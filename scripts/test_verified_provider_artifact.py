from hashlib import sha256
from io import BytesIO
from unittest import TestCase
from zipfile import ZIP_DEFLATED, ZipFile
import json
import subprocess
import sys
from pathlib import Path

from source_topic_fallback import Blocked, source_failures
from verified_provider_artifact import (
    ARTIFACT_NAME, ENTRY, REPOSITORY, Trust, verified_receipt_reader,
)


class ProviderArtifactIntegration(TestCase):
    def test_archive_compares_scope_and_independent_origins(self):
        path = ".github/workflows/proved_source_search.yml"
        sha = "a"*40
        trust = Trust(22,path,sha)
        sources, archives = {}, {}
        rounds = []
        for i, family, origin in [(1,"wikimedia_commons","museum_a"),(2,"institutional_collection","museum_b")]:
            event = dict(id=i,workflow_id=22,path=path,head_sha=sha,head_branch="main",
                         event="schedule",status="completed",conclusion="success",
                         repository={"full_name":REPOSITORY},head_repository={"full_name":REPOSITORY})
            summary=dict(episode="EP13",topic="cement",candidate_manifest_sha256="b"*64,
                         family=family,run_id=i,status="complete_no_commercial_core_footage",
                         pending_review=0,provider_errors=[],role_results={
                             k:{"status":"none_viable","completed_query_count":1}
                             for k in ("burning","mixing")})
            receipt=json.dumps(dict(summary,schema="mbl.provider_search_receipt.v1",
                                    original_collections=[origin])).encode()
            bio=BytesIO()
            with ZipFile(bio,"w",ZIP_DEFLATED) as file:
                file.writestr(ENTRY,receipt)
            a=bio.getvalue()
            archives[i]=a
            sources[i]=(event,[dict(id=i,name=ARTIFACT_NAME,size_in_bytes=len(a),
                                    digest="sha256:"+sha256(a).hexdigest(),expired=False,workflow_run={"id":i})])
            rounds.append(dict(summary,raw_evidence_sha256=sha256(receipt).hexdigest()))

        reader=verified_receipt_reader(trust,sources.__getitem__,archives.__getitem__)
        def plan():
            return source_failures(rounds,"EP13","cement","b"*64,["burning","mixing"],reader)
        assert plan()["still_missing_roles"]==["burning","mixing"]
        sources[2][0]["head_sha"]="d"*40
        with self.assertRaisesRegex(Blocked,"SOURCE_SEARCH_RECEIPT_NOT_VERIFIED"):
            plan()
        sources[2][0]["head_sha"]=sha
        rounds[1]["role_results"]["mixing"]["completed_query_count"]=2
        with self.assertRaisesRegex(Blocked,"SOURCE_SEARCH_RECEIPT_NOT_VERIFIED"):
            plan()

    def test_parser_controls(self):
        p=Path(__file__).with_name("verified_provider_artifact.py")
        result=subprocess.check_output([sys.executable,str(p)],text=True)
        self.assertIn("VERIFIED_PROVIDER_ARTIFACT_SELFTEST_PASS",result)
