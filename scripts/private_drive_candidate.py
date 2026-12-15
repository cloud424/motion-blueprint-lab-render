"""Rehearsal implementation: pre-approval Drive candidate, not a release ticket.

The Drive IDs belong only in the private reservation and receipt. Application
callers must provide the successful run and trusted expectation from the
workflow API, not values copied unverified from a report. No self-adoption of an
unknown filename, no link sharing, no Make calls.
"""
import hashlib
import json
import os
import tempfile
import re
import urllib.parse
from pathlib import Path

from native_drive_stage import Drive, EP, ID, SHA, UPLOAD, binary_sha256, check

SCHEMA = "mbl-private-drive-candidate-v1"
FOLDER = "Motion Blueprint Lab｜私有審稿"
REPO = "cloud424/motion-blueprint-lab-render"
SIZE_LIMIT = 256 * 1024 * 1024
COMMIT = re.compile("[0-9a-f]{40}")
IDENTITY_FIELDS = frozenset(("episode", "render_run_id", "run_attempt", "commit_sha",
                             "source_sha256", "bytes", "technical_report_sha256"))
REF_FIELDS = IDENTITY_FIELDS | {"schema", "candidate_ref", "publication_allowed"}
RESERVATION_FIELDS = IDENTITY_FIELDS | {"schema", "file_id"}
RECEIPT_FIELDS = REF_FIELDS | {"file_id"}
RUN_FIELDS = frozenset(("repository", "ref", "event", "status", "conclusion",
                        "render_run_id", "run_attempt", "commit_sha"))


def match(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def identity(source):
    check(isinstance(source, dict) and IDENTITY_FIELDS <= source.keys(), "CANDIDATE_IDENTITY_INCOMPLETE")
    x = {k: source[k] for k in IDENTITY_FIELDS}
    check(match(EP, x["episode"]) and match(COMMIT, x["commit_sha"])
          and match(SHA, x["source_sha256"]) and match(SHA, x["technical_report_sha256"])
          and all(type(x[k]) is int and x[k] > 0 for k in ("render_run_id", "run_attempt", "bytes"))
          and x["bytes"] <= SIZE_LIMIT, "CANDIDATE_IDENTITY_INVALID")
    return x


def proof_fields(reservation):
    check(isinstance(reservation, dict) and reservation.keys() == RESERVATION_FIELDS
          and reservation.get("schema") == SCHEMA and match(ID, reservation.get("file_id")),
          "CANDIDATE_RESERVATION_INVALID")
    x = identity(reservation)
    ref = hashlib.sha256(canonical(reservation)).hexdigest()
    return x | {"schema": SCHEMA, "candidate_ref": ref, "publication_allowed": False}


def bind_verified(technical, state, release, pixel, motion, trusted_run):
    """Check identity only; the caller must still execute substantive QA gates."""
    check(isinstance(state, dict) and state.keys() == RECEIPT_FIELDS, "CANDIDATE_PRIVATE_RECEIPT_INVALID")
    expected = proof_fields({k: state[k] for k in RESERVATION_FIELDS})
    check(all(type(state[k]) is type(v) and state[k] == v for k, v in expected.items()),
          "CANDIDATE_PRIVATE_RECEIPT_MISMATCH")
    check(isinstance(technical, bytes) and
          hashlib.sha256(technical).hexdigest() == expected["technical_report_sha256"],
          "CANDIDATE_TECH_REPORT_HASH_MISMATCH")
    def no_duplicates(pairs):
        result = {}
        for key, value in pairs:
            check(key not in result, "CANDIDATE_AMBIGUOUS_TECH_REPORT")
            result[key] = value
        return result
    try:
        t = json.loads(technical, object_pairs_hook=no_duplicates)
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError("CANDIDATE_TECH_REPORT_INVALID") from None
    check(isinstance(t, dict) and t.get("episode") == expected["episode"]
          and t.get("sha256") == expected["source_sha256"]
          and type(t.get("bytes")) is int and t["bytes"] == expected["bytes"]
          and t.get("published") is False, "CANDIDATE_TECH_REPORT_MISMATCH")
    check(isinstance(trusted_run, dict) and trusted_run.keys() == RUN_FIELDS
          and trusted_run["repository"] == REPO and trusted_run["ref"] == "refs/heads/main"
          and trusted_run["event"] in {"workflow_dispatch", "schedule", "workflow_run"}
          and trusted_run["status"] == "completed" and trusted_run["conclusion"] == "success"
          and all(type(trusted_run[k]) is type(expected[k]) and trusted_run[k] == expected[k]
                  for k in ("commit_sha", "render_run_id", "run_attempt")), "CANDIDATE_RUN_NOT_TRUSTED")
    for label, whole_record in (("RELEASE", release), ("PIXEL", pixel), ("MOTION", motion)):
        q = whole_record.get("private_drive_candidate") if isinstance(whole_record, dict) else None
        check(isinstance(q, dict) and q.keys() == REF_FIELDS
              and all(type(q[k]) is type(v) and q[k] == v for k,v in expected.items()),
              "CANDIDATE_" + label + "_MISMATCH")
    return expected


class CandidateDrive(Drive):
    def __init__(self, folder, **kwargs):
        super().__init__(folder, folder_name=FOLDER, **kwargs)

    def _verify(self, record, reservation):
        f = reservation["file_id"]
        pub = proof_fields(reservation)
        name, props = self._name_props(pub)
        check(record.get("id") == f and record.get("name") == name
              and record.get("parents") == [self.folder] and record.get("mimeType") == "video/mp4"
              and record.get("sha256Checksum") == pub["source_sha256"] and record.get("size") == str(pub["bytes"])
              and record.get("appProperties") == props and record.get("shared") is False
              and record.get("trashed") is False, "CANDIDATE_DRIVE_METADATA_MISMATCH")
        return pub

    @staticmethod
    def _name_props(pub):
        ep, ref = pub["episode"], pub["candidate_ref"]
        return f"{ep}_PrivateQA_{ref}.mp4", {
            "mblProfile":SCHEMA, "mblEpisode":ep, "mblCandidateRef":ref, "mblSHA256":pub["source_sha256"]}

    def verify_reserved(self, reservation):
        pub = proof_fields(reservation)
        file_id = reservation["file_id"]
        self._verify(self.read(file_id), reservation)
        check(self.binary_reader(file_id, self.headers, pub["bytes"]) == pub["source_sha256"],
              "CANDIDATE_DRIVE_BYTES_MISMATCH")
        self._verify(self.read(file_id), reservation)
        return pub | {"file_id": file_id}

    def materialize_verified(self, reservation, destination, *, stream_reader=binary_sha256):
        """Read exact bytes for QA, never leave a partial or overwrite the target."""
        pub = proof_fields(reservation)
        fid = reservation["file_id"]
        path = Path(destination)
        self._verify(self.read(fid), reservation)
        fd, pending = tempfile.mkstemp(prefix=".mbl-candidate-", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as sink:
                read_digest = stream_reader(fid, self.headers, pub["bytes"], sink=sink)
                sink.flush()
                os.fsync(sink.fileno())
            check(Path(pending).stat().st_size == pub["bytes"], "CANDIDATE_READBACK_SIZE_MISMATCH")
            with open(pending, "rb") as stream:
                check(hashlib.file_digest(stream, "sha256").hexdigest() == read_digest == pub["source_sha256"],
                      "CANDIDATE_READBACK_HASH_MISMATCH")
            self._verify(self.read(fid), reservation)
            os.link(pending, path, follow_symlinks=False)
            return pub | {"file_id": fid}
        finally:
            Path(pending).unlink(missing_ok=True)

    def upload_reserved(self, video, reservation):
        # reservation.file_id must have been returned by Drive files.generateIds
        # and persisted privately BEFORE this function. It survives lost responses.
        pub = proof_fields(reservation)
        file_id = reservation["file_id"]
        path = Path(video)
        check(not path.is_symlink() and path.is_file() and path.stat().st_size == pub["bytes"],
              "CANDIDATE_LOCAL_SIZE_MISMATCH")
        with path.open("rb") as stream:
            data = stream.read(pub["bytes"] + 1)
        check(len(data) == pub["bytes"] and hashlib.sha256(data).hexdigest() == pub["source_sha256"],
              "CANDIDATE_LOCAL_HASH_MISMATCH")
        check(len(data) >= 16 and data[4:8] == b"ftyp", "CANDIDATE_NOT_ISO_MEDIA")
        name, props = self._name_props(pub)
        try:
            existing = self.read(file_id)
        except ValueError as e:
            if str(e) != "DRIVE_HTTP_404":
                raise
        else:
            self._verify(existing, reservation)
            return self.verify_reserved(reservation)
        found = self.find(name)
        check(found is None or found == file_id, "CANDIDATE_RESERVED_NAME_CONFLICT")
        if found == file_id:
            return self.verify_reserved(reservation)
        meta = {"id":file_id, "name":name,"mimeType":"video/mp4","parents":[self.folder],"appProperties":props}
        try:
            headers, _ = self.call("/files","POST",{"uploadType":"resumable","fields":"id"},meta,UPLOAD,
                                   {"X-Upload-Content-Type":"video/mp4","X-Upload-Content-Length":str(len(data))})
        except ValueError as e:
            if str(e) == "DRIVE_HTTP_409":
                return self.verify_reserved(reservation)
            raise
        url = headers.get("Location") or headers.get("location")
        u = urllib.parse.urlsplit(url or "")
        query = urllib.parse.parse_qs(u.query)
        check(u.scheme == "https" and u.netloc == "www.googleapis.com"
              and u.path == "/upload/drive/v3/files" and not u.fragment
              and len(query.get("upload_id",[])) == 1, "CANDIDATE_DRIVE_SESSION_INVALID")
        try:
            _, obj = self.request(url, "PUT",data,self.headers | {
                "Content-Type":"video/mp4","Content-Length":str(len(data))})
        except ValueError as e:
            # A response can be lost after a successful commit. Read the reserved ID,
            # never issue a second write here and never create a different ID.
            if str(e) not in {"DRIVE_RESPONSE_UNAVAILABLE","DRIVE_HTTP_409"}:
                raise
            return self.verify_reserved(reservation)
        check(obj.get("id") == file_id, "CANDIDATE_DRIVE_RETURNED_WRONG_ID")
        return self.verify_reserved(reservation)
