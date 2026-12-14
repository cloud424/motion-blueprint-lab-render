#!/usr/bin/env python3
"""Verify a revocable one-video Drive download without publishing or sharing the original."""
import hashlib,json,os,re,sys,urllib.error,urllib.parse,urllib.request
from pathlib import Path
from native_drive_stage import Drive,identity,verify,ID,PROFILE,API,NoRedirect

EP="EP12"
SHA="05ee558b27d65100e3a6dcc00969142a2ae6c1b79d7575ae9f3093621e0bc858"
SIZE=20509229
COPY=f"{EP}_{SHA[:20]}_DRIVE_DOWNLOAD_PROBE.mp4"
PROPS={"mblProfile":PROFILE,"mblEpisode":EP,"mblSHA256":SHA,"mblPurpose":"ep12-single-file-download-probe"}
HOSTS={"drive.google.com","drive.usercontent.google.com","www.googleapis.com"}

def need(ok,code):
    if not ok:raise ValueError(code)

def meta(d,f):
    return d.call("/files/"+f,query={"fields":"id,name,parents,trashed,ownedByMe,shared,size,sha256Checksum,mimeType,appProperties,webContentLink,resourceKey"})[1]

def copy_identity(d,f,m):
    return m.get("id")==f and m.get("name")==COPY and m.get("ownedByMe") is True and m.get("parents")==[d.folder] and m.get("trashed") is False and m.get("mimeType")=="video/mp4" and m.get("size")==str(SIZE) and m.get("sha256Checksum")==SHA and m.get("appProperties")==PROPS

def perm(d,f):
    _,r=d.call("/files/"+f+"/permissions",query={"fields":"nextPageToken,permissions(id,type,role,allowFileDiscovery)","pageSize":100})
    p=r.get("permissions")
    need(isinstance(p,list) and not r.get("nextPageToken"),"COPY_PERMISSION_LIST_INCOMPLETE")
    need(all(isinstance(x.get("id"),str) and re.fullmatch(r"[A-Za-z0-9_-]{1,160}",x["id"]) and
             (x.get("role")=="owner" or (x.get("type")=="anyone" and x.get("role")=="reader" and x.get("allowFileDiscovery") is False)) for x in p),"COPY_PERMISSION_UNEXPECTED")
    need(sum(x.get("role")=="owner" for x in p)==1,"COPY_OWNER_NOT_UNIQUE")
    anyone=[x["id"] for x in p if x.get("type")=="anyone"]
    need(len(anyone)<=1,"COPY_ANYONE_PERMISSION_AMBIGUOUS")
    return anyone[0] if anyone else None

def valid_host(url):
    u=urllib.parse.urlsplit(url)
    return u.scheme=="https" and u.netloc in HOSTS and not u.fragment

def download(url):
    opener=urllib.request.build_opener(NoRedirect())
    for _ in range(4):
        need(valid_host(url),"ANONYMOUS_DOWNLOAD_REDIRECT_NOT_GOOGLE_DRIVE")
        req=urllib.request.Request(url,headers={"Accept":"video/mp4,application/octet-stream","Accept-Encoding":"identity"})
        try:
            with opener.open(req,timeout=50) as r:
                need(r.status==200 and r.headers.get_content_type() in {"video/mp4","application/octet-stream"},"DRIVE_NOT_DIRECT_VIDEO")
                h=hashlib.sha256();count=0
                while chunk:=r.read(min(1048576,SIZE-count+1)):
                    count+=len(chunk);need(count<=SIZE,"DIRECT_SIZE_EXCEEDED");h.update(chunk)
                need(count==SIZE and h.hexdigest()==SHA,"DIRECT_FILE_BYTES_MISMATCH")
                return
        except urllib.error.HTTPError as exc:
            if exc.code not in {301,302,303,307,308} or not exc.headers.get("Location"):
                raise ValueError("DRIVE_DIRECT_HTTP_"+str(exc.code)) from None
            url=urllib.parse.urljoin(url,exc.headers["Location"])
        except OSError:
            raise ValueError("DRIVE_DIRECT_READ_UNAVAILABLE") from None
    raise ValueError("DRIVE_TOO_MANY_REDIRECTS")

def probe():
    stamp=json.loads(Path(f"episodes/{EP}_Drive_Staging.json").read_text())
    need(stamp=={"schema":PROFILE,"episode":EP,"source_sha256":SHA,"bytes":SIZE,
                 "stage_state":"private_exact_verified"},"EXACT_SOURCE_PROOF_MISSING")
    need(not Path("published",EP+".json").exists(),"EP12_ALREADY_RECORDED_NO_SHARE")
    d=Drive(os.environ.get("MBL_DRIVE_STAGE_FOLDER_ID"))
    source=d.find(identity(EP,SHA)[0])
    verify(d.read(source),source,d.folder,EP,SHA,SIZE,False)
    copy=d.find(COPY)
    if copy is None:
        _,f=d.call("/files/"+source+"/copy","POST",{"fields":"id"},{"name":COPY,"parents":[d.folder],"appProperties":PROPS})
        copy=f.get("id")
    need(isinstance(copy,str) and ID.fullmatch(copy) and copy!=source,"COPY_ID_INVALID")
    need(copy_identity(d,copy,meta(d,copy)),"COPY_IDENTITY_MISMATCH")
    try:
        if perm(d,copy) is None:
            d.call("/files/"+copy+"/permissions","POST",{"fields":"id,type,role,allowFileDiscovery"},
                   {"type":"anyone","role":"reader","allowFileDiscovery":False})
        m=meta(d,copy)
        need(copy_identity(d,copy,m) and m.get("shared") is True and perm(d,copy),"COPY_SHARE_READBACK_MISMATCH")
        q={"id":copy,"export":"download","confirm":"t"}
        if isinstance(m.get("resourceKey"),str) and re.fullmatch("[A-Za-z0-9_-]+",m["resourceKey"]):
            q["resourcekey"]=m["resourceKey"]
        download("https://drive.usercontent.google.com/download?"+urllib.parse.urlencode(q))
        print("EP12_DRIVE_DIRECT_BINARY_VERIFIED")
    finally:
        if copy_identity(d,copy,meta(d,copy)):
            p=perm(d,copy)
            if p:
                d.call("/files/"+copy+"/permissions/"+p,"DELETE")
            need(perm(d,copy) is None and meta(d,copy).get("shared") is False,"COPY_PERMISSION_REVOCATION_UNVERIFIED")
            verify(d.read(source),source,d.folder,EP,SHA,SIZE,False)
            print("EP12_TEMP_ACCESS_REVOKED_ORIGINAL_REMAINS_PRIVATE")
        else:
            raise ValueError("COPY_IDENTITY_CHANGED_REVIEW_PERMISSION")

if __name__=="__main__":
    try:
        if sys.argv[1:]==["--self-test"]:
            assert valid_host("https://drive.usercontent.google.com/download")
            assert not valid_host("https://drive.google.com@example.org/download")
            assert not valid_host("http://drive.google.com/download")
            print("DRIVE_DIRECT_HOST_GUARD_PASS")
        elif not sys.argv[1:]:
            probe()
        else:
            raise ValueError("BAD_ARGUMENTS")
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
