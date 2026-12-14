#!/usr/bin/env python3
"""Single-owner timed dispatch + durable recovery. Never send unknown attempts twice."""
import argparse, json, os, re, subprocess, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from documentary_mix import motion_pass
from native_release_bridge import make_json, MakeApi, Blocked, require, read, exact_qa, native_stage, media_matches, REPO, MAKE, TEAM, QUEUE, YT_DEDUP, OTHER_DEDUP, FLAGS, EP
from select_private_candidate import expected_recipe, digest
from publication_copy import build as build_publication_copy, fingerprint as copy_fingerprint

TZ=ZoneInfo("Asia/Taipei")
SITES=("youtube","facebook","instagram","tiktok")
MASTER=7035615
LEGACY=7091723
CHILDREN={"youtube":7020474,"facebook":7023251,"instagram":7023627,"tiktok":7024536}
POLICY=Path("editorial/Native_Dispatch_Policy.json")
ROOT=Path("episodes")
DISPATCHED={"dispatch_intent_pending","dispatch_in_progress","dispatched_pending_public_verification"}

def utcnow():
    return datetime.now(timezone.utc).isoformat()

def next_slot(after):
    after=after.astimezone(TZ)
    for offset in range(8):
        dt=(after+timedelta(days=offset)).replace(hour=2,minute=0,second=0,microsecond=0)
        if dt.weekday() in (0,2,4) and dt>after:
            return dt
    raise Blocked("CALENDAR_ERROR")

def valid_receipt(ep,r):
    return r.get("episode")==ep and r.get("publication_state")=="complete" and all(
        r.get("platforms",{}).get(site,{}).get("status")=="public_verified" and
        r["platforms"][site].get("id") and str(r["platforms"][site].get("url","")).startswith("https://")
        and r["platforms"][site].get("verified_at") and r["platforms"][site].get("verification_method")
        for site in SITES)

def select_head(policy,rotation,load):
    anchor=policy["anchor"]; ep=anchor["episode"]
    require(EP.fullmatch(ep) and int(ep[2:])>=2,"INVALID_ANCHOR")
    n=int(ep[2:]); prev="EP"+str(n-1).zfill(2)
    require(prev==anchor["previous_episode"] and valid_receipt(prev,load(prev) or {}),"ANCHOR_PREDECESSOR_MISSING")
    slot=datetime.fromisoformat(anchor["scheduled_slot"]).astimezone(TZ)
    require(slot.weekday() in (0,2,4) and slot.hour==2 and slot.minute==0,"ANCHOR_SLOT_INVALID")
    allowed={x["episode"] for x in rotation["fixed_examples"]}
    while ep in allowed:
        r=load(ep)
        if r is None:return ep,slot
        require(valid_receipt(ep,r),"INCOMPLETE_OR_CONFLICTING_RECEIPT_"+ep)
        verified=datetime.fromisoformat(r["verified_at"]).astimezone(TZ)
        slot=next_slot(max(slot,verified))
        n+=1;ep="EP"+str(n).zfill(2)
    return ep,slot

def load_receipt(ep):
    p=Path("published",ep+".json")
    return read(p) if p.is_file() else None

def persist(path,obj):
    value=json.dumps(obj,indent=2,sort_keys=True,ensure_ascii=False)+"\n"
    if path.exists() and path.read_text()==value:return
    path.write_text(value)
    subprocess.run(["git","add","--",str(path)],check=True)
    subprocess.run(["git","commit","-m","Native dispatch checkpoint "+path.stem],check=True)
    for _ in range(3):
        if subprocess.run(["git","push","origin","HEAD:main"],timeout=90).returncode==0:return
        subprocess.run(["git","fetch","origin","main"],check=True,timeout=90)
        if subprocess.run(["git","rebase","origin/main"],timeout=90).returncode:
            subprocess.run(["git","rebase","--abort"],check=True)
            raise Blocked("CONCURRENT_CHECKPOINT_CONFLICT")
    raise Blocked("CHECKPOINT_PUSH_UNVERIFIED")

class DispatchApi(MakeApi):
    def scenario(self,sid,inputs=None):
        require(sid in {LEGACY,MASTER,*CHILDREN.values()},"DISPATCH_SCENARIO_OUT_OF_SCOPE")
        if inputs is not None:require(sid==MASTER,"ONLY_EXISTING_MASTER_ALLOWED")
        path=f"/scenarios/{sid}"+("/run" if inputs is not None else "")
        data=json.dumps({"responsive":False,"data":inputs}).encode() if inputs is not None else None
        req=urllib.request.Request(MAKE+path,method="POST" if data else "GET",data=data,headers={
            "Authorization":"Token "+self._token,"Accept":"application/json","Content-Type":"application/json",
            "User-Agent":"MotionBlueprintLab-native-dispatch"})
        try:
            return make_json(self._opener,req,55)
        except urllib.error.HTTPError as e:raise Blocked("DISPATCH_HTTP_"+str(e.code)) from None
        except (ValueError,OSError) as e:raise Blocked("DISPATCH_RESULT_UNKNOWN_"+type(e).__name__) from None
    def retire_legacy(self):
        # Explicit owner-authorized cutover, never mutate any other scenario.
        req=urllib.request.Request(MAKE+f"/scenarios/{LEGACY}/stop",method="POST",headers={"Authorization":"Token "+self._token,"Accept":"application/json","User-Agent":"MotionBlueprintLab-native-cutover"})
        try:
            return make_json(self._opener,req,55)
        except urllib.error.HTTPError as e:raise Blocked("LEGACY_STOP_HTTP_"+str(e.code)) from None
        except (OSError,ValueError) as e:raise Blocked("LEGACY_STOP_UNCERTAIN_"+type(e).__name__) from None
    def check(self):
        info={}
        for sid in (LEGACY,MASTER,*CHILDREN.values()):
            s=self.scenario(sid).get("scenario",{})
            require(s.get("id")==sid and s.get("teamId")==TEAM and isinstance(s.get("isActive"),bool),"SCENARIO_IDENTITY_MISMATCH")
            require(sid==LEGACY or s["isActive"],"PUBLISHER_INACTIVE_"+str(sid))
            info[sid]=s["isActive"]
        return info
    def fresh(self,ep,key):
        rows=[x for x in self.records(QUEUE) if x.get("data",{}).get("episode")==ep]
        require(len(rows)==1 and rows[0].get("key")==key,"QUEUE_NOT_UNIQUE")
        return rows[0]["data"]
    def patch(self,key,fields):
        require(re.fullmatch(r"[A-Za-z0-9._:-]+",key),"INVALID_QUEUE_KEY")
        self.call("PATCH",f"/data-stores/{QUEUE}/data/{key}",fields)
    def dedup_presence(self,key):
        y=self.records(YT_DEDUP);o=self.records(OTHER_DEDUP)
        return {"youtube":any(r["key"]==key for r in y),**{site:any(r["key"]==site+":"+key for r in o) for site in SITES[1:]}}

def preflight(ep,state,q,stage,bridge,row,caption,motion):
    digest_value,size,key=exact_qa(ep,state,q)
    native_stage(ep,q,stage,digest_value,size)
    latest=state["latest_candidate"];run=latest["run_id"];aid=latest["artifact_id"]
    require(latest["recipe"]==expected_recipe(state),"STALE_RECIPE")
    require(bridge.get("status")=="queue_ready_verified" and bridge.get("source_sha256")==digest_value and bridge.get("queue_key")==row["key"],"BRIDGE_NOT_READY")
    require(stage.get("status")=="cloudinary_exact_binary_verified" and row["data"].get("outputUrl")==stage.get("cloudinary_url"),"CDN_NOT_VERIFIED")
    require(row["data"].get("approval")=="approved" and all(row["data"].get(f)=="verified" for f in FLAGS),"QUEUE_QA_PENDING")
    require(key==f"motionblueprintlab:{ep}:{row['data']['slug']}","SOURCE_KEY_MISMATCH")
    mixed=q.get("documentary_composition")
    legacy_script="scripts/verify_candidate_motion.py"
    motion_script="scripts/verify_candidate_mixed_motion.py" if mixed is not None else legacy_script
    if mixed is not None:
        require(motion.get("legacy_measure_verifier_sha256")==digest(legacy_script),"LEGACY_MEASURE_VERIFIER_CHANGED")
    for proof,gate,script in ((caption,"caption_pixel_gate","scripts/verify_candidate_pixels.py"),(motion,"motion_signal_gate",motion_script)):
        require(proof.get("candidate_sha256")==digest_value and proof.get("candidate_run_id")==run and proof.get("candidate_artifact_id")==aid and proof.get(gate)=="pass" and proof.get("verifier_sha256")==digest(script),"INDEPENDENT_QA_STALE")
    require(caption.get("cue_pass_count")==caption.get("cue_count")==q["on_screen_cue_count"] and motion_pass(motion,q.get("documentary_composition")),"INDEPENDENT_QA_INCOMPLETE")
    require(q.get("documentary_composition") is None,"AI_DISCLOSURE_API_ROUTE_NOT_ENABLED")
    return digest_value,size,key

def main(dry=False,cutover=False,cutover_only=False):
    policy=read(POLICY)
    require(policy["project"]=="Motion Blueprint Lab" and policy["legacy_scheduler"]==LEGACY and policy["master"]==MASTER and policy["children"]==CHILDREN and policy["queue"]==QUEUE and policy["dedup"]==[YT_DEDUP,OTHER_DEDUP],"POLICY_SCOPE_MISMATCH")
    owner=policy.get("release_owner","github")
    require(owner in {"github","make"},"UNKNOWN_RELEASE_OWNER")
    if owner == "make":
        print("MAKE_OWNS_RELEASE_NO_GITHUB_DISPATCH");return
    api=DispatchApi(os.environ.get("MBL_MAKE_API_TOKEN","").strip())
    info=api.check()
    ep,slot=select_head(policy,read("editorial/Motion_Blueprint_Lab_Rotation.json"),load_receipt)
    print("NATIVE_HEAD",ep,"SLOT",slot.isoformat(),"LEGACY_ACTIVE",info[LEGACY],"ENABLED",policy["enabled"])
    rows=[x for x in api.records(QUEUE) if x.get("data",{}).get("episode")==ep]
    if not rows:
        print("BLOCKED_NEXT_EP_NOT_PROVISIONED",ep);return
    require(len(rows)==1,"QUEUE_NOT_UNIQUE")
    row=rows[0];d=row["data"];key=f"motionblueprintlab:{ep}:{d['slug']}"
    status=str(d.get("status",""))
    presence=api.dedup_presence(key)
    print("QUEUE",status,"PLATFORM_DEDUP_PRESENCE",json.dumps(presence))
    if dry:
        print("READ_ONLY_PREFLIGHT_OK_NO_MUTATION");return
    if not policy["enabled"]:
        require(cutover and policy.get("cutover_requested") is True,"CUTOVER_NOT_ENABLED")
        # Cut over only outside the legacy execution window and after checking all
        # target scenario identities, native receipt ordering and unique queue.
        now=datetime.now(TZ)
        require(not(now.weekday() in (0,2,4) and ((now.hour==1 and now.minute>=45) or now.hour==2)),"LEGACY_WINDOW_CUTOVER_DEFERRED")
        require(status in DISPATCHED or status=="ready_for_autopublish" or status in {"buffer_source_research_pending","render_qa_pending_visual_rights_review","render_qa_pending","cloudinary_staging"},"UNKNOWN_HEAD_STATE")
        if info[LEGACY]:api.retire_legacy()
        require(api.check()[LEGACY] is False,"LEGACY_STOP_NOT_VERIFIED")
        policy.update(enabled=True,cutover_requested=False,cutover_verified_utc=utcnow(),cutover_head=ep)
        persist(POLICY,policy)
        print("SINGLE_DISPATCH_CUTOVER_VERIFIED",ep,"LEGACY_INACTIVE")
        # Never dispatch in the same execution that retires the old scheduler.
        return
    if cutover_only:
        require(not info[LEGACY],"LEGACY_REACTIVATED")
        print("SINGLE_DISPATCH_ALREADY_MIGRATED");return
    require(not info[LEGACY],"LEGACY_SCHEDULER_STILL_ACTIVE_NO_DISPATCH")
    if datetime.now(TZ)<slot:
        print("NOT_DUE_NO_DISPATCH");return
    ip=ROOT/f"{ep}_Makeup_Dispatch.json"
    prior=read(ip) if ip.exists() else None
    if prior:
        require(prior.get("episode")==ep and prior.get("sourceKey")==key and prior.get("queue_key")==row["key"],"DISPATCH_INTENT_CONFLICT")
    if all(presence.values()):
        if status in {"dispatch_intent_pending","dispatch_in_progress"}:
            api.patch(row["key"],{"status":"dispatched_pending_public_verification"})
            require(api.fresh(ep,row["key"]).get("status")=="dispatched_pending_public_verification","DISPATCH_LOCK_READBACK")
        print("ALL_FOUR_LEDGER_IDS_PRESENT_NATIVE_VERIFICATION_REQUIRED");return
    if any(presence.values()) or status in DISPATCHED:
        # A recorded intent without the separate pre-POST attempt marker is safe
        # to resume ONLY when the locked queue has no platform dedup at all.
        safe_prepost=not any(presence.values()) and status=="dispatch_intent_pending" and prior and prior.get("status")=="dispatch_intent_recorded" and not prior.get("master_execution_id")
        if not safe_prepost:
            print("DISPATCH_IN_FLIGHT_OR_PARTIAL_NO_MASTER_REPLAY",ep)
            from native_child_recovery import run_recovery
            run_recovery(api,ep,row,prior,presence)
            return
    if status.startswith("published"):
        raise Blocked("QUEUE_PUBLISHED_BUT_NATIVE_RECEIPT_MISSING")
    if status not in {"ready_for_autopublish","dispatch_intent_pending"}:
        print("BLOCKED_PRODUCTION_OR_QA",ep,status);return
    state=read(ROOT/f"{ep}_Recovery_State.json");q=read(ROOT/f"{ep}_R3_Release_QA.json")
    st=read(ROOT/f"{ep}_Native_Staging.json");bridge=read(ROOT/f"{ep}_Native_Bridge.json")
    cap=read(ROOT/f"{ep}_Caption_Pixel_QA.json");motion=read(ROOT/f"{ep}_Motion_Signal_QA.json")
    sha,size,key=preflight(ep,state,q,st,bridge,row,cap,motion)
    from native_child_recovery import guard_contract, lock_present
    contract=guard_contract(api)
    require(not any(lock_present(api,site,key) for site in SITES),"PRIOR_PLATFORM_ATTEMPT_LOCK_FOUND")
    require(media_matches(st["cloudinary_url"],sha,size),"CDN_EXACT_READBACK_FAILED")
    title,desc,credit=build_publication_copy(ep,q)
    copy_sha=copy_fingerprint(title,desc,credit)
    if prior:
        require(prior.get("status")=="dispatch_intent_recorded" and prior.get("source_sha256")==sha and not prior.get("master_execution_id") and prior.get("attempt_lock_contract")==contract and prior.get("publication_copy_sha256")==copy_sha,"PRIOR_ATTEMPT_UNKNOWN_NO_REPLAY")
    else:
        prior={"episode":ep,"sourceKey":key,"source_sha256":sha,"queue_key":row["key"],"scenario_id":MASTER,
               "scheduled_slot":slot.isoformat(),"status":"dispatch_intent_recorded","cloudinary_url":st["cloudinary_url"],
               "publication_verified":False,"recorded_utc":utcnow(),"attempt_lock_contract":contract,"publication_copy_sha256":copy_sha}
        persist(ip,prior)
    require(api.fresh(ep,row["key"])==d,"QUEUE_CHANGED")
    require(not any(api.dedup_presence(key).values()),"DEDUP_FOUND_BEFORE_DISPATCH")
    require(guard_contract(api)==contract and not any(lock_present(api,site,key) for site in SITES),"ATOMIC_GUARD_OR_LOCK_CHANGED")
    if status=="ready_for_autopublish":api.patch(row["key"],{"status":"dispatch_intent_pending"})
    require(api.fresh(ep,row["key"]).get("status")=="dispatch_intent_pending","LOCK_NOT_PERSISTED")
    # Persist a conservative attempt state BEFORE the external POST. A lost response never triggers a second master.
    prior.update(status="dispatch_attempt_started_no_replay",attempted_utc=utcnow())
    persist(ip,prior)
    outcome=api.scenario(MASTER,{"episode":ep,"videoUrl":st["cloudinary_url"],"videoTitle":title,
        "videoDescription":desc,"sourceKey":key,"sourceUrl":credit,**{f:"verified" for f in FLAGS},"approval":"approved"})
    eid=outcome.get("executionId")
    require(isinstance(eid,str) and re.fullmatch(r"[A-Za-z0-9_-]{12,100}",eid),"MASTER_EXECUTION_UNKNOWN")
    prior.update(status="dispatch_attempt_recorded_native_verification_pending",master_execution_id=eid)
    persist(ip,prior)
    api.patch(row["key"],{"status":"dispatched_pending_public_verification"})
    require(api.fresh(ep,row["key"]).get("status")=="dispatched_pending_public_verification","DISPATCH_STATUS_READBACK")
    print("MASTER_ACCEPTED_NOT_PUBLIC",ep,eid)

def selftest():
    assert next_slot(datetime.fromisoformat("2026-12-04T08:35:00+08:00")).isoformat()=="2026-12-07T02:00:00+08:00"
    assert next_slot(datetime.fromisoformat("2026-12-07T01:59:59+08:00")).hour==2
    def rec(ep,ts):
        return {"episode":ep,"publication_state":"complete","verified_at":ts,"platforms":{s:{"id":"x","url":"https://example.org/x","status":"public_verified","verified_at":ts,"verification_method":"test"} for s in SITES}}
    p={"anchor":{"episode":"EP10","previous_episode":"EP09","scheduled_slot":"2026-12-04T02:00:00+08:00"}}
    rot={"fixed_examples":[{"episode":x} for x in ("EP09","EP10","EP11","EP12")]}
    rs={"EP09":rec("EP09","2026-12-02T08:00:00+08:00")}
    assert select_head(p,rot,rs.get)[0]=="EP10"
    rs["EP11"]=rec("EP11","2026-12-07T03:00:00+08:00")
    assert select_head(p,rot,rs.get)[0]=="EP10"
    rs.pop("EP11");rs["EP10"]=rec("EP10","2026-12-04T09:00:00+08:00")
    assert select_head(p,rot,rs.get)==("EP11",datetime.fromisoformat("2026-12-07T02:00:00+08:00"))
    rs["EP10"]["platforms"].pop("tiktok")
    try:select_head(p,rot,rs.get)
    except Blocked:pass
    else:raise AssertionError("incomplete native receipt accepted")
    print("NATIVE_DISPATCH_SELF_TEST_PASS")

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--self-test",action="store_true");ap.add_argument("--dry-run",action="store_true");ap.add_argument("--activate-if-ready",action="store_true");ap.add_argument("--cutover-only",action="store_true");a=ap.parse_args()
    try:selftest() if a.self_test else main(a.dry_run,a.activate_if_ready or a.cutover_only,a.cutover_only)
    except (Blocked,KeyError,TypeError,ValueError,OSError,subprocess.SubprocessError) as e:
        print("NATIVE_DISPATCH_BLOCKED",str(e) if isinstance(e,Blocked) else type(e).__name__);raise SystemExit(1)
