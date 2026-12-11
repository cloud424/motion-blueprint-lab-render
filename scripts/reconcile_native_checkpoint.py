#!/usr/bin/env python3
"""Persist exact native technical QA progress; NEVER approve or publish an episode."""
from __future__ import annotations
import argparse
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
import select_private_candidate as selector

EP_RE = re.compile(r"EP[0-9]{2,}")
SHA_RE = re.compile(r"[a-f0-9]{64}")
TERMINAL = {"cloudinary_staging", "release_ready", "publication_verification", "published"}
TECH_STAGES = {"source_acquisition", "source_review", "private_render", "render_pending", "render_qa"}
GATES = ("licenseVerified", "qualityVerified", "uniqueVerified", "originalityVerified")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def verify_speech(report, ep, candidate):
    if not isinstance(report, dict):
        return None
    if (report.get("episode") != ep or
        report.get("candidate_run_id") != candidate.get("run_id") or
        report.get("candidate_sha256") != candidate.get("sha256") or
        report.get("release_approval") != "pending" or
        report.get("full_decode_pass") is not True or
        report.get("caption_word_coverage_exact") is not True or
        not isinstance(report.get("caption_events"), int) or report["caption_events"] < 30):
        return None
    try:
        cov = float(report["aligned_word_fraction"])
        extra = float(report["extra_word_fraction"])
        p90 = float(report["caption_word_timing_p90_seconds"])
    except (KeyError, ValueError, TypeError):
        return None
    if not (0 <= cov <= 1 and 0 <= extra and 0 <= p90):
        return None
    if report.get("speech_machine_gate") not in {"pass", "review_required"}:
        return None
    passed = cov >= .94 and extra <= .08 and p90 <= .70
    if (report["speech_machine_gate"] == "pass") != passed:
        return None
    return {"status": "pass" if passed else "review_required",
            "candidate_sha256": candidate["sha256"],
            "candidate_run_id": candidate["run_id"],
            "aligned_word_fraction": cov, "extra_word_fraction": extra,
            "caption_word_timing_p90_seconds": p90,
            "caption_events": report["caption_events"],
            "caption_word_coverage_exact": True, "full_decode_pass": True}


def state_eligible(state, ep):
    return (state.get("episode") == ep and state.get("approval") == "pending" and
            state.get("four_site_public_verified") is False and
            state.get("stage") in TECH_STAGES and
            not any(state.get(k) == "verified" for k in GATES))


def reconcile_state(state, ep, candidate, expected_recipe, speech):
    if not state_eligible(state, ep):
        return None
    if (candidate.get("status") != "technical_candidate_only" or
        candidate.get("recipe") != expected_recipe or
        not SHA_RE.fullmatch(str(candidate.get("sha256", ""))) or
        not SHA_RE.fullmatch(str(candidate.get("acquisition_report_sha256", ""))) or
        not isinstance(candidate.get("run_id"), int) or
        not isinstance(candidate.get("artifact_id"), int) or
        not isinstance(candidate.get("qa_artifact_id"), int) or
        not 165 <= float(candidate.get("duration_seconds", 0)) <= 175):
        return None
    pin=state.get("last_source_result",{})
    recovery=state.get("expired_source_recovery",{})
    if recovery:
        # A finished speech report can arrive after a private source rewind.
        # Only the new ready source pin can advance the technical checkpoint.
        if (pin.get("stage_ready") is not True or not pin.get("artifact_id") or
            pin.get("artifact_id")==recovery.get("former_artifact_id") or
            pin.get("report_sha256")!=candidate["acquisition_report_sha256"] or
            state.get("stage") not in {"render_pending","render_qa"}):
            return None
    if state.get("latest_candidate", {}).get("run_id", 0) > candidate["run_id"]:
        return None
    # Do not erase any semantic/rights evidence. Technical proof does not grant approval.
    result = dict(state)
    same = state.get("latest_candidate", {}).get("sha256") == candidate["sha256"]
    if not same and state.get("latest_candidate"):
        result["previous_technical_candidate"] = state["latest_candidate"]
    latest = dict(state.get("latest_candidate", {})) if same else {}
    latest.update(candidate)
    result.update(stage="render_qa", status="render_qa_pending_visual_rights_review",
                  render_workflow_run_id=candidate["run_id"],
                  render_workflow_run_status="success_real_mp4",
                  latest_candidate=latest,
                  selected_real_source_count=candidate.get("real_source_count",9),
                  source_acquisition_report_sha256=candidate["acquisition_report_sha256"])
    if speech is not None:
        result["independent_speech_review"] = speech
        result["qa_status"] = ("speech_pass_visual_rights_pending" if speech["status"] == "pass"
                               else "speech_defect_needs_review")
        result["next_action"] = ("Inspect exact final MP4 full motion, real-pixel caption safe zone, "
                                 "factual accuracy and rights for each source; no release until every gate passes."
                                 if speech["status"] == "pass" else
                                 "Review actual speech defect evidence and repair only affected narration/caption recipe.")
        if result.get("last_error") and not same:
            result["previous_checkpoint_error"] = result["last_error"]
            result["last_error"] = None
    elif not same or not result.get("independent_speech_review"):
        result.pop("independent_speech_review", None)
        result["qa_status"] = "independent_speech_qa_pending"
        result["next_action"] = "Run exact independent speech QA; preserve visual, rights and factual gates."
    if result == state:
        return None
    result["last_checked_utc"] = datetime.now(timezone.utc).isoformat()
    return result


def speech_evidence(entry, candidate, ep, evidence_dir):
    current = evidence_dir / f"{ep}_Independent_Speech_QA.json"
    if current.is_file():
        report = read(current)
        proof = verify_speech(report, ep, candidate)
        if proof:
            run_id = int(os.environ.get("GITHUB_RUN_ID", "0"))
            if run_id <= 0:
                raise ValueError("Missing current review execution ID")
            proof["run_id"] = run_id
            return proof
    prior = entry.get("speech_review")
    if not isinstance(prior, dict) or not isinstance(prior.get("run_id"), int):
        return None
    run = prior["run_id"]
    name = f"{ep}_INDEPENDENT_SPEECH_QA"
    a = selector.artifacts(run).get(name)
    if not a:
        return None
    report = selector.download_report(run, name, f"{ep}_Independent_Speech_QA.json")
    proof = verify_speech(report, ep, candidate)
    if proof:
        proof.update(run_id=run, artifact_id=a["id"])
    return proof


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--evidence-dir", type=Path, default=Path("qa"))
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        self_test()
        return
    evidence = read(args.evidence_dir / "MBL_Native_Recovery_Status.json")
    if evidence.get("repo") != selector.REPO or evidence.get("publication_allowed") is not False:
        raise SystemExit("Invalid or absent native selection proof")
    changed = []
    for entry in evidence.get("episodes", []):
        ep = entry.get("episode", "")
        candidate = entry.get("candidate")
        if not EP_RE.fullmatch(ep) or not isinstance(candidate, dict):
            continue
        # Existing receipt of any type protects a published or ambiguous episode.
        if Path("published", f"{ep}.json").exists():
            continue
        path = Path("episodes", f"{ep}_Recovery_State.json")
        if not path.is_file():
            continue
        state = read(path)
        if not state_eligible(state, ep):
            continue
        try:
            expected = selector.expected_recipe(state)
            proof = speech_evidence(entry, candidate, ep, args.evidence_dir)
            new = reconcile_state(state, ep, candidate, expected, proof)
        except (ValueError, KeyError, OSError, RuntimeError, TypeError) as exc:
            print(ep, "TECHNICAL_RECONCILIATION_PENDING", type(exc).__name__)
            continue
        if new is not None:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(new, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(path)
            changed.append(ep)
            print(ep, new["qa_status"], "approval remains pending")
    print("CHECKPOINTS_UPDATED", json.dumps(changed))


def self_test():
    ep="EP99"
    state={"episode":ep,"stage":"source_acquisition","approval":"pending","four_site_public_verified":False}
    recipe={"draft_sha256":"a"*64,"renderer_sha256":"b"*64}
    candidate={"status":"technical_candidate_only","recipe":recipe,"sha256":"c"*64,
               "acquisition_report_sha256":"d"*64,"run_id":1,"artifact_id":2,
               "qa_artifact_id":3,"duration_seconds":173.5}
    report={"episode":ep,"candidate_run_id":1,"candidate_sha256":"c"*64,
            "release_approval":"pending","full_decode_pass":True,
            "caption_word_coverage_exact":True,"caption_events":47,
            "aligned_word_fraction":.961,"extra_word_fraction":.045,
            "caption_word_timing_p90_seconds":0,"speech_machine_gate":"pass"}
    proof=verify_speech(report,ep,candidate)
    assert proof["status"]=="pass"
    assert verify_speech(dict(report,candidate_sha256="e"*64),ep,candidate) is None
    assert verify_speech(dict(report,aligned_word_fraction=.8),ep,candidate) is None
    assert verify_speech(dict(report,release_approval="approved"),ep,candidate) is None
    out=reconcile_state(state,ep,candidate,recipe,proof)
    assert out["stage"]=="render_qa" and out["approval"]=="pending"
    assert reconcile_state(dict(state,stage="render_pending"),ep,candidate,recipe,proof)["stage"]=="render_qa"
    assert out["qa_status"]=="speech_pass_visual_rights_pending"
    assert out["four_site_public_verified"] is False
    assert reconcile_state(out,ep,candidate,recipe,proof) is None
    assert reconcile_state(dict(state,approval="approved"),ep,candidate,recipe,proof) is None
    assert reconcile_state(dict(state,stage="published"),ep,candidate,recipe,proof) is None
    assert reconcile_state(state,ep,candidate,{"draft_sha256":"f"*64},proof) is None
    assert reconcile_state(dict(state,latest_candidate={"run_id":9}),ep,candidate,recipe,proof) is None
    recovery={"former_artifact_id":11}
    def rewound(stage,aid,ready,sha="d"*64):
        return dict(state,stage=stage,expired_source_recovery=recovery,
                    last_source_result={"artifact_id":aid,"stage_ready":ready,"report_sha256":sha})
    assert reconcile_state(rewound("source_acquisition",11,False),ep,candidate,recipe,proof) is None
    assert reconcile_state(rewound("render_qa",11,True),ep,candidate,recipe,proof) is None
    assert reconcile_state(rewound("render_pending",12,True,"e"*64),ep,candidate,recipe,proof) is None
    assert reconcile_state(rewound("render_pending",12,False),ep,candidate,recipe,proof) is None
    assert reconcile_state(rewound("render_pending",12,True),ep,candidate,recipe,proof)["stage"]=="render_qa"
    blocked=reconcile_state(state,ep,candidate,recipe,None)
    assert blocked["qa_status"]=="independent_speech_qa_pending"
    print("NATIVE_CHECKPOINT_SELF_TEST_PASS")


if __name__ == "__main__":
    main()
