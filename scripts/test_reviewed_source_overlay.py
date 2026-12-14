import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from reviewed_source_overlay import load_sources


class ReviewedOverlayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        (root/"episodes").mkdir()
        (root/"editorial").mkdir()
        self.base=root/"episodes"/"EP77_Source_Candidates.json"
        self.side=root/"episodes"/"EP77_Reviewed_Source_Overlay.json"
        self.scout=root/"editorial"/"EP77_Archive.json"
        self.b={"episode":"EP77","topic":"Lime binder","source_candidates":[]}
        c={"id":"commons:77","slug":"old_kiln","page_verified":True,"source_type":"wikimedia_commons","file_name":"Old kiln.webm","author":"Archive", "stage":"kiln",
           "url":"https://commons.wikimedia.org/wiki/File:Old_kiln.webm","license":"https://creativecommons.org/licenses/by/3.0/",
           "reviewed_large_original":{"bytes":400000000,"sha1":"1"*40,"page_id":77},
           "source_window":{"start_seconds":60,"duration_seconds":20,"basis":"Kiln glow visible."}}
        self.s={"project":"Motion Blueprint Lab","episode":"EP77","source_rows":[{
           "candidate":c,"original_sha256":"2"*64,"clip_review":{"sha256":"3"*64,"full_decode_pass":True,"source_audio_removed":True,"status":"candidate_window_visible_not_release_approved"},
           "attribution":"Archive, CC BY 3.0","rights_provenance":{"historical_context":"Archival demonstration, not ancient footage."}}]}
        self.pins()
    def pins(self):
        def save(p,x):
            p.write_text(json.dumps(x),encoding="utf-8")
            return hashlib.sha256(p.read_bytes()).hexdigest()
        save(self.side,{"episode":"EP77","topic":"Lime binder","base_manifest_sha256":save(self.base,self.b),
                        "scout_filename":self.scout.name,"scout_sha256":save(self.scout,self.s)})
    def test_private_overlay_with_distinct_hash(self):
        d,p,only=load_sources(self.base)
        self.assertTrue(only)
        self.assertEqual(d["source_candidates"][0]["expected_original_sha256"],"2"*64)
        self.assertNotEqual(p["base_candidate_manifest_sha256"],p["candidate_manifest_sha256"])
    def test_no_overlay_preserves_legacy_hash(self):
        self.side.unlink()
        _,p,only=load_sources(self.base)
        self.assertFalse(only)
        self.assertEqual(p["candidate_manifest_sha256"],hashlib.sha256(self.base.read_bytes()).hexdigest())
    def test_rejects_stale_base(self):
        self.base.write_bytes(self.base.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"stale"):
            load_sources(self.base)
    def test_rejects_modified_evidence(self):
        self.scout.write_bytes(self.scout.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"identity mismatch"):
            load_sources(self.base)
    def test_rejects_collision(self):
        self.b["source_candidates"]=[{"id":"commons:77","slug":"already_exists"}]
        self.pins()
        with self.assertRaisesRegex(ValueError,"collides"):
            load_sources(self.base)
    def test_rejects_nonvalidated_clip_even_when_rehashed(self):
        self.s["source_rows"][0]["clip_review"]["full_decode_pass"]=False
        self.pins()
        with self.assertRaisesRegex(ValueError,"exact reviewed"):
            load_sources(self.base)
    def test_cross_episode_rejected(self):
        self.s["episode"]="EP78"
        self.pins()
        with self.assertRaisesRegex(ValueError,"identity mismatch"):
            load_sources(self.base)
    def test_rejects_unlicensed_large_original(self):
        self.s["source_rows"][0]["candidate"]["license"]="https://creativecommons.org/licenses/by-nc/4.0/"
        self.pins()
        with self.assertRaisesRegex(ValueError,"freely licensed"):
            load_sources(self.base)
