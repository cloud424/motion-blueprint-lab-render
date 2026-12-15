#!/usr/bin/env python3
"""Generic Google Drive release planning; no posting or permission changes."""
from datetime import datetime, timedelta
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo
from native_dispatch import load_receipt, next_slot, select_head
from native_release_bridge import Blocked, read, require
from drive_release_contract import next_drive_release
from native_drive_stage import identity
from build_make_drive_handoff import at, release_window_contains

def window(earliest, now):
    """Choose the current legitimate Make window for an overdue head, never a stale ticket."""
    require(isinstance(now, datetime) and now.utcoffset() is not None, "NEED_REAL_TIMEZONE")
    tz = ZoneInfo("Asia/Taipei")
    now, earliest = now.astimezone(tz), earliest.astimezone(tz)
    for offset in range(7):
        tick = (now - timedelta(days=offset)).replace(hour=2, minute=0, second=0, microsecond=0)
        if tick.weekday() in (0, 2, 4) and tick <= now:
            if tick >= earliest and release_window_contains(now, tick):
                return tick, tick
            break
    return None, max(earliest, next_slot(now))

def unresolved_ticket(root, episode, planned_slot, sha256, source_key, size, earliest):
    """Read local durable evidence only. Never replace or assume absence of attempts.

    A different or malformed ticket forces reconciliation before the workflow
    can contact a queue provider or create any new scoped Drive object.
    """
    file = root/"episodes"/(episode+"_Make_Drive_Intent.json")
    if not file.exists():
        return None
    try:
        t = read(file)
        required = {"status", "version", "provider", "episode", "source_sha256", "bytes",
                    "source_key", "queue_key", "scheduled_slot", "earliest_slot", "delivery_url_sha256"}
        if set(t) != required or t["status"] != "exact_make_queue_patch_intent" or type(t["version"]) is not int or t["version"] != 1:
            raise ValueError("ticket shape")
        if (t["episode"] != episode or t["provider"] != "google_drive" or
            type(t["bytes"]) is not int or t["bytes"] != size or t["source_key"] != source_key or
            t["source_sha256"] != sha256 or not re.fullmatch(r"[A-Za-z0-9._:-]+", t["queue_key"]) or
            not re.fullmatch(r"[a-f0-9]{64}",t["delivery_url_sha256"])):
            raise ValueError("ticket source")
        old = at(t["scheduled_slot"])
        prior = at(t["earliest_slot"])
        local=old.astimezone(ZoneInfo("Asia/Taipei"))
        if prior != earliest or old < prior or local.weekday() not in (0,2,4) or (local.hour,local.minute,local.second,local.microsecond)!=(2,0,0,0):
            raise ValueError("ticket slot")
        if old == planned_slot:
            return None
        return "WAIT_STALE_DRIVE_TICKET_RETIREMENT" if old < planned_slot else "WAIT_FUTURE_DRIVE_TICKET_RECONCILIATION"
    except (Blocked, KeyError, OSError, ValueError, TypeError):
        return "WAIT_INVALID_DRIVE_TICKET_RECONCILIATION"

def plan(root, now, receipt_loader=load_receipt):
    policy=read(root/"editorial/Native_Dispatch_Policy.json")
    rotation=read(root/"editorial/Motion_Blueprint_Lab_Rotation.json")
    episode,slot=select_head(policy,rotation,receipt_loader)
    delivery_slot, next_eligible = window(slot, now)
    base={"episode":episode,"earliest_slot":slot.isoformat(),"scheduled_slot":next_eligible.isoformat(),
          "source_provider":"google_drive","publisher":"make",
          "shared_folder":False,"write_performed":False}
    if receipt_loader(episode) is not None:
        return base|{"status":"ALREADY_PUBLIC"}
    paths=[root/"episodes"/(episode+suffix) for suffix in ("_Recovery_State.json","_R3_Release_QA.json","_Drive_Staging.json")]
    absent=[suffix for path,suffix in zip(paths,("production_state","approved_media","private_drive_receipt")) if not path.is_file()]
    if absent:
        return base|{"status":"WAIT_EPISODE_EVIDENCE","missing":absent}
    if delivery_slot is None:
        return base|{"status":"WAIT_SCHEDULE"}
    try:
        r=next_drive_release(policy,rotation,receipt_loader,lambda e:tuple(read(p) for p in paths),now)
    except (Blocked,KeyError,ValueError,TypeError) as exc:
        return base|{"status":"WAIT_EXACT_RELEASE_GATE","blocker":str(exc) if isinstance(exc,Blocked) else type(exc).__name__}
    orphan=unresolved_ticket(root,episode,delivery_slot,r["sha256"],r["sourceKey"],r["bytes"],slot)
    if orphan:
        return base|{"status":orphan,"new_delivery_allowed":False,
                     "queue_or_platform_attempt_absence_proven":False}
    name,props=identity(episode,r["sha256"])
    # This specifies the copied identity, but intentionally does not make a
    # public object or assume a media URL can be parsed as proof.
    return base|{"status":"ELIGIBLE_DRY_RUN_ONLY","approved_sha256":r["sha256"],
                 "bytes":r["bytes"],"source_key":r["sourceKey"],"private_object_exact_name":name,
                 "copy_name":episode+"_"+r["sha256"][:20]+"_DELIVERY.mp4",
                 "copy_tags":props|{"mblPurpose":"scheduled-single-file-copy"},
                 "required_checks":["sole Make clock","exact named channel and ID","atomic master intent",
                                    "per-site duplicate guard","native public links","close Drive permission before trash"]}

if __name__=="__main__":
    print(json.dumps(plan(Path("."),datetime.now(ZoneInfo("Asia/Taipei"))),ensure_ascii=False,indent=2))

