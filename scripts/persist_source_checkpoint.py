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
    if Path("published",ep+".json").exists() or state["stage"]!="source_acquisition" or state.get("approval")!="pending":
        print(ep,"ACQUISITION_ALREADY_ADVANCED");return
    if int(state.get("source_workflow_run_id") or 0)>run:
        print(ep,"NEWER_ACQUISITION_ALREADY_RECORDED");return
    current=sha(Path("episodes",ep+"_Source_Candidates.json"))==report["candidate_manifest_sha256"]
    ready=bool(report["stage_ready"] and current and count>=9 and len(report["roles"])>=7)
    failures=[{k:x[k] for k in ("slug","id","stage","result","http_status","error","retry_after") if k in x} for x in report["outputs"] if x["result"]!="downloaded_valid_media_not_release_approved"]
    state["provider_cooldowns"]=report.get("provider_cooldowns",{})
    state["source_failure_evidence"]=failures
    state["source_candidate_count"]=len(report["outputs"])
    state.update(acquired_source_count=count,source_workflow_run_id=run,source_artifact_id=aid,
                 source_workflow_run_status="complete_private_source_candidate_artifact" if ready else "source_stage_pending_partial_artifact_preserved",
                 last_source_result={"run_id":run,"artifact_id":aid,"unique_downloaded_video_files":count,
                      "roles":report["roles"],"stage_ready":ready,"candidate_manifest_current":current,
                      "report_sha256":sha(rp),"verified_proxy_hashes":len(good)},
                 last_checked_utc=datetime.now(timezone.utc).isoformat(),
                 last_error=None if ready else "Source acquisition incomplete or candidate manifest changed; retain valid bytes and continue native discovery.",
                 next_action="Independent real-motion, source semantic and third-party review before selecting nine distinct sources and rendering." if ready else "Automatically discover alternatives and rerun source acquisition using verified partial bytes. No release approval.")
    sp.write_text(json.dumps(state,indent=2,sort_keys=True)+"\n")
    subprocess.run(["git","add","--",str(sp)],check=True)
    subprocess.run(["git","commit","-m",f"{ep} persist exact native acquisition result"],check=True)
    for attempt in range(3):
        if subprocess.run(["git","push","origin","HEAD:main"]).returncode==0:
            print(ep,"SOURCE_CHECKPOINT_PERSISTED",count,"of 9",ready);return
        subprocess.run(["git","fetch","origin","main"],check=True)
        if subprocess.run(["git","rebase","origin/main"]).returncode:
            subprocess.run(["git","rebase","--abort"],check=True)
            raise SystemExit("Source checkpoint conflict: next scheduled run reconciles current state; no force push")
    raise SystemExit("Source checkpoint push failed; preserve artifact")

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--episode",required=True);ap.add_argument("--run",required=True,type=int);ap.add_argument("--artifact",required=True,type=int);a=ap.parse_args();main(a.episode,a.run,a.artifact)
