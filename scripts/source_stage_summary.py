"""Independent read-only source stage summary, never a release or topic decision."""
from pathlib import Path
import argparse, hashlib, json, re, tempfile, unittest

EP = re.compile(r"EP[0-9]{2,5}\Z")
ROLE = re.compile(r"[a-z][a-z0-9_]{1,40}\Z")
MAX_JSON = 4*1024*1024

def unique_fields(pairs):
    result={}
    for k,v in pairs:
        if k in result: raise ValueError("DUPLICATE_JSON_KEY")
        result[k]=v
    return result

def bounded(path):
    if not path.is_file(): return None, None
    with path.open("rb") as handle:
        b=handle.read(MAX_JSON+1)
    if len(b)>MAX_JSON: raise ValueError("SOURCE_REPORT_OVER_LIMIT")
    z=json.loads(b,object_pairs_hook=unique_fields)
    if not isinstance(z,dict): raise ValueError("SOURCE_REPORT_NOT_OBJECT")
    return z,hashlib.sha256(b).hexdigest()

def natural(n):
    return type(n) is int and 0<=n<=5000

def classify(ep, state, manifest):
    if manifest is None or state is None: return "SOURCE_PREFLIGHT_WAITING_FOR_STATE_OR_MANIFEST"
    if state.get("episode")!=ep or manifest.get("episode")!=ep or not isinstance(state.get("topic"),str) or manifest.get("topic")!=state["topic"]:
        return "SOURCE_PREFLIGHT_EPISODE_OR_TOPIC_MISMATCH"
    entries=manifest.get("source_candidates")
    gaps=manifest.get("source_gaps")
    if (not isinstance(entries,list) or not all(isinstance(z,dict) for z in entries)
        or not isinstance(gaps,list) or any(not isinstance(z,str) or not ROLE.fullmatch(z) for z in gaps)
        or len(set(gaps))!=len(gaps)): return "SOURCE_PREFLIGHT_INVALID_CANDIDATE_OR_GAP_SHAPE"
    result=state.get("last_source_result")
    if not isinstance(result,dict):
        return "SOURCE_METADATA_ONLY_UNMEASURED" if entries else "SOURCE_DISCOVERY_PENDING_EMPTY_MANIFEST"
    counts=[state.get("acquired_source_count"),result.get("unique_downloaded_video_files"),
            result.get("verified_proxy_hashes")]
    if not all(natural(n) for n in counts) or type(result.get("stage_ready")) is not bool:
        return "SOURCE_INVENTORY_UNKNOWN"
    roles=result.get("roles")
    if not isinstance(roles,list) or not all(isinstance(z,str) and ROLE.fullmatch(z) for z in roles) or len(set(roles))!=len(roles):
        return "SOURCE_INVENTORY_UNKNOWN"
    if result.get("candidate_manifest_current") is not True:
        return "SOURCE_ACQUISITION_RESULT_STALE_OR_MANIFEST_UNCONFIRMED"
    if result["stage_ready"]:
        return "SOURCE_STAGE_READY_REPORTED_NEEDS_ARTIFACT_VERIFICATION" if entries and all(n>0 for n in counts) and roles else "SOURCE_STAGE_CONTRADICTORY"
    if any(counts) or roles:
        return "SOURCE_PARTIAL_ACQUISITION_WITHOUT_READY_ARTIFACT"
    if entries:
        return "SOURCE_CANDIDATES_LISTED_NO_VERIFIED_MEDIA"
    if counts==[0,0,0] and not roles:
        return "SOURCE_NO_CANDIDATE_NO_VERIFIED_MEDIA"
    return "SOURCE_INVENTORY_UNKNOWN"

def report(root,ep,bridge_status):
    if not EP.fullmatch(ep) or not re.fullmatch(r"[A-Za-z_0-9]{2,90}",bridge_status):
        raise ValueError("UNSAFE_EPISODE_OR_BRIDGE_STATUS")
    episode=root/"episodes"
    state,_=bounded(episode/f"{ep}_Recovery_State.json")
    manifest,digest=bounded(episode/f"{ep}_Source_Candidates.json")
    production=classify(ep,state,manifest)
    gaps=manifest.get("source_gaps",[]) if manifest else []
    gaps=[z for z in gaps if isinstance(z,str) and ROLE.fullmatch(z)] if isinstance(gaps,list) else []
    return {"episode":ep,"source_gate":production,"candidate_manifest_raw_sha256":digest,
            "known_required_role_gaps":gaps,"production_stage":(state or {}).get("stage"),
            "formal_qa_record_present":(episode/f"{ep}_R3_Release_QA.json").is_file(),
            "private_drive_stage_record_present":(episode/f"{ep}_Drive_Staging.json").is_file(),
            "publication_receipt_present":(root/"published"/f"{ep}.json").is_file(),
            "bridge_preflight_status_reported_by_separate_gate":bridge_status,
            "make_handoff_tested_here":False,"counts_as_failed_search_evidence":False,
            "topic_switch_authorized":False,"publication_attempted":False}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--self-test",action="store_true")
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--preflight",type=Path)
    o=parser.parse_args()
    if o.self_test:
        unittest.main(argv=[__file__],exit=True,verbosity=1)
    x,_=bounded(o.preflight)
    if not x or x.get("write_performed") is not False: raise SystemExit("READ_ONLY_BRIDGE_REPORT_REQUIRED")
    print(json.dumps(report(o.root,x["episode"],x["status"]),sort_keys=True))

class SourceGateTests(unittest.TestCase):
    def setUp(self):
        self.state={"episode":"EP93","topic":"Test","acquired_source_count":0,"last_source_result":{
          "stage_ready":False,"candidate_manifest_current":True,"unique_downloaded_video_files":0,"verified_proxy_hashes":0,"roles":[]}}
        self.manifest={"episode":"EP93","topic":"Test","source_candidates":[],"source_gaps":["kiln","mixing"]}
    def label(self,expected):
        self.assertEqual(classify("EP93",self.state,self.manifest),expected)
    def test_empty_zero_is_not_an_exhausted_search(self):
        self.label("SOURCE_NO_CANDIDATE_NO_VERIFIED_MEDIA")
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/"episodes").mkdir()
            (p/"episodes/EP93_Recovery_State.json").write_text(json.dumps(self.state))
            (p/"episodes/EP93_Source_Candidates.json").write_text(json.dumps(self.manifest))
            x=report(p,"EP93","ELIGIBLE_DRY_RUN_ONLY")
            self.assertEqual(x["known_required_role_gaps"],["kiln","mixing"])
            self.assertTrue(all(x[k] is False for k in ("counts_as_failed_search_evidence","make_handoff_tested_here","topic_switch_authorized")))
    def test_green_and_no_source_remain_separate(self):
        self.state["last_source_result"]["stage_ready"]=True
        self.label("SOURCE_STAGE_CONTRADICTORY")
    def test_list_is_not_artifact(self):
        self.manifest["source_candidates"]=[{}]
        self.label("SOURCE_CANDIDATES_LISTED_NO_VERIFIED_MEDIA")
    def test_stale(self):
        self.state["last_source_result"]["candidate_manifest_current"]=False
        self.label("SOURCE_ACQUISITION_RESULT_STALE_OR_MANIFEST_UNCONFIRMED")
    def test_different_episode(self):
        self.manifest["episode"]="EP94"
        self.label("SOURCE_PREFLIGHT_EPISODE_OR_TOPIC_MISMATCH")
    def test_invalid_counts_and_roles_are_unknown(self):
        self.state["acquired_source_count"]=True
        self.label("SOURCE_INVENTORY_UNKNOWN")
        self.state["acquired_source_count"]=0
        self.state["last_source_result"]["roles"]=["mixing","mixing"]
        self.label("SOURCE_INVENTORY_UNKNOWN")
    def test_partial_media_is_not_ready(self):
        self.state["acquired_source_count"]=1
        self.label("SOURCE_PARTIAL_ACQUISITION_WITHOUT_READY_ARTIFACT")
    def test_unmeasured(self):
        self.state.pop("last_source_result")
        self.label("SOURCE_DISCOVERY_PENDING_EMPTY_MANIFEST")
    def test_json_ambiguous(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x.json";p.write_text('{"a":false,"a":true}')
            with self.assertRaisesRegex(ValueError,"DUPLICATE_JSON"): bounded(p)

if __name__=="__main__": main()
