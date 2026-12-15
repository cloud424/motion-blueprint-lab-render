import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

from build_make_drive_handoff import FLAGS, SITES, TIKTOK_BUFFER_ID, release_window_contains
from native_dispatch import LEGACY, MASTER, QUEUE
from native_release_bridge import Blocked
from prepare_scheduled_make_delivery import bound_intent, prepare
from plan_next_drive_make_release import plan, unresolved_ticket, window
from scheduled_drive_delivery import Delivery, copy_spec, resume_exact_delivery
from native_drive_stage import identity


class Preparation(TestCase):
    def setUp(self):
        ctx = TemporaryDirectory()
        self.addCleanup(ctx.cleanup)
        self.root = Path(ctx.name)
        for d in ("episodes", "editorial"):
            (self.root / d).mkdir()
        self.events = []
        self.intents = {}
        self.now = datetime.fromisoformat("2026-12-16T02:07:00+08:00")
        self.slot = "2026-12-16T02:00:00+08:00"
        self.digest, self.size = "f" * 64, 12345678
        self.url = "https://drive.usercontent.google.com/download?id=copyID1234567890&export=download&confirm=t"
        self.key = "motionblueprintlab:EP13:fixture"
        self.plan = {"status": "ELIGIBLE_DRY_RUN_ONLY", "episode": "EP13",
                     "approved_sha256": self.digest, "bytes": self.size, "source_key": self.key,
                     "scheduled_slot": self.slot, "earliest_slot": self.slot, "source_provider": "google_drive"}
        self.data = {"episode": "EP13", "slug": "fixture", "status": "render_qa_pending", "approval": "pending"}
        self.owner = {"project": "Motion Blueprint Lab", "release_owner": "make",
                      "provider": "google_drive", "publisher": LEGACY, "master": MASTER,
                      "queue": QUEUE, "enabled": True}
        self.save("editorial/Make_Drive_Release_Policy", self.owner)
        copy = {"title": "EP13 | Fixture", "description": "Test only", "sourceUrl": "https://example.org",
                "sourceKey": self.key}
        copy["sha256"] = hashlib.sha256((copy["title"] + "\n" + copy["description"] + "\n" + copy["sourceUrl"]).encode()).hexdigest()
        self.save("episodes/EP13_R3_Release_QA", {"episode": "EP13", "release_authorized": True,
                 "published": False, "source_sha256": self.digest, "actual_media": {"bytes": self.size},
                 "publication_copy": copy})
        for x in ("Recovery_State", "Drive_Staging"):
            self.save("episodes/EP13_" + x, {})
        self.channel = {"service": "tiktok", "name": "@motionblueprintlab", "id": TIKTOK_BUFFER_ID, "paused": False}

    def save(self, p, data):
        (self.root / (p + ".json")).write_text(json.dumps(data))

    def queue_record(self, *unused):
        return {"key": "row13", "data": self.data.copy()}

    def patch(self, key, fields):
        self.events.append("patch")
        self.data.update(fields)

    def open(self, drive, plan, due, reader):
        self.events.append("open")
        self.assertTrue(due())
        return Delivery("EP13", self.digest, self.size, "sourceID123456", "copyID1234567890", self.url)

    def persist(self, ep, doc):
        if ep in self.intents:
            raise Blocked("EXISTING_INTENT")
        self.intents[ep] = doc
        self.events.append("persist")

    def resume(self, drive, plan, intent, url, reader):
        self.events.append("resume_read_only")
        return Delivery("EP13", self.digest, self.size, "sourceID123456", "copyID1234567890", url)

    def run_prepare(self, **kwargs):
        return prepare(self.root, self, object, lambda: ([self.channel], self.now.isoformat()),
                       lambda: self.now, **({"planner": lambda *_: self.plan,
                       "verify_evidence": lambda *_: {"source_sha256": self.digest, "bytes": self.size, "source_key": self.key},
                       "load_intent": self.intents.get, "persist_intent": self.persist,
                       "resume_delivery": self.resume, "open_delivery": self.open, "close_delivery": lambda *_: self.events.append("close"),
                       "clear": lambda *_: dict.fromkeys(SITES, False),
                       "payload": lambda *_: {"status": "ready_for_autopublish", "approval": "approved",
                                                **dict.fromkeys(FLAGS, "verified")}} | kwargs))

    def test_exact_readback_no_url_and_no_replay(self):
        proof = self.run_prepare()
        self.assertEqual(proof["delivery_url_sha256"], hashlib.sha256(self.url.encode()).hexdigest())
        self.assertNotIn(self.url, json.dumps(proof))
        self.assertEqual(self.events, ["open", "persist", "patch"])
        self.assertEqual(self.run_prepare(), proof)
        self.assertEqual(self.events, ["open", "persist", "patch", "resume_read_only"])
        self.assertNotIn(self.url, json.dumps(self.intents))

    def test_disabled_inactive(self):
        self.save("editorial/Make_Drive_Release_Policy", self.owner | {"enabled": False})
        with self.assertRaisesRegex(Blocked, "OWNER_NOT_ARMED"):
            self.run_prepare()
        self.assertEqual(self.events, [])

    def test_wrong_channel_never_opens_copy(self):
        self.channel["id"] = "a" * 24
        with self.assertRaisesRegex(Blocked, "TIKTOK_CONNECTION"):
            self.run_prepare()
        self.assertEqual(self.events, [])

    def test_observed_attempt_after_copy_does_not_revoke(self):
        def clear(*unused):
            if self.events:
                raise Blocked("EXISTING_ATTEMPT")
            return dict.fromkeys(SITES, False)
        with self.assertRaisesRegex(Blocked, "COPY_RECONCILE"):
            self.run_prepare(clear=clear)
        self.assertEqual(self.events, ["open"])

    def test_ambiguous_patch_never_revokes_or_retries(self):
        def patch(key, fields):
            self.events.append("uncertain")
            self.data.update(fields)
            raise Blocked("PATCH_UNCERTAIN")
        self.patch = patch
        with self.assertRaisesRegex(Blocked, "PATCH_UNCERTAIN"):
            self.run_prepare()
        proof = self.run_prepare()
        self.assertEqual(proof["source_sha256"], self.digest)
        self.assertEqual(self.events, ["open", "persist", "uncertain", "resume_read_only"])

    def test_uncommitted_or_already_claimed_not_replayed(self):
        def lost_before(key, fields):
            raise Blocked("PATCH_UNCERTAIN")
        self.patch = lost_before
        with self.assertRaisesRegex(Blocked, "PATCH_UNCERTAIN"):
            self.run_prepare()
        with self.assertRaisesRegex(Blocked, "RECONCILE_ONLY"):
            self.run_prepare()
        self.assertEqual(self.events, ["open", "persist"])

    def test_stale_slot_and_wrong_payload_cannot_recover(self):
        self.run_prepare()
        old = self.plan["scheduled_slot"]
        self.plan["scheduled_slot"] = "2026-12-18T02:00:00+08:00"
        with self.assertRaisesRegex(Blocked, "RECONCILE_ONLY"):
            self.run_prepare()
        self.plan["scheduled_slot"] = old
        self.data["outputName"] = "altered.mp4"
        with self.assertRaisesRegex(Blocked, "RECOVERY_QUEUE_PAYLOAD_MISMATCH"):
            self.run_prepare()
        self.assertEqual(self.events.count("patch"), 1)

    def test_active_attempt_blocks_recovery(self):
        self.run_prepare()
        def claimed(*unused):
            raise Blocked("EXISTING_ATTEMPT")
        with self.assertRaisesRegex(Blocked, "EXISTING_ATTEMPT"):
            self.run_prepare(clear=claimed)
        self.assertEqual(self.events, ["open", "persist", "patch"])

    def test_no_persist_never_writes_queue(self):
        with self.assertRaisesRegex(Blocked, "INTENT_OR_QUEUE_RECONCILE"):
            self.run_prepare(persist_intent=lambda *unused: None)
        self.assertEqual(self.events, ["open"])

    def test_git_push_commits_but_response_is_lost_no_revoke(self):
        def uncertain(ep, doc):
            self.persist(ep,doc)
            raise OSError("HTTP acknowledgment disappeared")
        with self.assertRaisesRegex(Blocked,"INTENT_OR_QUEUE_RECONCILE"):
            self.run_prepare(persist_intent=uncertain)
        self.assertIn("EP13",self.intents)
        self.assertEqual(self.events,["open","persist"])
        with self.assertRaisesRegex(Blocked,"RECONCILE_ONLY"):
            self.run_prepare()
        self.assertEqual(self.events,["open","persist"])

    def test_queue_changes_after_durable_intent_no_revoke_or_patch(self):
        def changed(ep, doc):
            self.persist(ep,doc)
            self.data["status"]="uncertain_manual_attempt"
        with self.assertRaisesRegex(Blocked,"INTENT_OR_QUEUE_RECONCILE"):
            self.run_prepare(persist_intent=changed)
        self.assertEqual(self.events,["open","persist"])

    def test_pre_ticket_known_empty_can_close_after_open(self):
        def late(*args):
            result=self.open(*args)
            self.now+=timedelta(minutes=25)
            return result
        with self.assertRaisesRegex(Blocked,"QUEUE_CHANGED_BEFORE_HANDOFF"):
            self.run_prepare(open_delivery=late)
        self.assertEqual(self.events,["open","close"])

    def test_drive_resume_reads_scope_and_anonymous_bytes_only(self):
        class FakeDrive:
            folder = "folder123456789"
            def __init__(self, fixture):
                self.ep, self.sha, self.size = "EP13", fixture.digest, fixture.size
                self.calls = []
            def find(self, name):
                if name == identity(self.ep, self.sha)[0]:
                    return "sourceID123456"
                if name == copy_spec(self.ep, self.sha)[0]:
                    return "copyID1234567890"
                raise AssertionError(name)
            def source(self, op):
                name, props = op(self.ep, self.sha)
                shared = op is copy_spec
                return {"name": name, "appProperties": props, "parents": [self.folder], "size": str(self.size),
                        "id": "copyID1234567890" if shared else "sourceID123456", "shared": shared,
                        "sha256Checksum": self.sha, "mimeType": "video/mp4", "ownedByMe": True, "trashed": False}
            def read(self, fid):
                assert fid == "sourceID123456"
                return self.source(identity)
            def call(self, path, method="GET", query=None):
                assert method == "GET"
                self.calls.append(path)
                if path.endswith("/permissions"):
                    return {}, {"permissions": [{"type":"user","role":"owner"},{"type":"anyone","role":"reader",
                                  "allowFileDiscovery":False,"id":"permission123"}]}
                assert path == "/files/copyID1234567890"
                return {}, self.source(copy_spec)
        drive = FakeDrive(self)
        proof = {"delivery_url_sha256": hashlib.sha256(self.url.encode()).hexdigest()}
        delivery = resume_exact_delivery(drive, self.plan, proof, self.url,
                        lambda url, sha, size: (url,sha,size) == (self.url,self.digest,self.size))
        self.assertEqual(delivery.copy_id, "copyID1234567890")
        self.assertEqual(len(drive.calls), 2)
        with self.assertRaisesRegex(Blocked, "RECOVERY_SCOPED_URL"):
            resume_exact_delivery(drive, self.plan, proof, self.url+"&resourcekey=wrong", lambda *_: True)
        with self.assertRaisesRegex(Blocked, "ANONYMOUS_COPY_DIFFERS"):
            resume_exact_delivery(drive, self.plan, proof, self.url, lambda *_: False)

    def test_same_half_open_window_in_plan_and_mutation(self):
        start = datetime.fromisoformat(self.slot)
        cutoff = start + timedelta(minutes=20)
        just_before = cutoff - timedelta(microseconds=1)
        self.assertTrue(release_window_contains(start, start))
        self.assertTrue(release_window_contains(just_before.astimezone(timezone.utc), start))
        self.assertFalse(release_window_contains(cutoff, start))
        self.assertFalse(release_window_contains(start - timedelta(microseconds=1), start))
        self.assertFalse(release_window_contains(start.replace(tzinfo=None), start))
        self.assertEqual(window(start, just_before), (start, start))
        actual, next_at = window(start, cutoff)
        self.assertIsNone(actual)
        self.assertEqual(next_at.isoformat(), "2026-12-18T02:00:00+08:00")
        self.now = cutoff
        with self.assertRaisesRegex(Blocked, "DELIVERY_WINDOW_CLOSED"):
            self.run_prepare()
        self.assertEqual(self.events, [])
        self.assertEqual(self.intents, {})

    def test_close_during_read_only_preflight_never_opens_copy(self):
        def slow_read(*unused):
            self.now = datetime.fromisoformat("2026-12-16T02:20:00+08:00")
            return dict.fromkeys(SITES, False)
        with self.assertRaisesRegex(Blocked, "DELIVERY_WINDOW_CLOSED"):
            self.run_prepare(clear=slow_read)
        self.assertEqual(self.events, [])
        self.assertEqual(self.intents, {})

    def test_pinned_ticket_routes_stale_future_and_invalid_without_write(self):
        t=bound_intent(self.plan,"row13")|{"delivery_url_sha256":"2"*64}
        start=datetime.fromisoformat(self.slot)
        later=datetime.fromisoformat("2026-12-18T02:00:00+08:00")
        def read_slot(slot):
            return unresolved_ticket(self.root,"EP13",slot,self.digest,self.key,self.size,start)
        self.assertIsNone(read_slot(later))
        self.save("episodes/EP13_Make_Drive_Intent",t)
        self.assertIsNone(read_slot(start))
        self.assertEqual(read_slot(later),"WAIT_STALE_DRIVE_TICKET_RETIREMENT")
        self.save("episodes/EP13_Make_Drive_Intent",t|{"scheduled_slot":later.isoformat()})
        self.assertEqual(read_slot(start),"WAIT_FUTURE_DRIVE_TICKET_RECONCILIATION")
        for bad in ({"source_sha256":"1"*64},{"provider":"cloudinary"},{"queue_key":"https://invalid.example/secret"},
                    {"earliest_slot":"2026-12-14T02:00:00+08:00"},{"version":True},
                    {"scheduled_slot":"2026-12-16T02:02:00+08:00"},{"delivery_url_sha256":"unsafe"},
                    {"password":"do not echo"}):
            with self.subTest(bad=bad):
                self.save("episodes/EP13_Make_Drive_Intent",t|bad)
                self.assertEqual(read_slot(later),"WAIT_INVALID_DRIVE_TICKET_RECONCILIATION")
        (self.root/"episodes"/"EP13_Make_Drive_Intent.json").write_text("{")
        self.assertEqual(read_slot(later),"WAIT_INVALID_DRIVE_TICKET_RECONCILIATION")
        self.assertEqual(self.events,[])

    def test_planner_holds_overdue_intent_before_any_new_delivery(self):
        self.save("editorial/Native_Dispatch_Policy", {})
        self.save("editorial/Motion_Blueprint_Lab_Rotation", {})
        self.save("episodes/EP13_Make_Drive_Intent",
            bound_intent(self.plan,"row13")|{"delivery_url_sha256":"2"*64})
        earliest=datetime.fromisoformat(self.slot)
        now=datetime.fromisoformat("2026-12-18T02:05:00+08:00")
        with patch("plan_next_drive_make_release.select_head",return_value=("EP13",earliest)), \
             patch("plan_next_drive_make_release.next_drive_release",return_value={
                 "sha256":self.digest,"bytes":self.size,"sourceKey":self.key}):
            r=plan(self.root,now,lambda ep:None)
        self.assertEqual(r["status"],"WAIT_STALE_DRIVE_TICKET_RETIREMENT")
        self.assertFalse(r["write_performed"])
        self.assertFalse(r["new_delivery_allowed"])
        self.assertFalse(r["queue_or_platform_attempt_absence_proven"])
        self.assertNotIn("copy_name",r)

    def test_outside_window_is_no_write(self):
        self.plan["status"] = "WAIT_SCHEDULE"
        self.assertIs(self.run_prepare()["write_performed"], False)
        self.assertEqual(self.events, [])


if __name__ == "__main__":
    main()
