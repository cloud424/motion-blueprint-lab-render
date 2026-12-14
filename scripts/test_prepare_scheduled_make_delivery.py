import hashlib
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from build_make_drive_handoff import FLAGS, SITES, TIKTOK_BUFFER_ID
from native_dispatch import LEGACY, MASTER, QUEUE
from native_release_bridge import Blocked
from prepare_scheduled_make_delivery import prepare
from scheduled_drive_delivery import Delivery


class Preparation(TestCase):
    def setUp(self):
        ctx = TemporaryDirectory()
        self.addCleanup(ctx.cleanup)
        self.root = Path(ctx.name)
        for d in ("episodes", "editorial"):
            (self.root / d).mkdir()
        self.events = []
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

    def run_prepare(self, **kwargs):
        return prepare(self.root, self, object, lambda: ([self.channel], self.now.isoformat()),
                       lambda: self.now, **({"planner": lambda *_: self.plan,
                       "verify_evidence": lambda *_: {"source_sha256": self.digest, "bytes": self.size, "source_key": self.key},
                       "open_delivery": self.open, "close_delivery": lambda *_: self.events.append("close"),
                       "clear": lambda *_: dict.fromkeys(SITES, False),
                       "payload": lambda *_: {"status": "ready_for_autopublish", "approval": "approved",
                                                **dict.fromkeys(FLAGS, "verified")}} | kwargs))

    def test_exact_readback_no_url_and_no_replay(self):
        proof = self.run_prepare()
        self.assertEqual(proof["delivery_url_sha256"], hashlib.sha256(self.url.encode()).hexdigest())
        self.assertNotIn(self.url, json.dumps(proof))
        self.assertEqual(self.events, ["open", "patch"])
        with self.assertRaisesRegex(Blocked, "QUEUE_ALREADY_PREPARED"):
            self.run_prepare()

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

    def test_duplicate_after_copy_closes_before_patch(self):
        def clear(*unused):
            if self.events:
                raise Blocked("EXISTING_ATTEMPT")
            return dict.fromkeys(SITES, False)
        with self.assertRaisesRegex(Blocked, "EXISTING_ATTEMPT"):
            self.run_prepare(clear=clear)
        self.assertEqual(self.events, ["open", "close"])

    def test_ambiguous_patch_never_revokes_or_retries(self):
        def patch(key, fields):
            self.events.append("uncertain")
            self.data.update(fields)
            raise Blocked("PATCH_UNCERTAIN")
        self.patch = patch
        with self.assertRaisesRegex(Blocked, "PATCH_UNCERTAIN"):
            self.run_prepare()
        with self.assertRaisesRegex(Blocked, "QUEUE_ALREADY_PREPARED"):
            self.run_prepare()
        self.assertEqual(self.events, ["open", "uncertain"])

    def test_outside_window_is_no_write(self):
        self.plan["status"] = "WAIT_SCHEDULE"
        self.assertIs(self.run_prepare()["write_performed"], False)
        self.assertEqual(self.events, [])


if __name__ == "__main__":
    main()
