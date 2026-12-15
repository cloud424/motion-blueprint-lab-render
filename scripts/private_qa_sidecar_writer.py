"""Seal producer-written QA sidecars in the app-owned private Drive folder.

No release, permission or deletion operations. A per-attempt durable reservation
must be persisted by the trusted producer before calling this module. Unknown
writes are resolved by reserved ID only, never replayed under another ID.
"""
import hashlib
import json
import re
import secrets

from native_drive_stage import ID, SHA, UPLOAD, check, binary_sha256
from private_candidate_consumers import AUX, _sidecars
from private_drive_candidate import RECEIPT_FIELDS, RESERVATION_FIELDS, proof_fields
from private_qa_sidecars import FIELDS, MIME, SCHEMA, read_private_sidecars

RESERVATION_SCHEMA = "mbl-private-qa-sidecars-reservation-v1"
RESERVATION_KEYS = {"schema", "candidate_ref", "producer_sha256", "entries"}


def _burned_names(receipt):
    return {key:receipt["episode"] + "_" + receipt["candidate_ref"] + suffix
            for key,(suffix,_) in AUX.items()}


def _check_scope(drive, receipt, record, approved_producer_pins):
    check(isinstance(receipt,dict) and receipt.keys()==RECEIPT_FIELDS,"QA_WRITE_RECEIPT_SCHEMA")
    public=proof_fields({key:receipt[key] for key in RESERVATION_FIELDS})
    check(all(type(receipt[key]) is type(value) and receipt[key]==value for key,value in public.items()),
          "QA_WRITE_RECEIPT_SCOPE")
    check(isinstance(approved_producer_pins,dict) and approved_producer_pins.keys()==AUX.keys() and
          all(type(digest) is str and SHA.fullmatch(digest) for digest in approved_producer_pins.values())
          and approved_producer_pins["technical_report"]==public["technical_report_sha256"],
          "QA_WRITE_TRUSTED_PINS")
    check(isinstance(record,dict) and record.keys()==RESERVATION_KEYS and
          record["schema"]==RESERVATION_SCHEMA and record["candidate_ref"]==public["candidate_ref"] and
          record["producer_sha256"]==approved_producer_pins and
          isinstance(record["entries"],dict) and record["entries"].keys()==AUX.keys(),"QA_WRITE_RESERVED_SCOPE")
    ids={drive.folder,receipt["file_id"]}
    for k,row in record["entries"].items():
        check(isinstance(row,dict) and row.keys()=={"id","bytes"} and
              isinstance(row["id"],str) and ID.fullmatch(row["id"]) and row["id"] not in ids and
              type(row["bytes"]) is int and 0<row["bytes"]<=AUX[k][1],"QA_WRITE_RESERVED_ITEM")
        ids.add(row["id"])
    return public


def _meta(drive,key,name,ref,entry):
    return {"id":entry["id"],"name":name,"parents":[drive.folder],"mimeType":MIME[key],
            "appProperties":{"mblProfile":SCHEMA,"mblCandidateRef":ref,"mblRole":key}}


def _match_meta(record, meta, size, digest):
    check(isinstance(record,dict) and all(record.get(k)==v for k,v in meta.items()) and
          record.get("ownedByMe") is True and record.get("shared") is False and
          record.get("trashed") is False and "driveId" not in record and record.get("size")==str(size)
          and record.get("sha256Checksum")==digest and isinstance(record.get("version"),str)
          and re.fullmatch(r"[1-9][0-9]{0,39}",record["version"]), "QA_WRITE_METADATA_MISMATCH")


def _get(drive, fid):
    try:
        return drive.call("/files/"+fid,query={"fields":FIELDS})[1]
    except ValueError as err:
        if str(err)=="DRIVE_HTTP_404":
            return None
        raise


def _multipart(meta, data):
    for _ in range(5):
        boundary="mbl_"+secrets.token_hex(24)
        key=boundary.encode("ascii")
        if key not in data:
            break
    else:
        raise ValueError("QA_WRITE_MULTIPART_BOUNDARY_COLLISION")
    tag=b"--"+key
    start=(tag+b"\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"+
           json.dumps(meta,ensure_ascii=True,separators=(",",":")).encode("ascii"))
    body=(start+b"\r\n"+tag+b"\r\nContent-Type: "+meta["mimeType"].encode("ascii")+
          b"\r\n\r\n"+data+b"\r\n"+tag+b"--\r\n")
    return body,"multipart/related; boundary="+boundary


def upload_reserved_private_sidecars(drive,receipt,reservation,payloads, *,
                                     trusted_producer_pins,reader=binary_sha256):
    expect=_check_scope(drive,receipt,reservation,trusted_producer_pins)
    _sidecars(payloads,trusted_producer_pins,expect)
    items=reservation["entries"]
    check(all(len(payloads[k])==items[k]["bytes"] for k in AUX),"QA_WRITE_LOCAL_SIZE_MISMATCH")
    # Require existing byte-verified video plus the correct reservation before
    # writing any auxiliary file. The typed drive object verifies folder + owner.
    video_r={key:receipt[key] for key in RESERVATION_FIELDS}
    check(drive.verify_reserved(video_r)==receipt,"QA_WRITE_VIDEO_NOT_VERIFIED")
    names=_burned_names(receipt)
    metas={k:_meta(drive,k,names[k],expect["candidate_ref"],items[k]) for k in AUX}
    missing=[]
    for k,meta in metas.items():
        fid=meta["id"]; found=drive.find(names[k]); old=_get(drive,fid)
        check(found is None or found==fid,"QA_WRITE_NAME_CONFLICT")
        if old is None:
            check(found is None,"QA_WRITE_INDEX_UNCERTAIN")
            missing.append(k)
        else:
            _match_meta(old,meta,items[k]["bytes"],trusted_producer_pins[k])
    for k in missing:
        meta=metas[k];fid=meta["id"]
        raw,ctype=_multipart(meta,payloads[k])
        try:
            _, created=drive.request(UPLOAD+"/files?uploadType=multipart&fields=id","POST",raw,
                         drive.headers|{"Content-Type":ctype,"Content-Length":str(len(raw))})
        except ValueError as e:
            if str(e) not in {"DRIVE_RESPONSE_UNAVAILABLE","DRIVE_HTTP_409"}:
                raise
            current=_get(drive,fid)
            check(current is not None,"QA_WRITE_COMMIT_UNCONFIRMED_RETAIN_RESERVATION")
        else:
            check(isinstance(created,dict) and created.get("id")==fid,"QA_WRITE_PROVIDER_RETURNED_WRONG_ID")
            current=_get(drive,fid)
        _match_meta(current,meta,items[k]["bytes"],trusted_producer_pins[k])
    # Do not trust HTTP acceptance or the returned checksum. Use the same
    # independent byte reader as downstream and verify stable versions.
    result=read_private_sidecars(drive,receipt,items,pinned_hashes=trusted_producer_pins,reader=reader)
    check(result==payloads,"QA_WRITE_EXACT_READBACK_FAILED")
    check(all(drive.find(names[k])==items[k]["id"] for k in AUX),"QA_WRITE_FINAL_NAME_INDEX_NOT_CONFIRMED")
    check(drive.verify_reserved(video_r)==receipt,"QA_WRITE_VIDEO_CHANGED_DURING_SIDE_CAR_SEAL")
    return {"scope":"private_verified_sidecars","candidate_ref":expect["candidate_ref"],
            "sidecar_roles":sorted(AUX),"publication_allowed":False}
