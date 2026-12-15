#!/usr/bin/env python3
"""Revoke and trash one verified temporary Make delivery copy; never the private master."""
import argparse
import hashlib
import os
import urllib.parse
from pathlib import Path

from native_drive_stage import Drive, EP, ID, cleanup_match, identity, verify
from native_release_bridge import Blocked, read, require, save
from reconcile_native_publication import is_closed, make_handoff_path
from scheduled_drive_delivery import copy_spec, metadata, permission, revoke


def proof(stage, receipt, handoff, state):
    ep, sha, size = cleanup_match(stage, receipt)
    designated=make_handoff_path(ep)
    link_hash=handoff.get("delivery_url_sha256")
    import re
    require(receipt.get("delivery_transport")=="google_drive" and receipt.get("staging_proof")==str(designated)
            and isinstance(link_hash,str) and re.fullmatch(r"[a-f0-9]{64}",link_hash)
            and receipt.get("delivery_url_sha256")==link_hash
            and handoff.get("status")=="make_queue_ready_with_verified_download"
            and handoff.get("provider")=="google_drive"
            and (handoff.get("episode"),handoff.get("source_sha256"),handoff.get("bytes"),handoff.get("source_key"))
                ==(ep,sha,size,receipt.get("source_key"))
            and state.get("episode")==ep and state.get("stage")=="published"
            and state.get("four_site_public_verified") is True
            and state.get("publication_receipt")==f"published/{ep}.json"
            and isinstance(handoff.get("queue_key"),str) and bool(handoff["queue_key"])
            and state.get("make_queue",{}).get("key")==handoff["queue_key"]
            and is_closed(state.get("make_queue",{}).get("status")),
            "MAKE_DRIVE_CLEANUP_RECEIPT_OR_QUEUE_NOT_CLOSED")
    return ep,sha,size,link_hash


def validate_copy(d, cid, ep, sha, size, trashed):
    name,props=copy_spec(ep,sha)
    obj=metadata(d,cid)
    require(obj.get("id")==cid and obj.get("name")==name and obj.get("parents")==[d.folder]
            and obj.get("ownedByMe") is True and obj.get("trashed") is trashed
            and obj.get("size")==str(size) and obj.get("sha256Checksum")==sha
            and obj.get("mimeType")=="video/mp4" and obj.get("appProperties")==props,
            "EXACT_TEMPORARY_COPY_REQUIRED")
    return obj


def cleanup(d, stage, receipt, handoff, state):
    ep,sha,size,link_hash=proof(stage,receipt,handoff,state)
    src=d.find(identity(ep,sha)[0])
    require(isinstance(src,str) and ID.fullmatch(src),"PRIVATE_MASTER_UNAVAILABLE")
    verify(d.read(src),src,d.folder,ep,sha,size,False)
    name,_=copy_spec(ep,sha)
    query={"q":f"'{d.folder}' in parents and name = '{name}'",
           "fields":"nextPageToken,files(id,trashed)","spaces":"drive","pageSize":100}
    _, rows=d.call("/files",query=query)
    files=rows.get("files")
    require(isinstance(files,list) and len(files)==1 and not rows.get("nextPageToken"),
            "EXACT_TEMPORARY_COPY_MISSING_OR_AMBIGUOUS")
    cid=files[0].get("id")
    trashed=files[0].get("trashed")
    require(isinstance(cid,str) and ID.fullmatch(cid) and cid!=src and type(trashed) is bool,
            "COPY_IS_NOT_ISOLATED")
    obj=validate_copy(d,cid,ep,sha,size,trashed)
    q={"id":cid,"export":"download","confirm":"t"}
    if obj.get("resourceKey"):
        import re
        require(re.fullmatch(r"[A-Za-z0-9_-]+",obj["resourceKey"]),"INVALID_RESOURCE_KEY")
        q["resourcekey"]=obj["resourceKey"]
    url="https://drive.usercontent.google.com/download?"+urllib.parse.urlencode(q)
    require(hashlib.sha256(url.encode()).hexdigest()==link_hash,"TEMPORARY_LINK_IDENTITY_MISMATCH")
    if not trashed:
        revoke(d,ep,sha,size,cid)
        d.call("/files/"+cid,"PATCH",{"fields":"id,trashed"},{"trashed":True})
    require(validate_copy(d,cid,ep,sha,size,True).get("shared") is False,
            "TEMPORARY_COPY_TRASH_OR_ACCESS_NOT_VERIFIED")
    require(permission(d,cid) is None,"TEMPORARY_COPY_ACCESS_NOT_REVOKED")
    verify(d.read(src),src,d.folder,ep,sha,size,False)
    return {"episode":ep,"source_sha256":sha,"bytes":size,"delivery_url_sha256":link_hash,
            "cleanup_status":"temporary_copy_revoked_and_trashed","private_master_retained":True}


def fixture():
    ep="EP13"; sha="a"*64; size=160000; key=f"motionblueprintlab:{ep}:fixture"; qkey="fixture"
    stage={"episode":ep,"source_sha256":sha,"bytes":size,"schema":"motion-blueprint-lab-stage-v1","stage_state":"private_exact_verified"}
    def field(url, method, **more):
        return dict(url=url,verification_method=method,status="public_verified",verified_at="2026-12-16T02:01:30+08:00",**more)
    sites={"youtube":field("https://www.youtube.com/shorts/abcdefghijk","youtube_api",channel_id="UCJuf-bWezi0rsRGY1fIrsTw"),
           "facebook":field("https://www.facebook.com/reel/1234567890","facebook_graph_api",page_id="1440357612492904"),
           "instagram":field("https://www.instagram.com/reel/Foo","instagram_graph_api",account_id="17841422263657367"),
           "tiktok":field("https://www.tiktok.com/@motionblueprintlab/video/1234567890123456","tiktok_native_page",author="motionblueprintlab",private=False)}
    class FakeDrive:
        folder="folder_1234567"
        source="private_1234567"
        copy="delivery_1234567"
        def __init__(self): self.mutations=[]; self.is_trashed=False; self.grant=True; self.records=1; self.bad=False
        def find(self,name): return self.source
        def read(self,fid):
            name,props=identity(ep,sha) if fid==self.source else copy_spec(ep,sha)
            return dict(id=fid,name=name,appProperties=props,ownedByMe=True,parents=[self.folder],shared=fid==self.copy and self.grant,
                        size=str(size),sha256Checksum="b"*64 if fid==self.copy and self.bad else sha,mimeType="video/mp4",trashed=fid==self.copy and self.is_trashed)
        def call(self,path,method="GET",query=None,obj=None):
            if method=="DELETE":
                assert path==f"/files/{self.copy}/permissions/public"
                self.grant=False; self.mutations.append("revoke"); return {},{}
            if method=="PATCH":
                assert path=="/files/"+self.copy and obj=={"trashed":True} and not self.grant
                self.is_trashed=True; self.mutations.append("trash"); return {},{}
            if path=="/files": return {},{"files":[{"id":self.copy,"trashed":self.is_trashed}]*self.records}
            if path.endswith("/permissions"):
                return {},{"permissions":[{"role":"owner"}]+([{"id":"public","role":"reader","type":"anyone","allowFileDiscovery":False}] if self.grant else [])}
            assert path=="/files/"+self.copy
            return {},self.read(self.copy)
    digest=hashlib.sha256(b"https://drive.usercontent.google.com/download?id=delivery_1234567&export=download&confirm=t").hexdigest()
    receipt={"episode":ep,"source_sha256":sha,"source_key":key,"delivery_transport":"google_drive",
             "publication_state":"complete","staging_proof":str(make_handoff_path(ep)),
             "delivery_url_sha256":digest,"platforms":sites}
    handoff={"episode":ep,"status":"make_queue_ready_with_verified_download","source_sha256":sha,"bytes":size,"provider":"google_drive",
             "queue_key":qkey,"source_key":key,"delivery_url_sha256":digest}
    state={"episode":ep,"stage":"published","four_site_public_verified":True,"publication_receipt":f"published/{ep}.json",
           "make_queue":{"key":qkey,"status":"published_four_native_public_verified_2026-12-16"}}
    d=FakeDrive()
    for dd,rr,hh,ss in [
        (FakeDrive(),dict(receipt,platforms={k:v for k,v in sites.items() if k!="tiktok"}), handoff,state),
        (FakeDrive(),receipt,dict(handoff,delivery_url_sha256="0"*64),state),
        (FakeDrive(),receipt,handoff,dict(state,stage="publication_verification")),
        (FakeDrive(),dict(receipt,delivery_url_sha256="0"*64),dict(handoff,delivery_url_sha256="0"*64),state),
    ]:
        try: cleanup(dd,stage,rr,hh,ss)
        except (Blocked,ValueError): assert not dd.mutations
        else: raise AssertionError("unsafe cleanup")
    for mode in ("duplicate","wrong_sha"):
        dd=FakeDrive()
        dd.records=2 if mode=="duplicate" else 1
        dd.bad=mode=="wrong_sha"
        try: cleanup(dd,stage,receipt,handoff,state)
        except (Blocked,ValueError): assert not dd.mutations
        else: raise AssertionError("unsafe copy cleanup")
    assert cleanup(d,stage,receipt,handoff,state)["private_master_retained"] and d.mutations==["revoke","trash"]
    assert cleanup(d,stage,receipt,handoff,state)["private_master_retained"] and d.mutations==["revoke","trash"]
    print("GENERIC_DRIVE_TEMP_CLEANUP_SELF_TEST_PASS")


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args()
    if a.self_test: fixture(); return
    folder=os.environ.get("MBL_DRIVE_STAGE_FOLDER_ID","").strip()
    drive=None
    for published in sorted(Path("published").glob("EP*.json")):
        ep=published.stem
        if not EP.fullmatch(ep) or int(ep[2:])<13: continue
        receipt=read(published)
        if receipt.get("delivery_transport")!="google_drive": continue
        handoff=read(make_handoff_path(ep))
        base=Path("episodes")
        stage=read(base/f"{ep}_Drive_Staging.json")
        state=read(base/f"{ep}_Recovery_State.json")
        if state.get("stage")!="published":
            print("DRIVE_TEMP_CLEANUP_WAIT_QUEUE_CLOSED",ep); continue
        _,sha,size,digest=proof(stage,receipt,handoff,state)
        close=base/f"{ep}_Drive_Temporary_Cleanup.json"
        if close.is_file():
            require(read(close)=={"episode":ep,"source_sha256":sha,"bytes":size,"delivery_url_sha256":digest,
                "cleanup_status":"temporary_copy_revoked_and_trashed","private_master_retained":True},"CLEANUP_RECEIPT_IDENTITY_CHANGED")
            continue
        if drive is None: drive=Drive(folder)
        save(close,cleanup(drive,stage,receipt,handoff,state))
        print("DRIVE_TEMP_CLEANUP_VERIFIED",ep)


if __name__=="__main__":
    try: main()
    except (Blocked,ValueError,OSError,KeyError,TypeError) as exc:
        # No API request body, download link, credential, or object ID in logs.
        print("DRIVE_TEMP_CLEANUP_BLOCKED",type(exc).__name__)
        raise SystemExit(1)
