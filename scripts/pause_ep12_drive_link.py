#!/usr/bin/env python3
"""Close the EP12 transfer link while TikTok is not connected. Never trash either file."""
import hashlib,os,re
import urllib.parse
from pathlib import Path
import ep12_drive_download_probe as d
from native_dispatch import DispatchApi,ROOT
from native_child_recovery import lock_present,execution,request,MASTER
from native_release_bridge import require,read
EP=d.EP
def run():
    if Path("published",EP+".json").exists():
        print("PUBLICATION_ALREADY_COMPLETE_USE_NORMAL_CLEANUP");return
    i=read(ROOT/f"{EP}_Drive_Dispatch.json")
    k=i.get("sourceKey")
    require(i.get("status")=="dispatch_attempt_recorded_native_verification_pending" and
        i.get("master_execution_id")=="f344e8c8caf346cd8648573318bfe0c2" and
        i.get("source_sha256")==d.SHA and i.get("bytes")==d.SIZE,"WRONG_OR_UNCERTAIN_MASTER")
    stage=read(ROOT/f"{EP}_Drive_Staging.json")
    require(stage.get("episode")==EP and stage.get("source_sha256")==d.SHA and stage.get("bytes")==d.SIZE
            and stage.get("stage_state")=="private_exact_verified","WRONG_MASTER_FILE")
    api=DispatchApi(os.environ.get("MBL_MAKE_API_TOKEN","").strip())
    p=api.dedup_presence(k)
    require(p=={"youtube":True,"facebook":True,"instagram":True,"tiktok":False} and not lock_present(api,"tiktok",k),"POSSIBLE_TIKTOK_FETCH_RETAIN_LINK")
    queue=api.fresh(EP,i["queue_key"])
    require(queue.get("status")=="dispatched_pending_public_verification" and
            hashlib.sha256(queue.get("outputUrl","").encode()).hexdigest()==i.get("delivery_url_sha256"),"QUEUE_MEDIA_OR_STATE_CHANGED")
    g=d.Drive(os.environ.get("MBL_DRIVE_STAGE_FOLDER_ID"))
    source=g.find(d.identity(EP,d.SHA)[0])
    d.verify(g.read(source),source,g.folder,EP,d.SHA,d.SIZE,False)
    fid=g.find(d.COPY)
    require(isinstance(fid,str) and d.ID.fullmatch(fid) and fid!=source and d.copy_identity(g,fid,d.meta(g,fid)),"WRONG_TEMP_COPY")
    u=urllib.parse.urlsplit(queue["outputUrl"])
    require(u.scheme=="https" and u.netloc=="drive.usercontent.google.com" and urllib.parse.parse_qs(u.query).get("id")==[fid],"NOT_CURRENT_TRANSFER_COPY")
    pid=d.perm(g,fid)
    if pid:
        require(not lock_present(api,"tiktok",k) and api.dedup_presence(k)==p,"NEW_TIKTOK_ACTIVITY_RETAIN_LINK")
        g.call("/files/"+fid+"/permissions/"+pid,"DELETE")
    require(d.perm(g,fid) is None and d.meta(g,fid).get("shared") is False,"LINK_REVOCATION_NOT_VERIFIED")
    d.verify(g.read(source),source,g.folder,EP,d.SHA,d.SIZE,False)
    print("EP12_ONLY_TEMP_LINK_PAUSED_PRIVATE_SOURCE_AND_COPY_RETAINED")
if __name__=="__main__":
    run()
