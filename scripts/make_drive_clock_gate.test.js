const assert = require('node:assert/strict');
const { driveReady } = require('./make_drive_clock_gate');
const tests = [
  [
    {
      "episode": "EP13",
      "sameEpisodeLockExists": false,
      "anySiteAttemptExists": false,
      "accountGuardVerified": true,
      "queueKey": "q1",
      "deliveryUrlSha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "owner": {
        "enabled": true,
        "project": "Motion Blueprint Lab",
        "release_owner": "make",
        "publisher": 7091723,
        "master": 7035615,
        "queue": 201478,
        "provider": "google_drive"
      },
      "predecessor": {
        "episode": "EP12",
        "publication_state": "complete",
        "verified_at": "2026-12-14T02:01:13Z",
        "platforms": {
          "youtube": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "facebook": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "instagram": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "tiktok": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          }
        }
      },
      "handoff": {
        "earliest_slot": "2026-12-16T02:00:00+08:00",
        "scheduled_slot": "2026-12-18T02:00:00+08:00",
        "status": "make_queue_ready_with_verified_download",
        "provider": "google_drive",
        "episode": "EP13",
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bytes": 500000,
        "source_key": "motionblueprintlab:EP13:sample",
        "queue_key": "q1",
        "delivery_url_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
      },
      "driveStage": {
        "schema": "motion-blueprint-lab-stage-v1",
        "episode": "EP13",
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bytes": 500000,
        "stage_state": "private_exact_verified"
      },
      "qa": {
        "episode": "EP13",
        "release_authorized": true,
        "published": false,
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "actual_media": {
          "bytes": 500000
        },
        "publication_copy": {
          "sourceKey": "motionblueprintlab:EP13:sample"
        },
        "final_real_pixel_caption_review": "passed",
        "real_scene_visual_review": "passed",
        "rights_and_creator_review": "passed",
        "history_and_science_review": "passed",
        "complete_audio_video_review": "passed",
        "originality_review": "passed"
      },
      "liveState": {
        "episode": "EP13",
        "latest_candidate": {
          "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        },
        "four_site_public_verified": false,
        "make_queue": {
          "key": "q1"
        }
      },
      "queue": {
        "slug": "sample",
        "status": "ready_for_autopublish",
        "approval": "approved",
        "outputUrl": "https://drive.usercontent.google.com/download?id=test123456789012&export=download&confirm=t",
        "licenseVerified": "verified",
        "qualityVerified": "verified",
        "uniqueVerified": "verified",
        "originalityVerified": "verified"
      },
      "checkedAt": "2026-12-18T02:03:00+08:00"
    },
    "verified"
  ],
  [
    {
      "episode": "EP13",
      "sameEpisodeLockExists": false,
      "anySiteAttemptExists": false,
      "accountGuardVerified": true,
      "queueKey": "q1",
      "deliveryUrlSha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "owner": {
        "enabled": true,
        "project": "Motion Blueprint Lab",
        "release_owner": "make",
        "publisher": 7091723,
        "master": 7035615,
        "queue": 201478,
        "provider": "google_drive"
      },
      "predecessor": {
        "episode": "EP12",
        "publication_state": "complete",
        "verified_at": "2026-12-14T02:01:13Z",
        "platforms": {
          "youtube": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "facebook": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "instagram": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "tiktok": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          }
        }
      },
      "handoff": {
        "earliest_slot": "2026-12-16T02:00:00+08:00",
        "scheduled_slot": "2026-12-16T02:00:00+08:00",
        "status": "make_queue_ready_with_verified_download",
        "provider": "google_drive",
        "episode": "EP13",
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bytes": 500000,
        "source_key": "motionblueprintlab:EP13:sample",
        "queue_key": "q1",
        "delivery_url_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
      },
      "driveStage": {
        "schema": "motion-blueprint-lab-stage-v1",
        "episode": "EP13",
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bytes": 500000,
        "stage_state": "private_exact_verified"
      },
      "qa": {
        "episode": "EP13",
        "release_authorized": true,
        "published": false,
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "actual_media": {
          "bytes": 500000
        },
        "publication_copy": {
          "sourceKey": "motionblueprintlab:EP13:sample"
        },
        "final_real_pixel_caption_review": "passed",
        "real_scene_visual_review": "passed",
        "rights_and_creator_review": "passed",
        "history_and_science_review": "passed",
        "complete_audio_video_review": "passed",
        "originality_review": "passed"
      },
      "liveState": {
        "episode": "EP13",
        "latest_candidate": {
          "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        },
        "four_site_public_verified": false,
        "make_queue": {
          "key": "q1"
        }
      },
      "queue": {
        "slug": "sample",
        "status": "ready_for_autopublish",
        "approval": "approved",
        "outputUrl": "https://drive.usercontent.google.com/download?id=test123456789012&export=download&confirm=t",
        "licenseVerified": "verified",
        "qualityVerified": "verified",
        "uniqueVerified": "verified",
        "originalityVerified": "verified"
      },
      "checkedAt": "2026-12-18T02:03:00+08:00"
    },
    "NOT_WITHIN_APPROVED_SLOT"
  ],
  [
    {
      "episode": "EP13",
      "sameEpisodeLockExists": true,
      "anySiteAttemptExists": false,
      "accountGuardVerified": true,
      "queueKey": "q1",
      "deliveryUrlSha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "owner": {
        "enabled": true,
        "project": "Motion Blueprint Lab",
        "release_owner": "make",
        "publisher": 7091723,
        "master": 7035615,
        "queue": 201478,
        "provider": "google_drive"
      },
      "predecessor": {
        "episode": "EP12",
        "publication_state": "complete",
        "verified_at": "2026-12-14T02:01:13Z",
        "platforms": {
          "youtube": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "facebook": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "instagram": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "tiktok": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          }
        }
      },
      "handoff": {
        "earliest_slot": "2026-12-16T02:00:00+08:00",
        "scheduled_slot": "2026-12-18T02:00:00+08:00",
        "status": "make_queue_ready_with_verified_download",
        "provider": "google_drive",
        "episode": "EP13",
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bytes": 500000,
        "source_key": "motionblueprintlab:EP13:sample",
        "queue_key": "q1",
        "delivery_url_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
      },
      "driveStage": {
        "schema": "motion-blueprint-lab-stage-v1",
        "episode": "EP13",
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bytes": 500000,
        "stage_state": "private_exact_verified"
      },
      "qa": {
        "episode": "EP13",
        "release_authorized": true,
        "published": false,
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "actual_media": {
          "bytes": 500000
        },
        "publication_copy": {
          "sourceKey": "motionblueprintlab:EP13:sample"
        },
        "final_real_pixel_caption_review": "passed",
        "real_scene_visual_review": "passed",
        "rights_and_creator_review": "passed",
        "history_and_science_review": "passed",
        "complete_audio_video_review": "passed",
        "originality_review": "passed"
      },
      "liveState": {
        "episode": "EP13",
        "latest_candidate": {
          "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        },
        "four_site_public_verified": false,
        "make_queue": {
          "key": "q1"
        }
      },
      "queue": {
        "slug": "sample",
        "status": "ready_for_autopublish",
        "approval": "approved",
        "outputUrl": "https://drive.usercontent.google.com/download?id=test123456789012&export=download&confirm=t",
        "licenseVerified": "verified",
        "qualityVerified": "verified",
        "uniqueVerified": "verified",
        "originalityVerified": "verified"
      },
      "checkedAt": "2026-12-18T02:03:00+08:00"
    },
    "DUPLICATE_OR_CHANNEL_GUARD_UNPROVEN"
  ],
  [
    {
      "episode": "EP13",
      "sameEpisodeLockExists": false,
      "anySiteAttemptExists": false,
      "accountGuardVerified": true,
      "queueKey": "q1",
      "deliveryUrlSha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "owner": {
        "enabled": true,
        "project": "Motion Blueprint Lab",
        "release_owner": "make",
        "publisher": 7091723,
        "master": 7035615,
        "queue": 201478,
        "provider": "google_drive"
      },
      "predecessor": {
        "episode": "EP12",
        "publication_state": "complete",
        "verified_at": "2026-12-14T02:01:13Z",
        "platforms": {
          "youtube": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "facebook": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "instagram": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "tiktok": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          }
        }
      },
      "handoff": {
        "earliest_slot": "2026-12-16T02:00:00+08:00",
        "scheduled_slot": "2026-12-18T02:00:00+08:00",
        "status": "make_queue_ready_with_verified_download",
        "provider": "google_drive",
        "episode": "EP13",
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bytes": 500000,
        "source_key": "motionblueprintlab:EP13:sample",
        "queue_key": "q1",
        "delivery_url_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
      },
      "driveStage": {
        "schema": "motion-blueprint-lab-stage-v1",
        "episode": "EP13",
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bytes": 500000,
        "stage_state": "private_exact_verified"
      },
      "qa": {
        "episode": "EP13",
        "release_authorized": true,
        "published": false,
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "actual_media": {
          "bytes": 500000
        },
        "publication_copy": {
          "sourceKey": "motionblueprintlab:EP13:sample"
        },
        "final_real_pixel_caption_review": "passed",
        "real_scene_visual_review": "passed",
        "rights_and_creator_review": "passed",
        "history_and_science_review": "passed",
        "complete_audio_video_review": "passed",
        "originality_review": "passed"
      },
      "liveState": {
        "episode": "EP13",
        "latest_candidate": {
          "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        },
        "four_site_public_verified": false,
        "make_queue": {
          "key": "q1"
        }
      },
      "queue": {
        "slug": "sample",
        "status": "ready_for_autopublish",
        "approval": "approved",
        "outputUrl": "https://drive.usercontent.google.com/download?id=test123456789012&export=download&confirm=t",
        "licenseVerified": "verified",
        "qualityVerified": "verified",
        "uniqueVerified": "verified",
        "originalityVerified": "verified"
      },
      "checkedAt": "2026-12-18T02:21:00+08:00"
    },
    "NOT_WITHIN_APPROVED_SLOT"
  ],
  [
    {
      "episode": "EP13",
      "sameEpisodeLockExists": false,
      "anySiteAttemptExists": false,
      "accountGuardVerified": true,
      "queueKey": "q1",
      "deliveryUrlSha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "owner": {
        "enabled": true,
        "project": "Motion Blueprint Lab",
        "release_owner": "make",
        "publisher": 7091723,
        "master": 7035615,
        "queue": 201478,
        "provider": "google_drive"
      },
      "predecessor": {
        "episode": "EP12",
        "publication_state": "complete",
        "verified_at": "2026-12-14T02:01:13Z",
        "platforms": {
          "youtube": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "facebook": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "instagram": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          },
          "tiktok": {
            "status": "public_verified",
            "id": "123",
            "url": "https://example.com/example",
            "verified_at": "2026-12-14T02:01:13Z"
          }
        }
      },
      "handoff": {
        "earliest_slot": "2026-12-21T02:00:00+08:00",
        "scheduled_slot": "2026-12-18T02:00:00+08:00",
        "status": "make_queue_ready_with_verified_download",
        "provider": "google_drive",
        "episode": "EP13",
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bytes": 500000,
        "source_key": "motionblueprintlab:EP13:sample",
        "queue_key": "q1",
        "delivery_url_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
      },
      "driveStage": {
        "schema": "motion-blueprint-lab-stage-v1",
        "episode": "EP13",
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "bytes": 500000,
        "stage_state": "private_exact_verified"
      },
      "qa": {
        "episode": "EP13",
        "release_authorized": true,
        "published": false,
        "source_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "actual_media": {
          "bytes": 500000
        },
        "publication_copy": {
          "sourceKey": "motionblueprintlab:EP13:sample"
        },
        "final_real_pixel_caption_review": "passed",
        "real_scene_visual_review": "passed",
        "rights_and_creator_review": "passed",
        "history_and_science_review": "passed",
        "complete_audio_video_review": "passed",
        "originality_review": "passed"
      },
      "liveState": {
        "episode": "EP13",
        "latest_candidate": {
          "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        },
        "four_site_public_verified": false,
        "make_queue": {
          "key": "q1"
        }
      },
      "queue": {
        "slug": "sample",
        "status": "ready_for_autopublish",
        "approval": "approved",
        "outputUrl": "https://drive.usercontent.google.com/download?id=test123456789012&export=download&confirm=t",
        "licenseVerified": "verified",
        "qualityVerified": "verified",
        "uniqueVerified": "verified",
        "originalityVerified": "verified"
      },
      "checkedAt": "2026-12-18T02:03:00+08:00"
    },
    "RELEASE_BEFORE_EARLIEST_SLOT"
  ]
];
for (const [input, expected] of tests) {const r=driveReady(input); assert.equal(r.reason??r.pass, expected); if(r.pass==='verified'){assert.equal(r.claim_key,'master:motionblueprintlab:EP13');assert.equal(r.claim_overwrite,false);}}
console.log('MAKE_RECOVERY_SLOT_NO_POST: 5 cases passed');

const approved = tests[0][0];
const fenced = driveReady(approved);
assert.equal(fenced.ticket_fence_key, `drive-ticket:motionblueprintlab:EP13:1797530400:${"a".repeat(64)}`);
assert.equal(fenced.ticket_fence_kind, "dispatch");
assert.equal(fenced.ticket_fence_overwrite, false);
assert.equal(fenced.ticket_fence_protocol, "mbl-drive-ticket-fence-v1");
assert.equal(driveReady({...approved,checkedAt:"2026-12-18T02:20:00+08:00"}).reason, "NOT_WITHIN_APPROVED_SLOT");
assert.equal(driveReady({...approved,handoff:{...approved.handoff,scheduled_slot:"2026-12-18T02:00:00"}}).reason, "RELEASE_SLOT_TIMEZONE_MISSING");
