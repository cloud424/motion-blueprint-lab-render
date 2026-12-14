"""Read back exact Drive staging and all source evidence before Make queue writes."""
from hashlib import sha256
import re

from documentary_mix import motion_pass
from native_release_bridge import exact_qa, read, require
from native_drive_stage import PROFILE
from publication_copy import fingerprint


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify(root, episode, state, qa, drive):
    require(re.fullmatch(r"EP[0-9]{2,}", episode) and int(episode[2:]) >= 13,
            "ONLY_FUTURE_DRIVE_EPISODES")
    sha, size, key = exact_qa(episode, state, qa)
    require(type(qa["actual_media"]["bytes"]) is int, "DRIVE_BYTE_COUNT_MUST_BE_INTEGER")
    require(drive == {"schema": PROFILE, "episode": episode, "source_sha256": sha,
                       "bytes": size, "stage_state": "private_exact_verified"},
            "DRIVE_RECEIPT_MISMATCH")
    p = qa["production"]
    run, artifact = p["final_render_run_id"], p["final_artifact_id"]
    require(type(run) is int and run > 0 and type(artifact) is int and artifact > 0,
            "INVALID_RENDER_IDENTIFIERS")
    candidate = state["latest_candidate"]
    require((candidate["sha256"], candidate["run_id"], candidate["artifact_id"]) ==
            (sha, run, artifact), "LATEST_CANDIDATE_MISMATCH")
    def epfile(suffix):
        return root / "episodes" / (episode + suffix + ".json")
    review = epfile("_Editorial_Review")
    require(digest(review) == qa["editorial_evidence"]["review_sha256"] and
            read(review)["candidate_sha256"] == sha, "EDITORIAL_REVIEW_MISMATCH")
    native = read(epfile("_Native_Staging"))
    require((native.get("episode"), native.get("source_sha256"), native.get("bytes"),
             native.get("render_run_id"), native.get("artifact_id")) ==
            (episode, sha, size, run, artifact) and
            native.get("status") == "private_drive_exact_binary_verified" and
            native.get("staging_transport") == "authenticated_google_drive" and
            native.get("publication_allowed") is False,
            "NATIVE_DRIVE_STAGING_MISMATCH")
    mixed = qa.get("documentary_composition")
    for suffix, field, verifier, stamp in [
        ("_Caption_Pixel_QA", "caption_pixel_gate", "verify_candidate_pixels.py", "caption_pixel_proof_sha256"),
        ("_Motion_Signal_QA", "motion_signal_gate",
         "verify_candidate_mixed_motion.py" if mixed is not None else "verify_candidate_motion.py",
         "motion_signal_proof_sha256"),
    ]:
        proof = epfile(suffix)
        x = read(proof)
        require(native.get(stamp) == digest(proof) and
                (x.get("episode"), x.get("candidate_sha256"), x.get("candidate_run_id"),
                 x.get("candidate_artifact_id")) == (episode, sha, run, artifact) and
                x.get("verifier_sha256") == digest(root / "scripts" / verifier) and
                x.get(field) == "pass" and x.get("release_approval") == "pending",
                "INDEPENDENT_PROOF_CHANGED_" + field.upper())
        if field == "caption_pixel_gate":
            count = qa["on_screen_cue_count"]
            require(count == x.get("cue_count") == x.get("cue_pass_count") ==
                    len(x.get("samples", [])) and all(f.get("pass") is True for f in x["samples"]),
                    "CAPTION_SAMPLE_MISMATCH")
        else:
            if mixed is not None:
                require(x.get("legacy_measure_verifier_sha256") ==
                        digest(root / "scripts/verify_candidate_motion.py"),
                        "MIXED_BASE_VERIFIER_CHANGED")
            require(motion_pass(x, mixed), "MOTION_EVIDENCE_INCOMPLETE")
    cp = qa["publication_copy"]
    require(cp.get("sha256") == fingerprint(cp["title"], cp["description"], cp["sourceUrl"]),
            "PUBLICATION_COPY_FINGERPRINT_MISMATCH")
    require(mixed is None, "MIXED_NATIVE_AI_DISCLOSURE_NOT_VERIFIED")
    return {"episode": episode, "source_sha256": sha, "bytes": size, "source_key": key,
            "run_id": run, "artifact_id": artifact}
