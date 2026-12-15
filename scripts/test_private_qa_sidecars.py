import hashlib
import unittest

from private_qa_sidecars import read_private_sidecars, AUX, MIME, SCHEMA
from private_drive_candidate import SCHEMA as VIDEO_SCHEMA, proof_fields

H = lambda v: hashlib.sha256(v).hexdigest()
RAW = {"technical_report": b'{"episode":"EP13","sha256":"' + b'a'*64 + b'","bytes":8,"published":false}',
       "edit_manifest":b'{"episode":"EP13"}', "captions_srt":b'SRT', "captions_ass":b'ASS'}

class FakeDrive:
    folder = "QaParentID0123456789"
    headers = {}
    def __init__(self):
        self.meta = {}
        self.body = {}
        self.read_count = 0
    def call(self, path, *, query):
        return {}, self.meta[path.split("/")[-1]].copy()
    def stream(self, fid, headers, size, *, sink):
        self.read_count += 1
        sink.write(self.body[fid])
        return H(self.body[fid])

class TestPrivateQASidecars(unittest.TestCase):
    def setUp(self):
        self.pins = {k:H(v) for k,v in RAW.items()}
        r = {"schema":VIDEO_SCHEMA,"file_id":"VideoFileID123456789","episode":"EP13","render_run_id":2,
             "run_attempt":1,"commit_sha":"d"*40,"source_sha256":"a"*64,
             "technical_report_sha256":self.pins["technical_report"],"bytes":8}
        self.receipt = proof_fields(r) | {"file_id":r["file_id"]}
        ref = self.receipt["candidate_ref"]
        self.drive = FakeDrive()
        self.entries = {}
        for i, (k, (suffix, _)) in enumerate(AUX.items()):
            fid = f"PrivateSidecarObjFile{i}"
            self.entries[k] = {"id":fid,"bytes":len(RAW[k])}
            self.drive.body[fid] = RAW[k]
            self.drive.meta[fid] = {"id":fid,"name":"EP13_"+ref+suffix,"parents":[self.drive.folder],
                 "mimeType":MIME[k],"size":str(len(RAW[k])),"version":"1","sha256Checksum":self.pins[k],
                 "appProperties":{"mblProfile":SCHEMA,"mblCandidateRef":ref,"mblRole":k},
                 "ownedByMe":True,"shared":False,"trashed":False}
        self.ass = self.entries["captions_ass"]["id"]
    def invoke(self, reader=None):
        return read_private_sidecars(self.drive,self.receipt,self.entries,pinned_hashes=self.pins,
                                     reader=reader or self.drive.stream)
    def test_exact(self):
        self.assertEqual(self.invoke(),RAW)
    def test_refuses_shared_moved_wrong_role_or_wrong_checksum_before_download(self):
        record = self.drive.meta[self.ass]
        for k,v in [("shared",True),("parents",["Elsewhere"]),("ownedByMe",False),
                    ("sha256Checksum","f"*64),("appProperties",{}),("version","0")]:
            self.drive.meta[self.ass] = record | {k:v}
            with self.subTest(k=k), self.assertRaisesRegex(ValueError,"METADATA"):
                self.invoke()
        self.assertEqual(self.drive.read_count,0)
    def test_duplicate_file_id(self):
        self.entries["captions_ass"]["id"] = self.entries["captions_srt"]["id"]
        with self.assertRaisesRegex(ValueError,"RESERVATION"): self.invoke()
        self.assertEqual(self.drive.read_count,0)
    def test_changed_bytes(self):
        self.drive.body[self.ass] = b'bad'
        with self.assertRaisesRegex(ValueError,"BYTES"): self.invoke()
    def test_excess_bytes_are_bounded(self):
        self.drive.body[self.ass] = b'too much'
        with self.assertRaisesRegex(ValueError,"SIZE"): self.invoke()
    def test_changed_revision_even_if_bytes_match(self):
        def stream(*args, **kwargs):
            digest = self.drive.stream(*args, **kwargs)
            if args[0] == self.ass: self.drive.meta[self.ass]["version"] = "2"
            return digest
        with self.assertRaisesRegex(ValueError,"REVISION"): self.invoke(stream)
    def test_cannot_replace_trusted_technical_pin(self):
        self.pins["technical_report"] = "f"*64
        with self.assertRaisesRegex(ValueError,"PIN_SET"): self.invoke()
        self.assertEqual(self.drive.read_count,0)

if __name__ == "__main__":
    unittest.main()
