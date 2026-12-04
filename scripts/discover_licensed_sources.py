#!/usr/bin/env python3
"""Bounded Commons API source discovery; never make semantic or release claims from metadata."""
import argparse, hashlib, html, json, re, sys, time, urllib.parse, urllib.request, urllib.error
from pathlib import Path
from html.parser import HTMLParser

ROOT=Path("episodes")
API="https://commons.wikimedia.org/w/api.php"
LIC={
    "https://creativecommons.org/licenses/by/3.0/":"CC BY 3.0",
    "https://creativecommons.org/licenses/by/4.0/":"CC BY 4.0",
    "https://creativecommons.org/publicdomain/zero/1.0/":"CC0 1.0",
}
class Plain(HTMLParser):
    def __init__(self):super().__init__();self.parts=[]
    def handle_data(self,d):self.parts.append(d)
def plain(value):
    p=Plain();p.feed(str(value or ""));return " ".join(" ".join(p.parts).split()).strip()

def field(ext,k):
    return plain(ext.get(k,{}).get("value",""))

def normalized_license(value):
    u=urllib.parse.urlsplit(value)
    if u.netloc!="creativecommons.org" or u.scheme not in ("http","https"):return None
    path=u.path.rstrip("/")+"/"
    val="https://creativecommons.org"+path
    return val if val in LIC else None

def topic_match(topic,title,description):
    # Search relevance is not source relevance: require topic-specific terms
    # in the actual filename or description, not in the user's query.
    text=(title+" "+description).lower().replace("_"," ")
    if re.search(r"\b(blender|tutorial animation|animated tutorial|simulation|screen recording|computer animation|cad tutorial|cake recipe|cake baking|origami)\b",text):return False
    terms={
        "paper":r"(\b(papermaking|paper[ -]making|handmade paper|hand[ -]made paper|paper pulp|washi|paper mould|paper mold|paper maker|paper mill|papierherstellung|papiermacherei|papierschöpfen|papier schöpfen|geschept papier|fabrication du papier|fabrication papier)\b|手漉き和紙|紙漉き|手工造紙|手工造纸)",
        "material_extrusion_3d_printing":r"\b(3d[ -]print(?:er|ing|ed)?|3d[ -]druck(?:er)?|fused deposition|material extrusion|fused filament fabrication|fdm printer|fff printer)\b",
        "cement":r"\b(cement (?:kiln|manufactur|mill|plant|grind|production)|lime kiln|lime mortar|lime burning|limestone kiln|clinker)\w*\b",
    }
    return topic in terms and bool(re.search(terms[topic],text))

def candidate(page,role,topic=None):
    title=page.get("title","")
    if not title.startswith("File:") or not re.search(r"\.(webm|ogv|ogg|mp4)$",title,re.I):return None
    images=page.get("imageinfo",[])
    if len(images)!=1:return None
    i=images[0];e=i.get("extmetadata",{})
    if not str(i.get("mime","")).startswith("video/"):return None
    if not (0<int(i.get("size",0))<=380000000):return None
    license=normalized_license(field(e,"LicenseUrl"))
    name=field(e,"LicenseShortName")
    artist=field(e,"Artist")
    description=field(e,"ImageDescription")
    if topic is not None and not topic_match(topic,title,description):return None
    if not license or name!=LIC[license] or not artist or artist.lower() in ("unknown","unknown author","various","anonymous"):return None
    restrictions=field(e,"Restrictions")
    if restrictions and restrictions.lower() not in ("none","no restrictions"):return None
    filename=title[5:]
    identifier="commons:"+filename.replace(" ","_")
    url="https://commons.wikimedia.org/wiki/File:"+urllib.parse.quote(filename.replace(" ","_"),safe="")
    return {"slug":"commons_"+hashlib.sha256(identifier.encode()).hexdigest()[:18],"id":identifier,"file_name":filename,"url":url,
            "author":artist[:600],"stage":"discovery_"+role,"orientation":"unknown","page_verified":True,"license":license,
            "source_type":"wikimedia_commons","provider_metadata":{"page_id":page.get("pageid"),"file_sha1":i.get("sha1"),"license_short_name":name,"description":field(e,"ImageDescription")[:700],"original_bytes":i.get("size")},
            "rights_review":"Official Commons API declared file author and exact supported license; actual media, semantic relevance, embedded and third-party rights review still pending. Do not treat metadata as release approval."}

def search(query,offset=0):
    params={"action":"query","format":"json","formatversion":2,"generator":"search","gsrnamespace":6,
            "gsrsearch":query+" filetype:video","gsrlimit":10,"gsroffset":int(offset),"prop":"imageinfo",
            "iiprop":"url|mime|size|sha1|extmetadata","iiextmetadatafilter":"Artist|LicenseUrl|LicenseShortName|Restrictions|ImageDescription"}
    req=urllib.request.Request(API+"?"+urllib.parse.urlencode(params),headers={"User-Agent":"MotionBlueprintLab/1.0 (https://github.com/cloud424/motion-blueprint-lab-render; educational licensed footage research)","Accept":"application/json"})
    with urllib.request.urlopen(req,timeout=30) as res:
        data=json.load(res)
    if "error" in data:raise ValueError("Commons API "+str(data["error"].get("code")))
    return data.get("query",{}).get("pages",[])

def load(p):return json.loads(p.read_text())
def main():
    plans=load(Path("editorial/Source_Discovery_Plan.json"))
    rotation=load(Path("editorial/Motion_Blueprint_Lab_Rotation.json"))
    topics={x["episode"]:x["topic"] for x in rotation["fixed_examples"]}
    used=set()
    for p in ROOT.glob("EP*_R3_Release_QA.json"):
        used.update(str(x) for x in load(p).get("real_source_ids",[]))
    changes=0
    for p in sorted(ROOT.glob("EP*_Source_Candidates.json")):
        d=load(p);ep=d.get("episode","")
        sp=ROOT/f"{ep}_Recovery_State.json"
        if not sp.exists() or (Path("published")/(ep+".json")).exists():continue
        s=load(sp)
        if s.get("stage")!="source_acquisition" or s.get("approval")!="pending":continue
        if s.get("render_provisioning")=="private_source_led_draft_ready":
            print(ep,"SOURCE_SELECTION_FROZEN_FOR_EXACT_RENDER");continue
        plan=plans["topics"].get(topics.get(ep))
        if not plan:print(ep,"DISCOVERY_PLAN_MISSING");continue
        sources=d["source_candidates"]
        if len([x for x in sources if not x.get("skip_reason")])>=30:print(ep,"CANDIDATE_LIMIT_REACHED_NEEDS_SELECTION");continue
        ids={str(x["id"]) for x in sources}
        active_count=sum(not x.get("skip_reason") for x in sources)
        added=[]
        # Rotate across roles already represented in the current manifest; use a
        # fixed bounded batch so repeated runs do not exhaust shared provider quotas.
        acquired=set(s.get("last_source_result",{}).get("roles",[]))
        queries=sorted(plan.items(),key=lambda kv:(("discovery_"+kv[0]) in acquired, sum(x.get("stage")=="discovery_"+kv[0] and not x.get("skip_reason") for x in sources)))
        # Do not endlessly search the identical top ten records. Alternate
        # multilingual/category queries and pagination in each six-hour slot.
        tick=int(time.time()//21600)
        for role,variants in queries:
            if isinstance(variants,str):variants=[variants]
            if not isinstance(variants,list) or not variants or not all(isinstance(v,str) and v.strip() for v in variants):raise ValueError("bad query variants")
            index=(tick+int(hashlib.sha256(role.encode()).hexdigest()[:4],16))%(len(variants)*4)
            query=variants[index%len(variants)]
            offset=(index//len(variants))*10
            # First page catches new uploads; alternate pages/terms recover scarce topics.
            pages=search(query,offset)
            if not pages and offset:pages=search(query,0)
            for page in pages:
                obj=candidate(page,role,topics.get(ep))
                if obj and obj["id"] not in ids and obj["id"] not in used:
                    ids.add(obj["id"]);added.append(obj)
                    if sum(x["stage"]=="discovery_"+role for x in added)>=2:break
            time.sleep(2)
            if active_count+len(added)>=30 or len(added)>=8:break
        if added:
            d["source_candidates"]=sources+added[:30-active_count]
            p.write_text(json.dumps(d,indent=2,ensure_ascii=False)+"\n")
            changes+=1
        print(ep,"DISCOVERY_NEW",len(added[:30-active_count]),"METADATA_ONLY_NO_APPROVAL")
    print("DISCOVERY_MANIFEST_CHANGES",changes)

def selftest():
    p={"title":"File:Test.webm","pageid":1,"imageinfo":[{"mime":"video/webm","size":1000,"sha1":"test","extmetadata":{"Artist":{"value":"<a>Example Creator</a>"},"LicenseUrl":{"value":"https://creativecommons.org/licenses/by/4.0/"},"LicenseShortName":{"value":"CC BY 4.0"},"Restrictions":{"value":""}}}]}
    assert candidate(p,"test")["author"]=="Example Creator"
    assert not topic_match("paper","PortoBay Christmas Tips King Cake Recipe","drying")
    assert not topic_match("material_extrusion_3d_printing","Extrude Blender 2.80 Fundamentals","software tutorial")
    assert topic_match("paper","Washi Paper Making","actual craft")
    assert topic_match("paper","Herstellung","Papierherstellung mit Schöpfsieb")
    assert topic_match("paper","手漉き和紙","伝統工芸")
    assert topic_match("material_extrusion_3d_printing","3D printer operating","filament deposition")
    assert not topic_match("material_extrusion_3d_printing","3D printer simulation","software animation")
    p["imageinfo"][0]["extmetadata"]["Restrictions"]["value"]="Trademarked"
    assert candidate(p,"test") is None
    p["imageinfo"][0]["extmetadata"]["Restrictions"]["value"]=""
    p["imageinfo"][0]["extmetadata"]["LicenseUrl"]["value"]="https://creativecommons.org/licenses/by-nc/4.0/"
    assert candidate(p,"test") is None
    print("SOURCE_DISCOVERY_SELF_TEST_PASS")

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--self-test",action="store_true");a=ap.parse_args()
    try:selftest() if a.self_test else main()
    except urllib.error.HTTPError as ex:
        print("SOURCE_PROVIDER_BLOCKED",ex.code,"RETRY_AFTER",ex.headers.get("Retry-After","not supplied"),"next scheduled run; do not evade provider limits")
        raise SystemExit(1)
    except (OSError,ValueError,KeyError) as ex:
        print("SOURCE_DISCOVERY_PENDING",type(ex).__name__);raise SystemExit(1)
