"""Fence and quarantine one expired, never-claimed delivery.

Disabled by design until the Make dispatcher uses this same per-ticket
no-overwrite fence BEFORE its episode-wide claim. A list-then-write is
NOT an implementation of either the fence or the queue CAS.
"""
from datetime import timedelta
import hashlib
import re
from zoneinfo import ZoneInfo

from build_make_drive_handoff import at, drive_id
from native_drive_stage import identity, verify
from native_release_bridge import require
from scheduled_drive_delivery import copy_spec, exact_url, metadata, permission, revoke

SITES = {"youtube", "facebook", "instagram", "tiktok"}
FENCE_PROTOCOL = "mbl-drive-ticket-fence-v1"


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


def slot_is_regular(dt):
    x = dt.astimezone(ZoneInfo("Asia/Taipei"))
    return x.weekday() in {0, 2, 4} and (x.hour, x.minute, x.second, x.microsecond) == (2, 0, 0, 0)


def fence_key(ticket):
    """Use the same key for dispatch and expiry, irrespective of actor."""
    ep = ticket["episode"]
    digest = ticket["delivery_url_sha256"]
    slot = at(ticket["scheduled_slot"])
    require(re.fullmatch(r"EP[0-9]{2,}", ep) and int(ep[2:]) >= 13
            and ep == f"EP{int(ep[2:]):02d}" and slot_is_regular(slot)
            and re.fullmatch(r"[a-f0-9]{64}", digest), "INVALID_TICKET_FENCE_IDENTITY")
    return f"drive-ticket:motionblueprintlab:{ep}:{int(slot.timestamp())}:{digest}"


def validate_ticket(t, clock):
    ep, sha, size, key, qkey = (t[k] for k in ("episode", "source_sha256", "bytes", "source_key", "queue_key"))
    fence = fence_key(t)
    slot, earliest = (at(t[k]) for k in ("scheduled_slot", "earliest_slot"))
    require(t.get("provider") == "google_drive" and t.get("version") == 1
            and t.get("status") == "exact_make_queue_patch_intent"
            and re.fullmatch(r"[a-f0-9]{64}", sha)
            and type(size) is int and 100000 < size < 60000000
            and re.fullmatch(r"motionblueprintlab:" + ep + r":[A-Za-z0-9_-]+", key)
            and re.fullmatch(r"[A-Za-z0-9._:-]+", qkey)
            and slot_is_regular(earliest) and earliest <= slot, "INVALID_NAMED_DRIVE_TICKET")
    now = clock()
    require(now.utcoffset() is not None and now - slot >= timedelta(minutes=25),
            "DRIVE_TICKET_WINDOW_NOT_EXPIRED")
    return ep, sha, size, key, qkey, fence


def no_submit(api, ep, key):
    evidence = api.submission_evidence(ep, key)
    require(evidence.get("authoritative") is True and evidence.get("master") is False
            and set(evidence.get("sites", {})) == SITES
            and all(x is False for x in evidence["sites"].values()), "TICKET_SUBMISSION_NOT_EXCLUDED")


def retire(ticket, api, drive, clock):
    ep, sha, size, key, qkey, fence = validate_ticket(ticket, clock)
    require(api.fence_protocol() == FENCE_PROTOCOL, "MAKE_RETIREMENT_FENCE_NOT_DEPLOYED")
    # Do not even reserve an immutable retirement fence if the adapter cannot
    # guarantee an atomic compare-and-retire on this exact queue. Make's blind
    # UpdateRecord/PATCH cannot satisfy this contract by reading before writing.
    atomic = getattr(api, "queue_retirement_is_atomic", None)
    require(callable(atomic) and atomic(qkey) is True, "QUEUE_ATOMIC_RETIREMENT_UNPROVEN")
    no_submit(api, ep, key)

    # Only a durable retire claim can proceed; if a publisher won this key
    # (even if still in flight and no downstream record is visible), stop.
    claim = {"protocol": FENCE_PROTOCOL, "kind": "retire_unclaimed",
             "episode": ep, "source_sha256": sha, "source_key": key,
             "queue_key": qkey, "url_sha256": ticket["delivery_url_sha256"]}
    api.create_fence_if_absent(fence, claim)
    require(api.read_fence(fence) == claim, "TICKET_ALREADY_CLAIMED_OR_CLAIM_UNPROVEN")
    no_submit(api, ep, key)

    src = drive.find(identity(ep, sha)[0])
    verify(drive.read(src), src, drive.folder, ep, sha, size, False)
    active, tags = copy_spec(ep, sha)
    retired = active.replace("_DELIVERY.mp4", "_EXPIRED_" + fingerprint(fence)[:24] + ".mp4")
    own = drive.find(retired)
    current = drive.find(active)
    require((own is not None) != (current is not None), "DELIVERY_SCOPE_AMBIGUOUS_OR_MISSING")
    cid = own or current
    require(cid != src, "TEMPORARY_COPY_IS_PRIVATE_MASTER")

    def copy_proof(expected_name):
        obj = metadata(drive, cid)
        require(obj.get("id") == cid and obj.get("name") == expected_name
                and obj.get("parents") == [drive.folder] and obj.get("trashed") is False
                and obj.get("ownedByMe") is True and obj.get("sha256Checksum") == sha
                and obj.get("size") == str(size) and obj.get("mimeType") == "video/mp4"
                and obj.get("appProperties") == tags, "EXPIRED_COPY_IDENTITY_MISMATCH")
        url = exact_url(cid, obj)
        require(drive_id(url) == cid and fingerprint(url) == claim["url_sha256"],
                "EXPIRED_COPY_URL_FINGERPRINT_MISMATCH")
        return url, obj

    url, _ = copy_proof(retired if own else active)
    queue = api.read_exact_queue(qkey)
    require(queue.get("key") == qkey and queue.get("episode") == ep and queue.get("sourceKey") == key,
            "EXPIRED_QUEUE_IDENTITY_MISMATCH")
    mark = "expired_private:" + fingerprint(fence)
    if queue.get("status") == "ready_for_autopublish":
        require(own is None and queue.get("outputUrl") == url, "EXPIRED_QUEUE_LINK_CHANGED")
        # Drive metadata reads can take long enough for unrelated recovery to
        # appear. Recheck the fence and submission evidence at the write boundary.
        require(api.read_fence(fence) == claim, "TICKET_RETIREMENT_FENCE_CHANGED")
        no_submit(api, ep, key)
        api.retire_queue_if_unchanged(queue, mark)
    safe = api.read_exact_queue(qkey)
    require(safe.get("key") == qkey and safe.get("sourceKey") == key and safe.get("episode") == ep
            and safe.get("status") == mark and safe.get("outputUrl") == "", "QUEUE_NOT_CONFIRMED_RETIRED")
    require(api.read_fence(fence) == claim, "TICKET_RETIREMENT_FENCE_CHANGED")
    no_submit(api, ep, key)
    if not own:
        revoke(drive, ep, sha, size, cid)
        # Retain the unpublished copy privately under a distinct name. A new
        # slot cannot re-open the old URL, because it must create a fresh ID.
        drive.call("/files/" + cid, "PATCH", {"fields": "id,name"}, {"name": retired})
    _, obj = copy_proof(retired)
    require(obj.get("shared") is False and permission(drive, cid) is None
            and drive.find(retired) == cid and drive.find(active) is None, "RETIREMENT_READBACK_FAILED")
    verify(drive.read(src), src, drive.folder, ep, sha, size, False)
    return {"status": "expired_unclaimed_copy_isolated_privately", "episode": ep,
            "source_sha256": sha, "delivery_url_sha256": claim["url_sha256"],
            "fence": fence, "private_master_retained": True}
