import copy
import unittest

from native_release_bridge import Blocked
from verify_make_ticket_fence import (
    ATTEMPTS, IDS, STORE, GATE_INPUTS, MASTER_PARAMS, MASTER_MAPPER, QUEUE_PARAMS, QUEUE_MAPPER,
    QUEUE_STATUS_MAPPER, QUEUE_READ_MAPPER, exact_live_code, verify_ticket_fence, verify_evidence_requests
)

FIX = 'function evaluatePreparedRelease(input) {return {ticket_fence_protocol:"mbl-drive-ticket-fence-v1"}}\nif (typeof module !== "undefined" && module.exports) module.exports = Object.assign(evaluatePreparedRelease, { driveReady });'
# Independent fixture from the six HTTP modules read back on the disarmed clock.
REAL_EVIDENCE = [{'id': 12,
  'module': 'http:MakeRequest',
  'version': 4,
  'parameters': {'authenticationType': 'noAuth'},
  'mapper': {'url': 'https://raw.githubusercontent.com/cloud424/motion-blueprint-lab-render/main/published/{{3.result.previousEpisode}}.json',
             'method': 'get',
             'headers': [{'name': 'Accept', 'value': 'application/json'}],
             'timeout': 25,
             'shareCookies': False,
             'parseResponse': True,
             'allowRedirects': True,
             'stopOnHttpError': False,
             'requestCompressedContent': True}},
 {'id': 14,
  'module': 'http:MakeRequest',
  'version': 4,
  'parameters': {'authenticationType': 'noAuth'},
  'mapper': {'url': 'https://raw.githubusercontent.com/cloud424/motion-blueprint-lab-render/main/editorial/Make_Drive_Release_Policy.json',
             'method': 'get',
             'headers': [{'name': 'Accept', 'value': 'application/json'}],
             'timeout': 25,
             'shareCookies': False,
             'parseResponse': True,
             'allowRedirects': False,
             'stopOnHttpError': False,
             'requestCompressedContent': True}},
 {'id': 15,
  'module': 'http:MakeRequest',
  'version': 4,
  'parameters': {'authenticationType': 'noAuth'},
  'mapper': {'url': 'https://raw.githubusercontent.com/cloud424/motion-blueprint-lab-render/main/episodes/{{3.result.episode}}_Make_Drive_Handoff.json',
             'method': 'get',
             'headers': [{'name': 'Accept', 'value': 'application/json'}],
             'timeout': 25,
             'shareCookies': False,
             'parseResponse': True,
             'allowRedirects': False,
             'stopOnHttpError': False,
             'requestCompressedContent': True}},
 {'id': 16,
  'module': 'http:MakeRequest',
  'version': 4,
  'parameters': {'authenticationType': 'noAuth'},
  'mapper': {'url': 'https://raw.githubusercontent.com/cloud424/motion-blueprint-lab-render/main/episodes/{{3.result.episode}}_Drive_Staging.json',
             'method': 'get',
             'headers': [{'name': 'Accept', 'value': 'application/json'}],
             'timeout': 25,
             'shareCookies': False,
             'parseResponse': True,
             'allowRedirects': False,
             'stopOnHttpError': False,
             'requestCompressedContent': True}},
 {'id': 17,
  'module': 'http:MakeRequest',
  'version': 4,
  'parameters': {'authenticationType': 'noAuth'},
  'mapper': {'url': 'https://raw.githubusercontent.com/cloud424/motion-blueprint-lab-render/main/episodes/{{3.result.episode}}_R3_Release_QA.json',
             'method': 'get',
             'headers': [{'name': 'Accept', 'value': 'application/json'}],
             'timeout': 25,
             'shareCookies': False,
             'parseResponse': True,
             'allowRedirects': True,
             'stopOnHttpError': False,
             'requestCompressedContent': True}},
 {'id': 18,
  'module': 'http:MakeRequest',
  'version': 4,
  'parameters': {'authenticationType': 'noAuth'},
  'mapper': {'url': 'https://raw.githubusercontent.com/cloud424/motion-blueprint-lab-render/main/episodes/{{3.result.episode}}_Recovery_State.json',
             'method': 'get',
             'headers': [{'name': 'Accept', 'value': 'application/json'}],
             'timeout': 25,
             'shareCookies': False,
             'parseResponse': True,
             'allowRedirects': True,
             'stopOnHttpError': False,
             'requestCompressedContent': True}}]

def fixture(disabled=True):
    m={i:{"id":i} for i in IDS}
    for item in REAL_EVIDENCE:
        m[item["id"]].update(copy.deepcopy(item))
    for i,key in ATTEMPTS.items():
        m[i].update(module="datastore:ExistRecord",parameters={"datastore":STORE},mapper={"key":key})
    for i,key in ((20,"ticket_fence_key"),(19,"claim_key")):
        m[i].update(module="datastore:AddRecord",parameters={"datastore":STORE},
                    mapper={"key":"{{13.result."+key+"}}","overwrite":False})
    f=[{"a":f"{{{{{i}.exist}}}}","b":False,"o":"boolean:equal"} for i in (7,8,10,11,*ATTEMPTS)]
    f += [{"a":"{{13.result.pass}}","b":"verified","o":"text:equal"},
          {"a":"{{13.result.ticket_fence_protocol}}","b":"mbl-drive-ticket-fence-v1","o":"text:equal"}]
    m[20]["filter"]={"conditions":[f]}
    m[13].update(module="code:ExecuteCode",mapper={"codeEditorJavascript":exact_live_code(FIX),
          "inputFormat":"editor", "language":"javascript", "input":[{"name":k,"value":v} for k,v in GATE_INPUTS.items()]})
    m[2].update(module="datastore:SearchRecord",parameters=copy.deepcopy(QUEUE_PARAMS),mapper=copy.deepcopy(QUEUE_MAPPER))
    for i,mod,bound in ((5,"datastore:UpdateRecord",QUEUE_STATUS_MAPPER),(6,"datastore:GetRecord",QUEUE_READ_MAPPER)):
        m[i].update(module=mod,parameters={"datastore":201478},mapper=copy.deepcopy(bound))
    m[4].update(module="scenario-service:CallSubscenario",parameters=copy.deepcopy(MASTER_PARAMS),mapper=copy.deepcopy(MASTER_MAPPER),disabled=disabled)
    return {"response":{"blueprint":{"flow":list(m.values())}}},m

class FenceEvidence(unittest.TestCase):
    def test_both_disarmed_and_armed_have_exact_same_scope(self):
        self.assertTrue(verify_ticket_fence(fixture()[0],FIX,armed=False))
        self.assertTrue(verify_ticket_fence(fixture(False)[0],FIX,armed=True))
        with self.assertRaisesRegex(Blocked,"ARMED_STATE"):
            verify_ticket_fence(fixture()[0],FIX,armed=True)
    def test_live_evidence_reads_and_drift(self):
        self.assertIsNone(verify_evidence_requests({m["id"]: m for m in REAL_EVIDENCE}))
        for selected in (12, 14, 15, 16, 17, 18):
            for drift in ("url", "method", "auth", "redirect", "disabled", "parser", "headers"):
                doc, modules = fixture()
                m = modules[selected]
                if drift == "url": m["mapper"]["url"] = m["mapper"]["url"].replace("/main/", "/old-release/")
                if drift == "method": m["mapper"]["method"] = "post"
                if drift == "auth": m["parameters"] = {"authenticationType": "oauth"}
                if drift == "redirect": m["mapper"]["allowRedirects"] = not m["mapper"]["allowRedirects"]
                if drift == "disabled": m["disabled"] = True
                if drift == "parser": m["mapper"]["parseResponse"] = 1
                if drift == "headers": m["mapper"]["headers"] = []
                with self.subTest(selected=selected, drift=drift):
                    with self.assertRaisesRegex(Blocked, f"EVIDENCE_READ_BINDING_CHANGED_{selected}$"):
                        verify_ticket_fence(doc,FIX,armed=False)

    def test_no_replay_on_topology_change(self):
        for what in ("reorder","skip","error_branch"):
            doc,m=fixture()
            flow=doc["response"]["blueprint"]["flow"]
            if what=="reorder":
                a,b=flow.index(m[20]),flow.index(m[19])
                flow[a],flow[b]=flow[b],flow[a]
            if what=="skip": flow.remove(m[23])
            if what=="error_branch": m[20]["onerror"]=[m[4]]
            with self.assertRaisesRegex(Blocked,"TOPOLOGY"):
                verify_ticket_fence(doc,FIX,armed=False)
    def test_not_atomic(self):
        doc,m=fixture()
        m[20]["mapper"]["overwrite"]=True
        with self.assertRaisesRegex(Blocked,"NO_OVERWRITE"):
            verify_ticket_fence(doc,FIX,armed=False)
    def test_wrong_attempt_key_or_store(self):
        doc,m=fixture();m[24]["parameters"]["datastore"]=99999
        with self.assertRaisesRegex(Blocked,"ATTEMPT_READ"):
            verify_ticket_fence(doc,FIX,armed=False)
    def test_or_filter_not_a_guard(self):
        doc,m=fixture();m[20]["filter"]["conditions"].append([{"a":"1","b":"1","o":"text:equal"}])
        with self.assertRaisesRegex(Blocked,"FENCE_FILTER"):
            verify_ticket_fence(doc,FIX,armed=False)
    def test_checked_in_code_and_exact_master(self):
        doc,m=fixture();m[13]["mapper"]["codeEditorJavascript"]+="/* bypass */"
        with self.assertRaisesRegex(Blocked,"CHECKED_IN"):
            verify_ticket_fence(doc,FIX,armed=False)
        doc,m=fixture();m[4]["parameters"]["scenario"]="SCN_0000000"
        with self.assertRaisesRegex(Blocked,"MASTER"):
            verify_ticket_fence(doc,FIX,armed=False)

    def test_exact_bytes_and_identity_remain_bound_at_master(self):
        for k,v in [("videoUrl","{{3.data.staleUrl}}"),("sourceKey","{{2.data.slug}}"),
                    ("episode","EP12"),("licenseVerified","YES")]:
            doc,m=fixture()
            m[4]["mapper"]["data"][k]=v
            with self.assertRaisesRegex(Blocked,"MASTER_RELEASE_BINDING"):
                verify_ticket_fence(doc,FIX,armed=False)
        doc,m=fixture();m[4]["mapper"]["data"]["unexpected"]="value"
        with self.assertRaisesRegex(Blocked,"MASTER_RELEASE_BINDING"):
            verify_ticket_fence(doc,FIX,armed=False)
    def test_gate_cannot_swap_input_or_duplicate_a_binding(self):
        for name in ("outputUrl","deliveryUrlSha256","handoff","qaHttp","queueKey"):
            doc,m=fixture()
            next(x for x in m[13]["mapper"]["input"] if x["name"]==name)["value"]="{{999.data}}"
            with self.assertRaisesRegex(Blocked,"GATE_INPUT_BINDING"):
                verify_ticket_fence(doc,FIX,armed=False)
        doc,m=fixture();m[13]["mapper"]["input"][1]=m[13]["mapper"]["input"][0].copy()
        with self.assertRaisesRegex(Blocked,"GATE_INPUT_BINDING"):
            verify_ticket_fence(doc,FIX,armed=False)
    def test_only_this_head_is_read_and_only_its_status_acknowledged(self):
        doc,m=fixture();m[2]["parameters"]["limit"]=2
        with self.assertRaisesRegex(Blocked,"QUEUE_READ_BINDING"):
            verify_ticket_fence(doc,FIX,armed=False)
        for i,k,v in ((5,"key","EP12"),(5,"upsert",True),(6,"key","{{3.key}}")):
            doc,m=fixture();m[i]["mapper"][k]=v
            with self.assertRaisesRegex(Blocked,"ACKNOWLEDGEMENT_BINDING"):
                verify_ticket_fence(doc,FIX,armed=False)
        doc,m=fixture();m[5]["mapper"]["data"]["status"]="published"
        with self.assertRaisesRegex(Blocked,"ACKNOWLEDGEMENT_BINDING"):
            verify_ticket_fence(doc,FIX,armed=False)

if __name__=="__main__":unittest.main()
