#!/usr/bin/env python3
"""User-authorized delivery relay of one approved master. Does not post to social."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import re
import urllib.error
import urllib.request
from native_release_bridge import exact_qa, native_stage, read
from native_drive_stage import Drive, API, NoRedirect, identity, verify, ID
from native_cloudinary_stage import stage, credentials, API as CD_API, OPENER as CD_OPENER, provider as cd_provider

EP = "EP12"
SHA = "05ee558b27d65100e3a6dcc00969142a2ae6c1b79d7575ae9f3093621e0bc858"
SIZE = 20_509_229

def insist(ok, code):
    if not ok:
        raise ValueError(code)

def sign_fields(fields, secret):
    canonical="&".join(f"{k}={v}" for k,v in sorted(fields.items()))
    return hashlib.sha256((canonical+secret).encode()).hexdigest()

def signed_adapter(url, authorization, data=None, content_type=None, *, absent_ok=False):
    if data is None:
        return cd_provider(url,authorization,absent_ok=absent_ok)
    insist(url==CD_API+"/video/upload" and isinstance(data,bytes),"RELAY_UPLOAD_SCOPE_MISMATCH")
    parsed=re.fullmatch(r"multipart/form-data; boundary=([a-f0-9]{48})",content_type or "")
    insist(parsed is not None,"RELAY_UPLOAD_BAD_BOUNDARY")
    boundary=parsed[1]
    marker=f"--{boundary}\r\n".encode()
    lead=data.split(b'name="file"; filename="candidate.mp4"',1)[0]
    fields=dict((k.decode(),v.decode()) for k,v in re.findall(rb'name="([a-z_]+)"\r\n\r\n([^\r\n]+)',lead))
    expected={"public_id":"motionblueprintlab/EP12_R3_05ee558b27d65100_FINAL","overwrite":"false","type":"upload"}
    dynamic=expected|{"asset_folder":"motionblueprintlab","use_asset_folder_as_public_id_prefix":"false"}
    insist(fields in (expected,dynamic),"RELAY_UPLOAD_SIGNING_FIELDS_MISMATCH")
    signed=fields|{"timestamp":str(int(time.time()))}
    signature=sign_fields(signed,os.environ["MBL_CLOUDINARY_API_SECRET"].strip())
    extra={"timestamp":signed["timestamp"],"api_key":os.environ["MBL_CLOUDINARY_API_KEY"].strip(),"signature":signature}
    added=b"".join(marker+f'Content-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k,v in extra.items())
    req=urllib.request.Request(url,data=added+data,headers={"Content-Type":content_type,"Accept":"application/json"})
    try:
        with CD_OPENER.open(req,timeout=90) as resp:
            result=json.loads(resp.read(1024*1024+1))
            insist(isinstance(result,dict) and "error" not in result,"CLOUDINARY_SIGNED_UPLOAD_BAD_RECEIPT")
            return result
    except urllib.error.HTTPError as exc:
        # Never expose provider bodies that can echo secrets or upload signatures.
        # Classify provider text without logging bodies, values, URLs or tokens.
        try:
            msg=str(json.loads(exc.read(8192)).get("error",{}).get("message","")).lower()
        except (ValueError,AttributeError,OSError):
            msg=""
        categories=(("ACCOUNT_DISABLED",("disabled","suspended")),("LIMIT_OR_QUOTA",("quota","limit","credit","allowance")),("UPLOAD_NOT_ALLOWED",("not allowed","not enabled","denied","permission","forbidden")),("CREDENTIAL_OR_SIGNATURE",("signature","api key","credential","authentication")),("UPLOAD_PRESET",("preset",)),("INVALID_FOLDER",("folder",)))
        category=next((label for label,words in categories if any(w in msg for w in words)),"UNCLASSIFIED")
        flags={
            "video": ("video upload","upload video","uploading videos","video files"),
            "media_policy": ("file type","resource type","extension","format","mime"),
            "account": ("this account","your account","product environment","cloud name"),
            "free_plan": ("free plan","plan does not","your plan"),
            "proxy": ("ip address","origin","security policy","firewall"),
            "asset_path": ("public id","public_id","asset folder","asset_folder"),
            "delivery": ("delivery type","upload type","authenticated"),
            "button": ("settings","setting","console","dashboard"),
            "unsigned": ("unsigned","signed upload"),
            "upload_disabled": ("uploads are disabled","uploading is disabled","upload is not allowed","uploads not allowed"),
            "not_activated": ("not activated","not verified","email verification","email address"),
            "inactive": ("inactive","enabled by","enable video"),
            "api_limit": ("upload limit","access denied","invalid request"),
        }
        detail=",".join(k for k,words in flags.items() if any(w in msg for w in words)) or "none"
        raise ValueError(f"CLOUDINARY_SIGNED_UPLOAD_HTTP_{exc.code}_{category} DETAIL_FLAGS={detail} NO_BLIND_RETRY") from None
    except OSError:
        raise ValueError("CLOUDINARY_SIGNED_UPLOAD_UNKNOWN_RECHECK_BEFORE_RETRY") from None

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
        url=stage(path,EP,SHA,SIZE,api=signed_adapter)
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
    assert sign_fields({"b":"2","a":"1"},"s")==hashlib.sha256(b"a=1&b=2s").hexdigest()
    print("EP12_DELIVERY_PIN_AND_SIGNATURE_TEST_PASS")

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
