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
    allowed=scene.get("allowed_source_slugs")
    if allowed is not None:
        req(isinstance(allowed,list) and 0<len(allowed)<=12 and all(isinstance(v,str) and re.fullmatch(r"[a-z0-9_]+",v) for v in allowed) and len(set(allowed))==len(allowed), "invalid explicit source slot")
        if m.get("slug") not in allowed:
            return False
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

def private_source_recovery_allowed(plan,state,release,stage):
    """Only an opted-in, private render can be reopened; existing evidence is preserved."""
    sha_pattern=r"[a-f0-9]{64}"
    latest=state.get("latest_candidate",{})
    proof=state.get("last_source_result",{})
    current=latest.get("sha256","")
    return (plan.get("recover_missing_private_source_after_render") is True
        and state.get("stage")=="render_qa" and state.get("approval")=="pending"
        and state.get("four_site_public_verified") is False
        and isinstance(current,str) and re.fullmatch(sha_pattern,current) is not None
        and isinstance(proof.get("report_sha256"),str) and re.fullmatch(sha_pattern,proof["report_sha256"]) is not None
        and latest.get("acquisition_report_sha256")==proof.get("report_sha256")
        and proof.get("stage_ready") is True
        and (release is None or (release.get("episode")==state.get("episode")
            and release.get("published") is False and isinstance(release.get("source_sha256"),str)
            and re.fullmatch(sha_pattern,release["source_sha256"])
            and release["source_sha256"]!=current))
        and (stage is None or (stage.get("episode")==state.get("episode")
            and stage.get("status")=="blocked_retry_pending" and stage.get("publication_allowed") is False)))

def missing_source_pin(run,aid,name):
    req(type(run) is int and run>0 and type(aid) is int and aid>0
        and isinstance(name,str) and re.fullmatch(r"EP[0-9]{2,}_[A-Za-z0-9_]+",name),"invalid source pin")
    pages=json.loads(gh("api","--paginate","--slurp",
        f"repos/cloud424/motion-blueprint-lab-render/actions/runs/{run}/artifacts?per_page=100"))
    req(isinstance(pages,list) and len(pages)>0,"source artifact inventory unavailable")
    total=pages[0].get("total_count")
    req(type(total) is int and total>=0 and all(p.get("total_count")==total and isinstance(p.get("artifacts"),list) for p in pages),"incomplete source artifact inventory")
    rows=[row for p in pages for row in p["artifacts"]]
    req(len(rows)==total and len({row["id"] for row in rows})==total,"inconsistent source artifact inventory")
    match=next((row for row in rows if row["id"]==aid),None)
    if match is None:return True
    req(match.get("name")==name and type(match.get("expired")) is bool,"pinned artifact metadata mismatch")
    return match["expired"]

def exact_proxy_rebind(plan, state, review_path, manifest_path, report_path, rows, items):
    """Apply a separate private visual review without altering the acquisition manifest."""
    r=read(review_path); proof=state["last_source_result"]
    expected=(plan["episode"],proof["run_id"],proof["artifact_id"],digest(report_path),digest(manifest_path))
    req((r.get("episode"),r.get("run_id"),r.get("artifact_id"),r.get("report_sha256"),r.get("manifest_sha256"))==expected
        and r.get("status")=="private_proxy_window_review" and r.get("release_approved") is False,
        "private proxy review lineage mismatch")
    targets={s["n"]:s for s in plan["scenes"] if s["type"]=="real"}
    media={m["slug"]:m for m in rows}
    wins=r["windows"]
    req(len(wins)==len(targets)==9 and {w["scene"] for w in wins}==set(targets)
        and len({w["slug"] for w in wins})==len(wins),"private proxy review incomplete or duplicate")
    rebound={}
    for w in wins:
        item=items[w["slug"]]; m=media[w["slug"]]; scene=targets[w["scene"]]
        req(w["roles"]==[scene["role"]] and scene["role"] in scene["aliases"]
            and w.get("observation") and len(w.get("sample_seconds",[]))>=4
            and all(w["start_seconds"]<=t<=w["end_seconds"] for t in w["sample_seconds"]),
            "private window review missing scene evidence")
        fresh=dict(item,reviewed_proxy_window=w)
        review=reviewed_window(m,fresh)
        req(review is not None and review["basis"]=="exact_proxy_visual_review","private proxy bytes or interval changed")
        rebound[w["slug"]]=fresh
    return rebound

def process(plan):
    ep=plan["episode"];req(re.fullmatch(r"EP[0-9]{2,}",ep),"invalid episode")
    sp=ROOT/f"{ep}_Recovery_State.json"
    if not sp.exists() or Path("published",ep+".json").exists():return
    state=read(sp)
    if state.get("approval")!="pending":return
    qa_path=ROOT/f"{ep}_R3_Release_QA.json"
    staging_path=ROOT/f"{ep}_Native_Staging.json"
    if plan.get("recover_missing_private_source_after_render") is True and state.get("stage")=="render_qa":
        release=read(qa_path) if qa_path.exists() else None
        stage=read(staging_path) if staging_path.exists() else None
        if private_source_recovery_allowed(plan,state,release,stage):
            pin=state["last_source_result"]
            if missing_source_pin(pin.get("run_id"),pin.get("artifact_id"),state.get("source_artifact")):
                recovery={
                    "former_candidate_sha256":state["latest_candidate"]["sha256"],
                    "former_report_sha256":pin["report_sha256"],
                    "former_artifact_id":pin["artifact_id"],
                    "stale_release_sha256":release["source_sha256"] if release else None,
                }
                state.update(stage="source_acquisition",render_provisioning="reacquire_expired_private_source",
                    expired_source_recovery=recovery,
                    last_error="Exact private source evidence is unavailable after rendering.",
                    next_action="Reacquire eligible source bytes. Preserve prior film and QA; independently requalify the next private candidate.")
                pin["stage_ready"]=False
                persist(sp,state)
                print(ep,"MISSING_PRIVATE_SOURCE_REOPENED_NO_RELEASE")
            else:print(ep,"EXACT_PRIVATE_SOURCE_ARTIFACT_STILL_AVAILABLE")
        return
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
    review_path=ROOT/f"{ep}_Private_Proxy_Window_Review.json"
    rebind=(review_path.is_file() and state.get("stage")=="mixed_artwork_pending"
            and state.get("render_provisioning")=="original_stills_pending"
            and state.get("four_site_public_verified") is False
            and plan.get("recover_missing_private_source_after_render") is True)
    if state.get("stage")!="source_acquisition" and not rebind:return
    if rebind:
        review_pin=digest(review_path)
        recovery=state.get("expired_source_recovery",{})
        former=state.get("latest_candidate",{})
        pin=state.get("last_source_result",{})
        staging=read(staging_path) if staging_path.exists() else None
        req(recovery.get("former_candidate_sha256") and recovery["former_candidate_sha256"]==former.get("sha256")
            and recovery.get("former_report_sha256")==former.get("acquisition_report_sha256")
            and recovery.get("former_artifact_id")!=pin.get("artifact_id")
            and pin.get("stage_ready") is True and (staging is None or (
                staging.get("episode")==ep and staging.get("status")=="blocked_retry_pending"
                and staging.get("publication_allowed") is False)),
            "private source recovery checkpoint missing or no longer blocked")
    proof=state.get("last_source_result",{})
    if not proof.get("run_id") or not proof.get("artifact_id"):
        print(ep,"WAIT_ACTUAL_SOURCE_ARTIFACT",state.get("acquired_source_count",0));return
    run=int(proof["run_id"]);aid=int(proof["artifact_id"])
    name=state["source_artifact"]
    cand_path=Path(state["source_candidates_document"])
    r_manifest_pin=digest(cand_path)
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
        if rebind:
            items=exact_proxy_rebind(plan,state,review_path,cand_path,rp,good,items)
        selected,gaps=choose(plan["scenes"],good,items)
        if selected is None:
            req(not rebind,"reviewed archive is not role complete; preserve old state")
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
            s={k:v for k,v in x.items() if k not in ("role","aliases","allowed_source_slugs")}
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
        if rebind:draft["private_proxy_window_review_sha256"]=review_pin
    # Preserve the exact private draft and connect the existing generic renderer.
    # Do not move from acquisition to release; speech and full QA still pending.
    dp=ROOT/f"{ep}_SourceLed_R3_Draft.json"
    if dp.exists() and read(dp)!=draft:
        req(rebind or state.get("render_provisioning")=="reacquire_expired_private_source","existing private draft differs without explicit expired-source recovery")
        if rebind:
            former=read(dp); recovery=state["expired_source_recovery"]
            req(former.get("episode")==ep and (
                    (former.get("selected_acquisition_report_sha256"),former.get("selected_source_artifact_id"))==
                    (recovery["former_report_sha256"],recovery["former_artifact_id"]) or
                    (former.get("selected_acquisition_report_sha256"),former.get("selected_source_artifact_id"),former.get("private_proxy_window_review_sha256"))==
                    (proof["report_sha256"],aid,review_pin))
                and all(x.get("type")!="ai_still" for x in former["scenes"])
                and [x["n"] for x in former["scenes"]]==[x["n"] for x in draft["scenes"]],
                "unexpected former draft; don't replace it")
            for scene,before in zip(draft["scenes"],former["scenes"]):
                req(scene["type"]==before["type"] and scene.get("mechanism")==before.get("mechanism"),
                    "rebind cannot replace timeline or mechanisms")
                for key in ("narration","subtitle","title"):
                    if key in before:scene[key]=before[key]
            if "voice_speed" in former:draft["voice_speed"]=former["voice_speed"]
            req(read(sp)==state and digest(review_path)==review_pin and digest(cand_path)==r_manifest_pin,
                "source or state advanced during review")
        if qa_path.exists():
            q=read(qa_path)
            recovery=state.get("expired_source_recovery",{})
            req(plan.get("recover_missing_private_source_after_render") is True
                and q.get("episode")==ep and q.get("published") is False
                and isinstance(q.get("source_sha256"),str)
                and q["source_sha256"]==recovery.get("stale_release_sha256")
                and recovery.get("former_candidate_sha256")==state.get("latest_candidate",{}).get("sha256")
                and q["source_sha256"]!=recovery.get("former_candidate_sha256")
                and (not staging_path.exists() or
                     (read(staging_path).get("status")=="blocked_retry_pending"
                      and read(staging_path).get("publication_allowed") is False))
                and not Path("published",ep+".json").exists(),
                "release QA already exists; do not replace draft")
        persist(dp,draft)
    elif not dp.exists():persist(dp,draft)
    if Path("published",ep+".json").exists():return
    current=read(sp)
    req(current.get("approval")=="pending" and current.get("stage")==state["stage"] and current.get("last_source_result",{}).get("artifact_id")==aid,"source checkpoint advanced")
    if rebind:
        req(current==state and digest(review_path)==review_pin,"rebind checkpoint advanced")
        current["private_proxy_rebind"]={"review_sha256":review_pin,"draft_sha256":digest(dp),"source_artifact_id":aid,"release_approved":False}
        for key in ("mixed_request_signature","mixed_artwork_signatures","artwork_repair_pending"):
            current.pop(key,None)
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
    plan={"recover_missing_private_source_after_render":True}
    state={"episode":"EP99","approval":"pending","stage":"render_qa","four_site_public_verified":False,
        "latest_candidate":{"sha256":"a"*64,"acquisition_report_sha256":"c"*64},
        "last_source_result":{"report_sha256":"c"*64,"stage_ready":True}}
    q={"episode":"EP99","source_sha256":"b"*64,"published":False}
    stage={"episode":"EP99","status":"blocked_retry_pending","publication_allowed":False}
    assert private_source_recovery_allowed(plan,state,q,stage)
    assert not private_source_recovery_allowed({},state,q,stage)
    assert not private_source_recovery_allowed(plan,{**state,"stage":"publication_verification"},q,stage)
    assert not private_source_recovery_allowed(plan,state,{**q,"published":True},stage)
    assert not private_source_recovery_allowed(plan,state,{**q,"source_sha256":"a"*64},stage)
    assert not private_source_recovery_allowed(plan,state,q,{**stage,"publication_allowed":True})
    assert not private_source_recovery_allowed(plan,{**state,"four_site_public_verified":True},q,stage)
    name="EP99_PRIVATE"
    archive_row={"id":8,"name":name,"expired":False}
    for listing,want in [([{"total_count":0,"artifacts":[]}],True),
                         ([{"total_count":1,"artifacts":[archive_row]}],False),
                         ([{"total_count":1,"artifacts":[{**archive_row,"expired":True}]}],True)]:
        with patch(__name__+".gh",return_value=json.dumps(listing)):
            assert missing_source_pin(10,8,name) is want
    with patch(__name__+".gh",side_effect=RuntimeError("temporary GitHub or authorization failure")):
        try:missing_source_pin(10,8,name)
        except RuntimeError:pass
        else:raise AssertionError("API failure must not count as expiration")
    print("MISSING_PRIVATE_SOURCE_RECOVERY_SELF_TEST_PASS")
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

