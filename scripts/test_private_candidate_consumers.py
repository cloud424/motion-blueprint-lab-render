import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from private_candidate_consumers import AUX,bind_for_consumer,pinned_github_render_run
from private_drive_candidate import SCHEMA,proof_fields,REPO

H=lambda b:hashlib.sha256(b).hexdigest()
MEDIA=b'exact test media fixture only'
SIDES={"technical_report":json.dumps({"episode":"EP13","sha256":H(MEDIA),"bytes":len(MEDIA),"published":False}).encode(),
       "edit_manifest":b'{"episode":"EP13"}',"captions_srt":b'fake fixed subtitle',"captions_ass":b'fake fixed captions'}
AUXSHA={k:H(v) for k,v in SIDES.items()}
RES={"schema":SCHEMA,"file_id":"PrivateDriveFileID12","episode":"EP13","render_run_id":1234,"run_attempt":2,
     "commit_sha":"a"*40,"source_sha256":H(MEDIA),"technical_report_sha256":AUXSHA["technical_report"],"bytes":len(MEDIA)}
PUBLIC=proof_fields(RES)
PRIVATE=PUBLIC|{"file_id":RES["file_id"]}
WF={"path":".github/workflows/mock.yml","id":123}
GH={"id":1234,"run_attempt":2,"workflow_id":123,"path":WF["path"],"head_branch":"main","head_sha":"a"*40,
    "status":"completed","conclusion":"success","event":"schedule","repository":{"full_name":REPO},"head_repository":{"full_name":REPO}}

class Fake:
    def __init__(self):
        self.count=0
        self.payload=MEDIA
    def materialize_verified(self,reservation,video):
        assert reservation==RES, "Incorrect provider reservation"
        self.count+=1
        with video.open("xb") as f: f.write(self.payload)
        return PRIVATE

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.fake=Fake()
        self.seen=[]
        self.api=[]
        def read(url,_):
            self.api.append(url)
            return GH
        self.run=pinned_github_render_run(PRIVATE,WF,read_json=read)
    def verify(self,kind,gate):
        def actual(root,ep,sha):
            self.seen.append(kind)
            assert (root/"EP13_R3_Drive_PRIVATE_QA.mp4").read_bytes()==MEDIA
            for k,(suffix,_) in AUX.items(): assert (root/(ep+suffix)).read_bytes()==SIDES[k]
            return {"episode":ep,"candidate_sha256":sha,gate:"pass","release_approval":"pending"}
        return actual
    def invoke(self,**kws):
        consumers={k:self.verify(k,g) for k,g in (("speech","speech_machine_gate"),("pixel","caption_pixel_gate"),("motion","motion_signal_gate"))}
        return bind_for_consumer(self.fake,kws.get("receipt",PRIVATE),kws.get("proof",PUBLIC),kws.get("run",self.run),
            lambda:kws.get("sidecars",SIDES),kws.get("pins",AUXSHA),self.root,consumers=kws.get("consumers",consumers))
    def test_all_consumers_run_on_same_private_bitstream_and_cleanup(self):
        r=self.invoke()
        self.assertEqual(self.api,[f"https://api.github.com/repos/{REPO}/actions/runs/1234/attempts/2"])
        self.assertEqual(self.fake.count,1)
        self.assertEqual(self.seen,["speech","pixel","motion"])
        self.assertNotIn(RES["file_id"],str(r))
        self.assertTrue(all(x["private_drive_candidate"]==PUBLIC and x["publication_allowed"] is False for x in r.values()))
        self.assertFalse(list(self.root.iterdir()))
    def test_no_provider_touch_on_stale_state_aux_or_wrong_main(self):
        for kw in ({"proof":PUBLIC|{"run_attempt":1}}, {"run":self.run|{"commit_sha":"b"*40}},
                   {"sidecars":SIDES|{"captions_ass":b"changed bytes"}},{"pins":AUXSHA|{"new_file":"a"*64}},
                   {"receipt":PRIVATE|{"source_sha256":"b"*64}}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):self.invoke(**kw)
        self.assertEqual(self.fake.count,0)
    def test_wrong_local_file_aborts_before_callbacks(self):
        self.fake.payload=b'not same even if size matches'[:len(MEDIA)]
        with self.assertRaisesRegex(ValueError,"LOCAL_MEDIA_HASH"):self.invoke()
        self.assertEqual(self.seen,[])
        self.assertFalse(list(self.root.iterdir()))
    def test_present_but_wrong_run_origin_is_not_trusted(self):
        for k,v in (("path",".github/workflows/other.yml"),("head_branch","repair"),
                    ("head_repository",{"full_name":"a/fork"}),("conclusion","failure"),("run_attempt",1),
                    ("workflow_id",124),("event","pull_request")):
            with self.subTest(k=k),self.assertRaisesRegex(ValueError,"NOT_TRUSTED"):
                pinned_github_render_run(PRIVATE,WF,read_json=lambda *_:GH|{k:v})
    def test_malformed_probe_is_never_counted_as_pass(self):
        for bad in ({"episode":"EP13","candidate_sha256":H(MEDIA),"speech_machine_gate":"pass","release_approval":"approved"},
                    {"episode":"EP13","candidate_sha256":"a"*64,"speech_machine_gate":"pass"},
                    {"episode":"EP13","candidate_sha256":H(MEDIA),"speech_machine_gate":"warn"}):
            with self.subTest(bad=bad),self.assertRaisesRegex(ValueError,"SPEECH"):
                self.invoke(consumers={"speech":lambda *_:bad,"pixel":lambda *_:None,"motion":lambda *_:None})
        self.assertFalse(list(self.root.iterdir()))

if __name__=="__main__":unittest.main(verbosity=2)
