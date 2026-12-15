import copy
import hashlib
import json
from pathlib import Path
import unittest
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile
from verified_provider_artifact import ARTIFACT_NAME, ENTRY, REPOSITORY, Trust, verified_receipt_reader

from source_discovery_observation import encode_partial_positive, interpret_index_probe
from source_topic_fallback import Blocked, source_failures


class Observations(unittest.TestCase):
    def setUp(self):
        self.m="a"*64
        self.roles=["slaking","mixing"]
        self.audit={"schema":"mbl.provider-scout.v1","episode":"EP13","manifest_sha256":self.m,"counts_toward_topic_switch":False,
            "results":[{"provider":"commons","role":"slaking","request":"https://commons.wikimedia.org/w/api.php?x=1",
                       "http":200,"outcome":"metadata_search_only","total":3,"returned":1,"sample":[{"id":53}],
                       "response_sha256":"1"*64,"exhaustive_archive_search":False,"usable_motion_verified":False,"rights_verified":False},
                       {"provider":"archive","role":"mixing","request":"https://archive.org/advancedsearch.php?x=1",
                        "http":429,"outcome":"deferred_http"}],
            "item_metadata_verification":[{"provider":"commons","role":"slaking","http":200,"page_id":53,
                "response_sha256":"2"*64,"license_metadata":{"LicenseUrl":"https://creativecommons.org/licenses/by-sa/4.0/"}}]}
        self.review={"schema":"mbl.independent_motion_rights_review.v1","episode":"EP13","topic":"cement",
            "candidate_manifest_sha256":self.m,"family":"wikimedia_commons","role":"slaking",
            "commercial_derivatives_verified":True,"ownership_verified":True,"license":"https://creativecommons.org/licenses/by/4.0/",
            "genuine_motion_verified":True,"asset_sha256":"2"*64,"original_collection":"collection_a"}

    def parse(self,x=None):
        return interpret_index_probe(json.dumps(self.audit if x is None else x).encode(),self.m,self.roles)

    def test_http200_and_provider_429_distinguished(self):
        r=self.parse()
        a,b=r["observations"]
        self.assertEqual(a["observation"],"additional_index_hits_uninspected")
        self.assertEqual(b["observation"],"provider_unavailable_or_unparsed")
        self.assertFalse(r["metadata_can_trigger_retopic"])
        self.assertEqual(r["original_collections"],[])
        self.assertEqual(a["candidates"][0]["assessment"],"declared_license_not_on_channel_allowlist")
        self.assertIs(a["completed_negative"],False)
        self.assertIs(b["completed_negative"],False)

    def test_license_label_not_ownership_and_motion(self):
        self.audit["item_metadata_verification"][0]["license_metadata"]["LicenseUrl"]="https://creativecommons.org/licenses/by/4.0/"
        a=self.parse()["observations"][0]
        self.assertEqual(a["candidates"][0]["assessment"],"declared_license_only_motion_and_ownership_unverified")
        self.assertEqual(a["authentic_media_positive"],0)

    def test_unreadable_metadata_not_turned_into_exhaustion(self):
        self.audit["item_metadata_verification"][0]["http"]=None
        a=self.parse()["observations"][0]
        self.assertEqual(a["candidates"][0]["assessment"],"item_metadata_unavailable")

    def test_rejects_unrelated_stale_or_contradictory_scout(self):
        for mutate in [
             lambda v:v.update(manifest_sha256="f"*64),
             lambda v:v["results"][0].update(request="https://commons.wikimedia.org.evil.example/w/api.php?x=1"),
             lambda v:v["results"][0].update(usable_motion_verified=True),
             lambda v:v["item_metadata_verification"][0].update(page_id=54),
             lambda v:v["results"].append(copy.deepcopy(v["results"][0])),
        ]:
            x=copy.deepcopy(self.audit); mutate(x)
            with self.assertRaises(ValueError): self.parse(x)

    def test_real_reviewed_ep13_metadata_is_never_countable(self):
        rel=Path("research/EP13_Lime_Provider_Audit_20261215T0700.json")
        if not rel.is_file():
            rel=Path(__file__).with_name(rel.name)
        self.assertTrue(rel.is_file(),"Actual immutable scout fixture missing")
        data=rel.read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(),"752b1858a5ec67c33f9691523c7a513b5bba3cb7fc88bca4787722bcacd10baa")
        r=interpret_index_probe(data,"e7c83d7ad44fda1a1a79cb1a5c9edb48a4d0f4e1d193ab9f2614f24d9f34fd9c",self.roles)
        self.assertEqual([x["total_index_hits"] for x in r["observations"]],[1,0,0,7])
        self.assertEqual([x["observation"] for x in r["observations"]],
                         ["bounded_hits_metadata_only","bounded_no_index_hits","bounded_no_index_hits","bounded_hits_metadata_only"])
        self.assertTrue(any(y["assessment"]=="item_metadata_unavailable" for x in r["observations"] for y in x["candidates"]))
        self.assertTrue(all(not a["completed_negative"] for a in r["observations"]))
        self.assertEqual(r["original_collections"],[])

    def positive(self,review=None,verified=True):
        obj = self.review if review is None else review
        raw=json.dumps(obj,sort_keys=True).encode()
        h=hashlib.sha256(raw).hexdigest()
        return encode_partial_positive("EP13","cement",self.m,"wikimedia_commons",3,self.roles,[h],
                                       lambda key:raw if verified and h==key else None)

    def negatives(self):
        rows=[]; blobs={}
        for n,origin,family in [(1,"collection_b","internet_archive"),(2,"collection_c","institutional_collection")]:
            summary={"episode":"EP13","topic":"cement","candidate_manifest_sha256":self.m,"family":family,
                     "run_id":n,"status":"complete_no_commercial_core_footage","pending_review":0,
                     "provider_errors":[],"role_results":{k:{"status":"none_viable","completed_query_count":1} for k in self.roles}}
            body={**summary,"schema":"mbl.provider_search_receipt.v1","original_collections":[origin]}
            raw=json.dumps(body,sort_keys=True).encode()
            h=hashlib.sha256(raw).hexdigest()
            blobs[n,h]=raw;rows.append({**summary,"raw_evidence_sha256":h})
        return rows,blobs

    def test_partial_positive_prevents_replacing_proved_role_without_counting_round(self):
        negative, blobs=self.negatives();data, pos=self.positive()
        h=pos["raw_evidence_sha256"];blobs[3,h]=data
        reader=lambda n,h:blobs.get((n,h))
        self.assertEqual(source_failures(negative,"EP13","cement",self.m,self.roles,reader)["still_missing_roles"],["mixing","slaking"])
        for order in ([pos,*negative],[*negative,pos]):
            self.assertEqual(source_failures(order,"EP13","cement",self.m,self.roles,reader)["still_missing_roles"],["mixing"])
        with self.assertRaisesRegex(Blocked,"TWO_INDEPENDENT"):
            source_failures([negative[0],pos],"EP13","cement",self.m,self.roles,reader)

    def test_partial_positive_tampered_manifest_or_licensing(self):
        for mutation in ({"commercial_derivatives_verified":False},{"genuine_motion_verified":False},
                         {"ownership_verified":False},{"license":"https://creativecommons.org/licenses/by-sa/4.0/"},
                         {"candidate_manifest_sha256":"f"*64},{"original_collection":"https://mirror.net/"}):
            with self.assertRaises(ValueError):self.positive({**self.review,**mutation})
        with self.assertRaisesRegex(ValueError,"NOT_AUTHENTICATED"):self.positive(verified=False)

    def test_authenticated_schedule_zip_allows_partial_positive_veto_only(self):
        rows, originals=self.negatives()
        body,positive=self.positive(); rows.append(positive)
        originals[3,positive["raw_evidence_sha256"]]=body
        path=".github/workflows/verified_source_observation.yml"; sha="e"*40
        trust=Trust(73,path,sha); items,archives={},{}
        for row in rows:
            i,h=row["run_id"],row["raw_evidence_sha256"]
            b=BytesIO()
            with ZipFile(b,"w",ZIP_DEFLATED) as f:
                f.writestr(ENTRY, originals[i,h])
            z=b.getvalue(); archives[i]=z
            run={"id":i,"workflow_id":73,"path":path,"head_sha":sha,"head_branch":"main","event":"schedule",
                 "status":"completed","conclusion":"success","repository":{"full_name":REPOSITORY},
                 "head_repository":{"full_name":REPOSITORY}}
            items[i]=(run,[{"id":i,"name":ARTIFACT_NAME,"size_in_bytes":len(z),"workflow_run":{"id":i},
                              "digest":"sha256:"+hashlib.sha256(z).hexdigest(),"expired":False}])
        reader=verified_receipt_reader(trust,items.__getitem__,archives.__getitem__)
        self.assertEqual(source_failures(rows,"EP13","cement",self.m,self.roles,reader)["still_missing_roles"],["mixing"])
        items[3][0]["event"]="workflow_dispatch"
        with self.assertRaisesRegex(Blocked,"PARTIAL_POSITIVE_RECEIPT_NOT_VERIFIED"):
            source_failures(rows,"EP13","cement",self.m,self.roles,reader)

    def test_partial_positive_bad_raw_receipt_blocks_instead_of_falling_through(self):
        ref,blobs=self.negatives();data,pos=self.positive();raw_sha=pos["raw_evidence_sha256"]
        blobs[3,raw_sha]=data+b" "
        with self.assertRaisesRegex(Blocked,"PARTIAL_POSITIVE_RECEIPT_NOT_VERIFIED"):
            source_failures(ref+[pos],"EP13","cement",self.m,self.roles,lambda n,h:blobs.get((n,h)))

if __name__=="__main__":
    unittest.main()
