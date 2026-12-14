#!/usr/bin/env python3
"""Scope one EP12 Drive-only release to the existing Make master and native locks."""
import hashlib,json,os,re,sys
from datetime import datetime
from pathlib import Path
import urllib.parse
import ep12_drive_download_probe as d
from native_dispatch import DispatchApi,ROOT,POLICY,SITES,MASTER,load_receipt,select_head,persist,utcnow
from native_release_bridge import exact_qa,read,ready_payload,FLAGS,require,Blocked
from native_child_recovery import guard_contract,lock_present
from select_private_candidate import expected_recipe,digest as file_digest
from documentary_mix import motion_pass
from publication_copy import build,fingerprint

INTENT=ROOT/f"{d.EP}_Drive_Dispatch.json"

def approved(ep,state,q):
    digest,size,key=exact_qa(ep,state,q)
    require((digest,size)==(d.SHA,d.SIZE),"IDENTITY_CHANGED")
    require(state["latest_candidate"]["recipe"]==expected_recipe(state),"STALE_RECIPE")
    require(q.get("documentary_composition") is None,"AI_DISCLOSURE_ROUTE_UNVERIFIED")
    review=ROOT/f"{ep}_Editorial_Review.json"
    require(file_digest(review)==q["editorial_evidence"]["review_sha256"] and read(review)["candidate_sha256"]==digest,"STALE_EDITORIAL")
    last=state["latest_candidate"]
    for filename,gate,verifier in [("Caption_Pixel","caption_pixel_gate","pixels"),("Motion_Signal","motion_signal_gate","motion")]:
        p=read(ROOT/f"{ep}_{filename}_QA.json")
        require(p.get("candidate_sha256")==digest and p.get("candidate_run_id")==last["run_id"] and p.get("candidate_artifact_id")==last["artifact_id"] and p.get(gate)=="pass" and p.get("verifier_sha256")==file_digest(f"scripts/verify_candidate_{verifier}.py"),"INDEPENDENT_QA_STALE")
        require((p.get("cue_pass_count")==p.get("cue_count")==q["on_screen_cue_count"]) if filename=="Caption_Pixel" else motion_pass(p,None),"INDEPENDENT_QA_INCOMPLETE")
    require(read(ROOT/f"{ep}_Drive_Staging.json")=={"schema":d.PROFILE,"episode":ep,"source_sha256":digest,"bytes":size,"stage_state":"private_exact_verified"},"DRIVE_STAGE_UNVERIFIED")
    return digest,size,key

def release():
    ep=d.EP
    if load_receipt(ep) or INTENT.exists():
        print("EP12_ALREADY_RECORDED_NO_REPLAY")
        return
    policy=read(POLICY)
    require(policy["project"]=="Motion Blueprint Lab" and policy["enabled"] is True,"OWNER_POLICY_NOT_ENABLED")
    api=DispatchApi(os.environ.get("MBL_MAKE_API_TOKEN","").strip())
    require(api.check()[policy["legacy_scheduler"]] is False,"DUPLICATE_CLOCK_ACTIVE")
    require(policy.get("master")==MASTER,"MASTER_SCOPE_MISMATCH")
    head,slot=select_head(policy,read("editorial/Motion_Blueprint_Lab_Rotation.json"),load_receipt)
    require(head==ep and datetime.now(slot.tzinfo)>=slot,"EP12_NOT_DUE_HEAD")
    state=read(ROOT/f"{ep}_Recovery_State.json");q=read(ROOT/f"{ep}_R3_Release_QA.json")
    digest,size,key=approved(ep,state,q)
    row=api.queue_record(state,ep,key)
    before=row["data"]
    require(before.get("approval")=="pending" and before.get("status")=="render_qa_pending_visual_rights_review" and not before.get("outputUrl"),"QUEUE_NOT_UNTOUCHED")
    contract=guard_contract(api)
    require(not any(api.dedup_presence(key).values()) and not any(lock_present(api,s,key) for s in SITES),"PRIOR_PLATFORM_ACTIVITY")
    title,desc,credit=build(ep,q)
    desc += '\n\nEnglish narration is synthetic. The engineering diagrams are original.'
    drive=d.Drive(os.environ.get("MBL_DRIVE_STAGE_FOLDER_ID"))
    source=drive.find(d.identity(ep,digest)[0])
    d.verify(drive.read(source),source,drive.folder,ep,digest,size,False)
    # Reuse only the known exact Drive copy previously proven by the isolated probe.
    fid=drive.find(d.COPY)
    require(isinstance(fid,str) and d.ID.fullmatch(fid) and fid!=source and d.copy_identity(drive,fid,d.meta(drive,fid)),"DRIVE_COPY_IDENTITY_MISMATCH")
    may_have_started=False
    try:
        if d.perm(drive,fid) is None:
            drive.call("/files/"+fid+"/permissions","POST",{"fields":"id,type,role,allowFileDiscovery"},{"type":"anyone","role":"reader","allowFileDiscovery":False})
        info=d.meta(drive,fid)
        require(d.copy_identity(drive,fid,info) and info.get("shared") is True and d.perm(drive,fid),"DRIVE_COPY_SHARE_MISMATCH")
        params={"id":fid,"export":"download","confirm":"t"}
        if isinstance(info.get("resourceKey"),str) and re.fullmatch("[A-Za-z0-9_-]+",info["resourceKey"]):
            params["resourcekey"]=info["resourceKey"]
        url="https://drive.usercontent.google.com/download?"+urllib.parse.urlencode(params)
        d.download(url)
        candidate_url_digest=hashlib.sha256(url.encode()).hexdigest()
        flags={f:"verified" for f in FLAGS}
        payload=ready_payload(ep,q,state,url,key,digest)|{"status":"dispatch_intent_pending","outputName":ep+"_Drive_Temporary.mp4"}
        require(api.fresh(ep,row["key"])==before and guard_contract(api)==contract
                and not any(api.dedup_presence(key).values()) and not any(lock_present(api,s,key) for s in SITES),"QUEUE_OR_LOCK_CHANGED")
        # Save the conservative no-replay marker in Git before touching the publishing queue.
        # The URL and Drive object identifier exist only in Make, not in the public repository.
        intent={"episode":ep,"sourceKey":key,"source_sha256":digest,"bytes":size,
                "transport":"private_drive_unlisted_exact_copy","delivery_url_sha256":candidate_url_digest,
                "queue_key":row["key"],"scenario_id":MASTER,"attempt_lock_contract":contract,
                "publication_copy_sha256":fingerprint(title,desc,credit),
                "status":"dispatch_attempt_started_no_replay","attempted_utc":utcnow()}
        persist(INTENT,intent)
        api.patch(row["key"],payload)
        m=api.fresh(ep,row["key"])
        require(all(m.get(k)==value for k,value in payload.items()),"DRIVE_QUEUE_LOCK_MISMATCH")
        require(not any(api.dedup_presence(key).values()) and not any(lock_present(api,s,key) for s in SITES),"PRIOR_SITE_LOCK_BEFORE_POST")
        may_have_started=True
        result=api.scenario(MASTER,{"episode":ep,"videoUrl":url,"videoTitle":title,
                  "videoDescription":desc,"sourceKey":key,"sourceUrl":credit,**flags,"approval":"approved"})
        eid=result.get("executionId")
        require(isinstance(eid,str) and re.fullmatch(r"[A-Za-z0-9_-]{12,100}",eid),"MAKE_ACCEPTANCE_UNKNOWN_DO_NOT_REPLAY")
        persist(INTENT,intent|{"status":"dispatch_attempt_recorded_native_verification_pending","master_execution_id":eid})
        api.patch(row["key"],{"status":"dispatched_pending_public_verification"})
        require(api.fresh(ep,row["key"]).get("status")=="dispatched_pending_public_verification","MAKE_ACCEPTED_QUEUE_READBACK_FAILED")
        print("EP12_MAKE_ACCEPTED_WAIT_NATIVE_PUBLIC_NOT_COMPLETE",eid)
    finally:
        if not may_have_started:
            require(d.copy_identity(drive,fid,d.meta(drive,fid)),"DRIVE_COPY_CHANGED_REVIEW_PERMISSION")
            p=d.perm(drive,fid)
            if p:
                drive.call("/files/"+fid+"/permissions/"+p,"DELETE")
            require(d.perm(drive,fid) is None,"COPY_SHARE_REVOCATION_UNVERIFIED")

def cleanup():
    p=Path("published",d.EP+".json")
    if not p.exists() or not INTENT.exists():
        print("EP12_DRIVE_RETAINED_WAIT_FOUR_PUBLIC_LINKS")
        return
    from native_drive_stage import cleanup_match
    receipt=read(p)
    stamp=read(ROOT/f"{d.EP}_Drive_Staging.json")
    ep,digest,size=cleanup_match(stamp,receipt)
    require((ep,digest,size)==(d.EP,d.SHA,d.SIZE) and receipt.get("delivery_transport")=="google_drive","CLEANUP_SCOPE_MISMATCH")
    drive=d.Drive(os.environ.get("MBL_DRIVE_STAGE_FOLDER_ID"))
    fid=drive.find(d.COPY)
    if fid is not None:
        require(isinstance(fid,str) and d.ID.fullmatch(fid) and d.copy_identity(drive,fid,d.meta(drive,fid)),"CLEANUP_COPY_MISMATCH")
        pid=d.perm(drive,fid)
        if pid:
            drive.call("/files/"+fid+"/permissions/"+pid,"DELETE")
        require(d.perm(drive,fid) is None and d.meta(drive,fid).get("shared") is False,"CLEANUP_COPY_STILL_SHARED")
        drive.call("/files/"+fid,"PATCH",{"fields":"id,trashed"},{"trashed":True})
        require(d.meta(drive,fid).get("trashed") is True,"CLEANUP_COPY_TRASH_UNVERIFIED")
    drive.trash(stamp,receipt)
    print("EP12_EXACT_TEMP_DRIVE_FILES_CLEANED_AFTER_FOUR_PUBLIC_PROOFS")

if __name__=="__main__":
    try:
        if sys.argv[1:]==["--cleanup"]:
            cleanup()
        elif not sys.argv[1:]:
            release()
        else:
            raise ValueError("INVALID_ARGUMENTS")
    except (Blocked,ValueError) as error:raise SystemExit(str(error)) from None
