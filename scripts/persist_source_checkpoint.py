#!/usr/bin/env python3
"""Persist exact actual acquisition artifact checkpoint only; no rights or release approval."""
import argparse, hashlib, json, re, subprocess
from datetime import datetime, timezone
from pathlib import Path

def sha(p):
    h=hashlib.sha256()
    with Path(p).open("rb") as f:
        for b in iter(lambda:f.read(1048576),b""):h.update(b)
    return h.hexdigest()

def is_missing_source_recovery(state,ep):
    marker=state.get("expired_source_recovery",{})
    pin=state.get("last_source_result",{})
    candidate=state.get("latest_candidate",{})
    return (state.get("episode")==ep=="EP12" and state.get("approval")=="pending"
            and state.get("four_site_public_verified") is False
            and state.get("stage") in {"render_qa","source_acquisition"}
            and state.get("render_provisioning")=="reacquire_expired_private_source"
            and pin.get("stage_ready") is False and bool(pin.get("artifact_id"))
            and pin.get("artifact_id")==marker.get("former_artifact_id")
            and pin.get("report_sha256")==marker.get("former_report_sha256")
            and candidate.get("sha256")==marker.get("former_candidate_sha256")
            and candidate.get("acquisition_report_sha256")==pin.get("report_sha256"))

def main(ep,run,aid):
    assert re.fullmatch(r"EP[0-9]{2,}",ep) and run>0 and aid>0
    root=Path("out_"+ep+"_sources"); rp=root/(ep+"_Source_Acquisition_Report.json")
    report=json.loads(rp.read_text())
    assert report["episode"]==ep and report["QA_APPROVED"] is False and report["ready_to_render"] is False
    good=[x["meta"] for x in report["outputs"] if x["result"]=="downloaded_valid_media_not_release_approved"]
    for x in good:
        assert re.fullmatch(r"[a-z0-9_]+",x["slug"])
        p=root/(x["slug"]+".mp4")
        assert p.is_file() and sha(p)==x["sha256"] and p.stat().st_size==x["bytes"]
    count=len({x["original_sha256"] for x in good})
    assert count==report["unique_original_hashes"]==report["unique_downloaded_video_files"]
    # This is an ephemeral runner checkout: update only against current main,
    # never overwrite an advanced stage or another job's newer evidence.
    subprocess.run(["git","fetch","origin","main"],check=True)
    subprocess.run(["git","checkout","--detach","origin/main"],check=True)
    sp=Path("episodes",ep+"_Recovery_State.json")
    state=json.loads(sp.read_text())
    recovering=is_missing_source_recovery(state,ep)
    if Path("published",ep+".json").exists() or (state["stage"]!="source_acquisition" and not recovering) or state.get("approval")!="pending":
        print(ep,"ACQUISITION_ALREADY_ADVANCED");return
    if int(state.get("source_workflow_run_id") or 0)>run:
        print(ep,"NEWER_ACQUISITION_ALREADY_RECORDED");return
    mp=Path("episodes",ep+"_Source_Candidates.json")
    current=sha(mp)==report["candidate_manifest_sha256"]
    manifest=json.loads(mp.read_text())
    assert manifest["episode"]==ep
    active={str(x["id"]):x for x in manifest["source_candidates"] if not x.get("skip_reason") and x.get("page_verified") is True}
    eligible=[]
    for m in good:
        x=active.get(str(m["pexels_id"]))
        if x and x["slug"]==m["slug"] and x["url"]==m["page"] and x["author"]==m["contributor"] and x["license"]==m["license"] and x["source_type"]==m["source_type"]:
            eligible.append(m)
    eligible_count=len({x["original_sha256"] for x in eligible})
    eligible_roles=sorted({active[str(m["pexels_id"])]["stage"] for m in eligible})
    ready=bool(report["stage_ready"] and current and eligible_count==count and eligible_count>=9 and len(eligible_roles)>=7)
    failures=[{k:x[k] for k in ("slug","id","stage","result","http_status","error","retry_after") if k in x} for x in report["outputs"] if x["result"]!="downloaded_valid_media_not_release_approved"]
    if recovering:
        state["stage"]="source_acquisition"
        state["status"]="source_acquisition_recovery_pending"
    state["provider_cooldowns"]=report.get("provider_cooldowns",{})
    state["source_failure_evidence"]=failures
    state["source_candidate_count"]=len(report["outputs"])
    state.update(acquired_source_count=eligible_count,source_workflow_run_id=run,source_artifact_id=aid,
                 source_workflow_run_status="complete_private_source_candidate_artifact" if ready else "source_stage_pending_partial_artifact_preserved",
                 last_source_result={"run_id":run,"artifact_id":aid,"unique_downloaded_video_files":eligible_count,"artifact_raw_unique_downloaded_video_files":count,
                      "roles":eligible_roles,"stage_ready":ready,"candidate_manifest_current":current,
                      "report_sha256":sha(rp),"verified_proxy_hashes":len(good)},
                 last_checked_utc=datetime.now(timezone.utc).isoformat(),
                 last_error=None if ready else "Source acquisition incomplete or candidate manifest changed; retain valid bytes and continue native discovery.",
                 next_action="Independent real-motion, source semantic and third-party review before selecting nine distinct sources and rendering." if ready else "Automatically discover alternatives and rerun source acquisition using verified partial bytes. No release approval.")
    sp.write_text(json.dumps(state,indent=2,sort_keys=True)+"\n")
    subprocess.run(["git","add","--",str(sp)],check=True)
    subprocess.run(["git","commit","-m",f"{ep} persist exact native acquisition result"],check=True)
    for attempt in range(3):
        if subprocess.run(["git","push","origin","HEAD:main"]).returncode==0:
            print(ep,"SOURCE_CHECKPOINT_PERSISTED",eligible_count,"of 9",ready,"raw artifact",count);return
        subprocess.run(["git","fetch","origin","main"],check=True)
        if subprocess.run(["git","rebase","origin/main"]).returncode:
            subprocess.run(["git","rebase","--abort"],check=True)
            raise SystemExit("Source checkpoint conflict: next scheduled run reconciles current state; no force push")
    raise SystemExit("Source checkpoint push failed; preserve artifact")

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--episode",required=True);ap.add_argument("--run",required=True,type=int);ap.add_argument("--artifact",required=True,type=int);a=ap.parse_args();main(a.episode,a.run,a.artifact)
