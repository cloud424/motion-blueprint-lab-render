"""Fail-closed Drive-only eligibility for one TikTok child makeup. No posting API calls."""
import hashlib,re
from urllib.parse import urlsplit,parse_qs
from drive_release_contract import exact_buffer_channel
from native_release_bridge import require, Blocked
SITES={"youtube","instagram","facebook"}
def transfer_url(url,sha):
    p=urlsplit(url);q=parse_qs(p.query,strict_parsing=True)
    require(p.scheme=="https" and p.netloc=="drive.usercontent.google.com" and p.path=="/download"
            and not p.fragment and set(q)<={"id","export","confirm","resourcekey"}
            and len(q.get("id",[]))==1 and re.fullmatch(r"[A-Za-z0-9_-]{12,160}",q["id"][0])
            and q.get("export")==["download"] and q.get("confirm")==["t"]
            and hashlib.sha256(url.encode()).hexdigest()==sha,"DRIVE_LINK_OR_HASH_CHANGED")

def clean_prelock_skip(child_id,child,expected_id):
    require(child_id==expected_id and re.fullmatch(r"[a-f0-9]{32}",expected_id),"CHILD_EXECUTION_ID_MISMATCH")
    require(child.get("execution",{}).get("id")==expected_id and child["execution"].get("status")=="success"
            and child.get("eventsTruncated") is not True and child.get("cyclesTotal",1)==1
            and not child.get("error") and not child.get("outputs"),"CHILD_OUTCOME_UNKNOWN_NO_RETRY")
    modules=child.get("modules",[])
    require(sorted((x.get("id"),x.get("invocations"),x.get("errors")) for x in modules)
            ==[(1,1,0),(2,1,0),(3,1,0),(7,1,0)],"LOCK_OR_POST_ENTERED_NO_RETRY")

def prepare(intent,drive,master,skipped,queue,platforms,channels,prior_attempt,lock_exists,buffer_absence_verified,provider_ready):
    ep=intent.get("episode"); h=intent.get("source_sha256"); n=intent.get("bytes"); sk=intent.get("sourceKey")
    require(re.fullmatch(r"EP[0-9]{2,}",ep or "") and re.fullmatch(r"[a-f0-9]{64}",h or "")
            and type(n) is int and n>0 and str(sk).startswith("motionblueprintlab:"+ep+":"),
            "INVALID_SIGNED_EPISODE_SCOPE")
    require(intent.get("transport")=="private_drive_unlisted_exact_copy"
            and intent.get("status")=="dispatch_attempt_recorded_native_verification_pending"
            and drive=={"schema":"motion-blueprint-lab-stage-v1","episode":ep,"source_sha256":h,"bytes":n,"stage_state":"private_exact_verified"},"DRIVE_OR_MASTER_NOT_CERTIFIED")
    oe=master.get("outputs",{})
    require(master.get("execution",{}).get("id")==intent.get("master_execution_id") and master["execution"].get("status")=="success"
            and oe.get("episode")==ep and oe.get("status")=="dispatch-accepted-not-public-verified","MASTER_RECORD_NOT_CERTIFIED")
    url=queue.get("data",{}).get("outputUrl","")
    require(queue.get("key")==intent.get("queue_key") and queue["data"].get("episode")==ep
            and ep+":"+str(queue["data"].get("slug"))==sk.removeprefix("motionblueprintlab:")
            and queue["data"].get("approval")=="approved"
            and queue["data"].get("status")=="dispatched_pending_public_verification","QUEUE_CHANGED")
    transfer_url(url,intent.get("delivery_url_sha256"))
    require(oe.get("videoUrl")==url,"MASTER_QUEUE_MEDIA_MISMATCH")
    clean_prelock_skip(oe.get("tiktokExecutionId"),skipped,oe.get("tiktokExecutionId",""))
    require(set(platforms)==SITES and all(v.get("status")=="public_verified" and v.get("id") for v in platforms.values()),"PRESERVE_OTHER_SITE_PROOFS")
    require(prior_attempt is False and lock_exists is False and buffer_absence_verified is True,"ANOTHER_TIKTOK_ATTEMPT_OR_UNPROVEN_ABSENCE")
    cid=exact_buffer_channel(channels)
    require(provider_ready=={"channel_id":cid,"verified_handle":"motionblueprintlab","publish_mode":"automatic","site":"tiktok"},"RESOLVE_AUTOMATIC_WRITE_TARGET_FIRST")
    # Caller must re-read live blueprints, locks and queue, persist its separate
    # no-replay intent BEFORE calling TikTok child only, and verify native public URL.
    return {"episode":ep,"site":"tiktok","channel_id":cid,"sourceKey":sk,"source_sha256":h,"bytes":n,"scope":"one_missing_child_only"}

def test():
    cid="9"*32
    base={"execution":{"id":cid,"status":"success"},"cyclesTotal":1,"modules":[{"id":m,"invocations":1,"errors":0} for m in (1,2,3,7)]}
    clean_prelock_skip(cid,base,cid)
    for change in ({"eventsTruncated":True},{"modules":base["modules"]+[{"id":8,"invocations":1,"errors":0}]},
                   {"modules":base["modules"]+[{"id":4,"invocations":1,"errors":1}]},{"cyclesTotal":2},
                   {"outputs":{"postId":"prior"}}):
        try:clean_prelock_skip(cid,base|change,cid)
        except Blocked:continue
        raise AssertionError("unsafe replay passed")
    print("DRIVE_TIKTOK_RECOVERY_PRELOCK_GUARDS_PASS")

if __name__=="__main__":
    test()
