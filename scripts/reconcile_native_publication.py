#!/usr/bin/env python3
"""Native public verification and closure for MBL; no social publish/retry calls."""
from __future__ import annotations
import argparse, hashlib, json, os, re, subprocess, urllib.error, urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from build_make_drive_handoff import drive_id
from native_drive_stage import PROFILE
from native_release_bridge import make_json, MakeApi, Blocked, require, read, save, exact_qa, native_stage, REPO, MAKE, TEAM, QUEUE, YT_DEDUP, OTHER_DEDUP, EP, FLAGS

AUDITS = {
    7223908: "MBL exact YouTube Buffer Instagram native verification (READ ONLY)",
    7035502: "Motion Blueprint Lab - Facebook Recent Videos (Read Only)",
    7179616: "Motion Blueprint Lab - TikTok public page audit (READ ONLY, NO PUBLISH)",
}
SITES = ("youtube","facebook","instagram","tiktok")
DISPATCHED = {"dispatch_in_progress","dispatched_pending_public_verification"}
ACCOUNT = "motionblueprintlab"
YT_CHANNEL = "UCJuf-bWezi0rsRGY1fIrsTw"
FB_PAGE = "1440357612492904"
IG_ACCOUNT = "17841422263657367"

def now(): return datetime.now(timezone.utc).isoformat()

class AuditApi(MakeApi):
    def request(self, method, sid, inputs=None):
        require(sid in AUDITS and method in {"GET","POST"},"AUDIT_SCOPE_VIOLATION")
        path=f"/scenarios/{sid}"+("/run" if method=="POST" else "")
        body=json.dumps({"responsive":True,"data":inputs or {}}).encode() if method=="POST" else None
        req=urllib.request.Request(MAKE+path,method=method,data=body,headers={
            "Authorization":"Token "+self._token,"Accept":"application/json","Content-Type":"application/json",
            "User-Agent":"MBL-native-public-audit"})
        try:
            return make_json(self._opener,req,55)
        except urllib.error.HTTPError as e:raise Blocked("AUDIT_HTTP_"+str(e.code)) from None
        except (ValueError,OSError) as e:raise Blocked("AUDIT_RESPONSE_UNCERTAIN_"+type(e).__name__) from None
    def audit(self,sid,inputs):
        info=self.request("GET",sid).get("scenario",{})
        require(info.get("id")==sid and info.get("teamId")==TEAM and info.get("isActive") is True and info.get("name")==AUDITS[sid],"AUDIT_SCENARIO_IDENTITY_MISMATCH")
        result=self.request("POST",sid,inputs)
        eid=result.get("executionId")
        require(isinstance(eid,str) and re.fullmatch(r"[A-Za-z0-9_-]{12,100}",eid),"AUDIT_EXECUTION_UNKNOWN")
        require(str(result.get("status")) in {"1","success"},"AUDIT_NOT_COMPLETE")
        out=result.get("outputs")
        if out is None:out=result.get("output")
        if out is None and isinstance(result.get("data"),dict):out=result["data"].get("outputs")
        if not isinstance(out,dict):
            print("AUDIT_RESPONSE_KEYS",sid,",".join(sorted(k for k in result if re.fullmatch(r"[A-Za-z0-9_]+",k))))
            raise Blocked("AUDIT_OUTPUTS_UNAVAILABLE")
        print("READONLY_AUDIT_EXECUTED",sid,eid)
        return out,eid

def exact_record(rows,key):
    matches=[x.get("data",{}) for x in rows if x.get("key")==key]
    require(len(matches)==1,"DEDUP_RECORD_MISSING_OR_AMBIGUOUS")
    return matches[0]

def ledger_ids(ep,key,yt_rows,other_rows):
    y=exact_record(yt_rows,key)
    require(y.get("sourceKey")==key,"YT_LEDGER_KEY_MISMATCH")
    title=y.get("videoTitle","")
    require(title.startswith(ep+" | "),"YT_TITLE_MISMATCH")
    ids={"youtube":y.get("youtubeVideoId")}
    for site in ("facebook","instagram","tiktok"):
        r=exact_record(other_rows,site+":"+key)
        require(r.get("sourceKey")==key and r.get("platform")==site and r.get("title")==title,"CROSS_PLATFORM_LEDGER_MISMATCH")
        ids[site]=r.get("postId")
    require(re.fullmatch(r"[A-Za-z0-9_-]{11}",str(ids["youtube"])),"YT_ID_INVALID")
    require(all(re.fullmatch(r"\d{8,25}",str(ids[k])) for k in ("facebook","instagram")),"META_ID_INVALID")
    require(re.fullmatch(r"[A-Za-z0-9_-]{12,100}",str(ids["tiktok"])),"BUFFER_ID_INVALID")
    return ids,title

def combined(ids,title,out,eid):
    items=out.get("youtube",{}).get("items",[])
    require(len(items)==1,"YOUTUBE_NOT_FOUND")
    y=items[0]
    require(y.get("id")==ids["youtube"] and y.get("snippet",{}).get("channelId")==YT_CHANNEL
            and y["snippet"].get("title")==title and y.get("status",{}).get("privacyStatus")=="public"
            and y["status"].get("uploadStatus")=="processed","YOUTUBE_NOT_PUBLIC_OR_WRONG_ITEM")
    require(str(out.get("igId"))==ids["instagram"] and out.get("igUser")==ACCOUNT,"INSTAGRAM_ACCOUNT_OR_ID_MISMATCH")
    ig=out.get("igLink","")
    require(re.fullmatch(r"https://www\.instagram\.com/(reel|p)/[A-Za-z0-9_-]+/?",ig),"INSTAGRAM_PERMALINK_INVALID")
    t=out.get("tiktok",{}).get("data",{}).get("post",{})
    require(t.get("id")==ids["tiktok"] and t.get("status")=="sent","BUFFER_NOT_SENT")
    m=re.fullmatch(r"https://(?:www\.)?tiktok\.com/@[A-Za-z0-9._]+/video/(\d{15,25})/?(?:\?[^#]*)?",str(t.get("externalLink","")))
    require(m,"BUFFER_NATIVE_VIDEO_ID_UNAVAILABLE")
    base={"status":"public_verified","verified_at":now(),"evidence":"Read-only Make 7223908 execution "+eid}
    return {"youtube":{**base,"id":ids["youtube"],"url":"https://www.youtube.com/shorts/"+ids["youtube"],
                       "channel_id":YT_CHANNEL,"verification_method":"youtube_api"},
            "instagram":{**base,"id":ids["instagram"],"url":ig,"account_id":IG_ACCOUNT,
                         "verification_method":"instagram_graph_api"}},m.group(1)

def facebook(ids,title,out,eid):
    require(str(out.get("id"))==ids["facebook"] and out.get("title")==title and out.get("published") is True,"FACEBOOK_NOT_PUBLIC_OR_DIFFERENT_RECENT_VIDEO")
    link=out.get("permalink","")
    require(re.fullmatch(r"https://(?:www\.)?facebook\.com/reel/"+ids["facebook"]+r"/?",link),"FACEBOOK_PERMALINK_INVALID")
    return {"status":"public_verified","id":ids["facebook"],"url":link,"page_id":FB_PAGE,
            "verified_at":now(),"verification_method":"facebook_graph_api","evidence":"Read-only Make 7035502 execution "+eid}

def tiktok(ids,title,vid,out,eid):
    t=out.get("video",{}); item=t.get("video",{}) or {}
    require(t.get("nativePublicVerified") is True and t.get("episodeMatch") is True and t.get("http")==200
            and str(t.get("requestedId"))==vid and str(item.get("id"))==vid and item.get("author")==ACCOUNT
            and item.get("privateItem") is False and item.get("statusCode")==0 and str(item.get("desc","")).startswith(title),"TIKTOK_NOT_NATIVE_PUBLIC")
    return {"status":"public_verified","id":vid,"url":f"https://www.tiktok.com/@{ACCOUNT}/video/{vid}",
            "buffer_post_id":ids["tiktok"],"author":ACCOUNT,"private":False,"verified_at":now(),
            "verification_method":"tiktok_native_page","evidence":"Read-only Make 7179616 execution "+eid}

def audit_four(api,ep,ids,title):
    out,eid=api.audit(7223908,{"youtubeId":ids["youtube"],"bufferPostId":ids["tiktok"],"instagramId":ids["instagram"]})
    proof,vid=combined(ids,title,out,eid)
    out,eid=api.audit(7035502,{})
    proof["facebook"]=facebook(ids,title,out,eid)
    out,eid=api.audit(7179616,{"videoId":vid,"expectedEpisode":ep})
    proof["tiktok"]=tiktok(ids,title,vid,out,eid)
    require(set(proof)==set(SITES),"FOUR_PUBLIC_PROOFS_REQUIRED")
    return proof

def same_receipt(ep,receipt,proof):
    return (receipt.get("episode")==ep and receipt.get("publication_state")=="complete"
            and all(receipt.get("platforms",{}).get(s,{}).get("status")=="public_verified" and
                    str(receipt["platforms"][s].get("id"))==str(proof[s]["id"]) for s in SITES))

def self_test():
    ep="EP13"; title=ep+" | Example"
    ids={"youtube":"Abcdefgh123","instagram":"12345678901234","facebook":"123456789012345","tiktok":"bufferPost123456"}
    vid="7714502907437108532";eid="example-readonly-execution"
    y={"id":ids["youtube"],"snippet":{"channelId":YT_CHANNEL,"title":title},"status":{"privacyStatus":"public","uploadStatus":"processed"}}
    out={"youtube":{"items":[y]},"igId":ids["instagram"],"igUser":ACCOUNT,"igLink":"https://www.instagram.com/reel/Example/",
         "tiktok":{"data":{"post":{"id":ids["tiktok"],"status":"sent","externalLink":"https://tiktok.com/@oldhandle/video/"+vid}}}}
    p,v=combined(ids,title,out,eid)
    assert v==vid and set(p)=={"youtube","instagram"}
    f={"id":ids["facebook"],"title":title,"published":True,"permalink":"https://www.facebook.com/reel/"+ids["facebook"]+"/"}
    p["facebook"]=facebook(ids,title,f,eid)
    t={"nativePublicVerified":True,"episodeMatch":True,"http":200,"requestedId":vid,"video":{"id":vid,"author":ACCOUNT,"desc":title,"privateItem":False,"statusCode":0}}
    p["tiktok"]=tiktok(ids,title,vid,{"video":t},eid)
    assert same_receipt(ep,{"episode":ep,"publication_state":"complete","platforms":p},p)
    def rejects(fn,*a):
        try:fn(*a)
        except Blocked:return
        raise AssertionError("unsafe proof accepted")
    rejects(combined,ids,title,dict(out,igUser="wrong"),eid)
    rejects(combined,ids,title,dict(out,tiktok={"data":{"post":{"status":"sending"}}}),eid)
    rejects(combined,ids,title,dict(out,youtube={"items":[dict(y,status={"privacyStatus":"private"})]}),eid)
    rejects(facebook,ids,title,dict(f,published=False),eid)
    rejects(facebook,ids,title,dict(f,id="987654321"),eid)
    rejects(tiktok,ids,title,vid,{"video":dict(t,episodeMatch=False)},eid)
    rejects(tiktok,ids,title,vid,{"video":dict(t,video=dict(t["video"],privateItem=True))},eid)
    rejects(tiktok,ids,title,vid,{"video":dict(t,video=dict(t["video"],author="wrong"))},eid)
    assert not same_receipt(ep,{"episode":ep,"publication_state":"complete","platforms":{"youtube":p["youtube"]}},p)
    class FixtureAudit:
        def __init__(self, private): self.private=private
        def audit(self,sid,inputs):
            if sid==7223908: return out,eid
            if sid==7035502: return f,eid
            assert sid==7179616
            return {"video":dict(t,video=dict(t["video"],privateItem=self.private))},eid
    rejects(audit_four,FixtureAudit(True),ep,ids,title)  # three public is insufficient
    assert set(audit_four(FixtureAudit(False),ep,ids,title))==set(SITES)
    closed="published_four_native_public_verified_2026-12-16"
    row={"key":"row1","data":{"episode":ep,"status":closed,"slug":"sample",
         "outputUrl":"https://drive.usercontent.google.com/download?id=abcdefgh12345678&export=download&confirm=t"}}
    prior={"episode":ep,"platforms":p}
    before=lambda _:{"stage":"publication_verification","make_queue":{"key":"row1"}}
    assert pending_rows([row],{ep},lambda _:prior,before)==[row]
    after=lambda _:{"stage":"published","four_site_public_verified":True,
         "publication_receipt":"published/EP13.json","make_queue":{"key":"row1","status":closed}}
    assert pending_rows([row],{ep},lambda _:prior,after)==[]
    assert pending_rows([row],{"EP12"},lambda _:None,before)==[]
    # These fixtures contain no real queue IDs, media links, or credentials.
    link=row["data"]["outputUrl"]
    binding={"delivery_transport":"google_drive","staging_proof":str(make_handoff_path(ep)),
             "delivery_url_sha256":hashlib.sha256(link.encode()).hexdigest()}
    receipt={"episode":ep,"source_key":f"motionblueprintlab:{ep}:sample",**binding}
    original={"key":"synthetic-row","data":dict(row["data"],status="dispatched_pending_public_verification",
              approval="approved",**{k:"verified" for k in FLAGS})}
    pd=closure_patch_for_date(date(2026,12,16))
    done={"key":original["key"],"data":dict(original["data"],**pd)}
    assert exact_drive_closure_row([original],original,receipt,binding)==original
    assert exact_drive_closure_row([done],original,receipt,binding,pd)==done
    assert exact_drive_closure_row([done],original,receipt,binding)==done
    def drift(**values):
        return [dict(done,data=dict(done["data"],**values))]
    rejects(exact_drive_closure_row,drift(lastUpdated="2026-12-17"),original,receipt,binding)
    no_date=dict(done["data"]);no_date.pop("lastUpdated")
    rejects(exact_drive_closure_row,[dict(done,data=no_date)],original,receipt,binding)
    rejects(exact_drive_closure_row,drift(outputUrl=link.replace("abcdefgh","87654321")),original,receipt,binding)
    rejects(exact_drive_closure_row,drift(approval="pending"),original,receipt,binding)
    rejects(exact_drive_closure_row,[done,dict(done,key="synthetic-copy")],original,receipt,binding)
    rejects(exact_drive_closure_row,drift(status="published_four_native_public_verified_2026-02-30"),original,receipt,binding)
    rejects(exact_drive_closure_row,drift(lastUpdated="2026-12-17",status="published_four_native_public_verified_2026-12-17"),original,receipt,binding,pd)
    assert closure_patch_for_date(date(2026,12,31))["lastUpdated"]=="2026-12-31"
    assert closure_patch_for_date(date(2027,1,1))["status"].endswith("_2027-01-01")
    print("DRIVE_QUEUE_CLOSURE_EVIDENCE_REGRESSION_PASS")
    sha="a"*64; cp="c"*64; key="motionblueprintlab:EP13:sample"; size=123456
    stage={"schema":PROFILE,"source_sha256":sha,"episode":ep,"bytes":size,"stage_state":"private_exact_verified"}
    handoff={"episode":ep,"source_sha256":sha,"bytes":size,"source_key":key,"queue_key":"row1",
             "provider":"google_drive","status":"make_queue_ready_with_verified_download",
             "publication_copy_sha256":cp,"delivery_url_sha256":hashlib.sha256(row["data"]["outputUrl"].encode()).hexdigest()}
    assert make_handoff_proof(ep,row,(sha,size,key),stage,handoff,cp)["delivery_transport"]=="google_drive"
    rejects(make_handoff_proof,ep,row,(sha,size,key),stage,dict(handoff,source_sha256="b"*64),cp)
    rejects(make_handoff_proof,ep,row,(sha,size,key),stage,dict(handoff,delivery_url_sha256="b"*64),cp)
    rejects(make_handoff_proof,ep,row,(sha,size,key),stage,dict(handoff,queue_key="row2"),cp)
    rejects(make_handoff_proof,ep,row,(sha,size,key),stage,handoff,"d"*64)
    rejects(make_handoff_proof,ep,row,(sha,size,key),stage,dict(handoff,provider="cloudinary"),cp)
    print("NATIVE_PUBLIC_AUDIT_SELF_TEST_PASS")

def drive_release_proof(ep,row,state,q):
    import hashlib
    intent=read(Path("episodes",ep+"_Drive_Dispatch.json"))
    url=row["data"].get("outputUrl","")
    require(drive_id(url),"INVALID_DRIVE_DELIVERY_URL")
    digest,size,expected_key=exact_qa(ep,state,q)
    require(intent.get("episode")==ep and intent.get("queue_key")==row["key"]
            and intent.get("source_sha256")==digest and intent.get("bytes")==size
            and intent.get("sourceKey")==expected_key
            and intent.get("delivery_url_sha256")==hashlib.sha256(url.encode()).hexdigest()
            and intent.get("transport")=="private_drive_unlisted_exact_copy"
            and intent.get("status") in {"dispatch_attempt_started_no_replay","dispatch_attempt_recorded_native_verification_pending"},"DRIVE_RELEASE_PROOF_MISMATCH")
    drive=read(Path("episodes",ep+"_Drive_Staging.json"))
    require(drive.get("episode")==ep and drive.get("source_sha256")==digest and drive.get("bytes")==size
            and drive.get("stage_state")=="private_exact_verified","DRIVE_STAGE_PROOF_MISMATCH")
    return digest,size,expected_key


def make_handoff_path(ep):
    require(isinstance(ep,str) and EP.fullmatch(ep)
            and ep=="EP"+str(int(ep[2:])).zfill(2) and int(ep[2:])>=13,"INVALID_MAKE_DRIVE_EPISODE")
    return Path("episodes",ep+"_Make_Drive_Handoff.json")


def make_handoff_proof(ep,row,identity,stage,handoff,expected_copy_sha):
    import hashlib
    digest,size,key=identity
    data=row["data"]
    require(handoff.get("status")=="make_queue_ready_with_verified_download"
            and handoff.get("provider")=="google_drive"
            and (handoff.get("episode"),handoff.get("source_sha256"),handoff.get("bytes"),
                 handoff.get("source_key"),handoff.get("queue_key"))==(ep,digest,size,key,row["key"])
            and re.fullmatch(r"[a-f0-9]{64}",expected_copy_sha or "")
            and handoff.get("publication_copy_sha256")==expected_copy_sha
            and data.get("episode")==ep and key==f"motionblueprintlab:{ep}:{data.get('slug')}"
            and (data.get("status") in DISPATCHED or is_closed(data.get("status"))),
            "MAKE_DRIVE_HANDOFF_MISMATCH")
    url=data.get("outputUrl","")
    require(drive_id(url) and handoff.get("delivery_url_sha256")==hashlib.sha256(url.encode()).hexdigest(),
            "MAKE_DRIVE_DOWNLOAD_EVIDENCE_MISMATCH")
    require(stage=={"schema":PROFILE,"episode":ep,"source_sha256":digest,"bytes":size,
                    "stage_state":"private_exact_verified"}, "DRIVE_STAGE_PROOF_MISMATCH")
    return {"delivery_transport":"google_drive","staging_proof":str(make_handoff_path(ep)),
            "delivery_url_sha256":handoff["delivery_url_sha256"]}


def is_closed(status):
    return isinstance(status,str) and re.fullmatch(r"published_four_native_public_verified_\d{4}-\d{2}-\d{2}",status) is not None


def closure_patch_for_date(closed_on):
    stamp=closed_on.isoformat()
    return {"status":"published_four_native_public_verified_"+stamp,"lastUpdated":stamp}


def exact_drive_closure_row(rows, initial, receipt, stage_proof, expected_patch=None):
    """Bind fresh queue and final readback to the verified Drive delivery.

    This is not an atomic CAS. A manual or concurrent writer may still race
    PATCH. An absent or divergent readback never yields a completion marker.
    """
    before=initial["data"]
    ep=receipt["episode"]
    key=initial["key"]
    require(isinstance(rows,list) and all(isinstance(r,dict) and isinstance(r.get("data"),dict) for r in rows),
            "DRIVE_CLOSE_QUEUE_READBACK_MALFORMED")
    boundary=[r for r in rows if r.get("key")==key or r["data"].get("episode")==ep]
    require(len(boundary)==1 and boundary[0].get("key")==key,"DRIVE_CLOSE_QUEUE_NOT_UNIQUE")
    data=boundary[0]["data"]
    require(data.get("episode")==before.get("episode")==ep and
            isinstance(data.get("slug"),str) and data.get("slug")==before.get("slug") and
            receipt.get("source_key")==f"motionblueprintlab:{ep}:{data['slug']}" and
            data.get("approval")==before.get("approval")=="approved" and
            all(data.get(k)==before.get(k)=="verified" for k in FLAGS),"DRIVE_CLOSE_IDENTITY_OR_QA_CHANGED")
    digest=stage_proof.get("delivery_url_sha256")
    link=data.get("outputUrl")
    require(stage_proof.get("delivery_transport")==receipt.get("delivery_transport")=="google_drive" and
            stage_proof.get("staging_proof")==receipt.get("staging_proof")==str(make_handoff_path(ep)) and
            isinstance(digest,str) and re.fullmatch(r"[a-f0-9]{64}",digest) and
            digest==receipt.get("delivery_url_sha256") and
            isinstance(link,str) and link==before.get("outputUrl") and drive_id(link) and
            hashlib.sha256(link.encode()).hexdigest()==digest,"DRIVE_CLOSE_DELIVERY_CHANGED")
    status=data.get("status")
    if is_closed(status):
        stamp=status.rsplit("_",1)[-1]
        try: date.fromisoformat(stamp)
        except ValueError: raise Blocked("DRIVE_CLOSE_DATE_INVALID") from None
        if expected_patch is None:
            require(data.get("lastUpdated")==stamp,"DRIVE_CLOSE_DATE_READBACK_MISMATCH")
    else:
        require(isinstance(status,str) and status in DISPATCHED,"DRIVE_CLOSE_STATUS_CHANGED")
    if expected_patch is not None:
        require(is_closed(status) and all(data.get(k)==v for k,v in expected_patch.items()),"DRIVE_CLOSE_PATCH_READBACK_MISMATCH")
    return boundary[0]


def pending_rows(rows,allowed,receipt_for,state_for):
    result=[]
    for row in rows:
        d=row.get("data",{}); ep=d.get("episode"); status=d.get("status")
        if ep not in allowed:
            continue
        if status in DISPATCHED:
            result.append(row)
        elif is_closed(status) and int(ep[2:])>=13:
            receipt=receipt_for(ep)
            state=state_for(ep)
            if not (receipt and state and state.get("stage")=="published"
                    and state.get("four_site_public_verified") is True
                    and state.get("publication_receipt")==str(Path("published",ep+".json"))
                    and state.get("make_queue",{}).get("key")==row.get("key")
                    and state.get("make_queue",{}).get("status")==status):
                result.append(row)
    return result


def optional_json(path):
    return read(path) if path.is_file() else None

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--self-test",action="store_true")
    ap.add_argument("--regression",action="store_true",help="Check latest complete receipt read-only; no mutation")
    args=ap.parse_args()
    if args.self_test:self_test();return
    token=os.environ.get("MBL_MAKE_API_TOKEN","").strip()
    require(token,"MAKE_TOKEN_MISSING")
    api=AuditApi(token)
    allowed={x["episode"] for x in read("editorial/Motion_Blueprint_Lab_Rotation.json")["fixed_examples"] if EP.fullmatch(x.get("episode",""))}
    rows=api.records(QUEUE)
    pending=pending_rows(rows,allowed,lambda ep:optional_json(Path("published",ep+".json")),
                         lambda ep:optional_json(Path("episodes",ep+"_Recovery_State.json")))
    if args.regression:
        candidates=[r for r in rows if r.get("data",{}).get("episode") in allowed and r["data"].get("status","").startswith("published_four_native_public_verified") and Path("published",r["data"]["episode"]+".json").is_file()]
        require(candidates,"NO_PUBLISHED_REGRESSION_EPISODE")
        row=max(candidates,key=lambda r:int(r["data"]["episode"][2:]))
    else:
        if not pending:
            print("NO_DISPATCHED_EP_TO_VERIFY");return
        row=min(pending,key=lambda r:int(r["data"]["episode"][2:]))
    data=row["data"];ep=data["episode"];key=f"motionblueprintlab:{ep}:{data['slug']}"
    require(len([r for r in rows if r.get("data",{}).get("episode")==ep])==1,"QUEUE_NOT_UNIQUE")
    require(data.get("approval")=="approved" and all(data.get(k)=="verified" for k in FLAGS),"QUEUE_QA_PENDING")
    ids,title=ledger_ids(ep,key,api.records(YT_DEDUP),api.records(OTHER_DEDUP))
    proof=audit_four(api,ep,ids,title)
    receipt_path=Path("published",ep+".json")
    if args.regression:
        require(same_receipt(ep,read(receipt_path),proof),"EXISTING_RECEIPT_MISMATCH")
        print("LIVE_FOUR_NATIVE_PUBLIC_REGRESSION_PASS",ep,"NO_MUTATION")
        return
    state_path=Path("episodes",ep+"_Recovery_State.json")
    state=read(state_path)
    require(state.get("make_queue",{}).get("key")==row["key"],"STATE_QUEUE_KEY_MISMATCH")
    q=read(Path("episodes",ep+"_R3_Release_QA.json"))
    drive_intent=Path("episodes",ep+"_Drive_Dispatch.json").is_file()
    new_drive=int(ep[2:])>=13
    close_binding=None
    if receipt_path.exists():
        receipt=read(receipt_path)
        require(same_receipt(ep,receipt,proof),"EXISTING_RECEIPT_MISMATCH")
        if new_drive:
            require(receipt.get("delivery_transport")=="google_drive" and receipt.get("source_key")==key
                    and receipt.get("source_sha256")==q.get("source_sha256")
                    and receipt.get("staging_proof")==str(make_handoff_path(ep)),"EXISTING_DRIVE_IDENTITY_MISMATCH")
            media_bytes=int(q["actual_media"]["bytes"])
            require(100000<media_bytes<60000000 and q["publication_copy"].get("sourceKey")==key,
                    "EXISTING_DRIVE_QA_MEDIA_OR_KEY_CHANGED")
            close_binding=make_handoff_proof(ep,row,(q.get("source_sha256"),media_bytes,key),
                                         read(Path("episodes",ep+"_Drive_Staging.json")),
                                         read(make_handoff_path(ep)),q["publication_copy"].get("sha256"))
    else:
        require(state.get("stage") not in {"published"} and state.get("four_site_public_verified") is False,"STATE_ALREADY_CLOSED")
        # Validate the pre-release evidence even if state has advanced to verification.
        st=dict(state,stage="render_qa") if state.get("stage")=="publication_verification" else state
        if new_drive:
            digest,size,expected_key=exact_qa(ep,st,q)
            require(expected_key==key,"DRIVE_SOURCE_KEY_MISMATCH")
            delivery=make_handoff_proof(ep,row,(digest,size,key),read(Path("episodes",ep+"_Drive_Staging.json")),
                                        read(make_handoff_path(ep)),q["publication_copy"].get("sha256"))
            close_binding=delivery
        elif drive_intent:
            digest,size,expected_key=drive_release_proof(ep,row,st,q)
            require(expected_key==key,"DRIVE_SOURCE_KEY_MISMATCH")
            delivery={"delivery_transport":"google_drive","staging_proof":f"episodes/{ep}_Drive_Dispatch.json"}
        else:
            stage=read(Path("episodes",ep+"_Native_Staging.json"))
            digest,size,expected_key=exact_qa(ep,st,q)
            native_stage(ep,q,stage,digest,size)
            require(expected_key==key and stage.get("status")=="cloudinary_exact_binary_verified"
                    and data.get("outputUrl")==stage.get("cloudinary_url"),"RELEASE_STAGE_MISMATCH")
            delivery={"cloudinary_url":stage["cloudinary_url"],"staging_proof":f"episodes/{ep}_Native_Staging.json"}
        prev="EP"+str(int(ep[2:])-1).zfill(2)
        pr=read(Path("published",prev+".json"))
        require(pr.get("episode")==prev and pr.get("publication_state")=="complete" and all(pr.get("platforms",{}).get(s,{}).get("status")=="public_verified" for s in SITES),"PREDECESSOR_INCOMPLETE")
        receipt={"episode":ep,"revision":q.get("revision","R3"),"publication_state":"complete",
                 "published_on":datetime.now(ZoneInfo("Asia/Taipei")).date().isoformat(),"verified_at":now(),
                 "title":title,"source_sha256":digest,**delivery,
                 "source_key":key,"qa_record":f"episodes/{ep}_R3_Release_QA.json",
                 "master_dispatch_proof":"Four exact dedup records and native public proofs; no replay.",
                 "platforms":proof}
        # git push is non-force; a conflicting concurrent writer stops the job.
        save(receipt_path,receipt)
    fresh_rows=api.records(QUEUE)
    if new_drive:
        require(close_binding is not None,"DRIVE_CLOSE_BINDING_MISSING")
        fresh=[exact_drive_closure_row(fresh_rows,row,receipt,close_binding)]
    else:
        fresh=[r for r in fresh_rows if r.get("data",{}).get("episode")==ep]
    require(len(fresh)==1 and fresh[0]["key"]==row["key"],"QUEUE_CHANGED")
    status=fresh[0]["data"].get("status","")
    fresh_data=fresh[0]["data"]
    require(fresh_data.get("slug")==data.get("slug") and fresh_data.get("approval")=="approved"
            and all(fresh_data.get(k)=="verified" for k in FLAGS),"QUEUE_IDENTITY_OR_QA_CHANGED")
    if not is_closed(status):
        require(fresh_data.get("outputUrl")==data.get("outputUrl"),"QUEUE_DELIVERY_CHANGED")
        require(status in DISPATCHED and fresh[0]["data"].get("approval")=="approved" and all(fresh[0]["data"].get(k)=="verified" for k in FLAGS),"QUEUE_STATUS_CHANGED")
        patch=closure_patch_for_date(datetime.now(ZoneInfo("Asia/Taipei")).date())
        api.call("PATCH",f"/data-stores/{QUEUE}/data/"+row["key"],patch)
        back_rows=api.records(QUEUE)
        if new_drive:
            exact_drive_closure_row(back_rows,row,receipt,close_binding,patch)
        else:
            back=[r for r in back_rows if r.get("key")==row["key"]]
            require(len(back)==1 and all(back[0]["data"].get(k)==v for k,v in patch.items()),"QUEUE_CLOSE_READBACK_MISMATCH")
        status=patch["status"]
    state.update(stage="published",status="published_four_native_public_verified",approval="approved",
                 four_site_public_verified=True,qa_status="full_release_QA_pass",
                 publication_receipt=str(receipt_path),last_checked_utc=now(),
                 next_action="Do not republish; verify scheduled episode-only artifact cleanup.")
    state["make_queue"]["status"]=status
    save(state_path,state)
    print("NATIVE_PUBLIC_RECEIPT_AND_QUEUE_CLOSED",ep)

if __name__=="__main__":
    try: main()
    except (Blocked,KeyError,ValueError,TypeError,OSError,subprocess.SubprocessError) as e:
        print("PUBLIC_VERIFICATION_PENDING",str(e) if isinstance(e,Blocked) else type(e).__name__)
        raise SystemExit(1)
