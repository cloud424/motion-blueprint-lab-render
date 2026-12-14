#!/usr/bin/env python3
"""Shared public-source identity, rights and provider cooldown gates.

Metadata permits private acquisition, never release. No scraping, guessed
media URLs, login bypass, alternate hosts for a rate-limited download, or paid
service. A candidate must retain the exact author, page and declared license.
"""
import hashlib, json, os, re, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from bounded_archival_download import media_cap

COMMONS_API="https://commons.wikimedia.org/w/api.php"
AGENT="MotionBlueprintLab/1.0 (https://github.com/cloud424/motion-blueprint-lab-render; licensed documentary footage research)"
CC_LICENSES={
    "https://creativecommons.org/licenses/by/2.0/":"CC BY 2.0",
    "https://creativecommons.org/licenses/by/3.0/":"CC BY 3.0",
    "https://creativecommons.org/licenses/by/4.0/":"CC BY 4.0",
    "https://creativecommons.org/publicdomain/zero/1.0/":"CC0 1.0",
}
DVIDS_TERMS="https://www.dvidshub.net/about/copyright"

class Text(HTMLParser):
    def __init__(self):super().__init__();self.parts=[]
    def handle_data(self,x):self.parts.append(x)

def plain(x):
    p=Text();p.feed(str(x or ""));return " ".join(" ".join(p.parts).split())

def field(meta,k):return plain(meta.get(k,{}).get("value",""))

def norm_license(s):
    u=urllib.parse.urlsplit(s or "")
    if u.scheme not in {"https","http"} or u.netloc!="creativecommons.org":return None
    # Normalize official translated deed URLs without admitting BY-SA/NC/ND.
    path=u.path.rstrip("/")
    path=re.sub(r"/deed(?:\.[a-zA-Z-]{2,20})?$","",path)
    v="https://creativecommons.org"+path+"/"
    return v if v in CC_LICENSES else None

def license_name_matches(license,name):
    # Commons reports CC0 as either CC0 or CC0 1.0. The exact URL still
    # has to identify the supported license; never accept generic "PD".
    if not license or license not in CC_LICENSES:return False
    return name==CC_LICENSES[license] or (license=="https://creativecommons.org/publicdomain/zero/1.0/" and name=="CC0")

def commons_video_mime(mime,title):
    # Ogg Theora video is commonly served as application/ogg. Accept only
    # explicit .ogv files in that container; FFmpeg must still prove video.
    return str(mime).startswith("video/") or (mime=="application/ogg" and str(title).lower().endswith(".ogv"))

def retry_seconds(headers,minimum=900):
    raw=headers.get("Retry-After","")
    try:delay=float(raw)
    except (ValueError,TypeError):
        try:delay=parsedate_to_datetime(raw).timestamp()-time.time()
        except (ValueError,TypeError,OverflowError):delay=minimum
    return int(max(minimum,delay+2))

def read_json(url,headers=None,timeout=40):
    req=urllib.request.Request(url,headers={"User-Agent":AGENT,"Accept":"application/json",**(headers or {})})
    with urllib.request.urlopen(req,timeout=timeout) as resp:
        return json.load(resp)

def commons_query(params):
    d=read_json(COMMONS_API+"?"+urllib.parse.urlencode({"action":"query","format":"json","formatversion":2,"maxlag":5,**params}))
    if "error" in d:raise ValueError("Commons API "+str(d["error"].get("code")))
    return d

def canonical_commons_asset(item):
    """Get the current official original URL and original SHA1, not a guessed CDN path."""
    name=item["file_name"].replace("_"," ")
    d=commons_query({"titles":"File:"+name,"prop":"imageinfo",
        "iiprop":"url|mime|size|sha1|extmetadata",
        "iiextmetadatafilter":"Artist|LicenseUrl|LicenseShortName|Restrictions|ImageDescription"})
    pages=d.get("query",{}).get("pages",[])
    if len(pages)!=1 or pages[0].get("missing") or pages[0]["title"].replace(" ","_")!="File:"+item["file_name"].replace(" ","_"):raise ValueError("Commons exact file title mismatch")
    info=pages[0].get("imageinfo",[])
    if len(info)!=1:raise ValueError("Commons original missing")
    i=info[0];e=i.get("extmetadata",{})
    if not commons_video_mime(i.get("mime",""),pages[0]["title"]):raise ValueError("Commons non-video original")
    if not 0<int(i.get("size",0)):raise ValueError("Commons original byte count unavailable")
    if field(e,"Restrictions").lower() not in ("","none","no restrictions"):raise ValueError("Commons restrictions require separate review")
    if not field(e,"Artist"):raise ValueError("Commons author missing")
    if item.get("license")==DVIDS_TERMS:
        # Narrow, explicit public-domain government candidate only. Exact DVIDS
        # source page/creator/review evidence has to be independently recorded.
        evidence=item.get("government_rights_evidence",{})
        if evidence.get("basis")!="US federal employee official duties" or not str(evidence.get("official_page","")).startswith("https://www.dvidshub.net/video/") or evidence.get("non_endorsement_disclaimer_required") is not True or field(e,"LicenseShortName").lower() not in {"public domain","pd","pd-usgov","pd-usgov-military-marines"}:
            raise ValueError("government public-domain evidence mismatch")
    else:
        lic=norm_license(field(e,"LicenseUrl"))
        if lic!=item.get("license") or not license_name_matches(lic,field(e,"LicenseShortName")):raise ValueError("Commons current license mismatch")
    url=i["url"];u=urllib.parse.urlsplit(url)
    if u.scheme!="https" or u.netloc!="upload.wikimedia.org" or not u.path.startswith("/wikipedia/commons/"):raise ValueError("Commons original URL outside official media")
    raw=i.get("sha1","")
    if not re.fullmatch(r"[0-9a-z]{20,40}",raw):raise ValueError("Commons original hash missing")
    proof={"provider":"wikimedia_commons","page_id":pages[0].get("pageid"),"sha1":raw,"bytes":i["size"],"author_metadata":field(e,"Artist"),"license_metadata":field(e,"LicenseShortName")}
    if i["size"]>media_cap(item,proof):raise ValueError("Commons original exceeds verified bounded size")
    return url,proof

def sha1_matches(path,expected):
    h=hashlib.sha1()
    with open(path,"rb") as f:
        for b in iter(lambda:f.read(1048576),b""):h.update(b)
    # MediaWiki imageinfo SHA1 may be a padded base36 value, or hexadecimal.
    if re.fullmatch(r"[0-9a-f]{40}",expected):return h.hexdigest()==expected
    return int(h.hexdigest(),16)==int(expected,36)

def selftest():
    import tempfile
    assert norm_license("http://creativecommons.org/licenses/by/2.0")=="https://creativecommons.org/licenses/by/2.0/"
    assert norm_license("https://creativecommons.org/licenses/by-nc/4.0/") is None
    assert norm_license("https://creativecommons.org/licenses/by-sa/4.0/") is None
    assert norm_license("https://creativecommons.org/publicdomain/zero/1.0/deed.en")=="https://creativecommons.org/publicdomain/zero/1.0/"
    assert norm_license("https://creativecommons.org/licenses/by-nc/4.0/deed.en") is None
    assert license_name_matches("https://creativecommons.org/publicdomain/zero/1.0/","CC0")
    assert not license_name_matches("https://creativecommons.org/licenses/by/4.0/","PD")
    assert commons_video_mime("application/ogg","File:test.ogv")
    assert not commons_video_mime("application/ogg","File:sound.ogg")
    assert retry_seconds({"Retry-After":"10"})==900
    assert retry_seconds({"Retry-After":"3600"})>=3600
    with tempfile.TemporaryDirectory() as t:
        p=Path(t)/"test";p.write_bytes(b"abc")
        assert sha1_matches(p,hashlib.sha1(b"abc").hexdigest())
        assert not sha1_matches(p,"0"*40)
    print("SOURCE_PROVIDER_POLICY_SELF_TEST_PASS")
if __name__=="__main__":selftest()
