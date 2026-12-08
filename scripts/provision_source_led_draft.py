#!/usr/bin/env python3
"""Build a private draft only from nine actual distinct verified source proxy bytes.
No final semantic, copyright, or public release authorization is inferred."""
import argparse, hashlib, json, re, shutil, subprocess, tempfile, zipfile
from datetime import datetime, timezone
from pathlib import Path
from select_private_candidate import gh, artifacts, digest
from native_dispatch import persist
from buffer_mechanisms import SUPPORTED

ROOT=Path("episodes")
def read(p):return json.loads(Path(p).read_text())
def req(x,msg):
    if not x:raise ValueError(msg)

SCENE_SECONDS=347/24

def reviewed_window(m,item):
    # A reviewed interval is bound to the actual normalized proxy, not merely
    # its source title. It is private scene evidence, never release clearance.
    v=item.get("reviewed_proxy_window")
    if v is None:
        return {"start_seconds":0.0,"roles":[item.get("stage","")],"source_note":label(item),"basis":"metadata_candidate_only"}
    if v.get("status")!="reviewed_private_window" or v.get("proxy_sha256")!=m.get("sha256") or v.get("original_sha256")!=m.get("original_sha256"):
        return None
    try:
        start=float(v["start_seconds"]);end=float(v["end_seconds"])
        duration=float(m["duration"])
        if not (0<=start<end<=duration+.001 and end-start>=SCENE_SECONDS+.02 and start+SCENE_SECONDS+.02<=duration):return None
    except (ValueError,TypeError,KeyError):return None
    roles=v.get("roles")
    if not isinstance(roles,list) or not roles or not all(isinstance(x,str) and x for x in roles):return None
    note=v.get("source_note")
    if not isinstance(note,str) or not note or len(note)>64:return None
    return {"start_seconds":start,"end_seconds":end,"roles":roles,"source_note":note,"basis":"exact_proxy_visual_review"}

def role_match(scene,m,item):
    v=reviewed_window(m,item)
    return v is not None and any(role in scene["aliases"] or role.startswith("discovery_") and role[10:] in scene["aliases"] for role in v["roles"])

def distinct_role_coverage(scenes,rows,items):
    """Maximum matching over conservative independent-source equivalence groups.
    Count group conflicts, not just roles with zero candidates. Metadata-only
    edges are private candidates, never observations or release approval.
    """
    scenes=[s for s in scenes if s["type"]=="real"]
    parent=list(range(len(rows)))
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]];i=parent[i]
        return i
    seen={}
    for i,m in enumerate(rows):
        item=items[m["slug"]]
        keys=[("id",str(m["pexels_id"])),("hash",m["original_sha256"])]
        if item.get("source_group"):keys.append(("group",item["source_group"]))
        for k in keys:
            if k in seen:parent[root(i)]=root(seen[k])
            else:seen[k]=i
    groups={root(i) for i in range(len(rows))}
    options={};reviewed={};counts={}
    for s in scenes:
        n=s["n"];opts=[i for i,m in enumerate(rows) if role_match(s,m,items[m["slug"]])]
        options[n]=sorted({root(i) for i in opts})
        reviewed[n]={root(i) for i in opts if reviewed_window(rows[i],items[rows[i]["slug"]])["basis"]=="exact_proxy_visual_review"}
        counts[n]=len(opts)
    matched={}
    def augment(n,visited):
        for g in options[n]:
            if g in visited:continue
            visited.add(g)
            if g not in matched or augment(matched[g],visited):
                matched[g]=n;return True
        return False
    for s in sorted(scenes,key=lambda s:(len(options[s["n"]]),s["n"])):
        augment(s["n"],set())
    assigned=set(matched.values())
    details={str(s["n"]):{"role":s["role"],"actual_options":counts[s["n"]],"independent_options":len(options[s["n"]]),"exact_reviewed_independent_options":len(reviewed[s["n"]]),"maximum_assignment_matched":s["n"] in assigned} for s in scenes}
    return {"independent_source_groups":len(groups),"maximum_distinct_assignments":len(assigned),
        "required_distinct_assignments":len(scenes),"missing_roles":sorted({s["role"] for s in scenes if not options[s["n"]]}),
        "unmatched_roles":sorted({s["role"] for s in scenes if s["n"] not in assigned}),
        "conflict_roles":sorted({s["role"] for s in scenes if options[s["n"]] and s["n"] not in assigned}),
        "source_role_coverage":details,"semantic_release_approval":False}

def choose(scenes,rows,items):
    scenes=[s for s in scenes if s["type"]=="real"]
    options={}
    for s in scenes:
        options[s["n"]]=[m for m in rows if role_match(s,m,items[m["slug"]])]
    # Solve a complete distinct assignment; not greedy reuse of one source
    # across several film beats. Deterministic tie order.
    order=sorted(scenes,key=lambda s:(len(options[s["n"]]),s["n"]))
    selected={}
    def dfs(i,ids,hashes,groups):
        if i==len(order):return True
        n=order[i]["n"]
        for m in options[n]:
            id=str(m["pexels_id"]);h=m["original_sha256"]
            group=items[m["slug"]].get("source_group") or id
            if id in ids or h in hashes or group in groups:continue
            selected[n]=m
            if dfs(i+1,ids|{id},hashes|{h},groups|{group}):return True
            selected.pop(n,None)
        return False
    if not dfs(0,set(),set(),set()):
        return None,{str(s["n"]):{"role":s["role"],"actual_options":len(options[s["n"]])} for s in scenes}
    return selected,{}

def label(item):
    s=(item.get("rights_review","")+" "+item.get("stage","")+" "+item.get("provider_metadata",{}).get("description","")).lower()
    if "reenactment" in s or "reconstruction" in s:return "MODERN CRAFT RECONSTRUCTION"
    if "time lapse" in s or "time-lapse" in s or "timelapse" in s:return "REAL PROCESS - TIME LAPSE"
    return "REAL CRAFT DEMONSTRATION" if any(x in s for x in ("paper","craft","washi")) else "REAL ENGINEERING FOOTAGE"

def exact_source_archive(run, aid, name, dest):
    """A re-run may leave multiple live artifacts with the same name."""
    repo = "cloud424/motion-blueprint-lab-render"
    route = f"repos/{repo}/actions/runs/{int(run)}/artifacts"
    listing = json.loads(gh("api", f"{route}?per_page=100"))
    exact = [a for a in listing.get("artifacts", [])
             if a.get("id") == int(aid) and a.get("name") == name and a.get("expired") is False]
    req(len(exact) == 1, "source artifact mismatch")
    archive = dest / "_source.zip"
    with archive.open("wb") as f:
        subprocess.run(["gh", "api", f"repos/{repo}/actions/artifacts/{int(aid)}/zip"],
                       stdout=f, check=True, timeout=180)
    signed = exact[0].get("digest", "")
    if signed:
        req(signed == "sha256:" + digest(archive), "source archive digest mismatch")
    with zipfile.ZipFile(archive) as z:
        names = [i for i in z.infolist() if not i.is_dir() and
                 (Path(i.filename).suffix == ".mp4" or Path(i.filename).name.endswith("_Source_Acquisition_Report.json"))]
        req(len(names) <= 100 and sum(i.file_size for i in names) <= 2 * 1024**3, "source archive size outside limits")
        for i in names:
            p = dest / Path(i.filename).name
            with z.open(i) as src, p.open("xb") as out:
                shutil.copyfileobj(src, out)

def still_handoff(plan, coverage, report_sha):
    """Durable private production work, not generated media or release approval."""
    if not re.fullmatch(r"[0-9a-f]{64}", report_sha):
        raise ValueError("invalid source evidence digest")
    requested = set(coverage["missing_roles"])
    requests = []
    for scene in plan["scenes"]:
        if scene["type"] != "real" or scene["role"] not in requested:
            continue
        if coverage["source_role_coverage"][str(scene["n"])]["actual_options"] != 0:
            raise ValueError("scene still has a verified proxy option")
        brief = {
            "episode": plan["episode"], "scene": scene["n"], "role": scene["role"],
            "subject": scene["title"], "visual_fact": scene["narration"],
            "historical_scope": plan.get("science_scope", ""),
            "fact_references": plan["sources"],
            "asset_type": "original_photoreal_cinematic_still",
            "on_screen_disclosure": "AI-GENERATED REENACTMENT",
            "count_as_real_motion": False, "paid_generation_allowed": False,
        }
        signature = hashlib.sha256(json.dumps(brief, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        requests.append({**brief, "work_key": signature})
    return {
        "source_report_sha256": report_sha,
        "status": "private_still_requests_pending" if requests else "no_uncovered_role",
        "requests": requests,
        "separate_source_conflicts": coverage["conflict_roles"],
        "render_authorized_by_this_record": False,
        "release_authorized": False,
    }

def process(plan):
    ep=plan["episode"];req(re.fullmatch(r"EP[0-9]{2,}",ep),"invalid episode")
    sp=ROOT/f"{ep}_Recovery_State.json"
    if not sp.exists() or Path("published",ep+".json").exists():return
    state=read(sp)
    if state.get("approval")!="pending":return
    if state.get("stage")=="render_pending":
        # Existing valid source artifact is reused until the renderer advances.
        # If it expired, reopen acquisition without granting any approval.
        run=state.get("last_source_result",{}).get("run_id")
        aid=state.get("last_source_result",{}).get("artifact_id")
        if run and aid and artifacts(run).get(state.get("source_artifact",""),{}).get("id")==aid:
            print(ep,"EXACT_RENDER_INPUT_ALREADY_PROVISIONED");return
        state.update(stage="source_acquisition",render_provisioning="reacquire_expired_private_source",
                     last_error="Private source artifact expired; reacquire exact or alternate eligible sources before new private draft.",
                     next_action="Resume native acquisition; no release approval.")
        state["last_source_result"]["stage_ready"]=False
        persist(sp,state);return
    if state.get("stage")!="source_acquisition":return
    proof=state.get("last_source_result",{})
    if not proof.get("run_id") or not proof.get("artifact_id"):
        print(ep,"WAIT_ACTUAL_SOURCE_ARTIFACT",state.get("acquired_source_count",0));return
    run=int(proof["run_id"]);aid=int(proof["artifact_id"])
    name=state["source_artifact"]
    cand_path=Path(state["source_candidates_document"])
    manifest=read(cand_path);req(manifest["episode"]==ep,"wrong source manifest")
    items={x["slug"]:x for x in manifest["source_candidates"] if not x.get("skip_reason")}
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        exact_source_archive(run, aid, name, root)
        paths=list(root.glob(f"{ep}_Source_Acquisition_Report.json"))
        req(len(paths)==1,"source report missing")
        rp=paths[0];report=read(rp)
        req(report["episode"]==ep and report["QA_APPROVED"] is False,"source report invalid")
        req(digest(rp)==proof["report_sha256"] and report["candidate_manifest_sha256"]==digest(cand_path),"source report stale")
        good=[]
        for x in report["outputs"]:
            if x.get("result")!="downloaded_valid_media_not_release_approved":continue
            m=x["meta"];slug=m["slug"];item=items.get(slug)
            if not item:continue
            req(re.fullmatch(r"[a-z0-9_]+",slug),"invalid slug")
            p=rp.parent/(slug+".mp4")
            req(p.is_file() and p.stat().st_size==m["bytes"] and digest(p)==m["sha256"],"actual proxy hash mismatch")
            req(str(m["pexels_id"])==str(item["id"]) and m["page"]==item["url"] and m["license"]==item["license"] and m["contributor"]==item["author"],"source identity/rights metadata mismatch")
            if m["duration"]>=14.5 and re.fullmatch(r"[a-f0-9]{64}",str(m.get("original_sha256",""))):good.append(m)
        selected,gaps=choose(plan["scenes"],good,items)
        if selected is None:
            gap_path=ROOT/f"{ep}_Source_Role_Gaps.json"
            coverage=distinct_role_coverage(plan["scenes"],good,items)
            persist(gap_path,{"episode":ep,"report_sha256":digest(rp),"actual_proxy_count":len(good),**coverage,"approval":"pending","status":"private_role_coverage_incomplete",
                              "still_fallback":still_handoff(plan,coverage,digest(rp))})
            print(ep,"SOURCE_ROLE_MAXIMUM_ASSIGNMENT",coverage["maximum_distinct_assignments"],"of",coverage["required_distinct_assignments"],"conflicts",coverage["conflict_roles"])
            print(ep,"SOURCE_ROLE_COVERAGE_BLOCKED",json.dumps(gaps));return
        req(report.get("stage_ready") is True,"acquisition count/roles threshold not reached")
        draft={k:v for k,v in plan.items() if k!="scenes"}
        draft.update(stage="private_draft_pending_actual_render_and_QA",selected_acquisition_report_sha256=digest(rp),
                     selected_source_run_id=run,selected_source_artifact_id=aid,source_role_selection_only=True)
        scenes=[]
        for x in plan["scenes"]:
            s={k:v for k,v in x.items() if k not in ("role","aliases")}
            if x["type"]=="real":
                m=selected[x["n"]];item=items[m["slug"]]
                v=reviewed_window(m,item);req(v is not None,"reviewed interval changed")
                s.update(clip_candidates=[m["slug"]],clip_start=v["start_seconds"],source_note=v["source_note"],source_role=x["role"],source_selection_basis=v["basis"])
                if v["basis"]=="exact_proxy_visual_review":
                    s["reviewed_proxy_window"]={"sha256":m["sha256"],"original_sha256":m["original_sha256"],"start_seconds":v["start_seconds"],"end_seconds":v["end_seconds"]}
            else:req(s["mechanism"] in SUPPORTED,"unsupported mechanism")
            scenes.append(s)
        req(len(scenes)==12 and len(selected)==9 and len({s["mechanism"] for s in scenes if s["type"]=="animation"})==3,"invalid plan")
        draft["scenes"]=scenes
    # Preserve the exact private draft and connect the existing generic renderer.
    # Do not move from acquisition to release; speech and full QA still pending.
    dp=ROOT/f"{ep}_SourceLed_R3_Draft.json"
    if dp.exists() and read(dp)!=draft:
        req(state.get("render_provisioning")=="reacquire_expired_private_source","existing private draft differs without explicit expired-source recovery")
        req(not (ROOT/f"{ep}_R3_Release_QA.json").exists(),"release QA already exists; do not replace draft")
        persist(dp,draft)
    elif not dp.exists():persist(dp,draft)
    if Path("published",ep+".json").exists():return
    current=read(sp)
    req(current.get("approval")=="pending" and current.get("stage")=="source_acquisition" and current.get("last_source_result",{}).get("artifact_id")==aid,"source checkpoint advanced")
    current.update(stage="render_pending",draft=str(dp),render_workflow=f".github/workflows/render_{ep}_R3.yml",
        render_artifact=f"{ep}_R3_PRIVATE_QA",render_qa_artifact=f"{ep}_R3_QA_EVIDENCE",selected_real_source_count=9,
        render_provisioning="private_source_led_draft_ready",next_action="Run private R3 rendering on exact nine role-matched source proxies; independent actual audio, visuals, science and rights final QA remains pending.")
    persist(sp,current)
    print(ep,"SOURCE_LED_PRIVATE_DRAFT_READY",len(selected),"NO_RELEASE_APPROVAL")

def selftest():
    scenes=[{"n":1,"type":"real","aliases":["a"],"role":"a"},{"n":2,"type":"real","aliases":["a","b"],"role":"b"}]
    rows=[{"slug":"one","pexels_id":"1","original_sha256":"x"},{"slug":"two","pexels_id":"2","original_sha256":"y"}]
    items={"one":{"stage":"a"},"two":{"stage":"b"}}
    x,g=choose(scenes,rows,items);assert x and x[1]["slug"]=="one" and x[2]["slug"]=="two"
    rows[1]["original_sha256"]="x";assert choose(scenes,rows,items)[0] is None
    rows[1]["original_sha256"]="y";items["one"]["source_group"]=items["two"]["source_group"]="same_shoot"
    assert choose(scenes,rows,items)[0] is None
    items["two"]["source_group"]="different_shoot"
    rows[0].update(sha256="s",duration=30)
    items["one"]["reviewed_proxy_window"]={"status":"reviewed_private_window","proxy_sha256":"s","original_sha256":"x","start_seconds":2,"end_seconds":18,"roles":["a"],"source_note":"REAL PROCESS"}
    assert reviewed_window(rows[0],items["one"])["start_seconds"]==2
    assert choose(scenes,rows,items)[0]
    rows[0]["sha256"]="changed";assert choose(scenes,rows,items)[0] is None
    rows[0]["sha256"]="s";items["one"]["reviewed_proxy_window"]["end_seconds"]=10;assert choose(scenes,rows,items)[0] is None
    # Two individually covered roles can still conflict on the same shoot.
    items={"one":{"stage":"a","source_group":"same"},"two":{"stage":"b","source_group":"same"}}
    rows=[{"slug":"one","pexels_id":"1","original_sha256":"x"},{"slug":"two","pexels_id":"2","original_sha256":"y"}]
    g=distinct_role_coverage(scenes,rows,items)
    assert g["independent_source_groups"]==1 and g["maximum_distinct_assignments"]==1 and len(g["conflict_roles"])==1
    items["two"]["source_group"]="distinct"
    g=distinct_role_coverage(scenes,rows,items)
    assert g["maximum_distinct_assignments"]==2 and not g["unmatched_roles"]
    rows[1]["original_sha256"]="x"
    assert distinct_role_coverage(scenes,rows,items)["independent_source_groups"]==1
    plan={"episode":"EP11","science_scope":"Test history","sources":["https://example.org/science"],"scenes":[
        {**z,"title":z["role"],"narration":"Visible process"} for z in scenes]}
    g=distinct_role_coverage(scenes,rows,items)
    assert still_handoff(plan,g,"a"*64)["requests"]==[] # duplicate shoot is a conflict, not absence
    g=distinct_role_coverage(scenes,rows[:1],items)
    # The a source matches both roles; neither role is a footage-absent scene.
    assert still_handoff(plan,g,"a"*64)["requests"]==[]
    scenes[1]["aliases"]=["b"]
    plan["scenes"][1]["aliases"]=["b"]
    g=distinct_role_coverage(scenes,rows[:1],items)
    h=still_handoff(plan,g,"a"*64)
    assert len(h["requests"])==1 and h["requests"][0]["role"]=="b"
    assert h["requests"][0]["work_key"]==still_handoff(plan,g,"b"*64)["requests"][0]["work_key"]
    assert not h["requests"][0]["count_as_real_motion"] and h["release_authorized"] is False
    assert not still_handoff(plan,distinct_role_coverage(scenes,[],items),"a"*64)["render_authorized_by_this_record"]
    print("SOURCE_LED_ASSIGNMENT_SELF_TEST_PASS")
    # A rerun left two live archives under one name. Download the pinned ID.
    from unittest.mock import patch
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        matches=[{"id":8,"name":"sources","expired":False},
                 {"id":7,"name":"sources","expired":False}]
        def download(args,stdout,**kwargs):
            assert args[-1].endswith("/artifacts/8/zip")
            with zipfile.ZipFile(stdout,"w") as z:
                z.writestr("nested/EP11_Source_Acquisition_Report.json","{}")
        with patch(__name__+".gh",return_value=json.dumps({"artifacts":matches})), patch.object(subprocess,"run",side_effect=download):
            exact_source_archive(10,8,"sources",root)
        assert (root/"EP11_Source_Acquisition_Report.json").read_text()=="{}"
    print("CINEMATIC_STILL_HANDOFF_SELF_TEST_PASS")

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--self-test",action="store_true");args=ap.parse_args()
    if args.self_test:selftest()
    else:
        failed=[]
        for p in sorted(Path("editorial").glob("EP*_Source_Led_Plan.json")):
            try:process(read(p))
            except (OSError,ValueError,KeyError,RuntimeError,TypeError,subprocess.SubprocessError) as ex:
                failed.append(p.name);print("SOURCE_LED_BLOCKED",p.name,type(ex).__name__,str(ex)[:180])
        if failed:raise SystemExit(1)
