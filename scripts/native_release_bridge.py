#!/usr/bin/env python3
"""Native release handoff: existing Make Cloudinary uploader + exact-SHA queue bridge.
No social publishing, no automatic approval, no secret logging. Uses the existing
release QA record, native staging evidence and the fixed Motion Blueprint Lab queue.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
import email.utils
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from documentary_mix import release_source_count, motion_pass

REPO = "cloud424/motion-blueprint-lab-render"
MAKE = "https://us2.make.com/api/v2"
TEAM = 3423562
QUEUE = 201478
YT_DEDUP = 200494
OTHER_DEDUP = 200693
UPLOAD = 7025570
GATES = ("final_real_pixel_caption_review","real_scene_visual_review",
         "rights_and_creator_review","history_and_science_review",
         "complete_audio_video_review","originality_review")
FLAGS = ("licenseVerified","qualityVerified","uniqueVerified","originalityVerified")
PENDING = {"buffer_source_research_pending","render_qa_pending_visual_rights_review",
           "render_qa_pending","cloudinary_staging","ready_for_autopublish"}
SHA = re.compile(r"[a-f0-9]{64}")
EP = re.compile(r"EP[0-9]{2,}")
ROOT = Path("episodes")
CDN = "https://res.cloudinary.com/juhsntij/video/upload/"

class Blocked(Exception):
    pass

def require(ok, reason):
    if not ok:
        raise Blocked(reason)

def read(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))

def gh(*args):
    return subprocess.check_output(["gh",*map(str,args)],text=True,timeout=180).strip()

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def make_json(opener,req,timeout=55):
    """Pace requests and retry only idempotent GET on transient errors.
    Mutation acceptance can be ambiguous; never resend a POST or PATCH here.
    A long Retry-After is handed to the persistent scheduled recovery.
    """
    method=req.get_method().upper()
    for attempt in range(3):
        time.sleep(.8)
        try:
            with opener.open(req,timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if method!="GET" or exc.code not in {429,502,503,504} or attempt==2:
                raise
            raw=exc.headers.get("Retry-After","")
            try:delay=float(raw)
            except (ValueError,TypeError):
                try:delay=email.utils.parsedate_to_datetime(raw).timestamp()-time.time()
                except (ValueError,TypeError,OverflowError):delay=8*(attempt+1)
            if delay>65:raise
            delay=max(3,delay)+1
            print("MAKE_READ_BACKOFF",exc.code,round(delay,1),flush=True)
            exc.close()
            time.sleep(delay)
        except (OSError,ValueError):
            if method!="GET" or attempt==2:raise
            time.sleep(3*(attempt+1))
    raise Blocked("MAKE_READ_RETRY_DEFERRED")

class MakeApi:
    def __init__(self, token):
        require(bool(token),"MAKE_TOKEN_MISSING")
        self._token=token
        self._opener=urllib.request.build_opener(NoRedirect())
    def call(self, method, path, data=None):
        # Hardcoded scope: no arbitrary API destinations or scenario IDs.
        allowed=re.fullmatch(r"/scenarios/(7025570|7091723)(/run)?",path)
        allowed=allowed or (method=="GET" and re.fullmatch(r"/scenarios/7025570/executions/[a-f0-9]{32}",path))
        allowed=allowed or re.fullmatch(r"/data-stores/(201478|200494|200693|218326)/data(?:/[A-Za-z0-9._%:-]+|\?pg%5Blimit%5D=100&pg%5Boffset%5D=\d+)?",path)
        require(allowed,"MAKE_ENDPOINT_OUT_OF_SCOPE")
        if method=="POST":
            require(path==f"/scenarios/{UPLOAD}/run","MAKE_POST_OUT_OF_SCOPE")
        elif method=="PATCH":
            require(path.startswith(f"/data-stores/{QUEUE}/data/"),"MAKE_PATCH_OUT_OF_SCOPE")
        else:
            require(method=="GET","MAKE_METHOD_OUT_OF_SCOPE")
        req=urllib.request.Request(MAKE+path,method=method,
            data=json.dumps(data).encode() if data is not None else None,
            headers={"Authorization":"Token "+self._token,"Accept":"application/json",
                     "Content-Type":"application/json","User-Agent":"MotionBlueprintLab-native-bridge"})
        try:
            return make_json(self._opener,req,55)
        except urllib.error.HTTPError as e:
            raise Blocked("MAKE_HTTP_"+str(e.code)) from None
        except (OSError,ValueError) as e:
            raise Blocked("MAKE_RESPONSE_UNCERTAIN_"+type(e).__name__) from None
    def records(self, store):
        result=[]
        for offset in range(0,2000,100):
            body=self.call("GET",f"/data-stores/{store}/data?pg%5Blimit%5D=100&pg%5Boffset%5D={offset}")
            batch=body.get("records")
            require(isinstance(batch,list),"MAKE_RECORDS_INVALID")
            result.extend(batch)
            if len(batch)<100:
                require(len({x["key"] for x in result})==len(result),"MAKE_PAGING_DUPLICATE")
                return result
        raise Blocked("MAKE_RECORD_PAGING_INCOMPLETE")
    def queue_record(self, state, ep, source_key):
        k=state.get("make_queue",{}).get("key")
        require(state.get("make_queue",{}).get("data_store")==QUEUE and isinstance(k,str) and re.fullmatch(r"[A-Za-z0-9._:-]+",k),"QUEUE_KEY_INVALID")
        rows=[r for r in self.records(QUEUE) if r.get("data",{}).get("episode")==ep]
        require(len(rows)==1 and rows[0].get("key")==k,"QUEUE_NOT_UNIQUE")
        r=rows[0]
        require(source_key==f"motionblueprintlab:{ep}:{r['data'].get('slug')}","SOURCE_KEY_MISMATCH")
        require(r["data"].get("status") in PENDING,"QUEUE_LOCKED_OR_PUBLISHED")
        require(r["data"].get("approval") in {"pending","approved"},"QUEUE_APPROVAL_UNKNOWN")
        return r
    def dedup_absent(self, key):
        yt={r["key"] for r in self.records(YT_DEDUP)}
        others={r["key"] for r in self.records(OTHER_DEDUP)}
        require(key not in yt and not any(f"{site}:{key}" in others for site in ("facebook","instagram","tiktok")),"DEDUP_OR_PRIOR_DISPATCH_FOUND")

def exact_qa(ep,state,q):
    require(EP.fullmatch(ep) and state.get("episode")==q.get("episode")==ep,"EP_MISMATCH")
    require(state.get("four_site_public_verified") is False and state.get("stage") not in {"published","publication_verification"},"ALREADY_DISPATCHED")
    require(q.get("release_authorized") is True and q.get("published") is False,"FULL_QA_PENDING")
    require(all(q.get(g)=="passed" for g in GATES) and q.get("native_dedup_preflight")=="verified","FULL_QA_INCOMPLETE")
    digest=q.get("source_sha256","")
    require(SHA.fullmatch(digest),"SHA_INVALID")
    latest=state.get("latest_candidate",{})
    if latest.get("sha256"):
        require(latest["sha256"]==digest,"CANDIDATE_CHANGED")
    require(165<=float(q["duration_seconds"])<=175 and int(q["on_screen_cue_count"])>=30,"MEDIA_PROFILE_INVALID")
    try:
        release_source_count(q)
    except ValueError as exc:
        raise Blocked("SOURCE_COMPOSITION_INVALID: "+str(exc)) from exc
    ledger=q["rights_evidence"]["source_ledger"]
    require(all(str(s.get("creator","")).strip() and str(s.get("url","")).startswith("https://") and str(s.get("license","")).startswith("https://") for s in ledger),"CREDITS_INCOMPLETE")
    facts=q["science_references"]
    require(isinstance(facts,list) and len(facts)>=1 and all(str(x).startswith("https://") for x in facts),"FACTS_INCOMPLETE")
    source_key=q["publication_copy"]["sourceKey"]
    require(re.fullmatch(r"motionblueprintlab:"+ep+r":[a-z0-9_-]+",source_key),"SOURCE_KEY_INVALID")
    size=int(q["actual_media"]["bytes"])
    require(100000<size<60000000,"VIDEO_SIZE_INVALID")
    return digest,size,source_key

def native_stage(ep,q,stage,digest,size):
    require(stage.get("episode")==ep and stage.get("source_sha256")==digest and stage.get("bytes")==size,"STAGE_SHA_OR_SIZE_MISMATCH")
    require(stage.get("publication_allowed") is False,"STAGING_IS_NOT_PUBLICATION")
    p=q["production"]
    require(stage.get("render_run_id")==p["final_render_run_id"] and stage.get("artifact_id")==p["final_artifact_id"],"STAGING_ARTIFACT_MISMATCH")
    require(stage.get("status") in {"exact_qa_asset_staged","cloudinary_exact_binary_verified"},"NATIVE_STAGE_PENDING")
    return stage

def names(ep,digest):
    tag=f"mbl-{ep.lower()}-r3-qa-{digest[:16]}"
    asset=f"{ep}_R3_{digest[:16]}_QA.mp4"
    pid=f"motionblueprintlab/{ep}_R3_{digest[:16]}_FINAL"
    return tag,asset,pid

def media_matches(url,digest,size):
    u=urllib.parse.urlsplit(url)
    require(u.scheme=="https" and u.netloc=="res.cloudinary.com" and u.path.startswith("/juhsntij/video/upload/motionblueprintlab/") or
            u.scheme=="https" and u.netloc=="res.cloudinary.com" and re.fullmatch(r"/juhsntij/video/upload/v\d+/motionblueprintlab/EP\d+_[A-Za-z0-9_]+\.mp4",u.path),"CDN_URL_INVALID")
    req=urllib.request.Request(url,headers={"Accept-Encoding":"identity","User-Agent":"MotionBlueprintLab-native-bridge"})
    opener=urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(req,timeout=40) as response:
            h=hashlib.sha256(); n=0
            while True:
                b=response.read(1048576)
                if not b:break
                n+=len(b)
                require(n<=size,"CDN_SIZE_MISMATCH")
                h.update(b)
            require(n==size and h.hexdigest()==digest,"CDN_SHA_MISMATCH")
            return True
    except urllib.error.HTTPError as e:
        if e.code==404:return False
        raise Blocked("CDN_HTTP_"+str(e.code)) from None

def save(path,doc):
    # Persist intent before any cross-service mutation. A failed push means no call.
    value=json.dumps(doc,ensure_ascii=False,indent=2,sort_keys=True)+"\n"
    if path.exists() and path.read_text(encoding="utf-8")==value:return
    path.write_text(value,encoding="utf-8")
    subprocess.run(["git","add","--",str(path)],check=True)
    subprocess.run(["git","commit","-m",f"Record native release handoff evidence: {path.stem}"],check=True)
    for attempt in range(3):
        if subprocess.run(["git","push","origin","HEAD:main"],timeout=90).returncode==0:return
        subprocess.run(["git","fetch","origin","main"],check=True,timeout=90)
        if subprocess.run(["git","rebase","origin/main"],timeout=90).returncode:
            subprocess.run(["git","rebase","--abort"],check=True)
            raise Blocked("CONCURRENT_EVIDENCE_CONFLICT_RECONCILE_NEXT_RUN")
    raise Blocked("EVIDENCE_PUSH_UNVERIFIED")

def ready_payload(ep,q,record,url,source_key,digest):
    ledger=q["rights_evidence"]["source_ledger"]
    draft=read(record["draft"])
    require(draft.get("episode")==ep and isinstance(draft.get("scenes"),list),"DRAFT_MISMATCH")
    narration=" ".join(s["narration"] for s in draft["scenes"])
    require(len(narration)>=150,"NARRATION_INCOMPLETE")
    licenses=" ; ".join(sorted({s["license"] for s in ledger}))
    return {"status":"ready_for_autopublish","approval":"approved",**{k:"verified" for k in FLAGS},
            "outputName":url.rsplit("/",1)[-1],"outputUrl":url,
            "narration":narration,"factsUrl":" ; ".join(q["science_references"]),
            "videoSource":" ; ".join(s["url"] for s in ledger),
            "videoAuthor":" ; ".join(dict.fromkeys(s["creator"] for s in ledger)),
            "videoLicense":"Verified per-source commercial-use ledger: "+licenses,
            "videoLicenseUrl":licenses,"photoLicense":"See verified episode rights ledger",
            "voice":q["actual_media"]["narration"],
            "storyboard":f"Exact approved SHA256 {digest}; source credits and QA: https://github.com/{REPO}/blob/main/episodes/{ep}_R3_Release_QA.json ; source key {source_key}.",
            "lastUpdated":datetime.now(ZoneInfo("Asia/Taipei")).date().isoformat()}

def exact_upload_url(result,eid,pid,size):
    # Only a completed execution of the existing scoped uploader may supply
    # its versioned Cloudinary delivery URL. Still verify actual media bytes.
    execution=result.get("execution",result)
    if not isinstance(execution,dict) or execution.get("id")!=eid:
        return None
    if str(execution.get("status","")).lower() not in {"1","success"}:
        return None
    out=result.get("outputs",result.get("output",execution.get("outputs",execution.get("output"))))
    if not isinstance(out,dict) or out.get("publicId")!=pid or out.get("bytes")!=size or out.get("width")!=720 or out.get("height")!=1280:
        return None
    u=out.get("cloudinaryUrl","")
    if not isinstance(u,str) or not re.fullmatch(re.escape(CDN)+r"v[0-9]+/"+re.escape(pid)+r"\.mp4",u):
        return None
    return u

def recover_upload(ep,digest,size,pid,cloud,intent,api):
    url=CDN+pid+".mp4"
    execution="native deterministic publicId readback"
    previous=read(intent) if intent.exists() else {}
    if previous:
        require(previous.get("source_sha256")==digest and previous.get("public_id")==pid,"BRIDGE_INTENT_IDENTITY_CONFLICT")
        eid=previous.get("execution_id")
        if isinstance(eid,str) and re.fullmatch(r"[a-f0-9]{32}",eid):
            try:
                reply=api.call("GET",f"/scenarios/{UPLOAD}/executions/{eid}")
                verified_url=exact_upload_url(reply,eid,pid,size)
                if verified_url:
                    url=verified_url;execution=eid
            except Blocked as exc:
                print(ep,"UPLOAD_EXECUTION_READ_DEFERRED",str(exc))
                # Deterministic exact-byte readback is still safe. Never
                # convert a missing/failed receipt into another POST.
    if media_matches(url,digest,size):
        save(cloud,{"episode":ep,"status":"uploaded_readback_pending","url":url,
             "public_id":pid,"expected_sha256":digest,"expected_bytes":size,
             "upload_execution":execution})
        print(ep,"CDN_BYTES_FOUND_WAIT_NATIVE_GATE");return True
    return False

def revoke_superseded_queue(ep,state,q,api):
    """Revoke only a proven stale, never-dispatched ready record; no upload or publish."""
    old=q.get("source_sha256","");new=state.get("latest_candidate",{}).get("sha256","")
    require(SHA.fullmatch(old) and SHA.fullmatch(new) and old!=new,"SUPERSESSION_NOT_PROVEN")
    require(state.get("stage")=="render_qa" and state.get("approval")=="pending" and q.get("episode")==ep and q.get("release_authorized") is True and q.get("published") is False,"STALE_APPROVAL_SCOPE")
    require(not Path("published",ep+".json").exists() and not (ROOT/f"{ep}_Makeup_Dispatch.json").exists(),"PRIOR_DISPATCH_DO_NOT_MUTATE")
    key=q["publication_copy"]["sourceKey"]
    r=api.queue_record(state,ep,key)
    data=r["data"]
    if data.get("approval")=="pending" and data.get("status") in PENDING-{"ready_for_autopublish"}:
        print(ep,"SUPERSEDED_QUEUE_ALREADY_PENDING");return
    require(data.get("approval")=="approved" and data.get("status")=="ready_for_autopublish" and all(data.get(k)=="verified" for k in FLAGS),"STALE_QUEUE_NOT_EXACT_READY")
    expected=f"{ep}_R3_{old[:16]}_FINAL.mp4"
    require(data.get("outputName")==expected and re.fullmatch(re.escape(CDN)+r"(?:v[0-9]+/)?motionblueprintlab/"+re.escape(expected),str(data.get("outputUrl",""))) and old in str(data.get("storyboard","")),"STALE_QUEUE_MEDIA_MISMATCH")
    def no_attempt():
        api.dedup_absent(key)
        require(not any(x["key"] in {site+":"+key for site in ("youtube","facebook","instagram","tiktok")} for x in api.records(218326)),"PRIOR_PLATFORM_ATTEMPT")
    no_attempt()
    record={"episode":ep,"old_sha256":old,"current_sha256":new,"queue_key":r["key"],"sourceKey":key,"old_outputUrl":data["outputUrl"],"status":"revocation_intent_recorded","publication_allowed":False}
    rp=ROOT/f"{ep}_Superseded_Queue_QA.json"
    save(rp,record)
    require(api.queue_record(state,ep,key)==r,"QUEUE_CHANGED_BEFORE_REVOCATION")
    no_attempt()
    payload={"status":"render_qa_pending_visual_rights_review","approval":"pending",**{k:"pending" for k in FLAGS},"outputUrl":"","outputName":"","storyboard":f"Superseded approval {old}; current candidate {new}. Current exact editorial, technical and staging QA required before dispatch.","lastUpdated":datetime.now(ZoneInfo("Asia/Taipei")).date().isoformat()}
    api.call("PATCH",f"/data-stores/{QUEUE}/data/"+urllib.parse.quote(r["key"],safe=""),payload)
    back=api.queue_record(state,ep,key)
    require(all(back["data"].get(k,"")==v for k,v in payload.items()),"STALE_QUEUE_REVOCATION_READBACK_MISMATCH")
    record["status"]="queue_pending_verified"
    save(rp,record)
    print(ep,"STALE_APPROVAL_REVOKED_VERIFIED",old,new)

def bridge(ep,state,q,stage,api):
    digest,size,key=exact_qa(ep,state,q)
    native_stage(ep,q,stage,digest,size)
    tag,asset,pid=names(ep,digest)
    cloud=ROOT/f"{ep}_Cloudinary_Staging.json"
    intent=ROOT/f"{ep}_Native_Bridge.json"
    r=api.queue_record(state,ep,key)
    api.dedup_absent(key)
    if stage["status"]=="cloudinary_exact_binary_verified":
        url=stage["cloudinary_url"]
        require(media_matches(url,digest,size),"VERIFIED_CDN_NOW_UNAVAILABLE")
        if r["data"]["status"]=="ready_for_autopublish":
            # A previous PATCH may have succeeded before its Git evidence
            # commit. Reconcile the exact approved queue, never PATCH again.
            require(r["data"].get("approval")=="approved" and r["data"].get("outputUrl")==url and all(r["data"].get(f)=="verified" for f in FLAGS),"READY_QUEUE_CONFLICT")
            require(api.queue_record(state,ep,key)==r,"QUEUE_CHANGED")
            api.dedup_absent(key)
            save(intent,{"episode":ep,"source_sha256":digest,"status":"queue_ready_verified","queue_key":r["key"],"cloudinary_url":url,"published":False})
            print(ep,"QUEUE_ALREADY_READY_RECONCILED");return
        require(r["data"]["approval"]=="pending","QUEUE_APPROVAL_CONFLICT")
        # Avoid a concurrent weekly dispatcher while converting pending -> ready.
        taipei=datetime.now(ZoneInfo("Asia/Taipei"))
        require(not(taipei.weekday() in (0,2,4) and (taipei.hour==2 or (taipei.hour==1 and taipei.minute>=50))),"RELEASE_WINDOW_NO_QUEUE_MUTATION")
        payload=ready_payload(ep,q,state,url,key,digest)
        # Recheck exact record and dedup immediately before patch.
        require(api.queue_record(state,ep,key)==r,"QUEUE_CHANGED")
        api.dedup_absent(key)
        api.call("PATCH",f"/data-stores/{QUEUE}/data/"+urllib.parse.quote(r["key"],safe=""),payload)
        back=api.queue_record(state,ep,key)
        require(all(back["data"].get(k)==v for k,v in payload.items()),"QUEUE_READBACK_MISMATCH")
        save(intent,{"episode":ep,"source_sha256":digest,"status":"queue_ready_verified","queue_key":r["key"],"cloudinary_url":url,"published":False})
        print(ep,"QUEUE_READY_VERIFIED");return
    require(stage.get("release_tag")==tag and stage.get("asset_url")==f"https://github.com/{REPO}/releases/download/{tag}/{asset}","STAGING_ASSET_URL_MISMATCH")
    url=CDN+pid+".mp4"
    if cloud.exists():
        c=read(cloud)
        require(c.get("expected_sha256")==digest and c.get("expected_bytes")==size,"CLOUD_STAGING_CONFLICT")
        print(ep,"WAIT_NATIVE_EXACT_READBACK");return
    # Recover an accepted upload by exact versioned receipt or exact deterministic bytes.
    if recover_upload(ep,digest,size,pid,cloud,intent,api):return
    if intent.exists():
        previous=read(intent)
        require(previous.get("source_sha256")==digest,"BRIDGE_INTENT_SHA_CONFLICT")
        # A timeout could have delivered the file. Never blindly reissue a POST.
        if previous.get("status") not in {"confirmed_upload_failed"}:
            raise Blocked("UPLOAD_INTENT_PENDING_RECONCILIATION")
    require(r["data"]["approval"]=="pending","QUEUE_APPROVAL_CONFLICT")
    with tempfile.TemporaryDirectory() as tmp:
        gh("release","download",tag,"--repo",REPO,"--pattern",asset,"--dir",tmp)
        f=Path(tmp)/asset
        require(f.stat().st_size==size and hashlib.sha256(f.read_bytes()).hexdigest()==digest,"RELEASE_ASSET_READBACK_MISMATCH")
    pending={"episode":ep,"source_sha256":digest,"status":"upload_intent_recorded","public_id":pid,"published":False}
    save(intent,pending)
    result=api.call("POST",f"/scenarios/{UPLOAD}/run",{"responsive":True,"data":{"videoUrl":stage["asset_url"],"publicId":pid}})
    execution=result.get("executionId")
    require(isinstance(execution,str) and re.fullmatch(r"[A-Za-z0-9_-]+",execution),"UPLOAD_EXECUTION_UNKNOWN")
    status=str(result.get("status",""))
    pending.update(execution_id=execution,status="confirmed_upload_failed" if status=="3" else "upload_accepted_readback_pending")
    save(intent,pending)
    print(ep,"UPLOAD_RECORDED",status)
    # Reconcile immediately when synchronous upload has finished. Independent
    # staging still verifies exact binary before queue approval.
    if pending["status"]=="upload_accepted_readback_pending":
        recover_upload(ep,digest,size,pid,cloud,intent,api)

def selftest():
    digest="a"*64; ep="EP99"; state={"episode":ep,"four_site_public_verified":False,"stage":"render_qa","latest_candidate":{"sha256":digest}}
    ledger=[{"id":str(i),"creator":"A","url":"https://example.org/"+str(i),"license":"https://example.org/license"} for i in range(9)]
    q={"episode":ep,"release_authorized":True,"published":False,**{k:"passed" for k in GATES},
       "native_dedup_preflight":"verified","source_sha256":digest,"duration_seconds":173.5,
       "on_screen_cue_count":47,"real_source_ids":[str(i) for i in range(9)],
       "rights_evidence":{"source_ledger":ledger},"science_references":["https://example.org/fact"],
       "publication_copy":{"sourceKey":"motionblueprintlab:EP99:example"},
       "actual_media":{"bytes":123456,"narration":"Kokoro English"},
       "production":{"final_render_run_id":12,"final_artifact_id":34}}
    assert exact_qa(ep,state,q)==(digest,123456,"motionblueprintlab:EP99:example")
    stage={"episode":ep,"source_sha256":digest,"bytes":123456,"publication_allowed":False,
           "render_run_id":12,"artifact_id":34,"status":"exact_qa_asset_staged"}
    assert native_stage(ep,q,stage,digest,123456)==stage
    def rejects(fn,*args):
        try:fn(*args)
        except Blocked:return
        raise AssertionError("gate did not block")
    rejects(exact_qa,ep,state,dict(q,release_authorized=False))
    rejects(exact_qa,ep,state,dict(q,rights_and_creator_review="pending"))
    rejects(exact_qa,ep,dict(state,stage="published"),q)
    rejects(exact_qa,ep,state,dict(q,real_source_ids=["1"]*9))
    rejects(exact_qa,ep,dict(state,latest_candidate={"sha256":"b"*64}),q)
    rejects(native_stage,ep,q,dict(stage,artifact_id=35),digest,123456)
    rejects(native_stage,ep,q,dict(stage,source_sha256="b"*64),digest,123456)
    rejects(native_stage,ep,q,dict(stage,publication_allowed=True),digest,123456)
    rejects(MakeApi,"")
    api=MakeApi("dummy-no-network")
    rejects(api.call,"POST","/scenarios/7035615/run",{})
    rejects(api.call,"PATCH","/data-stores/200494/data/x",{})
    rejects(api.call,"GET","/scenarios/123")
    eid="a"*32;pid="motionblueprintlab/EP99_R3_example_FINAL"
    versioned=CDN+"v123/"+pid+".mp4"
    out={"cloudinaryUrl":versioned,"publicId":pid,"bytes":123456,"width":720,"height":1280}
    response={"execution":{"id":eid,"status":"success"},"outputs":out}
    assert exact_upload_url(response,eid,pid,123456)==versioned
    assert exact_upload_url(dict(response,outputs=dict(out,bytes=123457)),eid,pid,123456) is None
    assert exact_upload_url(dict(response,outputs=dict(out,cloudinaryUrl="https://example.org/video.mp4")),eid,pid,123456) is None
    assert exact_upload_url(response,"b"*32,pid,123456) is None
    rejects(api.call,"POST","/scenarios/7025570/executions/"+eid,{})
    print("NATIVE_BRIDGE_SELF_TEST_PASS: exact upload receipt and scope controls")

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--self-test",action="store_true");args=ap.parse_args()
    if args.self_test:selftest();return
    rotation=read("editorial/Motion_Blueprint_Lab_Rotation.json")
    allowed={x["episode"] for x in rotation["fixed_examples"] if EP.fullmatch(x.get("episode",""))}
    token=os.environ.get("MBL_MAKE_API_TOKEN","").strip()
    if not token:
        print("BLOCKED_MAKE_TOKEN_MISSING: no network mutation; existing native production and Make release continue.")
        raise SystemExit(2)
    api=MakeApi(token)
    for sid in (UPLOAD,7091723):
        info=api.call("GET",f"/scenarios/{sid}").get("scenario",{})
        policy_path=Path("editorial/Native_Dispatch_Policy.json")
        policy=read(policy_path) if policy_path.exists() else {}
        make_owns=policy.get("release_owner","github") == "make"
        migrated=policy.get("enabled") is True and not make_owns
        require(info.get("id")==sid and info.get("teamId")==TEAM and (info.get("isActive") is True if sid==UPLOAD or not migrated else info.get("isActive") is False),"MAKE_SCENARIO_STATE_OR_TEAM_MISMATCH")
    print("MAKE_READONLY_AUTH_OK")
    failures=[]
    queue_rows=api.records(QUEUE)
    for p in sorted(ROOT.glob("EP*_Recovery_State.json")):
        state=read(p);ep=state.get("episode","")
        if ep not in allowed or p.name!=f"{ep}_Recovery_State.json" or Path("published",f"{ep}.json").exists():continue
        rows=[x for x in queue_rows if x.get("data",{}).get("episode")==ep]
        if len(rows)==1 and rows[0]["data"].get("status") in {"dispatch_intent_pending","dispatch_in_progress","dispatched_pending_public_verification"}:
            print(ep,"ALREADY_DISPATCHED_NATIVE_VERIFICATION_ONLY");continue
        qpath=ROOT/f"{ep}_R3_Release_QA.json";spath=ROOT/f"{ep}_Native_Staging.json"
        # Reconcile superseded approval even before current QA/staging exists.
        if qpath.exists():
            prior=read(qpath)
            old=prior.get("source_sha256","");new=state.get("latest_candidate",{}).get("sha256","")
            if SHA.fullmatch(old) and SHA.fullmatch(new) and old!=new:
                try:revoke_superseded_queue(ep,state,prior,api)
                except (Blocked,KeyError,TypeError,ValueError,OSError,subprocess.SubprocessError) as ex:
                    failures.append(ep);print(ep,"STALE_QUEUE_REVOCATION_PENDING",str(ex)[:180])
                print(ep,"WAIT_CURRENT_EXACT_RELEASE_EVIDENCE",new)
                continue
        if not qpath.exists() or not spath.exists():
            missing=[str(x) for x in (qpath,spath) if not x.exists()]
            print(ep,"WAITING_FOR_RELEASE_PREREQUISITES",",".join(missing), "NEXT_ACTION",state.get("next_action","review checkpoint"))
            # Pending private QA is an expected upstream dependency. Keep it
            # visible, never stage/publish it, but don't send a false run failure
            # every half hour. A ready/approved state missing proof IS a defect.
            if state.get("stage") in {"cloudinary_staging","release_ready"} or state.get("approval")=="approved":
                failures.append(ep)
            continue
        try:
            # An old approved document must never authorize a different render recipe.
            from select_private_candidate import expected_recipe
            latest=state.get("latest_candidate",{})
            require(latest.get("recipe")==expected_recipe(state),"STALE_CANDIDATE_RECIPE")
            proofpath=ROOT/f"{ep}_Motion_Signal_QA.json"
            require(proofpath.is_file(),"MOTION_SIGNAL_QA_MISSING")
            motion=read(proofpath)
            q=read(qpath)
            mixed=q.get("documentary_composition")
            legacy_verifier=Path("scripts/verify_candidate_motion.py")
            verifier=Path("scripts/verify_candidate_mixed_motion.py") if mixed is not None else legacy_verifier
            if mixed is not None:
                require(motion.get("legacy_measure_verifier_sha256")==hashlib.sha256(legacy_verifier.read_bytes()).hexdigest(),"LEGACY_MEASURE_VERIFIER_CHANGED")
            require(motion.get("episode")==ep and motion.get("candidate_sha256")==latest.get("sha256") and motion.get("candidate_run_id")==latest.get("run_id") and motion.get("candidate_artifact_id")==latest.get("artifact_id"),"MOTION_SIGNAL_CANDIDATE_MISMATCH")
            require(motion.get("verifier_sha256")==hashlib.sha256(verifier.read_bytes()).hexdigest(),"MOTION_VERIFIER_CHANGED")
            require(motion_pass(motion,mixed),"MOTION_OR_STILL_QA_INCOMPLETE")
            require(q.get("documentary_composition") is None,"AI_DISCLOSURE_API_ROUTE_NOT_ENABLED")
            bridge(ep,state,q,read(spath),api)
        except (Blocked,KeyError,TypeError,ValueError,OSError,subprocess.SubprocessError) as exc:
            failures.append(ep)
            print(ep,"BLOCKED",str(exc) if isinstance(exc,Blocked) else type(exc).__name__)
    if failures:raise SystemExit(1)

if __name__=="__main__":
    main()
