#!/usr/bin/env python3
"""User-authorized delivery relay of one approved master. Does not post to social."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import urllib.request
from native_release_bridge import exact_qa, native_stage, read
from native_drive_stage import Drive, API, NoRedirect, identity, verify, ID
from native_cloudinary_stage import stage, credentials

EP = "EP12"
SHA = "05ee558b27d65100e3a6dcc00969142a2ae6c1b79d7575ae9f3093621e0bc858"
SIZE = 20_509_229

def insist(ok, code):
    if not ok:
        raise ValueError(code)

def pin(digest, size, receipt):
    insist(digest == SHA and type(size) is int and size == SIZE, "AUTHORIZED_EP12_IDENTITY_CHANGED")
    insist(receipt == {"schema":"motion-blueprint-lab-stage-v1", "episode":EP,
                      "source_sha256":SHA, "bytes":SIZE, "stage_state":"private_exact_verified"},
           "MISSING_EXACT_PRIVATE_DRIVE_PROOF")

def copy_exact(drive, path):
    fid=drive.find(identity(EP,SHA)[0])
    insist(isinstance(fid,str) and ID.fullmatch(fid), "APPROVED_DRIVE_OBJECT_NOT_FOUND")
    verify(drive.read(fid),fid,drive.folder,EP,SHA,SIZE,False)
    request=urllib.request.Request(f"{API}/files/{fid}?alt=media",headers=drive.headers)
    h=hashlib.sha256()
    length=0
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=90) as r, path.open("xb") as f:
            while chunk:=r.read(min(1024*1024,SIZE-length+1)):
                length+=len(chunk)
                insist(length<=SIZE,"DRIVE_BINARY_LENGTH_EXCEEDED")
                f.write(chunk)
                h.update(chunk)
    except OSError:
        raise ValueError("EP12_PRIVATE_BINARY_READ_FAILED") from None
    insist(length==SIZE and h.hexdigest()==SHA,"DRIVE_EXACT_BYTES_CHANGED")
    verify(drive.read(fid),fid,drive.folder,EP,SHA,SIZE,False)

def main():
    root=Path("episodes")
    if Path("published",EP+".json").exists():
        print("EP12_RECEIPT_PRESENT_NO_RELAY")
        return
    q=read(root/f"{EP}_R3_Release_QA.json")
    state=read(root/f"{EP}_Recovery_State.json")
    digest,size,_=exact_qa(EP,state,q)
    pin(digest,size,read(root/f"{EP}_Drive_Staging.json"))
    review=root/f"{EP}_Editorial_Review.json"
    insist(hashlib.sha256(review.read_bytes()).hexdigest()==q["editorial_evidence"]["review_sha256"]
           and read(review)["candidate_sha256"]==digest,"EXACT_EDITORIAL_RECORD_CHANGED")
    prod=q["production"]
    for name, role in [("Caption_Pixel","caption_pixel_gate"),("Motion_Signal","motion_signal_gate")]:
        r=read(root/f"{EP}_{name}_QA.json")
        insist(r["candidate_sha256"]==digest and r["candidate_run_id"]==prod["final_render_run_id"]
               and r["candidate_artifact_id"]==prod["final_artifact_id"] and r[role]=="pass","EXACT_INDEPENDENT_EVIDENCE_CHANGED")
    credentials(os.environ)
    with tempfile.TemporaryDirectory(prefix="mbl-ep12-exact-") as t:
        path=Path(t)/"approved.mp4"
        copy_exact(Drive(os.environ.get("MBL_DRIVE_STAGE_FOLDER_ID")),path)
        url=stage(path,EP,SHA,SIZE)
    proof={"episode":EP,"source_sha256":SHA,"bytes":SIZE,
           "render_run_id":prod["final_render_run_id"],"artifact_id":prod["final_artifact_id"],
           "publication_allowed":False,"status":"cloudinary_exact_binary_verified",
           "cloudinary_url":url,"staging_transport":"verified_private_drive_temporary_delivery"}
    native_stage(EP,q,proof,SHA,SIZE)
    (root/f"{EP}_Native_Staging.json").write_text(json.dumps(proof,sort_keys=True,indent=2)+"\n")
    print("EP12_TEMPORARY_DELIVERY_EXACT_READBACK_OK_NO_POST")

def test():
    r={"schema":"motion-blueprint-lab-stage-v1","episode":EP,"source_sha256":SHA,
       "bytes":SIZE,"stage_state":"private_exact_verified"}
    pin(SHA,SIZE,r)
    for digest,size,receipt in [(SHA,0,r),("a"*64,SIZE,r),(SHA,SIZE,r|{"episode":"EP11"}),
                                (SHA,SIZE,r|{"stage_state":"pending"})]:
        try: pin(digest,size,receipt)
        except ValueError: continue
        raise AssertionError("non-authorized route accepted")
    print("EP12_DELIVERY_PIN_TEST_PASS")

if __name__=="__main__":
    try:
        if sys.argv[1:]==["--self-test"]:
            test()
        elif not sys.argv[1:]:
            main()
        else:
            raise ValueError("INVALID_ARGUMENTS")
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
