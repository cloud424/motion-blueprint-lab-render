import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from private_drive_candidate import CandidateDrive, REPO, SCHEMA, bind_verified, proof_fields

H = lambda x: hashlib.sha256(x).hexdigest()
MEDIA = bytes.fromhex('000000186674797069736f6d0000020069736f6d69736f32') + b'fixed-fixture'
TECH = json.dumps({"episode":"EP13","sha256":H(MEDIA),"bytes":len(MEDIA),"published":False}).encode()
RES = {"schema":SCHEMA,"episode":"EP13","render_run_id":1234,"run_attempt":1,
       "commit_sha":"a"*40,"source_sha256":H(MEDIA),"bytes":len(MEDIA),
       "technical_report_sha256":H(TECH),"file_id":"DriveCandidate12345"}
RUN = {k:RES[k] for k in ("commit_sha","render_run_id","run_attempt")} | {
    "repository":REPO,"ref":"refs/heads/main","event":"schedule","status":"completed","conclusion":"success"}


class Fake(CandidateDrive):
    def __init__(self):
        self.folder="DriveQAOwnerOnly123"
        self.headers={}
        self.file={}
        self.writes=0
        self.find_result=None
        self.ambiguous=False
        self.wrong_session=False
        self.sent={}
        self.return_digest=H(MEDIA)
        self.binary_reader=lambda *args:self.return_digest

    def read(self, fid):
        if not self.file:
            raise ValueError("DRIVE_HTTP_404")
        return self.file.copy()

    def find(self, name):
        return self.find_result

    def call(self, path, method, query, obj, host, headers):
        self.sent=obj
        return {"Location": ("https://www.googleapis.com" if not self.wrong_session else
                "https://elsewhere.invalid")+"/upload/drive/v3/files?upload_id=synthetic"}, {}

    def request(self, url, method, data, headers):
        self.writes+=1
        self.file=self.sent | {"parents":[self.folder],"size":str(len(data)),
                   "sha256Checksum":H(data),"shared":False,"trashed":False}
        if self.ambiguous:
            raise ValueError("DRIVE_RESPONSE_UNAVAILABLE")
        return {}, {"id":self.file["id"]}


class Tests(unittest.TestCase):
    def setUp(self):
        patcher=patch("socket.create_connection",side_effect=AssertionError("Network forbidden in fixture"))
        patcher.start();self.addCleanup(patcher.stop)
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.file=Path(d.name)/"fixture.mp4";self.file.write_bytes(MEDIA)
        self.out=self.file.with_name("mirror.mp4")
        self.fake=Fake()
        self.proof=proof_fields(RES)

    def uploaded(self):
        return self.fake.upload_reserved(self.file, RES)

    def test_reuse_same_id_and_exact_bytes(self):
        a=self.uploaded()
        self.assertEqual(a,self.uploaded())
        self.assertEqual(self.fake.writes,1)
        self.assertNotIn(RES["file_id"],str(self.proof))
        self.assertIs(a["publication_allowed"],False)

    def test_ambiguous_network_response_does_not_reupload(self):
        self.fake.ambiguous=True
        self.assertEqual(self.uploaded()["file_id"],RES["file_id"])
        self.assertEqual(self.fake.writes,1)

    def test_mismatches_and_shared_rejected(self):
        self.uploaded()
        for k,v in (("id","OtherID01234567"),("size","3"),("sha256Checksum","0"*64),("shared",True),
                    ("trashed",True),("parents",["OtherParent01234567"]),("mimeType","image/png"),
                    ("appProperties",{}),("name","renamed.mp4")):
            with self.subTest(k=k):
                old=self.fake.file[k];self.fake.file[k]=v
                with self.assertRaisesRegex(ValueError,"METADATA_MISMATCH"): self.uploaded()
                self.fake.file[k]=old
        self.assertEqual(self.fake.writes,1)

    def test_binary_behind_matching_metadata_rejected(self):
        self.uploaded();self.fake.return_digest="0"*64
        with self.assertRaisesRegex(ValueError,"BYTES_MISMATCH"):self.uploaded()
        self.assertEqual(self.fake.writes,1)

    def test_conflict_does_not_adopt_other_id(self):
        self.fake.find_result="OtherID01234567"
        with self.assertRaisesRegex(ValueError,"NAME_CONFLICT"):self.uploaded()
        self.assertFalse(self.fake.writes)

    def test_wrong_origin_never_receives_bytes(self):
        self.fake.wrong_session=True
        with self.assertRaisesRegex(ValueError,"SESSION_INVALID"):self.uploaded()
        self.assertFalse(self.fake.writes)

    def test_wrong_local_bytes_never_upload(self):
        self.file.write_bytes(b"x"*len(MEDIA))
        with self.assertRaisesRegex(ValueError,"LOCAL_HASH"):self.uploaded()
        self.assertFalse(self.fake.writes)

    def test_materialization_checks_real_file_and_never_clobbers(self):
        self.uploaded()
        def ok(f,h,s,sink): sink.write(MEDIA);return H(MEDIA)
        def bad(f,h,s,sink): sink.write(MEDIA[:-1]+b"X");return H(MEDIA)
        with self.assertRaisesRegex(ValueError,"READBACK_HASH"):
            self.fake.materialize_verified(RES,self.out,stream_reader=bad)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.fake.materialize_verified(RES,self.out,stream_reader=ok)["file_id"],RES["file_id"])
        self.assertEqual(self.out.read_bytes(),MEDIA)
        with self.assertRaises(FileExistsError):
            self.fake.materialize_verified(RES,self.out,stream_reader=ok)
        self.assertEqual(list(self.out.parent.glob(".mbl-candidate-*")),[])

    def test_identity_requires_three_matching_proofs_and_trusted_main(self):
        private=self.uploaded()
        witness={"private_drive_candidate":self.proof}
        self.assertEqual(bind_verified(TECH,private,witness,witness,witness,RUN),self.proof)
        pairs=(("source_sha256","f"*64),("bytes",1),("run_attempt",2),("render_run_id",1235),
               ("commit_sha","b"*40),("candidate_ref","a"*64),("publication_allowed",0),
               ("schema","v0"),("file_id",RES["file_id"]))
        for k,v in pairs:
            bad={"private_drive_candidate":self.proof|{k:v}}
            for i in range(3):
                samples=[witness]*3;samples[i]=bad
                with self.subTest(k=k,i=i),self.assertRaisesRegex(ValueError,"_MISMATCH"):
                    bind_verified(TECH,private,*samples,RUN)
        for k,v in (("ref","refs/pull/32/merge"),("conclusion","neutral"),("run_attempt",2),("event","pull_request")):
            with self.subTest(run=k),self.assertRaisesRegex(ValueError,"RUN_NOT_TRUSTED"):
                bind_verified(TECH,private,witness,witness,witness,RUN|{k:v})
        with self.assertRaisesRegex(ValueError,"TECH_REPORT_HASH"):
            bind_verified(TECH+b" ",private,witness,witness,witness,RUN)

if __name__=="__main__": unittest.main()
