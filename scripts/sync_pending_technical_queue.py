#!/usr/bin/env python3
"""Synchronize native technical QA to the existing pending Make queue; never approve or publish."""
from __future__ import annotations
import argparse
import json
import os
import re
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from native_release_bridge import MakeApi, Blocked, require, read, save, EP, SHA, REPO, QUEUE, YT_DEDUP, OTHER_DEDUP, FLAGS

PENDING_TECH={"buffer_source_research_pending","render_qa_pending","render_qa_pending_visual_rights_review"}
TARGET="render_qa_pending_visual_rights_review"

def payload(ep,s,d):
    require(s.get("episode")==d.get("episode")==ep,"EP_MISMATCH")
    require(s.get("stage")=="render_qa" and s.get("approval")=="pending" and s.get("four_site_public_verified") is False,"NOT_PENDING_TECH_QA")
    require(d.get("status") in PENDING_TECH and d.get("approval")=="pending" and all(d.get(k)=="pending" for k in FLAGS),"QUEUE_NOT_SAFE_PENDING")
    c=s["latest_candidate"];a=s["independent_speech_review"]
    require(c.get("status")=="technical_candidate_only" and SHA.fullmatch(c["sha256"]) and a.get("candidate_sha256")==c["sha256"] and a.get("candidate_run_id")==c["run_id"],"CANDIDATE_MISMATCH")
    require(a.get("status")=="pass" and a.get("caption_word_coverage_exact") is True and a.get("full_decode_pass") is True and float(a["aligned_word_fraction"])>=.94 and float(a["extra_word_fraction"])<=.08 and float(a["caption_word_timing_p90_seconds"])<=.70 and int(a["caption_events"])>=30,"SPEECH_QA_NOT_VERIFIED")
    require(s.get("qa_status")=="speech_pass_visual_rights_pending","QA_STATE_MISMATCH")
    note=f"Native technical QA passed only. Exact private candidate SHA256 {c['sha256']}; render run {c['run_id']}; independent speech run {a['run_id']}; {a['caption_events']} caption cues. Final motion, pixel captions, facts and rights review remain pending. No release or approval. See https://github.com/{REPO}/blob/main/episodes/{ep}_Recovery_State.json"
    return {"status":TARGET,"storyboard":note,"lastUpdated":datetime.now(ZoneInfo("Asia/Taipei")).date().isoformat()}

def reconcile(ep,s,row,api):
    key=f"motionblueprintlab:{ep}:{row['data']['slug']}"
    require(s.get("make_queue",{}).get("data_store")==QUEUE and s["make_queue"].get("key")==row["key"],"QUEUE_KEY_MISMATCH")
    require(re.fullmatch(r"[A-Za-z0-9._:-]+",row["key"]),"QUEUE_KEY_INVALID")
    p=payload(ep,s,row["data"])
    if all(row["data"].get(k)==v for k,v in p.items() if k!="lastUpdated") and s.get("make_queue",{}).get("status")==TARGET and s["make_queue"].get("native_technical_sync")=="verified_pending_only":
        print("NATIVE_PENDING_QUEUE_EXACT_ALREADY_SYNCED_NO_MUTATION",ep,flush=True)
        return
    api.dedup_absent(key)
    if not all(row["data"].get(k)==v for k,v in p.items() if k!="lastUpdated"):
        current=api.queue_record(s,ep,key)
        require(current==row,"QUEUE_CHANGED")
        api.call("PATCH",f"/data-stores/{QUEUE}/data/{row['key']}",p)
    back=api.queue_record(s,ep,key)
    require(all(back["data"].get(k)==v for k,v in p.items() if k!="lastUpdated"),"PENDING_QUEUE_READBACK_FAILED")
    require(back["data"].get("approval")=="pending" and all(back["data"].get(k)=="pending" for k in FLAGS),"PENDING_FLAGS_CHANGED")
    print("NATIVE_PENDING_QUEUE_WRITE_READBACK_PASS",ep,"approval=pending; no publication")
    if s["make_queue"].get("status")!=TARGET:
        s["make_queue"]["status"]=TARGET
        s["make_queue"]["native_technical_sync"]="verified_pending_only"
        save(Path("episodes",ep+"_Recovery_State.json"),s)

def selftest():
    ep="EP99";sha="a"*64
    s={"episode":ep,"stage":"render_qa","approval":"pending","four_site_public_verified":False,"qa_status":"speech_pass_visual_rights_pending",
       "latest_candidate":{"status":"technical_candidate_only","sha256":sha,"run_id":1},"independent_speech_review":{"status":"pass","candidate_sha256":sha,"candidate_run_id":1,"run_id":2,"caption_events":47,"caption_word_coverage_exact":True,"full_decode_pass":True,"aligned_word_fraction":.96,"extra_word_fraction":.04,"caption_word_timing_p90_seconds":0}}
    d={"episode":ep,"status":"buffer_source_research_pending","approval":"pending",**{k:"pending" for k in FLAGS}}
    p=payload(ep,s,d)
    assert p["status"]==TARGET and "approval" not in p and not any(k in p for k in FLAGS)
    def rejects(state,data):
        try:payload(ep,state,data)
        except Blocked:return
        raise AssertionError("unsafe queue update")
    rejects(dict(s,approval="approved"),d)
    rejects(dict(s,stage="published"),d)
    rejects(dict(s,four_site_public_verified=True),d)
    rejects(s,dict(d,status="ready_for_autopublish"))
    rejects(s,dict(d,approval="approved"))
    rejects(s,dict(d,qualityVerified="verified"))
    rejects(dict(s,independent_speech_review=dict(s["independent_speech_review"],candidate_sha256="b"*64)),d)
    print("PENDING_QUEUE_SELF_TEST_PASS")

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--self-test",action="store_true");args=ap.parse_args()
    if args.self_test:selftest();return
    api=MakeApi(os.environ.get("MBL_MAKE_API_TOKEN","").strip())
    allowed={x["episode"] for x in read("editorial/Motion_Blueprint_Lab_Rotation.json")["fixed_examples"] if EP.fullmatch(x.get("episode",""))}
    rows=api.records(QUEUE)
    for p in sorted(Path("episodes").glob("EP*_Recovery_State.json")):
        s=read(p);ep=s.get("episode","")
        if ep not in allowed or p.name!=f"{ep}_Recovery_State.json" or Path("published",ep+".json").exists():continue
        if s.get("stage")!="render_qa" or s.get("approval")!="pending" or s.get("qa_status")!="speech_pass_visual_rights_pending":continue
        if Path("episodes",ep+"_R3_Release_QA.json").exists():continue
        matches=[x for x in rows if x.get("data",{}).get("episode")==ep]
        require(len(matches)==1,"QUEUE_NOT_UNIQUE")
        if matches[0]["data"].get("status") not in PENDING_TECH:continue
        reconcile(ep,s,matches[0],api)

if __name__=="__main__":
    try:main()
    except (Blocked,KeyError,ValueError,TypeError,OSError) as e:
        print("NATIVE_PENDING_QUEUE_BLOCKED",str(e) if isinstance(e,Blocked) else type(e).__name__)
        raise SystemExit(1)
