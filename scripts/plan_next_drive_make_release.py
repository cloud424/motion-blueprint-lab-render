#!/usr/bin/env python3
"""Generic Google Drive release planning; no posting or permission changes."""
from datetime import datetime, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo
from native_dispatch import load_receipt, next_slot, select_head
from native_release_bridge import Blocked, read, require
from drive_release_contract import next_drive_release
from native_drive_stage import identity
from build_make_drive_handoff import release_window_contains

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

