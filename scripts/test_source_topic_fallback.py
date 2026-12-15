from datetime import datetime, timedelta, timezone
import copy
import hashlib
import json
import unittest
from source_topic_fallback import Blocked, plan_replacement, SITES


class Fallback(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,14,14,30,tzinfo=timezone.utc)
        self.old="1"*64
        self.cores=["burning","mixing"]
        self.rotation={"fixed_examples":[{"episode":"EP12","lane":"modern_engineering","topic":"filament"},
                                        {"episode":"EP13","lane":"traditional_manufacturing","topic":"cement"}],
                       "traditional_manufacturing_topic_pool":[{"topic_key":"cement","en":"Cement"},
                                                              {"topic_key":"printing","en":"Printing"}]}
        self.state={"episode":"EP13","stage":"source_acquisition","approval":"pending",
                    "four_site_public_verified":False,"publishing_queue_status":"not_provisioned_no_real_id",
                    "last_source_result":{"old_source_id":"must_not_reuse"},"voice":"old_voice",
                    "drive_staging":{"old":"must_not_reuse"}}
        evidence={k:{"status":"none_viable","completed_query_count":2} for k in self.cores}
        record={"episode":"EP13","topic":"cement","candidate_manifest_sha256":self.old,
                "status":"complete_no_commercial_core_footage","pending_review":0,
                "provider_errors":[],"role_results":evidence}
        self.rounds=[copy.deepcopy(record)|{"family":"wikimedia_commons","run_id":1,"raw_evidence_sha256":"2"*64},
                     copy.deepcopy(record)|{"family":"institutional_collection","run_id":2,"raw_evidence_sha256":"3"*64}]
        self.check={"head":"EP13","episode":"EP13","queue_exists":False,"master_lock_exists":False,"production_running":False,
                    "publication_result_uncertain":False,"site_attempts":dict.fromkeys(SITES,False),"readback_sha256":"4"*64,
                    "checked_at":self.now,"completed_topic_keys":["salt"],"retired_topic_keys":[],
                    "excluded_media_sha256":["f"*64]}
        self.backup={"topic":"printing","lane":"traditional_manufacturing","required_roles":["inking","printing"],
                     "research_evidence_sha256":"e"*64,
                     "science_references":["https://example.org/history","https://example.org/library"],"clips":[]}
        for i,role in enumerate(self.backup["required_roles"],9):
            self.backup["clips"].append({"sha256":str(i-2)*64,"role":role,"kind":"genuine_moving_video",
                     "rights_review":"commercial_derivatives_verified","creator":"Verified creator",
                     "url":"https://example.org/"+role,"license":"https://creativecommons.org/licenses/by/4.0/",
                     "independent_review_sha256":"5"*64})

    def seal(self, rounds=None, *, override_origins=None):
        receipts = {}
        for r in self.rounds if rounds is None else rounds:
            body={k:v for k,v in r.items() if k!="raw_evidence_sha256"}
            names=(override_origins or {}).get(r["run_id"], ["origin_"+r["family"]])
            raw=json.dumps(body|{"schema":"mbl.provider_search_receipt.v1",
                                 "original_collections":names},sort_keys=True).encode()
            digest=hashlib.sha256(raw).hexdigest()
            r["raw_evidence_sha256"]=digest
            receipts[(r["run_id"],digest)]=raw
        return lambda run,digest: receipts.get((run,digest))

    def actual(self, reader, verify=lambda _:True):
        return plan_replacement(self.rotation,self.state,self.old,self.cores,self.rounds,
                                self.backup,self.check,self.now,verify_asset=verify,load_verified_search=reader)

    def plan(self,verify=lambda _:True):
        return self.actual(self.seal(),verify)

    def test_provider_mirrors_are_not_independent_collections(self):
        reader=self.seal(override_origins={1:["archive_lvr"],2:["archive_lvr","archive_second"]})
        with self.assertRaisesRegex(Blocked,"TWO_INDEPENDENT"): self.actual(reader)
        reader=self.seal(override_origins={1:["archive_lvr"],2:["archive_second"]})
        self.assertEqual(self.actual(reader)["new_state"]["episode"],"EP13")

    def test_synthetic_summary_without_actual_reader_or_receipt_stops(self):
        self.seal()
        with self.assertRaisesRegex(Blocked,"TRUSTED_SOURCE_SEARCH_READER_REQUIRED"): self.actual(None)
        with self.assertRaisesRegex(Blocked,"SOURCE_SEARCH_RECEIPT_NOT_VERIFIED"): self.actual(lambda *_: None)

    def test_manifest_and_role_edits_do_not_reuse_valid_receipt(self):
        reader=self.seal()
        self.rounds[1]["role_results"]["mixing"]["completed_query_count"] += 1
        with self.assertRaisesRegex(Blocked,"SOURCE_SEARCH_RECEIPT_NOT_VERIFIED"): self.actual(reader)

    def test_wrong_returned_bytes_or_malformed_origins_block(self):
        reader=self.seal()
        with self.assertRaisesRegex(Blocked,"SOURCE_SEARCH_RECEIPT_NOT_VERIFIED"):
            self.actual(lambda *args: reader(*args)+b" ")
        for bad in (["same","same"], ["https://mirror.org"], [], [1]):
            reader=self.seal(override_origins={2:bad})
            with self.assertRaisesRegex(Blocked,"SOURCE_SEARCH_RECEIPT_NOT_VERIFIED"): self.actual(reader)

    def test_double_json_key_in_pinned_blob_is_rejected(self):
        reader=self.seal()
        r=self.rounds[0]
        raw=reader(r["run_id"],r["raw_evidence_sha256"])
        raw=b'{"run_id":1,'+raw[1:]
        r["raw_evidence_sha256"]=hashlib.sha256(raw).hexdigest()
        digest=r["raw_evidence_sha256"]
        with self.assertRaisesRegex(Blocked,"SOURCE_SEARCH_RECEIPT_NOT_VERIFIED"):
            self.actual(lambda i,h: raw if h==digest else reader(i,h))

    def test_positive_summary_cannot_contain_only_negative_roles(self):
        self.rounds[0]["status"]="complete_commercial_core_footage_available"
        with self.assertRaisesRegex(Blocked,"SOURCE_SEARCH_STATUS_CONTRADICTS_ROLE_OUTCOMES"): self.plan()

    def test_preserves_episode_and_archives_without_inheriting_artifacts(self):
        p=self.plan()
        self.assertEqual(p["new_state"]["episode"],"EP13")
        self.assertEqual(p["new_state"]["topic_key"],"printing")
        self.assertTrue(p["archive"]["preserve_all_bytes"])
        self.assertFalse(p["publication_allowed"])
        for k in ("last_source_result","voice","drive_staging","make_queue"):self.assertNotIn(k,p["new_state"])
        self.assertEqual(self.state["voice"],"old_voice")

    def test_same_provider_or_empty_job_not_second_search(self):
        self.rounds[1]["family"]="wikimedia_commons"
        with self.assertRaisesRegex(Blocked,"TWO_INDEPENDENT"):self.plan()
        self.rounds[1]["family"]="institutional_collection"
        self.rounds[1]["role_results"]["burning"]["completed_query_count"]=0
        with self.assertRaisesRegex(Blocked,"TWO_INDEPENDENT"):self.plan()

    def test_outage_not_no_footage(self):
        self.rounds[1]["provider_errors"]=["HTTP_429"]
        with self.assertRaisesRegex(Blocked,"TWO_INDEPENDENT"):self.plan()

    def test_result_pending_not_negative(self):
        self.rounds[1]["pending_review"]=1
        with self.assertRaisesRegex(Blocked,"TWO_INDEPENDENT"):self.plan()

    def test_old_manifest_not_negative(self):
        self.rounds[1]["candidate_manifest_sha256"]="d"*64
        with self.assertRaisesRegex(Blocked,"TWO_INDEPENDENT"):self.plan()

    def test_inflight_and_queue_block(self):
        for k in ("queue_exists","master_lock_exists","production_running","publication_result_uncertain"):
            self.check[k]=True
            with self.assertRaisesRegex(Blocked,"NOT_CLEAR"):self.plan()
            self.check[k]=False
        self.check["site_attempts"]["facebook"]=True
        with self.assertRaisesRegex(Blocked,"NOT_CLEAR"):self.plan()

    def test_wrong_lane_and_owner_lock(self):
        self.backup["lane"]="modern_engineering"
        with self.assertRaisesRegex(Blocked,"WRONG_LANE"):self.plan()
        self.backup["lane"]="traditional_manufacturing"
        self.state["topic_lock"]=True
        with self.assertRaisesRegex(Blocked,"OWNER_LOCK"):self.plan()

    def test_repeated_topic_or_clip_not_used(self):
        self.check["completed_topic_keys"].append("printing")
        with self.assertRaisesRegex(Blocked,"NOT_UNUSED"):self.plan()
        self.check["completed_topic_keys"].remove("printing")
        self.backup["clips"][0]["sha256"]="f"*64
        with self.assertRaisesRegex(Blocked,"MOTION_OR_RIGHTS"):self.plan()

    def test_verification_and_rights_mandatory(self):
        with self.assertRaisesRegex(Blocked,"MOTION_OR_RIGHTS"):self.plan(lambda _:False)
        self.backup["clips"][0]["license"]="https://creativecommons.org/licenses/by-nc/4.0/"
        with self.assertRaisesRegex(Blocked,"MOTION_OR_RIGHTS"):self.plan()

    def test_verified_positive_evidence_overrules_two_negatives_for_same_role(self):
        positive=copy.deepcopy(self.rounds[0])
        positive.update(family="authentic_demonstration",run_id=3,raw_evidence_sha256="8"*64,
                        status="complete_commercial_core_footage_available")
        positive["role_results"]["burning"]["status"]="verified_motion_available"
        self.rounds.append(positive)
        self.assertEqual(self.plan()["reason"]["still_missing_roles"],["mixing"])
        positive["role_results"]["mixing"]["status"]="verified_motion_available"
        with self.assertRaisesRegex(Blocked,"TWO_INDEPENDENT"):self.plan()
        positive["candidate_manifest_sha256"]="9"*64
        self.assertEqual(self.plan()["reason"]["still_missing_roles"],["burning","mixing"])

    def test_same_run_id_with_conflicting_outcomes_blocks_switch(self):
        a=copy.deepcopy(self.rounds[0])
        a["role_results"]["mixing"]["status"]="verified_motion_available"
        self.rounds.append(a)
        with self.assertRaisesRegex(Blocked,"CONFLICTING_SOURCE_SEARCH"):self.plan()

    def test_integer_zero_does_not_prove_no_platform_attempt(self):
        self.check["site_attempts"]["facebook"]=0
        with self.assertRaisesRegex(Blocked,"NOT_CLEAR"):self.plan()

    def test_stale_readback(self):
        self.check["checked_at"]=self.now-timedelta(minutes=6)
        with self.assertRaisesRegex(Blocked,"STALE_SWITCH"):self.plan()


if __name__=="__main__":
    unittest.main()

