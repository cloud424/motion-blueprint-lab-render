"""Read one immutable private provider-search ZIP into the fallback planner.

The index and run/artifact metadata must come from an authenticated GitHub
read-only client, never from the proposed episode, the artifact itself, or an
untrusted workflow. This module does not download, dispatch, publish, enable a
schedule, or manufacture negative receipts. No configured trust = no evidence.
"""
from dataclasses import dataclass
import hashlib
import io
import re
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

REPOSITORY = "cloud424/motion-blueprint-lab-render"
ARTIFACT_NAME = "verified-provider-search-receipt"
ENTRY = "provider_search_receipt.json"
SHA = re.compile(r"[a-f0-9]{64}")
OID = re.compile(r"[a-f0-9]{40}")
WORKFLOW = re.compile(r"\.github/workflows/[a-z0-9_-]+\.ya?ml")
BODY_LIMIT = 262144


@dataclass(frozen=True)
class Trust:
    workflow_id: int
    workflow_path: str
    reviewed_main_sha: str


def _valid_id(n):
    return type(n) is int and n > 0


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def verified_receipt_reader(trust, lookup, download):
    """Return callback(run_id, expected_receipt_sha256) -> bytes or None.

    lookup uses the AUTHENTICATED first-party run and in-run artifact listing.
    Pass in the pinned reviewed whole commit rather than a moving ref.
    download uses the authenticated GitHub artifact ID and returns raw ZIP bytes;
    it may not consume a caller- or record-authored URL.
    """
    def read(run_id, digest):
        if (not isinstance(trust, Trust)
                or not _valid_id(trust.workflow_id)
                or not WORKFLOW.fullmatch(trust.workflow_path)
                or not OID.fullmatch(trust.reviewed_main_sha)
                or not _valid_id(run_id)
                or not isinstance(digest,str) or not SHA.fullmatch(digest)):
            return None
        try:
            run, artifacts = lookup(run_id)
            if (run.get("id") != run_id or run.get("workflow_id") != trust.workflow_id
                    or run.get("path") != trust.workflow_path
                    or run.get("head_sha") != trust.reviewed_main_sha
                    or run.get("head_branch") != "main" or run.get("event") != "schedule"
                    or run.get("status") != "completed" or run.get("conclusion") != "success"
                    or run.get("repository",{}).get("full_name") != REPOSITORY
                    or run.get("head_repository",{}).get("full_name") != REPOSITORY
                    or len(artifacts) > 60):
                return None
            entries = [a for a in artifacts if a.get("name") == ARTIFACT_NAME]
            if len(entries) != 1:
                return None
            artifact = entries[0]
            aid, n = artifact.get("id"), artifact.get("size_in_bytes")
            if (not _valid_id(aid) or not _valid_id(n) or n > 2*BODY_LIMIT
                    or artifact.get("expired") is not False
                    or artifact.get("workflow_run",{}).get("id") != run_id):
                return None
            pinned = artifact.get("digest")
            if (not isinstance(pinned,str) or not pinned.startswith("sha256:")
                    or not SHA.fullmatch(pinned[7:])):
                return None
            raw = download(aid)
            if type(raw) is not bytes or len(raw) != n or _sha(raw) != pinned[7:]:
                return None
            with ZipFile(io.BytesIO(raw)) as z:
                meta = z.infolist()
                if len(meta) != 1:
                    return None
                m = meta[0]
                if (m.filename != ENTRY or m.orig_filename != ENTRY
                        or m.flag_bits & 1 or m.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
                        or not 1 <= m.file_size <= BODY_LIMIT
                        or (m.external_attr >> 16) & 0o170000 not in {0, 0o100000}):
                    return None
                with z.open(m) as f:
                    data = f.read(BODY_LIMIT+1)
                    if len(data) != m.file_size or _sha(data) != digest:
                        return None
                return data
        except (AttributeError, TypeError, ValueError, OSError, RuntimeError, BadZipFile):
            # Calls are read-only. A missing/unverified receipt is not evidence
            # that sources are unavailable, even when the job was green.
            return None
    return read


if __name__ == "__main__":
    from copy import deepcopy
    from zipfile import ZipInfo

    p = ".github/workflows/reviewed_provider_receipt.yml"
    t = Trust(29, p, "1234567890"*4)
    def pack(name, body, extras=None):
        b = io.BytesIO()
        with ZipFile(b, "w", ZIP_DEFLATED) as f:
            f.writestr(name,body)
            if extras:
                f.writestr(*extras)
        return b.getvalue()
    data = b'{"schema":"mbl.provider_search_receipt.v1","episode":"EP13"}'
    archive = pack(ENTRY,data)
    run = dict(id=81,workflow_id=29,path=p,head_sha=t.reviewed_main_sha,
               head_branch="main",event="schedule",status="completed",conclusion="success",
               repository={"full_name":REPOSITORY},head_repository={"full_name":REPOSITORY})
    def item(blob):
        return dict(id=33,name=ARTIFACT_NAME,size_in_bytes=len(blob),digest="sha256:"+_sha(blob),
                    expired=False,workflow_run={"id":81})
    a = item(archive)
    calls = []
    def check(r=run, items=None, raw=archive, digest=_sha(data), want=None, selected=t):
        items = [a] if items is None else items
        calls.clear()
        def download(id):
            calls.append(id)
            return raw
        reader = verified_receipt_reader(selected,lambda _: (r,items), download)
        assert reader(81,digest) == want
        return calls[:]
    assert check(want=data) == [33]
    for changes in [dict(head_branch="pr"),dict(head_sha="9"*40),dict(workflow_id=30),
                    dict(event="pull_request"),dict(path=".github/workflows/other.yml"),
                    dict(status="queued"),dict(conclusion="failure"),
                    dict(head_repository={"full_name":"some/fork"})]:
        assert check(r={**run,**changes}) == []
    assert check(items=[a,a]) == []
    assert check(items=[{**a,"workflow_run":{"id":888}}]) == []
    assert check(items=[{**a,"expired":True}]) == []
    assert check(items=[{**a,"digest":None}]) == []
    assert check(selected=None) == []
    assert check(raw=archive+b"\n") == [33]
    assert check(digest="0"*64) == [33]
    for b in [pack("../"+ENTRY,data),pack(ENTRY,data,("alternate.json",data)),
              pack(ENTRY,b"x"*(BODY_LIMIT+1)),b"not a ZIP"]:
        assert check(items=[item(b)],raw=b) == [33]
    symlink=ZipInfo(ENTRY)
    symlink.create_system=3
    symlink.external_attr=0o120777<<16
    b=pack(symlink,data)
    assert check(items=[item(b)],raw=b) == [33]
    print("VERIFIED_PROVIDER_ARTIFACT_SELFTEST_PASS")
