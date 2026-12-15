"""Trusted-main exact Drive queue preparer. It cannot publish or activate Make."""
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.request
from datetime import datetime, timezone

from build_make_drive_handoff import TIKTOK_BUFFER_ID, at
from native_dispatch import DispatchApi, QUEUE
from native_drive_stage import Drive
from native_release_bridge import Blocked, MAKE, REPO, TEAM, make_json, read, require
from plan_next_drive_make_release import plan
from preflight_make_drive import ReadOnlyMake
from prepare_scheduled_make_delivery import prepare
from verify_make_ticket_fence import verify_ticket_fence

AUDIT = 7438974
AUDIT_NAME = "MBL | Exact Buffer TikTok account preflight (READ ONLY, NO PUBLISH)"
PUBLISHER = 7091723
EP = re.compile(r"EP[0-9]{2,}")
DIGEST = re.compile(r"[a-f0-9]{64}")


class ExactPreparationMake(ReadOnlyMake):
    """Adds only one permitted queue PATCH and a fixed read-only audit query."""
    def patch(self, key, fields):
        require(re.fullmatch(r"[A-Za-z0-9._:-]+", key) is not None, "INVALID_QUEUE_KEY")
        require(fields.get("status")=="ready_for_autopublish" and fields.get("approval")=="approved"
                and isinstance(fields.get("outputUrl"),str), "INVALID_PREPARE_ONLY_PATCH")
        DispatchApi.call(self,"PATCH",f"/data-stores/{QUEUE}/data/{key}",fields)

    def api_read_or_audit(self, method, sid, *, blueprint=False):
        # No master or publishing child dispatch can use this method.
        permitted = method == "GET" and sid in {AUDIT,PUBLISHER} or method == "POST" and sid == AUDIT and not blueprint
        require(permitted, "PREPARER_NETWORK_SCOPE")
        path = f"/scenarios/{sid}" + ("/blueprint" if blueprint else "/run" if method == "POST" else "")
        data = b'{"responsive":true,"data":{}}' if method=="POST" else None
        request = urllib.request.Request(MAKE + path, data=data, method=method,
            headers={"Authorization":"Token "+self._token,"Content-Type":"application/json","Accept":"application/json",
                     "User-Agent":"MotionBlueprintLab-read-only-account-proof"})
        try:
            return make_json(self._opener,request,55)
        except (OSError,ValueError):
            # The audit does not publish; never print API bodies, tokens or mapped URLs.
            raise Blocked("MAKE_READ_ONLY_AUDIT_UNAVAILABLE") from None

    def verify_live_publishing_fence(self, source):
        meta=self.api_read_or_audit("GET",PUBLISHER).get("scenario",{})
        require(meta.get("id")==PUBLISHER and meta.get("teamId")==TEAM
                and meta.get("isActive") is True,"MAKE_CLOCK_NOT_ARMED_FOR_REAL_HANDOFF")
        return verify_ticket_fence(self.api_read_or_audit("GET",PUBLISHER,blueprint=True),source,armed=True)

    def read_channels(self):
        meta=self.api_read_or_audit("GET",AUDIT).get("scenario",{})
        require(meta.get("id")==AUDIT and meta.get("teamId")==TEAM and
                meta.get("isActive") is True and meta.get("name")==AUDIT_NAME,"BUFFER_READBACK_SCENARIO_WRONG")
        bp=self.api_read_or_audit("GET",AUDIT,blueprint=True)
        verify_audit_blueprint(bp)
        result=self.api_read_or_audit("POST",AUDIT)
        require(str(result.get("status")) in ("1","success") and isinstance(result.get("executionId"),str),
                "BUFFER_READBACK_EXECUTION_NOT_COMPLETE")
        out=result.get("outputs") or result.get("output")
        if out is None and isinstance(result.get("data"),dict):
            out=result["data"].get("outputs")
        row=verify_buffer_output(out)
        return [row],out["checkedAt"]


def verify_audit_blueprint(raw):
    doc=raw.get("response",raw)
    bp=doc.get("blueprint",doc)
    if isinstance(bp,str):
        bp=json.loads(bp)
    flow=bp.get("flow")
    require(isinstance(flow,list) and [m.get("module") for m in flow]==[
        "scenario-service:StartSubscenario","http:MakeRequest","code:ExecuteCode","scenario-service:ReturnData"]
        and all(not m.get("routes") and not m.get("onerror") for m in flow),"AUDIT_BLUEPRINT_SCOPE_CHANGED")
    amap=flow[1].get("mapper",{})
    require(amap.get("url")=="https://api.buffer.com" and amap.get("method")=="post"
            and amap.get("allowRedirects") is False and isinstance(amap.get("jsonStringBodyContent"),str),
            "AUDIT_HTTP_ROUTE_WRONG")
    expected='{ channels(input: { organizationId: "6af7011df5147bf43b67ddc7" }) { id name service isQueuePaused } }'
    query=json.loads(amap["jsonStringBodyContent"])
    require(query=={"query":"query CheckChannel "+expected}, "AUDIT_QUERY_NOT_THE_FIXED_READONLY_QUERY")


def verify_buffer_output(out):
    require(isinstance(out,dict) and out.get("brand")=="Motion Blueprint Lab"
            and out.get("accountId")==TIKTOK_BUFFER_ID and out.get("service")=="tiktok"
            and out.get("handle")=="motionblueprintlab" and out.get("paused")=="false"
            and out.get("sameHandleCount")=="1" and out.get("sameIdCount")=="1",
            "BUFFER_READBACK_ACCOUNT_IDENTITY_UNVERIFIED")
    at(out["checkedAt"])
    return {"id":TIKTOK_BUFFER_ID,"name":"motionblueprintlab","service":"tiktok","paused":False}


class GitLedger:
    """Non-force main commits for nonsecret evidence; never rebase and retry a write."""
    def __init__(self,root):
        self.root=Path(root)
    def git(self,*cmd):
        p=subprocess.run(["git",*cmd],cwd=self.root,text=True,capture_output=True,timeout=45)
        require(p.returncode==0,"GIT_EVIDENCE_OPERATION_UNCONFIRMED")
        return p.stdout.strip()
    def aligned(self):
        head=self.git("rev-parse","HEAD")
        remote=self.git("ls-remote","origin","refs/heads/main").split()
        require(remote==[head,"refs/heads/main"],"MAIN_MOVED_REPLAN_NO_WRITE")
        return head
    @staticmethod
    def name(ep,proof=False):
        require(isinstance(ep,str) and EP.fullmatch(ep) is not None and int(ep[2:])>=13,"NOT_FUTURE_EPISODE")
        return Path("episodes",ep+("_Make_Drive_Handoff.json" if proof else "_Make_Drive_Intent.json"))
    def load_intent(self,ep):
        p=self.name(ep)
        path=self.root/p
        # A missing file in a stale clone is not authoritative absence.
        head=self.aligned()
        tracked=self.git("ls-tree",head,"--",p.as_posix())
        if not tracked:
            require(not path.exists() and not path.is_symlink(),"UNCOMMITTED_PREPARE_INTENT")
            require(self.aligned()==head,"MAIN_MOVED_REPLAN_NO_WRITE")
            return None
        require(path.is_file() and not path.is_symlink(),"TRACKED_PREPARE_INTENT_NOT_AVAILABLE")
        value=read(path)
        require(json.loads(self.git("show",head+":"+p.as_posix()))==value,"UNCOMMITTED_PREPARE_INTENT")
        require(self.aligned()==head,"MAIN_MOVED_REPLAN_NO_WRITE")
        return value
    def write(self,ep,value,proof=False):
        p=self.name(ep,proof)
        path=self.root/p
        require(value.get("episode")==ep and value.get("provider")=="google_drive"
                and isinstance(value.get("delivery_url_sha256"),str)
                and DIGEST.fullmatch(value["delivery_url_sha256"]) is not None,
                "GIT_EVIDENCE_SCOPE_MISMATCH")
        if path.exists():
            prior=json.loads(self.git("show","HEAD:"+p.as_posix()))
            def identity(x):
                if not proof:
                    return x
                guard=x.get("account_preflight",{}).copy()
                guard.pop("verified_at",None)
                return x|{"account_preflight":guard}
            require(identity(prior)==identity(value) and prior==read(path),"EXISTING_DIFFERENT_HANDOFF_EVIDENCE")
            self.aligned()
            return
        self.aligned()
        require(not self.git("status","--porcelain"), "PREPARER_REQUIRES_CLEAN_CHECKOUT")
        with path.open("x",encoding="utf-8") as handle:
            json.dump(value,handle,sort_keys=True,indent=2,ensure_ascii=False)
            handle.write("\n")
        self.git("add","--",p.as_posix())
        self.git("commit","-m",f"Record scoped private Drive handoff evidence for {ep}","--",p.as_posix())
        self.git("push","origin","HEAD:refs/heads/main")
        self.aligned()
    def persist_intent(self,ep,value):
        self.write(ep,value)


def run(root,env):
    require(env.get("GITHUB_ACTIONS")=="true" and env.get("GITHUB_REF")=="refs/heads/main"
            and env.get("GITHUB_REPOSITORY")==REPO and env.get("GITHUB_EVENT_NAME") in {"schedule","workflow_dispatch"}
            and env.get("MBL_DRIVE_QUEUE_PREPARER_ARMED")=="true","TRUSTED_MAIN_PREPARATION_NOT_ARMED")
    root=Path(root)
    now=lambda:datetime.now(timezone.utc)
    policy=read(root/"editorial/Make_Drive_Release_Policy.json")
    if policy.get("enabled") is not True:
        return {"status":"MAKE_OWNER_DISARMED","write_performed":False}
    p=plan(root,now())
    if p["status"]!="ELIGIBLE_DRY_RUN_ONLY":
        return {"status":p["status"],"episode":p["episode"],"write_performed":False}
    ledger=GitLedger(root)
    ledger.aligned()
    api=ExactPreparationMake(env.get("MBL_MAKE_API_TOKEN","").strip())
    api.verify_live_publishing_fence((root/"scripts/make_drive_clock_gate.js").read_text(encoding="utf-8"))
    result=prepare(root,api,lambda:Drive(env.get("MBL_DRIVE_STAGE_FOLDER_ID"),env=env),
                   api.read_channels,now,load_intent=ledger.load_intent,persist_intent=ledger.persist_intent)
    if result["status"]=="make_queue_ready_with_verified_download":
        ledger.write(result["episode"],result,True)
        return {"status":"EXACT_HANDOFF_READY_NO_PUBLISHER_CALL","episode":result["episode"]}
    return result


if __name__=="__main__":
    try:
        print(json.dumps(run(Path("."),os.environ),sort_keys=True))
    except (Blocked,ValueError,OSError,TypeError,KeyError,subprocess.SubprocessError) as exc:
        print(json.dumps({"status":"HANDOFF_BLOCKED","reason":str(exc) if isinstance(exc,Blocked)
                          else type(exc).__name__},sort_keys=True))
        raise SystemExit(2)
