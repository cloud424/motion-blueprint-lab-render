"""Prepare one exact approved Drive download for Make. Never invoke a publisher.

Side effects are constrained to one scoped Drive copy and the current Make
queue row. The caller persists the returned secret-free proof. Outside the
release window or without the live owner policy this module does not write.
"""
import hashlib
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path

from build_make_drive_handoff import at, build_receipt, drive_id, release_window_contains
from native_child_recovery import guard_contract, lock_present
from native_dispatch import CHILDREN, LEGACY, MASTER, QUEUE
from native_release_bridge import Blocked, NoRedirect, ready_payload, read, require
from plan_next_drive_make_release import plan
from scheduled_drive_delivery import open_for_due_release, resume_exact_delivery, revoke
from verify_make_drive_release_evidence import verify


def binary_matches(url, sha, size):
    drive_id(url)
    request = urllib.request.Request(url, headers={"Accept-Encoding": "identity"})
    count, digest = 0, hashlib.sha256()
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=40) as stream:
            require(stream.status == 200 and stream.headers.get_content_type()
                    in {"video/mp4", "application/octet-stream"}, "DRIVE_DOWNLOAD_NOT_MP4")
            while data := stream.read(1024 * 1024):
                count += len(data)
                require(count <= size, "DRIVE_DELIVERY_OVERSIZED")
                digest.update(data)
    except (urllib.error.HTTPError, OSError):
        raise Blocked("DRIVE_DOWNLOAD_UNAVAILABLE") from None
    return count == size and digest.hexdigest() == sha


def assert_clear(make, ep, key):
    clocks = make.check()
    require(make.read_alternate() is False and all(clocks.get(i) is True
            for i in (LEGACY, MASTER, *CHILDREN.values())), "MAKE_CLOCK_OWNERSHIP_NOT_PROVEN")
    guard_contract(make)
    used = make.dedup_presence(key)
    require(set(used) == set(CHILDREN) and all(v is False for v in used.values())
            and not any(lock_present(make, site, key) for site in CHILDREN)
            and not any(x.get("key") == "master:motionblueprintlab:" + ep
                        for x in make.records(218326)), "EXISTING_ATTEMPT_RECONCILE_ONLY")
    return used


def bound_intent(p, key):
    return {"status": "exact_make_queue_patch_intent", "version": 1, "provider": "google_drive",
            "episode": p["episode"], "source_sha256": p["approved_sha256"], "bytes": p["bytes"],
            "source_key": p["source_key"], "queue_key": key,
            "scheduled_slot": p["scheduled_slot"], "earliest_slot": p["earliest_slot"]}


def prepare(root, make, drive_factory, read_channels, clock, *,
            load_intent, persist_intent, resume_delivery=resume_exact_delivery,
            verify_binary=binary_matches, planner=plan, verify_evidence=verify,
            clear=assert_clear, open_delivery=open_for_due_release, close_delivery=revoke,
            payload=ready_payload):
    root = Path(root)
    p = planner(root, clock())
    if p["status"] != "ELIGIBLE_DRY_RUN_ONLY":
        return {"status": p["status"], "episode": p["episode"], "write_performed": False}
    ep, sha, n, key = (p[k] for k in ("episode", "approved_sha256", "bytes", "source_key"))
    owner = read(root / "editorial/Make_Drive_Release_Policy.json")
    require(all(owner.get(k) == v for k, v in {"project": "Motion Blueprint Lab",
            "release_owner": "make", "provider": "google_drive", "publisher": LEGACY,
            "master": MASTER, "queue": QUEUE, "enabled": True}.items())
            and owner.get("enabled") is True, "MAKE_DRIVE_OWNER_NOT_ARMED")
    def episode(suffix):
        return read(root / "episodes" / (ep + suffix + ".json"))
    state, qa, staged = (episode(s) for s in ("_Recovery_State", "_R3_Release_QA", "_Drive_Staging"))
    proof = verify_evidence(root, ep, state, qa, staged)
    require((proof["source_sha256"], proof["bytes"], proof["source_key"]) == (sha, n, key),
            "EXACT_RELEASE_EVIDENCE_CHANGED")
    slot = at(p["scheduled_slot"])
    def due():
        return release_window_contains(clock(), slot)
    first = make.queue_record(state, ep, key)
    intent = load_intent(ep)
    existing_url = first["data"].get("outputUrl")
    base = bound_intent(p, first["key"])
    if existing_url or intent is not None or first["data"].get("status") == "ready_for_autopublish":
        require(isinstance(intent, dict) and set(intent) == set(base) | {"delivery_url_sha256"}
                and all(intent.get(k) == v for k, v in base.items())
                and isinstance(existing_url, str) and
                hashlib.sha256(existing_url.encode()).hexdigest() == intent.get("delivery_url_sha256")
                and first["data"].get("status") == "ready_for_autopublish",
                "PREPARED_QUEUE_OR_INTENT_RECONCILE_ONLY")
    require(due(), "DELIVERY_WINDOW_CLOSED")
    # Validate practical queue fields and the receiving channel before opening a copy.
    fields = payload(ep, qa, state, "https://placeholder.invalid/prepared.mp4", key, sha)
    rows, checked = read_channels()
    checked = at(checked)
    from build_make_drive_handoff import TIKTOK_BUFFER_ID
    exact = [x for x in rows if x.get("service") == "tiktok" and
             str(x.get("name", "")).strip().lower().removeprefix("@") == "motionblueprintlab"]
    require(len(exact) == 1 and exact[0].get("id") == TIKTOK_BUFFER_ID
            and exact[0].get("paused") is False and sum(x.get("id") == TIKTOK_BUFFER_ID for x in rows) == 1
            and timedelta() <= clock() - checked <= timedelta(minutes=20),
            "TIKTOK_CONNECTION_NOT_VERIFIED")
    clear(make, ep, key)
    require(due(), "DELIVERY_WINDOW_CLOSED")
    drive = drive_factory()
    if intent is not None:
        # Handles a lost response or interrupted proof write AFTER Make accepted the patch.
        # No PATCH, permission change or replay is allowed in this branch.
        delivery = resume_delivery(drive, p, intent, existing_url, verify_binary)
        fields.update(outputUrl=delivery.url, outputName=f"{ep}_{sha[:20]}_DELIVERY.mp4")
        latest = make.queue_record(state, ep, key)
        require(all(latest["data"].get(k) == value for k, value in fields.items()),
                "RECOVERY_QUEUE_PAYLOAD_MISMATCH")
        used = clear(make, ep, key)
        require(due() and latest == first, "QUEUE_CHANGED_DURING_RECONCILIATION")
        return build_receipt(p, delivery, qa, latest, rows, used, checked.isoformat(), clock())
    delivery = open_delivery(drive, p, due, verify_binary)
    persist_started = False
    try:
        fields.update(outputUrl=delivery.url, outputName=f"{ep}_{sha[:20]}_DELIVERY.mp4")
        require(due() and make.queue_record(state, ep, key) == first, "QUEUE_CHANGED_BEFORE_HANDOFF")
        used = clear(make, ep, key)
        # Validate the expected shape before writing. Only actual readback can be returned.
        build_receipt(p, delivery, qa, {"key": first["key"], "data": first["data"] | fields},
                      rows, used, checked.isoformat(), clock())
        ticket = base | {"delivery_url_sha256": hashlib.sha256(delivery.url.encode()).hexdigest()}
        # A durable, verified ticket must exist before the first queue mutation.
        # The runtime must use create-if-absent persistence with serialized preparation for this episode.
        persist_started = True
        persist_intent(ep, ticket)
        require(load_intent(ep) == ticket and due(), "DURABLE_HANDOFF_INTENT_NOT_CONFIRMED")
        require(make.queue_record(state, ep, key) == first, "QUEUE_CHANGED_BEFORE_PATCH")
        used = clear(make, ep, key)
        require(due(), "DELIVERY_WINDOW_CLOSED")
    except Exception as cause:
        # The Git push may have committed the immutable ticket before its
        # response was lost. Never revoke simply because this runner did not PATCH.
        if persist_started:
            raise Blocked("DRIVE_INTENT_OR_QUEUE_RECONCILE_ONLY") from cause
        try:
            require(load_intent(ep) is None and make.queue_record(state, ep, key) == first,
                    "ROLLBACK_SCOPE_NOT_PROVEN")
            clear(make, ep, key)
        except Exception:
            raise Blocked("DRIVE_COPY_RECONCILE_BEFORE_REVOCATION") from cause
        close_delivery(drive, ep, sha, n, delivery.copy_id)
        raise
    # Never retry a PATCH with uncertain outcome. The next attempt must reconcile
    # the exact existing queue/copy, not reopen permissions or call the master.
    make.patch(first["key"], fields)
    after = make.queue_record(state, ep, key)
    require(after["key"] == first["key"] and
            all(after["data"].get(k) == fields[k] for k in fields),
            "MAKE_QUEUE_WRITE_READBACK_MISMATCH")
    return build_receipt(p, delivery, qa, after, rows, used, checked.isoformat(), clock())
