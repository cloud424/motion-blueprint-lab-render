"""Read-only production-to-Make prerequisite check. Never posts or enables a clock."""
import argparse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from native_dispatch import DispatchApi, CHILDREN, MASTER, LEGACY, QUEUE
from native_child_recovery import guard_contract, lock_present
from native_release_bridge import Blocked, require, read, make_json, MAKE, TEAM
from plan_next_drive_make_release import plan
from verify_make_drive_release_evidence import verify as verify_release_evidence

TZ = ZoneInfo("Asia/Taipei")
SITES = ("youtube", "facebook", "instagram", "tiktok")
OTHER_OLD_CLOCK = 7090801


def inactive_acceptance(make):
    """Inspect a disconnected publication timer. Never write a queue or activate Make."""
    clocks = make.check()
    require(clocks.get(LEGACY) is False and make.read_alternate() is False
            and all(clocks.get(i) is True for i in (MASTER, *CHILDREN.values())),
            "INACTIVE_MAKE_ACCEPTANCE_CLOCK_CONFLICT")
    return {"status": "INACTIVE_CLOCKS_VERIFIED_NO_POST", "write_performed": False,
            "publishing_enabled": False, "requires_separate_live_acceptance": True}


def preflight(root, make, now):
    p = plan(root, now)
    ep = p["episode"]
    need = p["status"]
    if need != "ELIGIBLE_DRY_RUN_ONLY":
        return {"episode": ep, "status": need, "write_performed": False}
    state = read(root / "episodes" / f"{ep}_Recovery_State.json")
    qa = read(root / "episodes" / f"{ep}_R3_Release_QA.json")
    drive = read(root / "episodes" / f"{ep}_Drive_Staging.json")
    evidence = verify_release_evidence(root, ep, state, qa, drive)
    require((evidence["source_sha256"], evidence["bytes"], evidence["source_key"]) ==
            (p["approved_sha256"], p["bytes"], p["source_key"]), "HANDOFF_RECHECK_MISMATCH")
    o = read(root / "editorial/Make_Drive_Release_Policy.json")
    require(o.get("project") == "Motion Blueprint Lab" and o.get("release_owner") == "make"
            and o.get("provider") == "google_drive" and o.get("publisher") == LEGACY
            and o.get("master") == MASTER and o.get("queue") == QUEUE
            and o.get("enabled") is True, "MAKE_DRIVE_OWNER_POLICY_NOT_LIVE")
    clocks = make.check()
    alternate = make.read_alternate()
    require(alternate is False and clocks.get(LEGACY) is True
            and all(clocks.get(i) is True for i in (MASTER, *CHILDREN.values())),
            "MAKE_CLOCK_OWNERSHIP_NOT_PROVEN")
    row = make.queue_record(state, ep, p["source_key"])
    guard_contract(make)
    used = make.dedup_presence(p["source_key"])
    require(set(used) == set(SITES) and all(v is False for v in used.values()),
            "DO_NOT_REPLAY_EXISTING_PUBLICATION")
    require(not any(lock_present(make, site, p["source_key"]) for site in SITES),
            "PLATFORM_ATTEMPT_EXISTS")
    locks = make.records(218326)
    require(not any(x.get("key") == "master:motionblueprintlab:" + ep for x in locks),
            "EPISODE_ALREADY_CLAIMED")
    require(row["data"].get("outputUrl") in (None, ""), "QUEUE_HAS_EXISTING_DELIVERY")
    return {"episode": ep, "status": "PREREQUISITES_VERIFIED_READ_ONLY",
            "scheduled_slot": p["scheduled_slot"], "write_performed": False}


class ReadOnlyMake(DispatchApi):
    def call(self, method, path, data=None):
        require(method == "GET" and data is None, "READ_ONLY_ONLY")
        return super().call(method, path)

    def scenario(self, sid, inputs=None):
        require(inputs is None, "READ_ONLY_ONLY")
        return super().scenario(sid, inputs)

    def retire_legacy(self):
        raise Blocked("READ_ONLY_ONLY")

    def read_alternate(self):
        request = urllib.request.Request(
            MAKE + f"/scenarios/{OTHER_OLD_CLOCK}", method="GET",
            headers={"Authorization": "Token " + self._token, "Accept": "application/json",
                     "User-Agent": "MotionBlueprintLab-drive-readonly-preflight"})
        try:
            row = make_json(self._opener, request).get("scenario", {})
        except (OSError, ValueError, TypeError) as exc:
            raise Blocked("ALTERNATE_MAKE_CLOCK_READBACK_UNAVAILABLE") from exc
        require(row.get("id") == OTHER_OLD_CLOCK and row.get("teamId") == TEAM
                and type(row.get("isActive")) is bool, "ALTERNATE_CLOCK_IDENTITY_UNKNOWN")
        return row["isActive"]


if __name__ == "__main__":
    import json
    import os

    a = argparse.ArgumentParser()
    mode = a.add_mutually_exclusive_group()
    mode.add_argument("--live-make-readback", action="store_true")
    mode.add_argument("--inactive-make-acceptance", action="store_true")
    opt = a.parse_args()
    root = Path(".")
    now = datetime.now(TZ)
    try:
        if opt.inactive_make_acceptance:
            result = inactive_acceptance(ReadOnlyMake(os.environ.get("MBL_MAKE_API_TOKEN", "").strip()))
        elif opt.live_make_readback:
            result = preflight(root, ReadOnlyMake(os.environ.get("MBL_MAKE_API_TOKEN", "").strip()), now)
        else:
            p = plan(root, now)
            result = {"episode":p["episode"], "status":p["status"], "write_performed":False}
    except (Blocked, KeyError, ValueError, OSError, TypeError) as exc:
        result = {"status":"BLOCKED", "reason":str(exc) if isinstance(exc, Blocked) else type(exc).__name__,
                  "write_performed":False}
    print(json.dumps(result, sort_keys=True))
