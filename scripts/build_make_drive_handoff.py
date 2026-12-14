"""Build a secret-free receipt for the exact preflighted Make/Drive queue entry.

Pure validator, not a publisher. The authenticated preparer must provide
actual Drive binary readback, Make queue readback, and current site checks.
"""
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

SITES = {"youtube", "facebook", "instagram", "tiktok"}
TIKTOK_BUFFER_ID = "6af702a562b70b94b019ed62"
FLAGS = ("licenseVerified", "qualityVerified", "uniqueVerified", "originalityVerified")


def need(ok, code):
    if not ok:
        raise ValueError(code)


def at(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    need(result.utcoffset() is not None, "MISSING_TIME_ZONE")
    return result


def release_window_contains(now, slot):
    # Match the sole Make clock: [02:00:00, 02:20:00), not inclusive at end.
    if not all(isinstance(v, datetime) and v.utcoffset() is not None for v in (now, slot)):
        return False
    return timedelta() <= now - slot < timedelta(minutes=20)


def drive_id(url):
    split = urlsplit(url)
    params = parse_qsl(split.query, keep_blank_values=True, strict_parsing=True)
    got = dict(params)
    need(split.scheme == "https" and split.netloc == "drive.usercontent.google.com"
         and split.path == "/download" and not split.fragment
         and re.fullmatch(r"[A-Za-z0-9_=&-]+", split.query)
         and len(params) == len(got) and set(got) <= {"id", "export", "confirm", "resourcekey"}
         and got.get("export") == "download" and got.get("confirm") == "t"
         and re.fullmatch(r"[A-Za-z0-9_-]{12,160}", got.get("id", ""))
         and ("resourcekey" not in got or re.fullmatch(r"[A-Za-z0-9_-]+", got["resourcekey"])),
         "INVALID_SCOPED_DRIVE_URL")
    return got["id"]


def build_receipt(plan, delivery, qa, queue, channels, site_attempts, checked_at, now):
    ep, digest, size, key = (plan[k] for k in ("episode", "approved_sha256", "bytes", "source_key"))
    slot = at(plan["scheduled_slot"])
    earliest = at(plan["earliest_slot"])
    taipei = slot.astimezone(ZoneInfo("Asia/Taipei"))
    start = earliest.astimezone(ZoneInfo("Asia/Taipei"))
    tick = lambda x: x.weekday() in {0, 2, 4} and (x.hour, x.minute, x.second, x.microsecond) == (2, 0, 0, 0)
    need(tick(start) and slot >= earliest, "RELEASE_BEFORE_EARLIEST_SLOT")
    need(tick(taipei)
         and release_window_contains(now, slot), "NOT_CURRENT_RELEASE_WINDOW")
    need(re.fullmatch(r"EP[0-9]{2,}", ep) and int(ep[2:]) >= 13
         and re.fullmatch(r"[a-f0-9]{64}", digest) and type(size) is int and 100000 < size < 60000000
         and plan.get("source_provider") == "google_drive"
         and (delivery.episode, delivery.sha256, delivery.size) == (ep, digest, size)
         and delivery.source_id != delivery.copy_id == drive_id(delivery.url),
         "SOURCE_AND_DELIVERY_MISMATCH")
    cp = qa["publication_copy"]
    fingerprint = hashlib.sha256((cp["title"] + "\n" + cp["description"] + "\n" + cp["sourceUrl"]).encode()).hexdigest()
    need(qa.get("episode") == ep and qa.get("release_authorized") is True and qa.get("published") is False
         and qa.get("source_sha256") == digest and qa.get("actual_media", {}).get("bytes") == size
         and cp.get("sourceKey") == key and cp.get("sha256") == fingerprint, "EXACT_QA_OR_COPY_MISMATCH")
    data = queue["data"]
    need(isinstance(queue["key"], str) and queue["key"] and data.get("episode") == ep
         and key == f"motionblueprintlab:{ep}:{data.get('slug')}"
         and data.get("status") == "ready_for_autopublish" and data.get("approval") == "approved"
         and data.get("outputUrl") == delivery.url
         and all(data.get(f) == "verified" for f in FLAGS), "MAKE_QUEUE_READBACK_MISMATCH")
    need(isinstance(site_attempts, dict) and set(site_attempts) == SITES
         and all(v is False for v in site_attempts.values()), "NATIVE_ATTEMPT_STATE_NOT_CLEAR")
    identity = lambda c: c.get("service") == "tiktok" and str(c.get("name", "")).strip().lower().removeprefix("@") == "motionblueprintlab"
    matches = [c for c in channels if isinstance(c, dict) and identity(c)]
    need(len(matches) == 1 and matches[0].get("id") == TIKTOK_BUFFER_ID
         and matches[0].get("paused") is False
         and sum(isinstance(c, dict) and c.get("id") == TIKTOK_BUFFER_ID for c in channels) == 1,
         "AMBIGUOUS_OR_WRONG_TIKTOK_DESTINATION")
    observed = at(checked_at)
    need(timedelta() <= now - observed <= timedelta(minutes=20), "STALE_TIKTOK_READBACK")
    return {"status": "make_queue_ready_with_verified_download", "provider": "google_drive",
            "episode": ep, "source_sha256": digest, "bytes": size, "source_key": key,
            "queue_key": queue["key"], "earliest_slot": earliest.isoformat(), "scheduled_slot": slot.isoformat(),
            "delivery_url_sha256": hashlib.sha256(delivery.url.encode()).hexdigest(),
            "publication_copy_sha256": fingerprint, "site_attempts_clear": True,
            "account_preflight": {"verified": True, "verified_at": observed.astimezone(timezone.utc).isoformat(),
                "tiktok": {"id": TIKTOK_BUFFER_ID, "handle": "motionblueprintlab", "paused": False}}}
