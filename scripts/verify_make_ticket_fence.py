"""Validate the exact live release graph from an authenticated read-only Make GET."""
import json
from native_release_bridge import require

CHAIN = (11,25,24,23,22,21,20,19,4)
ATTEMPTS = {25:"{{13.result.claim_key}}",24:"tiktok:{{13.result.sourceKey}}",
            23:"instagram:{{13.result.sourceKey}}",22:"facebook:{{13.result.sourceKey}}",
            21:"youtube:{{13.result.sourceKey}}"}
IDS = (1,2,3,12,14,15,16,17,18,13,7,8,10,*CHAIN,5,6,9)
STORE = 218326
PROTOCOL = "mbl-drive-ticket-fence-v1"


def exact_live_code(source):
    """Only replace the CommonJS export shim with the inline Make return."""
    marker = '\nif (typeof module !== "undefined" && module.exports) module.exports = Object.assign(evaluatePreparedRelease, { driveReady });'
    require(source.count(marker)==1 and not source.split(marker)[1].strip()
            and "ticket_fence_protocol:" in source, "CANONICAL_MAKE_GATE_MISSING_OR_CHANGED")
    return source.split(marker)[0] + "\nreturn evaluatePreparedRelease(input);\n"


def verify_ticket_fence(raw, expected_source, *, armed):
    doc=raw.get("response",raw)
    bp=doc.get("blueprint",doc)
    if isinstance(bp,str): bp=json.loads(bp)
    flow=bp.get("flow")
    require(type(armed) is bool and isinstance(flow,list) and all(isinstance(m,dict) for m in flow)
            and tuple(m.get("id") for m in flow)==IDS and not any(m.get("routes") or m.get("onerror")
            for m in flow),"PUBLISHER_TOPOLOGY_CHANGED")
    by_id={m["id"]:m for m in flow}
    for i,key in ATTEMPTS.items():
        m=by_id[i]
        require(m.get("module")=="datastore:ExistRecord" and not m.get("disabled")
                and m.get("parameters",{}).get("datastore")==STORE
                and m.get("mapper",{}).get("key")==key,"AUTHORITATIVE_ATTEMPT_READ_CHANGED")
    for i,key in ((20,"{{13.result.ticket_fence_key}}"),(19,"{{13.result.claim_key}}")):
        m=by_id[i]
        require(m.get("module")=="datastore:AddRecord" and not m.get("disabled")
                and m.get("parameters",{}).get("datastore")==STORE
                and m.get("mapper",{}).get("key")==key
                and m.get("mapper",{}).get("overwrite") is False,"ATOMIC_NO_OVERWRITE_FENCE_CHANGED")
    expected=[{"a":f"{{{{{i}.exist}}}}","b":False,"o":"boolean:equal"} for i in (7,8,10,11,*ATTEMPTS)]
    expected.extend([{"a":"{{13.result.pass}}","b":"verified","o":"text:equal"},
                     {"a":"{{13.result.ticket_fence_protocol}}","b":PROTOCOL,"o":"text:equal"}])
    f=by_id[20].get("filter",{}).get("conditions")
    require(isinstance(f,list) and len(f)==1 and isinstance(f[0],list) and len(f[0])==len(expected)
            and all(x in f[0] for x in expected),"ATTEMPT_FENCE_FILTER_NOT_PROVEN")
    gate=by_id[13]
    require(gate.get("module")=="code:ExecuteCode" and not gate.get("disabled")
            and gate.get("mapper",{}).get("codeEditorJavascript")==exact_live_code(expected_source),
            "MAKE_CODE_DOES_NOT_MATCH_CHECKED_IN_CONTRACT")
    pub=by_id[4]
    require(pub.get("module")=="scenario-service:CallSubscenario"
            and pub.get("parameters",{}).get("scenario")=="SCN_7035615"
            and bool(pub.get("disabled",False)) is not armed,"MASTER_OR_ARMED_STATE_CHANGED")
    return True
