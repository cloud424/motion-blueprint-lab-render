#!/usr/bin/env python3
"""Send only the EP12 TikTok child, after a verified pre-lock skip and account correction."""
import hashlib,os,re,urllib.parse
from pathlib import Path
import ep12_drive_download_probe as d
from ep12_drive_to_make import approved,INTENT
from native_dispatch import ROOT,DispatchApi,persist,utcnow
from native_release_bridge import require,read,FLAGS
from native_child_recovery import CHILDREN,guard_contract,lock_present,execution,normalize,request
from publication_copy import build,fingerprint
TIKTOK=7024536
CHANNEL="6af702a562b70b94b019ed62"
ORIGINAL="87cb17e04ee84594b5146e8182d48eaf"
MASTER="f344e8c8caf346cd8648573318bfe0c2"
RETRY=ROOT/"EP12_Drive_TikTok_Makeup.json"

def check_delivery(intent,qdata):
    u=urllib.parse.urlsplit(qdata.get("outputUrl",""))
    p=urllib.parse.parse_qs(u.query,strict_parsing=True)
    require(u.scheme=="https" and u.netloc=="drive.usercontent.google.com" and u.path=="/download"
        and not u.fragment and set(p)<={"id","export","confirm","resourcekey"} and len(p.get("id",[]))==1
        and d.ID.fullmatch(p["id"][0]) and p.get("export")==["download"] and p.get("confirm")==["t"]
        and hashlib.sha256(qdata["outputUrl"].encode()).hexdigest()==intent.get("delivery_url_sha256"),"DELIVERY_PROOF_MISMATCH")
    return qdata["outputUrl"],p["id"][0]

def run():
    if RETRY.exists() or Path("published",d.EP+".json").exists():
        print("TIKTOK_ALREADY_ATTEMPTED_NO_REPLAY");return
    require(CHILDREN["tiktok"]==TIKTOK,"WRONG_SITE")
    i=read(INTENT);q=read(ROOT/"EP12_R3_Release_QA.json");state=read(ROOT/"EP12_Recovery_State.json")
    sha,n,key=approved(d.EP,state,q)
    require(i.get("master_execution_id")==MASTER and i.get("sourceKey")==key and i.get("source_sha256")==sha
        and i.get("bytes")==n and i.get("transport")=="private_drive_unlisted_exact_copy","WRONG_EXISTING_DISPATCH")
    api=DispatchApi(os.environ.get("MBL_MAKE_API_TOKEN","").strip())
    require(api.check()[7091723] is False and guard_contract(api)==i["attempt_lock_contract"],"ACTIVE_CLOCK_OR_LOCK_CONTRACT_MISMATCH")
    def clean():
        require(api.dedup_presence(key)=={"youtube":True,"facebook":True,"instagram":True,"tiktok":False}
                and not lock_present(api,"tiktok",key),"ALREADY_ATTEMPTED_OR_OTHER_SITE_CHANGED")
    clean()
    master,mstatus,outputs,err=normalize(execution(api,7035615,MASTER))
    child,cstatus,coutputs,cerr=normalize(execution(api,TIKTOK,ORIGINAL))
    require(mstatus in {"1","success"} and not err and isinstance(outputs,dict) and outputs.get("episode")=="EP12"
            and outputs.get("tiktokExecutionId")==ORIGINAL and outputs.get("status")=="dispatch-accepted-not-public-verified","MASTER_LOG_MISMATCH")
    require(cstatus in {"1","success"} and not coutputs and not cerr,
            "ORIGINAL_TIKTOK_OUTCOME_CHANGED_OR_UNCERTAIN")
    # Separate authenticated Make inspection for this immutable original child:
    # 1, 2, 3, 7 each ran once, 8 (lock) and 4 (publishing) never ran.
    qdata=api.fresh(d.EP,i["queue_key"])
    require(qdata.get("status")=="dispatched_pending_public_verification" and
        qdata.get("approval")=="approved" and all(qdata.get(k)=="verified" for k in FLAGS),"QUEUE_NOT_ELIGIBLE")
    url,copy=check_delivery(i,qdata)
    require(outputs.get("videoUrl")==url,"MASTER_MEDIA_CHANGED")
    title,desc,credit=build(d.EP,q)
    desc+="\n\nEnglish narration is synthetic. The engineering diagrams are original."
    require(fingerprint(title,desc,credit)==i.get("publication_copy_sha256"),"PUBLICATION_COPY_CHANGED")
    drive=d.Drive(os.environ.get("MBL_DRIVE_STAGE_FOLDER_ID"))
    source=drive.find(d.identity(d.EP,sha)[0])
    d.verify(drive.read(source),source,drive.folder,d.EP,sha,n,False)
    require(copy!=source and d.copy_identity(drive,copy,d.meta(drive,copy)),"COPY_SCOPE_MISMATCH")
    touched=False
    try:
        if d.perm(drive,copy) is None:
            drive.call("/files/"+copy+"/permissions","POST",{"fields":"id,type,role,allowFileDiscovery"},
                    {"type":"anyone","role":"reader","allowFileDiscovery":False})
        require(d.perm(drive,copy) and d.meta(drive,copy).get("shared") is True,"COPY_PERMISSION_MISMATCH")
        d.download(url)
        clean()
        require(guard_contract(api)==i["attempt_lock_contract"] and api.fresh(d.EP,i["queue_key"])==qdata,"QUEUE_OR_GUARD_CHANGED")
        marker={"episode":d.EP,"site":"tiktok","source_key":key,"source_sha256":sha,"bytes":n,
                "previous_execution":ORIGINAL,"buffer_channel_id":CHANNEL,
                "delivery_url_sha256":i["delivery_url_sha256"],"status":"attempt_started_do_not_replay",
                "attempted_utc":utcnow()}
        persist(RETRY,marker)
        touched=True
        result=request(api,"POST",f"/scenarios/{TIKTOK}/run",{"responsive":False,"data":{
                     "videoUrl":url,"videoTitle":title,"videoDescription":desc,"sourceKey":key,"sourceUrl":credit,
                     **{k:"verified" for k in FLAGS}}})
        eid=result.get("executionId")
        require(isinstance(eid,str) and re.fullmatch(r"[a-f0-9]{32}",eid),"TIKTOK_ATTEMPT_UNKNOWN_NO_REPLAY")
        persist(RETRY,marker|{"status":"make_accepted_not_public","execution_id":eid})
        print("EP12_TIKTOK_ONLY_ACCEPTED_NOT_PUBLIC",eid)
    finally:
        if not touched and d.copy_identity(drive,copy,d.meta(drive,copy)):
            p=d.perm(drive,copy)
            if p:
                drive.call("/files/"+copy+"/permissions/"+p,"DELETE")
            require(d.perm(drive,copy) is None,"REVOCATION_NOT_VERIFIED")
if __name__=="__main__":
    run()
