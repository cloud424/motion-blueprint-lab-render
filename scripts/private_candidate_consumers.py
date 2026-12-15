"""Read exact private Drive material and run native QA without a video artifact.

This module supplies the shared transport/evidence seal. It does not fetch a
public link, approve publication, attest rights, or submit to Make.
"""
import hashlib
import json
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from native_drive_stage import NoRedirect, SHA, check
from private_drive_candidate import (
    REPO, RESERVATION_FIELDS, RECEIPT_FIELDS, REF_FIELDS, RUN_FIELDS,
    identity, proof_fields,
)

AUX = {
    "technical_report": ("_R3_Technical_Source_QA.json", 2_000_000),
    "edit_manifest": ("_R3_Edit_Manifest_PENDING.json", 2_000_000),
    "captions_srt": ("_English_Subtitles.srt", 512_000),
    "captions_ass": ("_R3_MobileSafe_English_Captions.ass", 512_000),
}
SAFE_RENDER_EVENT = frozenset({"workflow_dispatch", "schedule", "workflow_run"})
WORKFLOW_PATH = re.compile(r"\.github/workflows/[A-Za-z0-9_-]+\.yml")


def _sha(content):
    return hashlib.sha256(content).hexdigest()


def _map_exact(record, expect, keys, failure):
    check(isinstance(record, dict) and record.keys() == keys and all(
        type(record[k]) is type(v) and record[k] == v for k,v in expect.items()), failure)


def _valid_output(path):
    path = Path(path)
    check(path.is_dir() and path.resolve() == path.absolute(), "DRIVE_QA_WORK_ROOT_INVALID")
    return path


def _github_json(url, token):
    u=urlsplit(url)
    check(u.scheme=="https" and u.netloc=="api.github.com" and not u.fragment,
          "DRIVE_QA_GITHUB_DESTINATION_INVALID")
    h={"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"}
    if token:
        check(isinstance(token,str) and "\r" not in token and "\n" not in token,"DRIVE_QA_GITHUB_TOKEN_INVALID")
        h["Authorization"]="Bearer "+token
    try:
        with build_opener(NoRedirect()).open(Request(url,headers=h,method="GET"),timeout=28) as r:
            raw=r.read(512_001)
    except HTTPError as e:
        raise ValueError("DRIVE_QA_GITHUB_HTTP_"+str(e.code)) from None
    except OSError:
        raise ValueError("DRIVE_QA_GITHUB_UNAVAILABLE") from None
    check(len(raw)<=512_000,"DRIVE_QA_GITHUB_RESPONSE_OVERSIZE")
    return json.loads(raw)


def pinned_github_render_run(receipt, workflow, *, token=None, read_json=_github_json):
    """Verify API attempt and workflow destination; the workflow policy is trusted
    configuration and is never read from the candidate manifest or receipt."""
    item=identity(receipt)
    check(isinstance(workflow,dict) and workflow.keys()=={"id","path"} and
          type(workflow["id"]) is int and workflow["id"]>0 and
          isinstance(workflow["path"],str) and WORKFLOW_PATH.fullmatch(workflow["path"]),
          "DRIVE_QA_WORKFLOW_PIN_INVALID")
    run,attempt=item["render_run_id"],item["run_attempt"]
    api=f"https://api.github.com/repos/{REPO}/actions/runs/{run}/attempts/{attempt}"
    q=read_json(api,token)
    check(isinstance(q,dict) and
          all(type(q.get(k)) is int and q[k]==v for k,v in
              (("id",run),("run_attempt",attempt),("workflow_id",workflow["id"]))) and
          q.get("path")==workflow["path"] and
          q.get("head_branch")=="main" and q.get("head_sha")==item["commit_sha"] and
          q.get("status")=="completed" and q.get("conclusion")=="success" and
          q.get("event") in SAFE_RENDER_EVENT and
          all(isinstance(q.get(k),dict) and q[k].get("full_name")==REPO
              for k in ("repository","head_repository")), "DRIVE_QA_GITHUB_RUN_NOT_TRUSTED")
    return {k:item[k] for k in ("commit_sha","render_run_id","run_attempt")} | {
        "repository":REPO,"ref":"refs/heads/main","event":q["event"],"status":"completed","conclusion":"success"}


def _sidecars(raw, expected, scope):
    check(isinstance(raw,dict) and raw.keys()==set(AUX) and isinstance(expected,dict)
          and expected.keys()==set(AUX),"DRIVE_QA_SIDECAR_SET_MISMATCH")
    for key,(_,cap) in AUX.items():
        check(isinstance(raw[key],bytes) and 0<len(raw[key])<=cap and
              isinstance(expected[key],str) and SHA.fullmatch(expected[key]) and
              _sha(raw[key])==expected[key], "DRIVE_QA_SIDECAR_BYTES_MISMATCH")
    tech=json.loads(raw["technical_report"])
    edit=json.loads(raw["edit_manifest"])
    check(isinstance(tech,dict) and isinstance(edit,dict) and
          tech.get("episode")==edit.get("episode")==scope["episode"] and
          tech.get("sha256")==scope["source_sha256"] and
          type(tech.get("bytes")) is int and tech["bytes"]==scope["bytes"] and
          tech.get("published") is False and
          expected["technical_report"]==scope["technical_report_sha256"],
          "DRIVE_QA_SIDECAR_CANDIDATE_MISMATCH")


def bind_for_consumer(drive,receipt, public_candidate, trusted_run, sidecar_loader, sidecar_hashes,
                      work_root, *, consumers):
    """Run existing raw-media verifiers only after independently pinning the exact
    Drive receipt, provider run, and producer sidecars. Caller owns substantive
    verifier functions and trusted sidecar hashes. Return sanitized proof only."""
    check(isinstance(receipt,dict) and receipt.keys()==RECEIPT_FIELDS,"DRIVE_QA_PRIVATE_RECEIPT_INVALID")
    reservation={k:receipt[k] for k in RESERVATION_FIELDS}
    expected=proof_fields(reservation)
    _map_exact(receipt,expected,RECEIPT_FIELDS,"DRIVE_QA_PRIVATE_RECEIPT_MISMATCH")
    _map_exact(public_candidate,expected,REF_FIELDS,"DRIVE_QA_PUBLIC_CANDIDATE_MISMATCH")
    _map_exact(trusted_run,{"repository":REPO,"ref":"refs/heads/main","status":"completed","conclusion":"success",
       **{k:expected[k] for k in ("commit_sha","render_run_id","run_attempt")}},RUN_FIELDS,"DRIVE_QA_GH_RUN_FIELDS_MISMATCH")
    check(trusted_run["event"] in SAFE_RENDER_EVENT,"DRIVE_QA_GH_EVENT_MISMATCH")
    check(isinstance(consumers,dict) and consumers.keys()=={"speech","pixel","motion"},
          "DRIVE_QA_CONSUMERS_MISSING")
    # Loader is an authenticated read-only provider that selects the private
    # objects. No file URLs, reusable OAuth values, or signed links travel in proofs.
    sidecars=sidecar_loader()
    _sidecars(sidecars,sidecar_hashes,expected)
    ep=expected["episode"]
    result={}
    with tempfile.TemporaryDirectory(prefix="private-qa-",dir=_valid_output(work_root)) as d:
        root=Path(d)
        for key,(suffix,_) in AUX.items():
            with (root/(ep+suffix)).open("xb") as f:
                f.write(sidecars[key])
        video=root/(ep+"_R3_Drive_PRIVATE_QA.mp4")
        materialized=drive.materialize_verified(reservation,video)
        _map_exact(materialized,receipt,RECEIPT_FIELDS,"DRIVE_QA_MATERIALIZED_RECEIPT_MISMATCH")
        def recheck():
            check(video.is_file() and not video.is_symlink() and video.stat().st_size==expected["bytes"],
                  "DRIVE_QA_LOCAL_MEDIA_SIZE_MISMATCH")
            with video.open("rb") as stream:
                check(hashlib.file_digest(stream,"sha256").hexdigest()==expected["source_sha256"],
                      "DRIVE_QA_LOCAL_MEDIA_HASH_MISMATCH")
            for key,(suffix,cap) in AUX.items():
                f=root/(ep+suffix)
                check(f.is_file() and not f.is_symlink() and 0<f.stat().st_size<=cap and
                      _sha(f.read_bytes())==sidecar_hashes[key],"DRIVE_QA_LOCAL_SIDECARS_MUTATED")
        for key, gate in (("speech","speech_machine_gate"),("pixel","caption_pixel_gate"),("motion","motion_signal_gate")):
            recheck()
            witness=consumers[key](root,ep,expected["source_sha256"])
            gate_value=witness.get(gate) if isinstance(witness,dict) else None
            check(gate_value=="pass" and witness.get("episode")==ep and
                  witness.get("candidate_sha256")==expected["source_sha256"] and
                  witness.get("release_approval")=="pending" and
                  "private_drive_candidate" not in witness,"DRIVE_QA_"+key.upper()+"_NOT_BOUND_PASS")
            result[key]={"technical_gate":gate_value,"private_drive_candidate":dict(expected),
                         "independent_witness_sha256":_sha(json.dumps(witness,sort_keys=True,
                           ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()),
                         "publication_allowed":False}
        recheck()
    return result
