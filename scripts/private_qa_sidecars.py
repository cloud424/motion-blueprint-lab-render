"""Read exact private QA sidecars by reserved ID, never by mutable filename."""
import hashlib
import io

from native_drive_stage import binary_sha256, check, ID, SHA
from private_candidate_consumers import AUX, _sidecars
from private_drive_candidate import RECEIPT_FIELDS, RESERVATION_FIELDS, match, proof_fields

SCHEMA = "mbl-private-qa-sidecar-v1"
MIME = {"technical_report": "application/json", "edit_manifest": "application/json",
        "captions_srt": "text/plain", "captions_ass": "text/plain"}
FIELDS = "id,name,parents,ownedByMe,shared,trashed,mimeType,size,sha256Checksum,appProperties,driveId,version"


class _Bounded(io.BytesIO):
    def __init__(self, expected):
        super().__init__()
        self.expected = expected

    def write(self, raw):
        check(self.tell() + len(raw) <= self.expected, "QA_SIDECAR_SIZE_CHANGED")
        return super().write(raw)


def read_private_sidecars(drive, receipt, entries, *, pinned_hashes, reader=binary_sha256):
    """Use pins from independent trusted producer evidence, never from Drive metadata."""
    check(isinstance(receipt, dict) and receipt.keys() == RECEIPT_FIELDS, "QA_SIDECAR_BAD_RECEIPT")
    expected = proof_fields({key: receipt[key] for key in RESERVATION_FIELDS})
    check(all(type(receipt[k]) is type(v) and receipt[k] == v for k, v in expected.items()),
          "QA_SIDECAR_RECEIPT_MISMATCH")
    check(isinstance(entries, dict) and entries.keys() == AUX.keys() and
          isinstance(pinned_hashes, dict) and pinned_hashes.keys() == AUX.keys() and
          pinned_hashes["technical_report"] == expected["technical_report_sha256"],
          "QA_SIDECAR_PIN_SET_MISMATCH")
    ids = {receipt["file_id"], drive.folder}
    for key, (_, limit) in AUX.items():
        row = entries[key]
        check(isinstance(row, dict) and row.keys() == {"id", "bytes"} and
              match(ID, row["id"]) and row["id"] not in ids and
              type(row["bytes"]) is int and 0 < row["bytes"] <= limit and
              match(SHA, pinned_hashes[key]), "QA_SIDECAR_BAD_RESERVATION")
        ids.add(row["id"])

    def meta(fid, role, size):
        record = drive.call("/files/" + fid, query={"fields": FIELDS})[1]
        name = expected["episode"] + "_" + expected["candidate_ref"] + AUX[role][0]
        props = {"mblProfile": SCHEMA, "mblCandidateRef": expected["candidate_ref"], "mblRole": role}
        check(isinstance(record, dict) and
              all(record.get(k) == v for k, v in {
                  "id": fid, "name": name, "parents": [drive.folder], "mimeType": MIME[role],
                  "size": str(size), "sha256Checksum": pinned_hashes[role], "appProperties": props
              }.items()) and record.get("ownedByMe") is True and record.get("shared") is False and
              record.get("trashed") is False and "driveId" not in record and
              isinstance(record.get("version"), str) and record["version"].isascii() and
              record["version"].isdecimal() and int(record["version"]) > 0, "QA_SIDECAR_METADATA_MISMATCH")
        return record["version"]

    snapshots = {role: meta(row["id"], role, row["bytes"]) for role, row in entries.items()}
    result = {}
    for role, row in entries.items():
        with _Bounded(row["bytes"]) as sink:
            digest = reader(row["id"], drive.headers, row["bytes"], sink=sink)
            raw = sink.getvalue()
        check(len(raw) == row["bytes"] and hashlib.sha256(raw).hexdigest() ==
              pinned_hashes[role] == digest, "QA_SIDECAR_BYTES_MISMATCH")
        result[role] = raw
    for role, row in entries.items():
        check(meta(row["id"], role, row["bytes"]) == snapshots[role], "QA_SIDECAR_REVISION_CHANGED")
    _sidecars(result, pinned_hashes, expected)
    return result
