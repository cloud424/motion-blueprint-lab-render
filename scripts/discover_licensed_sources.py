#!/usr/bin/env python3
"""Bounded Commons API source discovery; never make semantic or release claims from metadata."""
import argparse, hashlib, html, json, re, sys, time, urllib.parse, urllib.request, urllib.error
import os
from source_provider_policy import CC_LICENSES, AGENT, commons_query, norm_license, license_name_matches, commons_video_mime
from public_archive_sources import archive_search, figshare_search
from persist_discovered_candidates import protected_capacity
from pathlib import Path
from html.parser import HTMLParser

ROOT=Path("episodes")
API="https://commons.wikimedia.org/w/api.php"
LIC=CC_LICENSES
class Plain(HTMLParser):
    def __init__(self):super().__init__();self.parts=[]
    def handle_data(self,d):self.parts.append(d)
def plain(value):
    p=Plain();p.feed(str(value or ""));return " ".join(" ".join(p.parts).split()).strip()

def field(ext,k):
    return plain(ext.get(k,{}).get("value",""))

def normalized_license(value):return norm_license(value)

def topic_match(topic,title,description):
    # Search relevance is not source relevance: require topic-specific terms
    # in the actual filename or description, not in the user's query.
    text=(title+" "+description).lower().replace("_"," ")
    if re.search(r"\b(blender|tutorial animation|animated tutorial|simulation|screen recording|computer animation|cad tutorial|cake recipe|cake baking|origami|rice[ -]paper|bánh tráng|edible paper|bioprint(?:ing|er)?|printing organs|print organs|metal 3d printer|powder bed|resin printer|vat photopolymerization)\b",text):return False
    terms={
        "paper":r"(\b(papermaking|paper[ -]making|handmade paper|hand[ -]made paper|paper pulp|washi|paper mould|paper mold|paper maker|paper mill|papierherstellung|papiermacherei|papierschöpfen|papier schöpfen|geschept papier|fabrication du papier|fabrication papier)\b|手漉き和紙|紙漉き|手工造紙|手工造纸)",
        "material_extrusion_3d_printing":r"\b(3d[ -]print(?:er|ing|ed)?|3d[ -]druck(?:er)?|fused deposition|material extrusion|fused filament fabrication|fdm printer|fff printer)\b",
        "weaving":r"(\b(hand[ -]?loom|traditional (?:loom|weaving)|loom weaving|weaving loom|weaving tant|tant saree|warp(?:ing)? mill|leinenweberei|leinwand|webstuhl|métier à tisser)\b|তাঁত)",
        "cement":r"\b(cement (?:rotary kiln|kiln|manufactur|mill|plant|grind|production)|lime kiln|lime mortar|lime burning|limestone kiln|clinker|limestone quarry|roman (?:concrete|harbou?r|port)|ancient concrete)\w*\b",
    }
    return topic in terms and bool(re.search(terms[topic],text))

def candidate(page,role,topic=None):
    title=page.get("title","")
    if not title.startswith("File:") or not re.search(r"\.(webm|ogv|ogg|mp4)$",title,re.I):return None
    images=page.get("imageinfo",[])
    if len(images)!=1:return None
    i=images[0];e=i.get("extmetadata",{})
    if not commons_video_mime(i.get("mime",""),title):return None
    if not (0<int(i.get("size",0))<=380000000):return None
    license=normalized_license(field(e,"LicenseUrl"))
    name=field(e,"LicenseShortName")
    artist=field(e,"Artist")
    description=field(e,"ImageDescription")
    if topic is not None and not topic_match(topic,title,description):return None
    if not license_name_matches(license,name) or not artist or artist.lower() in ("unknown","unknown author","various","anonymous"):return None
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

# Known public category inventories are more useful than repeated keyword top hits.
# Role hints come from file descriptions, never the category name alone.
CATEGORIES={
    "paper":["Papermaking","Hand-made paper manufacturing","Washi","Pulping (paper manufacturing)","Paper mills","Paper museums"],
    "material_extrusion_3d_printing":["Videos of 3D printing","Fused deposition modeling"],
}
ROLE_TERMS={
    "weaving":[
        ("loom_frame",r"\b(aufschlagen des webstuhls|erecting the loom|wooden loom frame assembly)\b"),
        ("comparative_power_loom",r"\b(narrow shuttle loom|power overpick loom)\b"),
        ("warp_preparation",r"\b(warping mill|warp preparation|warping the loom|schären der kette|scheren der kette)\b"),
        ("weft_preparation",r"\b(rewinds thread|weft winding|winds? (?:the )?weft|winding bobbins?)\b"),
        ("loom_threading",r"\b(threading heddles|drawing in|einziehen der kette|threading the loom|anknüpfen und schlichten|kette anknüpfen)\b"),
        ("finishing",r"\b(finished cloth|woven cloth roll|tuchbaum|cloth take[ -]up)\b"),
        ("weaving_motion",r"\b(weaving (?:tant|by hand|saree)|hand[ -]?loom weaving|shuttle loom|herstellung von leinwand|traditional weaving)\b"),
    ],
    "cement":[
        ("historical",r"\b(traditional lime kiln|historic lime kiln|historic limestone kiln|traditional lime burning|archaeological kiln)\b"),
        ("site_context",r"\b(roman (?:concrete|harbor|harbour|port)|ancient concrete|historic lime mortar structure)\b"),
        ("raw_material",r"\b(limestone quarry|limestone extraction|limestone raw material|volcanic ash deposit|pumice deposits?)\b"),
        ("kiln",r"\b(cement kiln|rotary kiln|lime kiln|lime burning|limestone kiln|clinker furnace)\b"),
        ("grinding",r"\b(cement grind|clinker grind|cement mill|grinding mill)\w*\b"),
        ("mixing",r"\b(lime mortar mixing|mixing lime mortar|mixing (?:the )?lime and sand|mixing cement|mortar mix(?:er|ing))\b"),
        ("setting",r"\b(lime mortar (?:application|construction)|pointing lime mortar|mortar curing|curing lime mortar|laying lime mortar)\b"),
    ],
    "paper":[("fiber_prep",r"\b(bark|rag sorting|raw fiber|raw fibre|kozo|lumpen)\b"),("beating",r"\b(beating|stampfen|pulping|stamper)\b"),("vat",r"\b(vat|pulp mixing|bütte)\b"),("couching",r"\b(couching|gautschen|wet sheet transfer)\b"),("pressing",r"\b(screw press|pressing|papier pressen)\b"),("drying",r"\b(drying|trocknen|drying board)\b"),("finished_sheet",r"\b(finished sheet|finished paper)\b"),("sheet_forming",r"\b(mould|mold|screen|schöpfsieb|schöpfen|nagashizuki)\b"),("craft",r"\b(handmade paper|hand papermaking|hand-made paper|traditional papermaking|washi)\b")],
    "material_extrusion_3d_printing":[("filament",r"\b(filament spool|filament feed|feeding filament)\b"),("bed",r"\b(first layer|build plate adhesion|raft|brim)\b"),("infill",r"\b(infill|internal lattice)\b"),("removal",r"\b(remov(?:ing|al)|detaching|support removal)\b"),("part",r"\b(finished part|completed print|finished object)\b"),("extrusion",r"\b(nozzle|extruder|extruding|extrusion)\b"),("layers",r"\b(layer deposition|layer by layer)\b"),("build",r"\b(filament|fdm|fff|fused deposition|replicator|reprap|hangprinter)\b"),("context",r"\b(3d printer|3d printing|3d print)\b")]
}

def infer_role(topic,title,desc,preferred=()):
    raw=(title+" "+desc).replace("_"," ").lower()
    if not topic_match(topic,title,desc):return None
    matches=[role for role,pattern in ROLE_TERMS.get(topic,[]) if re.search(pattern,raw)]
    return next((role for role in matches if role in preferred), matches[0] if matches else None)

def try_role_search(search_fn, variants, index):
    """One provider response failure is not a completed negative search."""
    offset=(index//len(variants))*10
    first=variants[index%len(variants)]
    try:
        pages=search_fn(first,offset)
        if not pages and offset:
            pages=search_fn(variants[(index+1)%len(variants)],0)
    except urllib.error.HTTPError as ex:
        return [], ex.code, True
    except (ValueError,OSError,TypeError,KeyError) as ex:
        return [],type(ex).__name__,True
    if not isinstance(pages,list):
        return [],"MALFORMED_PROVIDER_RESPONSE",True
    return [p for p in pages if isinstance(p,dict)],None,False

def category_pages(category):
    # A category's first 50 alphabetical members are often photos. Enumerate
    # bounded member pages first, then request metadata ONLY for actual videos.
    # Bounded pagination prevents unbounded requests; respect official API limits.
    cont={};titles=[];seen=set()
    for _ in range(4):
        d=commons_query({"list":"categorymembers","cmtitle":"Category:"+category,
                         "cmnamespace":6,"cmtype":"file","cmlimit":100,**cont})
        for m in d.get("query",{}).get("categorymembers",[]):
            name=m.get("title","")
            if name.startswith("File:") and re.search(r"\.(webm|ogv|ogg|mp4)$",name,re.I) and name not in seen:
                titles.append(name);seen.add(name)
        cont=d.get("continue",{})
        if not cont or len(titles)>=30:break
        time.sleep(1)
    if cont and len(titles)<30:
        print("COMMONS_CATEGORY_SCAN_BOUNDED",category,len(titles),"not full inventory")
    pages=[]
    for i in range(0,min(len(titles),30),10):
        d=commons_query({"titles":"|".join(titles[i:i+10]),"prop":"imageinfo",
                         "iiprop":"url|mime|size|sha1|extmetadata",
                         "iiextmetadatafilter":"Artist|LicenseUrl|LicenseShortName|Restrictions|ImageDescription"})
        pages.extend(d.get("query",{}).get("pages",[]))
        time.sleep(1)
    print("COMMONS_CATEGORY_VIDEO_CANDIDATES",category,len(pages))
    return pages

def gap_priority(ep,state,sources,plan):
    # Only current, exact report-bound gaps may influence the next search.
    # Old role gaps must not keep biasing a newly acquired or provisioned film.
    path=ROOT/f"{ep}_Source_Role_Gaps.json"
    missing=set()
    if path.exists():
        d=load(path)
        digest=state.get("last_source_result",{}).get("report_sha256","")
        if digest and d.get("episode")==ep and d.get("report_sha256")==digest and d.get("status")=="private_role_coverage_incomplete":
            missing={x["role"] for x in d.get("source_role_coverage",{}).values() if isinstance(x,dict) and x.get("actual_options")==0}
            missing.update(x for x in d.get("unmatched_roles",[]) if isinstance(x,str))
            print(ep,"DISTINCT_ROLE_ASSIGNMENT",d.get("maximum_distinct_assignments","legacy"),"of",d.get("required_distinct_assignments",9),"conflict",d.get("conflict_roles",[]))
    acquired=set(state.get("last_source_result",{}).get("roles",[]))
    print(ep,"EXACT_SOURCE_ROLE_GAPS",",".join(sorted(missing)) or "no_current_gap_record")
    ordered=sorted(plan.items(),key=lambda kv:(kv[0] not in missing,("discovery_"+kv[0]) in acquired,sum(x.get("stage")=="discovery_"+kv[0] and not x.get("skip_reason") for x in sources)))
    return ordered,missing

def pexels_pages(query,topic,role):
    # Uses the existing secret only when configured. No secret value is logged.
    key=os.environ.get("PEXELS_API_KEY","").strip()
    if not key:return []
    if "incategory:" in query or not re.search("[a-zA-Z]",query):return []
    url="https://api.pexels.com/videos/search?"+urllib.parse.urlencode({"query":query.replace('"',''),"per_page":15,"min_duration":15})
    req=urllib.request.Request(url,headers={"Authorization":key,"User-Agent":AGENT,"Accept":"application/json"})
    with urllib.request.urlopen(req,timeout=30) as resp:d=json.load(resp)
    out=[]
    for v in d.get("videos",[]):
        page=v.get("url","");u=urllib.parse.urlsplit(page);vid=str(v.get("id",""))
        if u.scheme!="https" or u.netloc!="www.pexels.com" or not re.fullmatch(r"/video/[^/]+-"+re.escape(vid)+r"/?",u.path) or not vid.isdigit():continue
        title=urllib.parse.unquote(u.path.split("/")[-2 if page.endswith("/") else -1]).replace("-"," ")
        actual=infer_role(topic,title,"",(role,))
        if not actual or not isinstance(v.get("duration"),(int,float)) or v["duration"]<14.5:continue
        author=v.get("user",{}).get("name")
        if not isinstance(author,str) or not author.strip():continue
        out.append({"slug":"pexels_"+vid,"id":vid,"url":page.rstrip("/")+"/","author":author,"stage":"discovery_"+actual,
            "orientation":"portrait" if v.get("height",0)>v.get("width",0) else "landscape","page_verified":True,
            "license":"https://www.pexels.com/license/","source_type":"pexels","duration_hint_seconds":v["duration"],
            "provider_metadata":{"description":title,"official_api":"Pexels videos/search","id":vid},
            "rights_review":"Official Pexels video search metadata; private download, actual content and third-party rights pending."})
    return out

def load(p):return json.loads(p.read_text())
def main():
    plans=load(Path("editorial/Source_Discovery_Plan.json"))
    rotation=load(Path("editorial/Motion_Blueprint_Lab_Rotation.json"))
    topics={x["episode"]:x["topic"] for x in rotation["fixed_examples"]}
    used=set()
    for p in ROOT.glob("EP*_R3_Release_QA.json"):
        used.update(str(x) for x in load(p).get("real_source_ids",[]))
    changes=0
    print("PEXELS_OPTIONAL_API", "configured" if os.environ.get("PEXELS_API_KEY","").strip() else "not_configured_no_new_authorization")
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
        ids={str(x["id"]) for x in sources}
        active_count=protected_capacity(sources)
        if active_count>=30:print(ep,"REVIEW_REQUIRED_ALL_SLOTS_PROTECTED");continue
        added=[]
        topic=topics.get(ep)
        queries,missing=gap_priority(ep,s,sources,plan)
        # Do not let already-covered roles fill a batch before exact gaps run.
        # Classification still requires role evidence in the provider metadata.
        def classify(topic,title,description):
            actual=infer_role(topic,title,description,missing)
            return actual if not missing or actual in missing else None
        def want(obj):
            stage=obj.get("stage","")
            return (not missing or (stage.removeprefix("discovery_") in missing and sum(x["stage"]==stage for x in added)<2)) and obj["id"] not in ids and obj["id"] not in used
        # Try direct public category inventory before keyword search. Restrict
        # each batch to candidate titles/descriptions with a meaningful role.
        commons_limited=False
        incomplete_roles=set()
        for category in ([] if missing else CATEGORIES.get(topic,[])):
            try:
                pages=category_pages(category)
                for page in pages:
                    desc=field((page.get("imageinfo") or [{}])[0].get("extmetadata",{}),"ImageDescription")
                    actual=classify(topic,page.get("title",""),desc)
                    if not actual:continue
                    obj=candidate(page,actual,topic)
                    if obj and want(obj):
                        ids.add(obj["id"]);added.append(obj)
                    if len(added)>=8 or active_count+len(added)>=30:break
            except urllib.error.HTTPError as ex:
                print(ep,"COMMONS_CATEGORY_DEFERRED",ex.code,"retry after provider cooldown")
                if ex.code in (429,503):commons_limited=True;break
            except (ValueError,OSError) as ex:print(ep,"COMMONS_CATEGORY_PENDING",type(ex).__name__)
            if len(added)>=8 or active_count+len(added)>=30:break
            time.sleep(2)
        # Rotate across roles already represented in the current manifest; use a
        # fixed bounded batch so repeated runs do not exhaust shared provider quotas.
        # Do not endlessly search the identical top ten records. Alternate
        # multilingual/category queries and pagination in each six-hour slot.
        tick=int(time.time()//21600)
        for role,variants in queries:
            if missing and role not in missing:continue
            if isinstance(variants,str):variants=[variants]
            if not isinstance(variants,list) or not variants or not all(isinstance(v,str) and v.strip() for v in variants):raise ValueError("bad query variants")
            index=(tick+int(hashlib.sha256(role.encode()).hexdigest()[:4],16))%(len(variants)*4)
            query=variants[index%len(variants)]
            offset=(index//len(variants))*10
            # First page catches new uploads; alternate pages/terms recover scarce topics.
            if len(added)>=8 or active_count+len(added)>=30:break
            if os.environ.get("PEXELS_API_KEY","").strip():
                try:
                    for obj in pexels_pages(query,topic,role):
                        if want(obj):
                            ids.add(obj["id"]);added.append(obj)
                        if len(added)>=8 or active_count+len(added)>=30:break
                except urllib.error.HTTPError as ex:
                    print(ep,"PEXELS_API_DEFERRED",ex.code)
                    if ex.code in (401,403,429,503):os.environ.pop("PEXELS_API_KEY",None)
                except (OSError,ValueError) as ex:print(ep,"PEXELS_API_PENDING",type(ex).__name__)
            if commons_limited:continue
            pages,reason,blocked=try_role_search(search,variants,index)
            if blocked:
                incomplete_roles.add(role)
                print(ep,"COMMONS_SEARCH_DEFERRED",role,reason)
                if reason in (429,503):commons_limited=True
                continue
            for page in pages:
                desc=field((page.get("imageinfo") or [{}])[0].get("extmetadata",{}),"ImageDescription")
                actual=infer_role(topic,page.get("title",""),desc,(role,) if role in missing else ())
                if not actual:continue
                obj=candidate(page,actual,topic)
                if obj and want(obj):
                    ids.add(obj["id"]);added.append(obj)
                    if sum(x["stage"]=="discovery_"+role for x in added)>=2:break
            time.sleep(2)
            if active_count+len(added)>=30 or len(added)>=8:break
        if incomplete_roles:
            print(ep,"COMMONS_INCOMPLETE_ROLES_NOT_NEGATIVE_EVIDENCE",sorted(incomplete_roles))
        # Independent public repositories do not consume Commons request quota.
        # Never infer commercial reuse rights from a search result alone.
        # Reserve part of each cycle for new providers even when Commons found candidates.
        archive_terms={"paper":'"papermaking" OR "paper making" OR "handmade paper" OR "washi"', "material_extrusion_3d_printing":'"fused filament fabrication" OR "3D printer" OR "3D printing"', "cement":'"lime kiln" OR "cement manufacturing"', "weaving":'"handloom weaving" OR "hand loom" OR "Leinenweberei"'}
        research_terms={"paper":["papermaking","handmade paper","pulp fiber"],"material_extrusion_3d_printing":["fused filament fabrication","material extrusion 3D printing","3D printer filament"],"cement":["cement manufacturing","lime kiln"]}
        if topic in archive_terms and active_count+len(added)<30:
            try:
                page=1+(int(time.time()//21600)%8)
                extra=archive_search(archive_terms[topic],classify,topic,ids|used,page=page)
                print(ep,"ARCHIVE_PAGE_RECOVERY",page)
                stop_at=min(len(added)+4,8,30-active_count)
                for obj in extra:
                    if len(added)>=stop_at:break
                    if want(obj):
                        ids.add(obj["id"]);added.append(obj)
                print(ep,"PUBLIC_ARCHIVE_NEW",len(extra))
            except urllib.error.HTTPError as ex:
                print(ep,"PUBLIC_ARCHIVE_DEFERRED",ex.code)
            except (OSError,ValueError,KeyError,TypeError) as ex:
                print(ep,"PUBLIC_ARCHIVE_PENDING",type(ex).__name__)
        if topic in research_terms and active_count+len(added)<30:
            terms=research_terms[topic]
            query=terms[int(time.time()//21600)%len(terms)]
            try:
                page=1+(int(time.time()//21600)//len(terms)%8)
                extra=figshare_search(query,classify,topic,ids|used,page=page)
                print(ep,"RESEARCH_PAGE_RECOVERY",page)
                stop_at=min(len(added)+4,8,30-active_count)
                for obj in extra:
                    if len(added)>=stop_at:break
                    if want(obj):
                        ids.add(obj["id"]);added.append(obj)
                print(ep,"PUBLIC_RESEARCH_NEW",len(extra))
            except urllib.error.HTTPError as ex:
                print(ep,"PUBLIC_RESEARCH_DEFERRED",ex.code)
            except (OSError,ValueError,KeyError,TypeError) as ex:
                print(ep,"PUBLIC_RESEARCH_PENDING",type(ex).__name__)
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
    assert infer_role("weaving","Bäuerliche Leinenweberei - 1. Schären der Kette","")=="warp_preparation"
    assert infer_role("weaving","Pinki Das Rewinds Thread for Weaving Tant Saree","")=="weft_preparation"
    assert infer_role("weaving","Weaving Tant Saree by Handloom","")=="weaving_motion"
    assert infer_role("weaving","Bäuerliche Leinenweberei - 4. Die Herstellung von Leinwand","")=="weaving_motion"
    assert infer_role("weaving","3D Blender traditional weaving simulation","") is None
    assert infer_role("weaving","Historic lime kiln","") is None
    def bad_response(q,o): raise ValueError("synthetic provider response rejected")
    assert try_role_search(bad_response,["a","b"],0)==([],"ValueError",True)
    def limited_response(q,o): raise urllib.error.HTTPError("https://example.com",429,"fixture",None,None)
    assert try_role_search(limited_response,["a","b"],0)==([],429,True)
    seen=[]
    def sparse_role(q,o):
        seen.append((q,o))
        return [] if o else [{"title":"Narrow shuttle loom"}]
    assert try_role_search(sparse_role,["a","b"],2)==([{"title":"Narrow shuttle loom"}],None,False)
    assert seen==[("a",10),("b",0)]
    assert try_role_search(lambda *a:{"bad":True},["a"],0)==([],"MALFORMED_PROVIDER_RESPONSE",True)
    assert topic_match("paper","Herstellung","Papierherstellung mit Schöpfsieb")
    assert topic_match("paper","手漉き和紙","伝統工芸")
    assert topic_match("material_extrusion_3d_printing","3D printer operating","filament deposition")
    assert not topic_match("material_extrusion_3d_printing","3D printer simulation","software animation")
    p["imageinfo"][0]["extmetadata"]["Restrictions"]["value"]="Trademarked"
    assert candidate(p,"test") is None
    p["imageinfo"][0]["extmetadata"]["Restrictions"]["value"]=""
    p["imageinfo"][0]["extmetadata"]["LicenseUrl"]["value"]="https://creativecommons.org/licenses/by-nc/4.0/"
    assert candidate(p,"test") is None
    assert infer_role("material_extrusion_3d_printing","3D printer extruder","filament extrusion")=="extrusion"
    assert infer_role("material_extrusion_3d_printing","Can you 3D print organs","") is None
    assert infer_role("paper","Traditional Vietnamese rice paper making","") is None
    assert infer_role("paper","Paper making with screw press","")=="pressing"
    assert infer_role("paper","Papermaking kozo fibers drying on a board","",{"drying"})=="drying"
    assert infer_role("paper","Papermaking kozo fibers","",{"drying"})=="fiber_prep"
    from tempfile import TemporaryDirectory
    global ROOT
    original_root=ROOT
    with TemporaryDirectory() as tmp:
        ROOT=Path(tmp)
        plan={"craft":["craft"],"drying":["drying"],"beating":["beating"]}
        gap={"episode":"EP11","report_sha256":"bound","status":"private_role_coverage_incomplete",
             "source_role_coverage":{"11":{"actual_options":0,"role":"drying"}},
             "unmatched_roles":["beating"]}
        (ROOT/"EP11_Source_Role_Gaps.json").write_text(json.dumps(gap))
        ordered,missing=gap_priority("EP11",{"last_source_result":{"report_sha256":"bound"}},[],plan)
        assert missing=={"beating","drying"} and ordered[-1][0]=="craft"
        assert not gap_priority("EP11",{"last_source_result":{"report_sha256":"stale"}},[],plan)[1]
        ROOT=original_root
    print("SOURCE_DISCOVERY_SELF_TEST_PASS")

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--self-test",action="store_true");a=ap.parse_args()
    try:selftest() if a.self_test else main()
    except urllib.error.HTTPError as ex:
        print("SOURCE_PROVIDER_BLOCKED",ex.code,"RETRY_AFTER",ex.headers.get("Retry-After","not supplied"),"next scheduled run; do not evade provider limits")
        raise SystemExit(1)
    except (OSError,ValueError,KeyError) as ex:
        print("SOURCE_DISCOVERY_PENDING",type(ex).__name__);raise SystemExit(1)
