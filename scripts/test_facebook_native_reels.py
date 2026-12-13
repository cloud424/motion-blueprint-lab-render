import hashlib
import unittest
from facebook_native_reels import advance, Blocked, PAGE, publication_evidence, start_info

VID = "1855703299028158"
OLD = "2631941200657689"
URL = "https://rupload.facebook.com/video-upload/v27.0/" + VID
MEDIA = b"private mocked fixture"
SHA = hashlib.sha256(MEDIA).hexdigest()
KEY = "motionblueprintlab:EP11:paper"
TITLE = "EP11 | How Paper Was Made by Hand"

class Journal:
    state = None
    claim = True
    def read(self): return self.state
    def initial_claim_verified(self): return self.claim
    def cas(self, old, new):
        if old != self.state: raise Blocked("CAS_CONFLICT")
        self.state = new

class API:
    def __init__(self):
        self.posts=[]; self.uploads=[]; self.rows=[]; self.who=PAGE
        self.finish={"success":True,"video_id":None,"post_id":"122120653689540832"}
        self.upload_status={"status":"complete","bytes_transferred":len(MEDIA)}
        self.raise_at=None
    def graph(self, method,path,form=None):
        if method=="POST":
            self.posts.append(form)
            if self.raise_at==form["upload_phase"]: raise TimeoutError()
            return {"video_id":VID,"upload_url":URL} if form["upload_phase"]=="start" else self.finish
        if path.startswith("me?"): return {"id":self.who}
        if path.startswith(VID+"?"): return {"id":VID,"length":0,"published":True,"status":{
          "uploading_phase":self.upload_status,"publishing_phase":{"status":"not_started"}}}
        return {"data":self.rows}
    def upload(self,url,data):
        self.uploads.append((url,data))
        if self.raise_at=="upload": raise TimeoutError()
        return {"success":True}

class TestReels(unittest.TestCase):
    def setUp(self): self.j=Journal(); self.api=API()
    def one(self, media=MEDIA,title=TITLE,desc="Credits"):
        return advance(self.api,self.j,media,KEY,SHA,title,desc,True)
    def reach_uploaded(self): self.one(); self.one()
    def test_exact_transcript_sequence(self):
        self.reach_uploaded()
        self.assertEqual(self.one()["phase"],"processing")
        self.assertEqual(self.j.state["video_id"],VID)
        self.assertEqual(self.j.state["post_id"],"122120653689540832")
        self.assertEqual(self.api.posts[-1]["is_ai_generated"],"true")
        self.assertEqual(self.one()["phase"],"processing")
        self.api.rows=[{"id":VID,"permalink_url":f"/reel/{VID}/"}]
        self.assertEqual(self.one()["phase"],"listed_public")
        self.assertEqual(len(self.api.posts),2)
        self.assertEqual(len(self.api.uploads),1)
    def test_wrong_account(self):
        self.api.who="1410804925458105"
        with self.assertRaisesRegex(Blocked,"WRONG_PAGE"): self.one()
        self.assertFalse(self.api.posts)
    def test_hash_mismatch(self):
        with self.assertRaisesRegex(Blocked,"MEDIA_BINDING"): self.one(b"other")
    def test_copy_stable(self):
        self.one()
        with self.assertRaisesRegex(Blocked,"STATE_BINDING"): self.one(desc="changed")
    def test_visible_incumbent(self):
        self.api.rows=[{"id":OLD,"description":TITLE}]
        with self.assertRaisesRegex(Blocked,"ALREADY_LISTED"):self.one()
        self.assertFalse(self.api.posts)
    def test_initial_claim_required(self):
        self.j.claim=False
        with self.assertRaisesRegex(Blocked,"INITIAL_NATIVE_CLAIM"):self.one()
    def test_wrong_bytes(self):
        self.reach_uploaded(); self.api.upload_status["bytes_transferred"]-=1
        with self.assertRaisesRegex(Blocked,"UPLOAD_NOT_READY"):self.one()
        self.assertEqual(len(self.api.posts),1)
    def test_timeout_in_start(self):
        self.api.raise_at="start"
        with self.assertRaises(TimeoutError):self.one()
        self.assertEqual(self.one()["phase"],"start_intent")
        self.assertEqual(len(self.api.posts),1)
    def test_timeout_in_upload(self):
        self.one(); self.api.raise_at="upload"
        with self.assertRaises(TimeoutError): self.one()
        self.assertEqual(self.one()["phase"],"upload_intent")
        self.assertEqual(len(self.api.uploads),1)
    def test_timeout_in_finish_reconciles_same_id(self):
        self.reach_uploaded(); self.api.raise_at="finish"
        with self.assertRaises(TimeoutError): self.one()
        self.assertEqual(self.one()["phase"],"finish_intent")
        self.api.rows=[{"id":VID,"permalink_url":f"/reel/{VID}/"}]
        self.assertEqual(self.one()["phase"],"listed_public")
        self.assertEqual(len(self.api.posts),2)
    def test_finish_returns_other_id(self):
        self.reach_uploaded(); self.api.finish["video_id"]=OLD
        with self.assertRaisesRegex(Blocked,"FINISH_NEEDS"):self.one()
        self.assertEqual(self.j.state["video_id"],VID)
        self.assertEqual(self.one()["phase"],"finish_intent")
    def test_untrusted_upload_host(self):
        with self.assertRaisesRegex(Blocked,"UPLOAD_URL"):
            start_info({"video_id":VID,"upload_url":"https://rupload.facebook.com@invalid.test"+URL[27:]})
    def test_wrong_permalink(self):
        with self.assertRaisesRegex(Blocked,"PERMALINK"):
            publication_evidence(VID,PAGE,{"data":[{"id":VID,"permalink_url":f"/reel/{OLD}/"}]})
    def test_false_green_is_not_public(self):
        self.reach_uploaded(); self.one()
        self.assertEqual(self.one()["phase"],"processing")
        self.assertNotIn("proof",self.j.state)

if __name__ == "__main__": unittest.main()
