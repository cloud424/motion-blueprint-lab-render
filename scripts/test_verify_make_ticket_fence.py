import copy
import unittest

from native_release_bridge import Blocked
from verify_make_ticket_fence import ATTEMPTS, IDS, STORE, exact_live_code, verify_ticket_fence

FIX = 'function evaluatePreparedRelease(input) {return {ticket_fence_protocol:"mbl-drive-ticket-fence-v1"}}\nif (typeof module !== "undefined" && module.exports) module.exports = Object.assign(evaluatePreparedRelease, { driveReady });'
def fixture(disabled=True):
    m={i:{"id":i} for i in IDS}
    for i,key in ATTEMPTS.items():
        m[i].update(module="datastore:ExistRecord",parameters={"datastore":STORE},mapper={"key":key})
    for i,key in ((20,"ticket_fence_key"),(19,"claim_key")):
        m[i].update(module="datastore:AddRecord",parameters={"datastore":STORE},
                    mapper={"key":"{{13.result."+key+"}}","overwrite":False})
    f=[{"a":f"{{{{{i}.exist}}}}","b":False,"o":"boolean:equal"} for i in (7,8,10,11,*ATTEMPTS)]
    f += [{"a":"{{13.result.pass}}","b":"verified","o":"text:equal"},
          {"a":"{{13.result.ticket_fence_protocol}}","b":"mbl-drive-ticket-fence-v1","o":"text:equal"}]
    m[20]["filter"]={"conditions":[f]}
    m[13].update(module="code:ExecuteCode",mapper={"codeEditorJavascript":exact_live_code(FIX)})
    m[4].update(module="scenario-service:CallSubscenario",parameters={"scenario":"SCN_7035615"},disabled=disabled)
    return {"response":{"blueprint":{"flow":list(m.values())}}},m

class FenceEvidence(unittest.TestCase):
    def test_both_disarmed_and_armed_have_exact_same_scope(self):
        self.assertTrue(verify_ticket_fence(fixture()[0],FIX,armed=False))
        self.assertTrue(verify_ticket_fence(fixture(False)[0],FIX,armed=True))
        with self.assertRaisesRegex(Blocked,"ARMED_STATE"):
            verify_ticket_fence(fixture()[0],FIX,armed=True)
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

if __name__=="__main__":unittest.main()
