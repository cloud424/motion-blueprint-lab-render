#!/usr/bin/env python3
"""Retry only one definitively failed child whose publishing operation never began.
A missing dedup key, a timeout or a successful Make run is not proof of absence.
Never replay master, clear dedup, or retry an ambiguous publishing-module error.
"""
import argparse, json, os, re, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
from pathlib import Path
from native_release_bridge import make_json, MakeApi, Blocked, require, read, media_matches, exact_qa, native_stage, MAKE, TEAM, QUEUE, FLAGS
from native_dispatch import CHILDREN, MASTER, DISPATCHED, SITES, ROOT, persist, utcnow, preflight
from publication_copy import build as build_publication_copy, fingerprint as copy_fingerprint

EID=re.compile(r"[a-f0-9]{32}")
ATTEMPT_STORE=218326
GUARD_MODULE=8
GUARD_REVISION="mbl-atomic-attempt-v1"
# From the actual installed child blueprints. Refuse changed module layouts;
# identity check is done before any recovery call.
EXPECTED={
 "youtube":{"publish":4,"pre":{1,2,3,6},"module":"youtube:uploadVideo"},
 "facebook":{"publish":4,"pre":{1,3},"module":"facebook-pages:uploadAReel"},
 "instagram":{"publish":4,"pre":{1,3},"module":"instagram-business:CreateAReelPost"},
 "tiktok":{"publish":4,"pre":{1,2,3,7},"module":"http:MakeRequest"},
}

def request(api,method,path,body=None):
    # Read-only logs, blueprint and execution details, or a single child run.
    ids="|".join(str(x) for x in CHILDREN.values())
    if method=="GET":
        ok=re.fullmatch(r"/scenarios/("+ids+"|"+str(MASTER)+r")/(?:executions/[a-f0-9]{32}|logs/[a-f0-9]{32}|blueprint|modules/4/logs(?:\?pg%5Blimit%5D=50&pg%5Boffset%5D=0&pg%5BsortBy%5D=timestamp&pg%5BsortDir%5D=desc)?)",path)
    else:
        ok=method=="POST" and re.fullmatch(r"/scenarios/("+ids+r")/run",path)
    require(ok,"CHILD_RECOVERY_API_OUT_OF_SCOPE")
    req=urllib.request.Request(MAKE+path,method=method,data=json.dumps(body).encode() if body is not None else None,headers={
        "Authorization":"Token "+api._token,"Accept":"application/json","Content-Type":"application/json","User-Agent":"MBL-child-recovery"})
    try:
        return make_json(api._opener,req,50)
    except urllib.error.HTTPError as e:raise Blocked("CHILD_RECOVERY_HTTP_"+str(e.code)+"_"+path.split("?")[0]) from None
    except (OSError,ValueError) as e:raise Blocked("CHILD_RECOVERY_RESPONSE_UNKNOWN_"+type(e).__name__) from None

def execution(api,sid,eid):
    require(isinstance(eid,str) and EID.fullmatch(eid),"CHILD_EXECUTION_ID_INVALID")
    return request(api,"GET",f"/scenarios/{sid}/executions/{eid}")

def normalize(result):
    # Only accept explicit documented execution status, not absence of output.
    e=result.get("execution",result)
    status=str(e.get("status","")).lower()
    out=result.get("outputs",result.get("output",e.get("outputs",e.get("output"))))
    err=result.get("error",e.get("error"))
    return e,status,out,err

def child_ids(api,intent):
    old=intent.get("child_execution_ids")
    if old is not None:
        require(set(old)==set(SITES) and len(set(old.values()))==4 and all(EID.fullmatch(str(x)) for x in old.values()),"CHILD_IDS_INVALID")
        return old
    eid=intent.get("master_execution_id")
    e,status,outputs,err=normalize(execution(api,MASTER,eid))
    require(str(status) in {"1","success"} and isinstance(outputs,dict),"MASTER_NOT_FINISHED_OR_OUTPUTS_UNKNOWN")
    require(outputs.get("episode")==intent["episode"] and outputs.get("videoUrl")==intent["cloudinary_url"] and outputs.get("status")=="dispatch-accepted-not-public-verified","MASTER_OUTPUT_EPISODE_MISMATCH")
    ids={k:outputs.get(k+"ExecutionId") for k in SITES}
    require(all(isinstance(x,str) and EID.fullmatch(x) for x in ids.values()) and len(set(ids.values()))==4,"MASTER_CHILD_EXECUTION_IDS_UNAVAILABLE")
    return ids

def blueprint_flow(raw):
    bp=raw.get("response",raw).get("blueprint")
    if isinstance(bp,str):
        try:bp=json.loads(bp)
        except ValueError:return False
    if not isinstance(bp,dict):return None
    # Only a linear installed child blueprint, no hidden alternate routes.
    flow=bp.get("flow")
    if not isinstance(flow,list) or any(not isinstance(x,dict) or x.get("routes") or x.get("onerror") or x.get("branches") for x in flow):return None
    return flow

def blueprint_ok(raw,site):
    flow=blueprint_flow(raw)
    if not flow:return False
    ids=[x.get("id") for x in flow]
    cfg=EXPECTED[site]
    if ids.count(cfg["publish"])!=1:return False
    pos=ids.index(cfg["publish"])
    return set(ids[:pos])==cfg["pre"] and flow[pos].get("module")==cfg["module"]

def guarded_blueprint(raw,site):
    flow=blueprint_flow(raw)
    if not flow:return False
    ids=[x.get("id") for x in flow]
    cfg=EXPECTED[site]
    if len(ids)!=len(set(ids)) or ids.count(4)!=1 or ids.count(GUARD_MODULE)!=1:return False
    pos=ids.index(4)
    if pos<1 or ids[pos-1]!=GUARD_MODULE or set(ids[:pos-1])!=cfg["pre"]:return False
    pub=flow[pos];g=flow[pos-1]
    if pub.get("module")!=cfg["module"] or g.get("module")!="datastore:AddRecord":return False
    if g.get("parameters",{}).get("datastore")!=ATTEMPT_STORE:return False
    mapper=g.get("mapper",{})
    if mapper.get("key")!=site+":{{1.sourceKey}}" or mapper.get("overwrite") is not False:return False
    if g.get("disabled") or g.get("flags",{}).get("disabled"):return False
    # Existing publisher QA filters must still be enforced before the lock.
    # YouTube checks QA/account/dedup at its preceding download stage.
    if site!="youtube" and (not pub.get("filter") or g.get("filter")!=pub.get("filter")):return False
    if site=="youtube" and not next((x.get("filter") for x in flow if x.get("id")==3),None):return False
    return True

def guard_contract(api):
    require(all(guarded_blueprint(request(api,"GET",f"/scenarios/{sid}/blueprint"),site) for site,sid in CHILDREN.items()),"ATOMIC_CHILD_GUARD_MISSING_OR_CHANGED")
    # Prove authorized access to the exact dedicated store before dispatch.
    rows=api.records(ATTEMPT_STORE)
    require(all(isinstance(x.get("key"),str) for x in rows),"ATTEMPT_LOCK_STORE_INVALID")
    return {"revision":GUARD_REVISION,"data_store":ATTEMPT_STORE,"guard_module":GUARD_MODULE}

def lock_present(api,site,key):
    require(site in SITES and re.fullmatch(r"motionblueprintlab:EP[0-9]{2,}:[a-z0-9_-]+",key),"ATTEMPT_LOCK_KEY_INVALID")
    target=site+":"+key
    return any(x["key"]==target for x in api.records(ATTEMPT_STORE))

def guarded_failure(detail,blueprint,site,contract,has_lock):
    _,status,_,_=normalize(detail)
    return (status in {"3","error"} and not has_lock and
            contract=={"revision":GUARD_REVISION,"data_store":ATTEMPT_STORE,"guard_module":GUARD_MODULE}
            and guarded_blueprint(blueprint,site))

def module_logs(api,sid):
    # Make's documented module-log pagination uses offset and a bounded limit.
    # The previous 100-item query returned HTTP 400 in the live EP10 regression.
    base=f"/scenarios/{sid}/modules/4/logs"
    try:
        return request(api,"GET",base+"?pg%5Blimit%5D=50&pg%5Boffset%5D=0&pg%5BsortBy%5D=timestamp&pg%5BsortDir%5D=desc")
    except Blocked as exc:
        if not str(exc).startswith("CHILD_RECOVERY_HTTP_400_"):raise
        # Default pagination may be supported. Recovery still requires proven
        # first-page ordering and coverage; a successful GET alone is not proof.
        return request(api,"GET",base)

def timestamp(v):
    if not isinstance(v,str):raise ValueError("timestamp missing")
    dt=datetime.fromisoformat(v.replace("Z","+00:00"))
    if dt.tzinfo is None:raise ValueError("timezone missing")
    return dt.astimezone(timezone.utc)

def covered_module_log_page(ops,site,eid,started,finished,now):
    items=ops.get("moduleLogs")
    pg=ops.get("pg")
    if not isinstance(items,list) or not items or not isinstance(pg,dict):return False
    if pg.get("offset")!=0 or pg.get("sortBy")!="timestamp" or pg.get("sortDir")!="desc":return False
    if not isinstance(pg.get("limit"),int) or not 1<=pg["limit"]<=50 or len(items)>pg["limit"]:return False
    try:
        if now<finished+timedelta(minutes=10):return False
        times=[]
        for x in items:
            if x.get("scenarioId")!=CHILDREN[site] or x.get("teamId")!=TEAM or not EID.fullmatch(str(x.get("executionId",""))):return False
            if x["executionId"]==eid:return False
            times.append(timestamp(x.get("timestamp")))
        # Never infer absence from an empty, truncated or too recent page.
        return times==sorted(times,reverse=True) and times[-1]<=started and times[0]<=now
    except (ValueError,KeyError,TypeError,AttributeError):return False

def safe_failure(detail,log,ops,site,eid,blueprint,now=None):
    e,status,out,err=normalize(detail)
    if str(status) not in {"3","error"} or not isinstance(err,dict) or out:return False
    if e.get("id",e.get("executionId"))!=eid:return False
    sl=log.get("scenarioLog")
    if not isinstance(sl,dict) or sl.get("id")!=eid or str(sl.get("status")) not in {"3","error"} or not isinstance(sl.get("duration"),(int,float)):return False
    module=err.get("moduleId")
    if module not in EXPECTED[site]["pre"]:return False
    if not blueprint_ok(blueprint,site):return False
    # Absence must be backed by an explicit complete module-log response covering
    # the failed execution interval. A truncated/missing page is never evidence.
    try:
        started=timestamp(e.get("startedAt",sl.get("startedAt",sl.get("timestamp"))))
        finished=started+timedelta(milliseconds=sl["duration"])
        if not covered_module_log_page(ops,site,eid,started,finished,now or datetime.now(timezone.utc)):return False
    except (ValueError,TypeError,OverflowError):return False
    # Require explicit terminal operation details; an error module ID on its own
    # cannot exclude a prior publishing cycle. Only single-cycle executions.
    cycles=e.get("cyclesTotal",detail.get("cyclesTotal",sl.get("cyclesTotal")))
    if cycles!=1:return False
    return True

def run_recovery(api,ep,row,intent,presence):
    if all(presence.values()):return
    require(row["data"]["status"] in DISPATCHED,"RECOVERY_QUEUE_NOT_LOCKED")
    require(intent and intent.get("master_execution_id") and intent.get("episode")==ep,"NO_EXACT_MASTER_INTENT")
    state=read(ROOT/f"{ep}_Recovery_State.json");q=read(ROOT/f"{ep}_R3_Release_QA.json")
    if state.get("stage")=="publication_verification":state=dict(state,stage="render_qa")
    st=read(ROOT/f"{ep}_Native_Staging.json");bridge=read(ROOT/f"{ep}_Native_Bridge.json")
    cap=read(ROOT/f"{ep}_Caption_Pixel_QA.json");motion=read(ROOT/f"{ep}_Motion_Signal_QA.json")
    digest,size,key=preflight(ep,state,q,st,bridge,row,cap,motion)
    require(intent.get("sourceKey")==key and intent.get("source_sha256")==digest and intent.get("cloudinary_url")==st["cloudinary_url"],"RECOVERY_INTENT_MEDIA_MISMATCH")
    require(not Path("published",ep+".json").exists(),"ALREADY_PUBLIC")
    ids=child_ids(api,intent)
    ip=ROOT/f"{ep}_Makeup_Dispatch.json"
    if intent.get("child_execution_ids")!=ids:
        intent["child_execution_ids"]=ids;persist(ip,intent)
    for site in SITES:
        if presence[site]:continue
        sid=CHILDREN[site]
        retries=intent.setdefault("child_retries",{}).setdefault(site,[])
        if retries and not retries[-1].get("execution_id"):
            print(ep,site,"CHILD_RETRY_RESPONSE_UNKNOWN_NO_REPLAY");continue
        eid=retries[-1]["execution_id"] if retries else ids[site]
        detail=execution(api,sid,eid)
        _,status,_,err=normalize(detail)
        if str(status) not in {"3","error"}:
            print(ep,site,"WAIT_EXISTING_CHILD_OR_DEDUP",str(status));continue
        bp=request(api,"GET",f"/scenarios/{sid}/blueprint")
        if intent.get("attempt_lock_contract"):
            contract=guard_contract(api)
            if not guarded_failure(detail,bp,site,intent["attempt_lock_contract"],lock_present(api,site,key)) or contract!=intent["attempt_lock_contract"]:
                print(ep,site,"BLOCKED_ATTEMPT_LOCK_PRESENT_OR_GUARD_CHANGED");continue
            failure_method="terminal_child_error_and_atomic_prepublication_lock_absent"
        else:
            log=request(api,"GET",f"/scenarios/{sid}/logs/{eid}")
            ops=module_logs(api,sid)
            if not safe_failure(detail,log,ops,site,eid,bp):
                print(ep,site,"BLOCKED_NO_DEFINITIVE_PREPUBLICATION_FAILURE_EVIDENCE");continue
            failure_method="legacy_exact_prepublication_log" 
        require(media_matches(st["cloudinary_url"],digest,size),"RECOVERY_MEDIA_UNAVAILABLE")
        require(api.fresh(ep,row["key"])==row["data"],"RECOVERY_QUEUE_CHANGED")
        require(not api.dedup_presence(key)[site],"RECOVERY_DEDUP_PRESENT")
        if intent.get("attempt_lock_contract"):require(not lock_present(api,site,key),"ATTEMPT_LOCK_APPEARED")
        proof={"previous_execution_id":eid,"failure_module_id":(err or {}).get("moduleId"),"failure_method":failure_method,"status":"attempt_started_no_replay","attempted_utc":utcnow()}
        retries.append(proof);persist(ip,intent)
        # This is the only non-idempotent call. It uses existing child guards and
        # only the exact failed site's verified sourceKey and media.
        title,desc,credit=build_publication_copy(ep,q)
        require(intent.get("publication_copy_sha256")==copy_fingerprint(title,desc,credit),"RECOVERY_PUBLIC_COPY_CHANGED_OR_UNBOUND")
        result=request(api,"POST",f"/scenarios/{sid}/run",{"responsive":False,"data":{
            "videoUrl":st["cloudinary_url"],"videoTitle":title,"videoDescription":desc,
            "sourceKey":key,"sourceUrl":credit,**{x:"verified" for x in FLAGS}}})
        new=result.get("executionId")
        require(isinstance(new,str) and EID.fullmatch(new) and new!=eid,"RETRY_EXECUTION_UNKNOWN")
        proof.update(status="accepted_native_verification_pending",execution_id=new)
        persist(ip,intent);print(ep,site,"SINGLE_CHILD_RETRY_ACCEPTED",new)
        # At most one retry per run; subsequent polls continue safely without
        # a lifetime retry limit. Never send a second master.
        return
    raise Blocked("NO_SAFE_CHILD_RETRY_AVAILABLE")

def selftest():
    eid="a"*32; site="youtube"
    detail={"execution":{"id":eid,"status":3,"cyclesTotal":1,"startedAt":"2026-12-04T00:00:00Z"},"error":{"moduleId":3}}
    log={"scenarioLog":{"id":eid,"status":3,"duration":400}}
    ops={"moduleLogs":[{"executionId":"b"*32,"scenarioId":CHILDREN[site],"teamId":TEAM,"timestamp":"2026-12-03T23:50:00Z"}],"pg":{"limit":50,"offset":0,"sortBy":"timestamp","sortDir":"desc"}}
    now=timestamp("2026-12-04T01:00:00Z")
    bp={"blueprint":{"flow":[{"id":i,"module":EXPECTED[site]["module"] if i==4 else "pre"} for i in [1,2,6,3,4,7,5]]}}
    assert safe_failure(detail,log,ops,site,eid,bp,now)
    assert not safe_failure(detail,log,ops,site,eid,bp,timestamp("2026-12-04T00:05:00Z"))
    assert not safe_failure(detail,log,{"moduleLogs":[],"pg":ops["pg"]},site,eid,bp,now)
    assert not safe_failure(detail,log,{"moduleLogs":[dict(ops["moduleLogs"][0],timestamp="2026-12-04T00:30:00Z")],"pg":ops["pg"]},site,eid,bp,now)
    assert not safe_failure(dict(detail,error={"moduleId":4}),log,ops,site,eid,bp)
    assert not safe_failure(dict(detail,execution={"id":eid,"status":3}),log,ops,site,eid,bp)
    assert not safe_failure(detail,log,{"moduleLogs":[{"executionId":eid}],"pg":{}},site,eid,bp)
    assert not safe_failure(detail,log,{"moduleLogs":[]},site,eid,bp)
    assert not safe_failure(detail,log,ops,site,eid,{"blueprint":{"flow":[{"id":4,"module":"different"}]}})
    guarded={"blueprint":{"flow":[{"id":i,"module":"datastore:AddRecord" if i==8 else EXPECTED[site]["module"] if i==4 else "pre",**({"parameters":{"datastore":ATTEMPT_STORE},"mapper":{"key":"youtube:{{1.sourceKey}}","overwrite":False}} if i==8 else {"filter":{"name":"QA"}} if i==3 else {})} for i in [1,2,6,3,8,4,7,5]]}}
    contract={"revision":GUARD_REVISION,"data_store":ATTEMPT_STORE,"guard_module":GUARD_MODULE}
    assert guarded_failure({"status":"ERROR"},guarded,site,contract,False)
    assert not guarded_failure({"status":"RUNNING"},guarded,site,contract,False)
    assert not guarded_failure({"status":"ERROR"},guarded,site,contract,True)
    assert not guarded_failure({"status":"ERROR"},bp,site,contract,False)
    assert not guarded_failure({"status":"ERROR"},guarded,site,{},False)
    print("CHILD_RECOVERY_SELF_TEST_PASS_NO_SOCIAL_CALL")

def probe():
    from native_dispatch import DispatchApi
    api=DispatchApi(os.environ.get("MBL_MAKE_API_TOKEN","").strip())
    api.check()
    contract=guard_contract(api)
    print("LIVE_ATOMIC_ATTEMPT_GUARDS_VERIFIED",json.dumps(contract))
    candidates=[]
    for p in Path("published").glob("EP*.json"):
        d=read(p);ep=d.get("episode","")
        if not re.fullmatch(r"EP[0-9]{2,}",ep) or d.get("publication_state")!="complete":continue
        ip=ROOT/f"{ep}_Makeup_Dispatch.json"
        if ip.exists() and read(ip).get("child_execution_ids"):
            candidates.append((int(ep[2:]),ep,read(ip)))
    if not candidates:
        print("NO_PUBLISHED_CHILD_EXECUTION_REGRESSION_AVAILABLE");return
    _,ep,intent=max(candidates,key=lambda x:x[0])
    ids=child_ids(api,intent)
    for site in SITES:
        sid=CHILDREN[site];eid=ids[site]
        d=execution(api,sid,eid)
        e,status,outputs,err=normalize(d)
        log=request(api,"GET",f"/scenarios/{sid}/logs/{eid}")
        ops=module_logs(api,sid)
        bp=request(api,"GET",f"/scenarios/{sid}/blueprint")
        sl=log.get("scenarioLog",{})
        print("LIVE_CHILD_STATUS",site,"execution",str(status),"log",str(sl.get("status")),"schema",sorted(e.keys()),sorted(sl.keys()))
        require(str(status).lower() in {"1","success"} and str(sl.get("status")).lower() in {"1","success"},"PUBLISHED_CHILD_EXECUTION_STATUS_NOT_PROVEN")
        require(isinstance(ops.get("moduleLogs"),list),"MODULE_LOG_SCHEMA_UNSUPPORTED")
        print("LIVE_CHILD_LOG_SCHEMA",ep,site,"execution_keys",sorted(e.keys()),"log_keys",sorted(sl.keys()),
              "module_log_count",len(ops["moduleLogs"]),"publishing_module_seen",any(x.get("executionId")==eid for x in ops["moduleLogs"]),
              "atomic_guard_blueprint_match",guarded_blueprint(bp,site),"NO_SOCIAL_CALL")
    print("CHILD_RECOVERY_LIVE_READONLY_REGRESSION_PASS")

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--self-test",action="store_true");ap.add_argument("--probe",action="store_true")
    args=ap.parse_args()
    if args.self_test:selftest()
    elif args.probe:probe()
