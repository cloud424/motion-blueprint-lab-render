#!/usr/bin/env python3
"""Construct complete compact attribution text from exact reviewed source ledger.
No network calls. The same function is used by master and failed-child recovery.
Do not rely on a repository link being publicly accessible.
"""
import re, hashlib
from documentary_mix import release_source_count
from urllib.parse import urlsplit

REPO="cloud424/motion-blueprint-lab-render"
LICENSES={
    "https://www.pexels.com/license/":"Pexels",
    "https://creativecommons.org/licenses/by/2.0/":"CC BY 2.0",
    "https://creativecommons.org/licenses/by/3.0/":"CC BY 3.0",
    "https://creativecommons.org/licenses/by/4.0/":"CC BY 4.0",
    "https://creativecommons.org/publicdomain/zero/1.0/":"CC0",
    "https://www.dvidshub.net/about/copyright":"US government",
    "https://creativecommons.org/publicdomain/mark/1.0/":"Public Domain Mark",
}
def req(ok,msg):
    if not ok:raise ValueError(msg)
def clean(v):
    req(isinstance(v,str) and bool(v.strip()) and not re.search(r"[\x00-\x1f\x7f]",v),"INVALID_COPY_FIELD")
    return v.strip()
def https(v):
    v=clean(v);u=urlsplit(v)
    req(u.scheme=="https" and u.hostname and not u.username and not u.password and not re.search(r"\s",v),"INVALID_SOURCE_URL")
    return v
def build(ep,q):
    cp=q["publication_copy"];title=clean(cp["title"])
    req(re.fullmatch(r"EP[0-9]{2,}",ep) and title.startswith(ep+" | ") and len(title)<=100,"PUBLIC_TITLE_SCOPE")
    credit=https(cp["sourceUrl"])
    req(credit==f"https://github.com/{REPO}/blob/main/episodes/{ep}_R3_Release_QA.json","PUBLIC_CREDIT_SCOPE")
    ledger=q["rights_evidence"]["source_ledger"]
    ids=q["real_source_ids"]
    release_source_count(q)
    licenses={}
    lines=[]
    for x in sorted(ledger,key=lambda s:s["scene"]):
        name=clean(x["creator"]);url=https(x["url"]);lic=https(x["license"])
        req(lic in LICENSES,"PUBLIC_COPY_UNSUPPORTED_LICENSE")
        req(bool(clean(x["modification"])),"PUBLIC_COPY_MISSING_EDIT")
        if lic not in licenses:licenses[lic]=str(len(licenses)+1)
        lines.append(f"{name} [{licenses[lic]}] {url}")
    photos=q["rights_evidence"].get("sourced_still_ledger",[])
    photo_lines=[]
    for x in sorted(photos,key=lambda s:s["scene"]):
        name=clean(x["creator"]);url=https(x["url"]);lic=https(x["license"])
        req(lic in LICENSES,"PUBLIC_COPY_UNSUPPORTED_PHOTO_LICENSE")
        change=clean(x["modification"])
        if lic not in licenses:licenses[lic]=str(len(licenses)+1)
        photo_lines.append(f"{name} [{licenses[lic]}] {url} ({change})")
    required=q["rights_evidence"].get("required_disclaimers",[])
    req(isinstance(required,list),"INVALID_DISCLAIMERS")
    # Preserve mandatory terms in the caption itself even for private GitHub.
    # Federal government material must always include a non-endorsement notice.
    if any(x["license"]=="https://www.dvidshub.net/about/copyright" or "u.s. army" in x["creator"].lower() for x in ledger):
        req(any("endorsement" in x.lower() and "not" in x.lower() for x in required),"GOVERNMENT_NON_ENDORSEMENT_MISSING")
    notes="\n".join(clean(x) for x in required)
    rights="\n".join(f"[{n}] {LICENSES[lic]} {lic}" for lic,n in licenses.items())
    desc=title+"\n\nOriginal documentary. Footage trimmed/reframed; source audio removed; original narration, captions and cutaways added.\n\nFootage:\n"+"\n".join(lines)+"\n\nLicenses:\n"+rights
    if photo_lines:desc=desc.replace("\n\nLicenses:\n","\n\nPhotographs:\n"+"\n".join(photo_lines)+"\n\nLicenses:\n",1)
    if any(row.get("kind")=="ai_still" for row in (q.get("documentary_composition") or {}).get("scenes",[])):
        desc+="\n\nSome scenes are labeled AI-generated reenactments, not archival footage."
    if notes:desc+="\n"+notes
    desc+="\n\nFull review: "+credit
    req(len(desc)<=2200,"PUBLIC_COPY_TOO_LONG_COMPLETE_CREDITS_REQUIRED")
    return title,desc,credit
def fingerprint(title,desc,credit):
    return hashlib.sha256((title+"\n"+desc+"\n"+credit).encode("utf-8")).hexdigest()
def selftest():
    ep="EP99";credit=f"https://github.com/{REPO}/blob/main/episodes/{ep}_R3_Release_QA.json"
    rows=[{"id":str(i),"scene":i+1,"creator":"Creator "+str(i),"url":f"https://example.org/video/{i}","license":"https://creativecommons.org/licenses/by/4.0/","modification":"trimmed"} for i in range(9)]
    q={"publication_copy":{"title":"EP99 | Test","sourceUrl":credit},"real_source_ids":[x["id"] for x in rows],"rights_evidence":{"source_ledger":rows}}
    a,b,c=build(ep,q);assert all(x["creator"] in b and x["url"] in b for x in rows)
    assert b.count(rows[0]["license"])==1 and fingerprint(a,b,c)==fingerprint(*build(ep,q))
    def rejected():
        try:build(ep,q)
        except ValueError:return True
        return False
    rows[0]["license"]="https://creativecommons.org/licenses/by-nc/4.0/";assert rejected()
    rows[0]["license"]="https://creativecommons.org/licenses/by/4.0/";rows[0]["creator"]="The U.S. Army";assert rejected()
    q["rights_evidence"]["required_disclaimers"]=["The appearance of U.S. military visual information does not imply endorsement."];assert "does not imply endorsement" in build(ep,q)[1]
    rows[0]["creator"]="x"*2300;assert rejected()
    print("PUBLICATION_COPY_SELF_TEST_PASS")
if __name__=="__main__":selftest()
