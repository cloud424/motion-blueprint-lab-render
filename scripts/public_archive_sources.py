#!/usr/bin/env python3
"""Free public Internet Archive and Figshare metadata discovery and exact-file checks.
No account, token, paid service, guessed media URL, or implied release clearance.
"""
import hashlib, json, re, urllib.parse, urllib.request, urllib.error, time
from source_provider_policy import AGENT, CC_LICENSES, norm_license, plain, read_json
ARCHIVE="https://archive.org"
FIGSHARE="https://api.figshare.com/v2"
VIDEO=re.compile(r"\.(mp4|webm|mov|m4v|ogv|avi|mpg|mpeg)$",re.I)
IDENT=re.compile(r"[A-Za-z0-9_.-]{1,150}")
MAX=380000000

def joined(v):
    return "; ".join(plain(x) for x in v) if isinstance(v,list) else plain(v)

def safe_file(name):
    return isinstance(name,str) and len(name)<250 and VIDEO.search(name) and all(x not in {"",".",".."} for x in name.split("/")) and not any(c in name for c in "\\\r\n")

def archive_meta(identifier):
    if not isinstance(identifier,str) or not IDENT.fullmatch(identifier):raise ValueError("archive ID invalid")
    return read_json(ARCHIVE+"/metadata/"+urllib.parse.quote(identifier,safe=""))

def archive_files(d):
    m=d.get("metadata",{})
    if m.get("mediatype")!="movies" or d.get("is_dark") or str(m.get("access-restricted-item","false")).lower() not in {"false","0",""}:return []
    lic=norm_license(m.get("licenseurl")) if isinstance(m.get("licenseurl"),str) else None
    creator=joined(m.get("creator"))
    if not lic or not creator or creator.lower() in {"unknown","anonymous","various","not provided"}:return []
    ident=m.get("identifier")
    if not isinstance(ident,str) or not IDENT.fullmatch(ident):return []
    good=[]
    for f in d.get("files",[]):
        name=f.get("name")
        if f.get("source")!="original" or not safe_file(name) or str(f.get("private","false")).lower() not in {"false","0",""}:continue
        try:size=int(f.get("size",0))
        except (ValueError,TypeError):continue
        if not 0<size<=MAX or not re.fullmatch(r"[a-f0-9]{40}",str(f.get("sha1",""))):continue
        good.append((name,size,f["sha1"]))
    return [(ident,name,size,h,lic,creator,joined(m.get("title")),joined(m.get("description"))) for name,size,h in good]

def archive_search(terms,role_fn,topic,known,page=1):
    # Search indexes are discovery, not the rights authority. The prior
    # wildcard licenseurl query silently excluded valid item records.
    # Require explicit supported license in actual item metadata below.
    q='mediatype:movies AND (title:('+terms+') OR description:('+terms+'))'
    if not isinstance(page,int) or not 1<=page<=20:raise ValueError("archive page outside bounded range")
    url=ARCHIVE+"/advancedsearch.php?"+urllib.parse.urlencode({"q":q,"fl[]":"identifier","rows":12,"output":"json","page":page,"sort[]":"identifier asc"})
    result=read_json(url)
    docs=result.get("response",{}).get("docs",[])
    print("ARCHIVE_SEARCH_PAGE",page,"total",result.get("response",{}).get("numFound"),"returned",len(docs))
    added=[]
    for doc in docs[:12]:
        ident=doc.get("identifier")
        if not isinstance(ident,str) or not IDENT.fullmatch(ident) or "archive:"+ident in known:continue
        try:
            files=archive_files(archive_meta(ident))
            for ident,name,size,h,lic,author,title,desc in files[:1]:
                role=role_fn(topic,title+" "+name,desc)
                if not role:continue
                key="archive:"+ident
                added.append({"id":key,"slug":"archive_"+hashlib.sha256(key.encode()).hexdigest()[:18],"url":ARCHIVE+"/details/"+ident,"author":author,"stage":"discovery_"+role,"orientation":"unknown","page_verified":True,"source_type":"internet_archive","license":lic,"provider_metadata":{"identifier":ident,"file_name":name,"sha1":h,"bytes":size,"description":(title+" "+desc)[:1500]},"rights_review":"Public archive uploader-declared license and original creator metadata checked. Independent ownership, embedded rights and real process review still required; no release approval."})
        except urllib.error.HTTPError as ex:
            # A withdrawn/stale item does not invalidate the rest of a search page.
            if ex.code not in {404, 410}:
                raise
            print("ARCHIVE_ITEM_SKIPPED",ident,ex.code)
        except (ValueError,KeyError,TypeError) as ex:
            print("ARCHIVE_ITEM_SKIPPED",ident,type(ex).__name__)
        finally:time.sleep(1)
        if len(added)>=4:break
    return added

def archive_asset(item):
    meta=item["provider_metadata"];ident=meta["identifier"]
    if item["id"]!="archive:"+ident or item["url"]!=ARCHIVE+"/details/"+ident:raise ValueError("archive identity mismatch")
    for ident,name,size,h,lic,author,title,desc in archive_files(archive_meta(ident)):
        if name==meta.get("file_name") and h==meta.get("sha1") and size==meta.get("bytes") and lic==item["license"] and author==item["author"]:
            return ARCHIVE+"/download/"+urllib.parse.quote(ident,safe="")+"/"+urllib.parse.quote(name,safe="/"),{"sha1":h,"bytes":size,"provider":"internet_archive"}
    raise ValueError("archive current file/author/license/hash mismatch")

def figshare_meta(aid):
    if not isinstance(aid,int) or aid<=0:raise ValueError("Figshare article ID invalid")
    return read_json(FIGSHARE+"/articles/"+str(aid))

def figshare_files(d):
    if d.get("is_public") is False or d.get("is_embargoed") or d.get("is_confidential"):return []
    aid=d.get("id");version=d.get("version")
    if not isinstance(aid,int) or not isinstance(version,int) or version<1:return []
    lic=norm_license((d.get("license") or {}).get("url",""))
    authors=[plain(x.get("full_name")) for x in d.get("authors",[]) if isinstance(x,dict)]
    if not lic or not authors or not all(authors):return []
    doi=d.get("doi","")
    if not isinstance(doi,str) or not re.fullmatch(r"10\.\d{4,9}/[A-Za-z0-9._()/:-]+",doi):return []
    out=[]
    for f in d.get("files",[]):
        fid=f.get("id");name=f.get("name");url=f.get("downloadUrl",f.get("download_url",""))
        if not isinstance(fid,int) or not safe_file(name) or f.get("is_link_only"):continue
        if not re.fullmatch(r"https://(?:figshare.com|api.figshare.com)/ndownloader/files/"+str(fid),url):continue
        size=f.get("size");h=f.get("computed_md5")
        if not isinstance(size,int) or not 0<size<=MAX or not re.fullmatch(r"[a-f0-9]{32}",str(h or "")):continue
        out.append((aid,version,doi,fid,name,url,size,h,lic,"; ".join(authors),joined(d.get("title")),joined(d.get("description"))))
    return out

def figshare_search(terms,role_fn,topic,known,page=1):
    if not isinstance(page,int) or not 1<=page<=20:raise ValueError("figshare page outside bounded range")
    req=urllib.request.Request(FIGSHARE+"/articles/search",method="POST",data=json.dumps({"search_for":terms,"page_size":15,"page":page,"order":"published_date","order_direction":"desc"}).encode(),headers={"User-Agent":AGENT,"Accept":"application/json","Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=40) as resp:results=json.load(resp)
    print("FIGSHARE_SEARCH_PAGE",page,"returned",len(results))
    out=[]
    for row in results[:15]:
        aid=row.get("id")
        if not isinstance(aid,int) or aid<=0:continue
        try:
            for aid,ver,doi,fid,name,url,size,h,lic,author,title,desc in figshare_files(figshare_meta(aid)):
                key="figshare:"+str(aid)
                if key in known or any(x["id"]==key for x in out):continue
                role=role_fn(topic,title+" "+name,desc)
                if not role:continue
                out.append({"id":key,"slug":"figshare_"+str(aid),"url":"https://doi.org/"+doi,"author":author,"stage":"discovery_"+role,"orientation":"unknown","page_verified":True,"license":lic,"source_type":"figshare","provider_metadata":{"article_id":aid,"article_version":ver,"file_id":fid,"file_name":name,"md5":h,"bytes":size,"description":(title+" "+desc)[:1500]},"rights_review":"Public research repository exact item authors and explicit commercial-adaptation license checked. Verify selected research footage, third-party material and factual context independently before any release."})
        except urllib.error.HTTPError as ex:
            # A withdrawn/stale item does not invalidate the rest of a search page.
            if ex.code not in {404, 410}:
                raise
            print("FIGSHARE_ITEM_SKIPPED",aid,ex.code)
        except (ValueError,KeyError,TypeError) as ex:
            print("FIGSHARE_ITEM_SKIPPED",aid,type(ex).__name__)
        finally:time.sleep(1)
        if len(out)>=4:break
    return out

def figshare_asset(item):
    m=item["provider_metadata"];aid=m["article_id"]
    if item["id"]!="figshare:"+str(aid):raise ValueError("Figshare source ID mismatch")
    for aid,ver,doi,fid,name,url,size,h,lic,author,title,desc in figshare_files(figshare_meta(aid)):
        if ver==m.get("article_version") and fid==m.get("file_id") and name==m.get("file_name") and h==m.get("md5") and size==m.get("bytes") and lic==item["license"] and author==item["author"] and item["url"]=="https://doi.org/"+doi:
            return url,{"md5":h,"bytes":size,"provider":"figshare"}
    raise ValueError("Figshare current item/file/license/hash mismatch")

def identity_matches(path,meta):
    if path.stat().st_size!=int(meta["bytes"]):return False
    h=hashlib.md5() if "md5" in meta else hashlib.sha1()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1048576),b""):h.update(b)
    return h.hexdigest()==meta.get("md5",meta.get("sha1"))

def selftest():
    d={"metadata":{"identifier":"example","mediatype":"movies","creator":"Author","licenseurl":"https://creativecommons.org/licenses/by/4.0/"},"files":[{"name":"file.mp4","source":"original","size":"200","sha1":"a"*40}]}
    assert len(archive_files(d))==1
    d["metadata"]["licenseurl"]="https://creativecommons.org/licenses/by-nc/4.0/"
    assert not archive_files(d)
    d["metadata"]["licenseurl"]="https://creativecommons.org/licenses/by/4.0/"
    d["files"][0]["private"]="true"
    assert not archive_files(d)
    assert not safe_file("../fake.mp4") and not safe_file("test.jpg")
    f={"id":1,"version":1,"doi":"10.1234/test","license":{"url":"https://creativecommons.org/licenses/by/4.0/"},"authors":[{"full_name":"Scientist"}],"files":[{"id":2,"name":"clip.mp4","downloadUrl":"https://figshare.com/ndownloader/files/2","size":500,"computed_md5":"a"*32}]}
    assert len(figshare_files(f))==1
    f["files"][0]["downloadUrl"]="https://example.org/file.mp4";assert not figshare_files(f)
    print("PUBLIC_ARCHIVE_SOURCE_SELF_TEST_PASS")
if __name__=="__main__":selftest()
