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


# Each Make evidence input must request the matching canonical record on main.
# A correct JS input key alone does not validate the HTTP source it consumes.
EVIDENCE_ROOT = 'https://raw.githubusercontent.com/cloud424/motion-blueprint-lab-render/main/'
EVIDENCE_PATHS = {
    12: 'published/{{3.result.previousEpisode}}.json',
    14: 'editorial/Make_Drive_Release_Policy.json',
    15: 'episodes/{{3.result.episode}}_Make_Drive_Handoff.json',
    16: 'episodes/{{3.result.episode}}_Drive_Staging.json',
    17: 'episodes/{{3.result.episode}}_R3_Release_QA.json',
    18: 'episodes/{{3.result.episode}}_Recovery_State.json',
}


def verify_evidence_requests(by_id):
    for mid, path in EVIDENCE_PATHS.items():
        m = by_id[mid]
        mapper = m.get('mapper')
        expected = {
            'url': EVIDENCE_ROOT + path,
            'headers': [{'name': 'Accept', 'value': 'application/json'}],
            'method': 'get', 'timeout': 25, 'shareCookies': False,
            'parseResponse': True, 'allowRedirects': mid in {12, 17, 18},
            'stopOnHttpError': False, 'requestCompressedContent': True,
        }
        require(m.get('module') == 'http:MakeRequest' and m.get('version') == 4
                and not m.get('disabled') and m.get('parameters') == {'authenticationType': 'noAuth'}
                and isinstance(mapper, dict) and mapper.keys() == expected.keys()
                and all(type(mapper[k]) is type(v) and mapper[k] == v for k,v in expected.items()),
                'GITHUB_EVIDENCE_READ_BINDING_CHANGED_' + str(mid))


# Known release bindings observed on the disconnected Motion Blueprint Lab clock.
QUEUE_PARAMS = {'limit': 1, 'datastore': 201478, 'continueWhenNoRes': True}
QUEUE_MAPPER = {'sort': [{'key': 'episode', 'order': 1}],
 'filter': [[{'a': 'status', 'b': 'ready_for_autopublish', 'o': 'text:equal'},
             {'a': 'approval', 'b': 'approved', 'o': 'text:equal'}]]}
GATE_INPUTS = {'episode': '{{3.result.episode}}',
 'queueKey': '{{2.key}}',
 'deliveryUrlSha256': '{{sha256(2.data.outputUrl)}}',
 'slug': '{{2.data.slug}}',
 'outputUrl': '{{2.data.outputUrl}}',
 'status': '{{2.data.status}}',
 'approval': '{{2.data.approval}}',
 'licenseVerified': '{{2.data.licenseVerified}}',
 'qualityVerified': '{{2.data.qualityVerified}}',
 'uniqueVerified': '{{2.data.uniqueVerified}}',
 'originalityVerified': '{{2.data.originalityVerified}}',
 'owner': '{{14.data}}',
 'ownerHttp': '{{14.statusCode}}',
 'predecessor': '{{12.data}}',
 'predecessorHttp': '{{12.statusCode}}',
 'driveStage': '{{16.data}}',
 'driveStageHttp': '{{16.statusCode}}',
 'handoff': '{{15.data}}',
 'handoffHttp': '{{15.statusCode}}',
 'qa': '{{17.data}}',
 'qaHttp': '{{17.statusCode}}',
 'liveState': '{{18.data}}',
 'liveStateHttp': '{{18.statusCode}}'}
MASTER_PARAMS = {'scenario': 'SCN_7035615', 'shouldWaitForExecutionEnd': False}
MASTER_MAPPER = {'data': {'episode': '{{13.result.episode}}',
          'approval': '{{2.data.approval}}',
          'videoUrl': '{{2.data.outputUrl}}',
          'sourceKey': '{{13.result.sourceKey}}',
          'sourceUrl': '{{13.result.sourceUrl}}',
          'videoTitle': '{{13.result.title}}',
          'uniqueVerified': '{{2.data.uniqueVerified}}',
          'licenseVerified': '{{2.data.licenseVerified}}',
          'qualityVerified': '{{2.data.qualityVerified}}',
          'videoDescription': '{{13.result.description}}',
          'originalityVerified': '{{2.data.originalityVerified}}'}}
QUEUE_STATUS_MAPPER = {'key': '{{2.key}}',
 'data': {'status': 'dispatched_pending_public_verification',
          'lastUpdated': '{{formatDate(now; "YYYY-MM-DD"; "Asia/Taipei")}}'},
 'upsert': False,
 'overwriteArrays': False}
QUEUE_READ_MAPPER = {'key': '{{2.key}}', 'returnWrapped': True}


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
    verify_evidence_requests(by_id)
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
    # Exact code alone is insufficient: Make can bind different input values or
    # pass a different file to the child without modifying the JS source.
    gate_map=gate.get("mapper",{})
    inputs=gate_map.get("input")
    require(gate_map.get("language")=="javascript" and gate_map.get("inputFormat")=="editor"
            and isinstance(inputs,list) and len(inputs)==len(GATE_INPUTS)
            and all(isinstance(x,dict) and set(x)=={"name","value"} and isinstance(x["name"],str)
                    and isinstance(x["value"],str) for x in inputs)
            and len({x["name"] for x in inputs})==len(inputs)
            and {x["name"]: x["value"] for x in inputs}==GATE_INPUTS, "GATE_INPUT_BINDING_CHANGED")
    queue=by_id[2]
    opts=queue.get("parameters",{})
    require(queue.get("module")=="datastore:SearchRecord" and not queue.get("disabled")
            and opts==QUEUE_PARAMS and type(opts.get("limit")) is int and opts.get("continueWhenNoRes") is True
            and queue.get("mapper")==QUEUE_MAPPER, "AUTHORIZED_QUEUE_READ_BINDING_CHANGED")
    for i,kind,mapper in ((5,"datastore:UpdateRecord",QUEUE_STATUS_MAPPER),
                          (6,"datastore:GetRecord",QUEUE_READ_MAPPER)):
        m=by_id[i]
        require(m.get("module")==kind and not m.get("disabled")
                and m.get("parameters")=={"datastore":QUEUE_PARAMS["datastore"]}
                and m.get("mapper")==mapper and (i!=5 or
                 (m["mapper"].get("upsert") is False and m["mapper"].get("overwriteArrays") is False)),
                "QUEUE_ACKNOWLEDGEMENT_BINDING_CHANGED")
    pub=by_id[4]
    require(pub.get("module")=="scenario-service:CallSubscenario"
            and pub.get("parameters")==MASTER_PARAMS
            and pub.get("parameters",{}).get("shouldWaitForExecutionEnd") is False
            and bool(pub.get("disabled",False)) is not armed,"MASTER_OR_ARMED_STATE_CHANGED")
    require(pub.get("mapper")==MASTER_MAPPER,"MASTER_RELEASE_BINDING_CHANGED")
    return True
