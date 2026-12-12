#!/usr/bin/env python3
"""Discover exact private render candidates in native Actions; never grant release approval."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from documentary_mix import technical_composition

REPO = "cloud424/motion-blueprint-lab-render"
EP_RE = re.compile(r"EP[0-9]{2,}")
SHA_RE = re.compile(r"[a-f0-9]{64}")
PLATFORMS = ("youtube", "facebook", "instagram", "tiktok")
ROOT = Path.cwd()
REVIEW_WORKFLOW = "review_render_candidate.yml"
SKIP_STAGES = {"published", "publication_verification", "release_ready", "cloudinary_staging"}
RUN_LIMIT = 18


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def confined(value, prefix):
    if not isinstance(value, str):
        raise ValueError("path missing")
    p = (ROOT / value).resolve()
    if not p.is_relative_to((ROOT / prefix).resolve()) or not p.is_file():
        raise ValueError(f"unavailable or out-of-scope path: {value}")
    return p


def gh(*args, timeout=90):
    p = subprocess.run(["gh", *map(str, args)], capture_output=True, text=True,
                       timeout=timeout, check=False)
    if p.returncode:
        raise RuntimeError(f"GitHub command failed: {p.stderr[-400:]}")
    return p.stdout


def runs(workflow):
    return json.loads(gh("run", "list", "--repo", REPO, "--workflow", workflow,
                         "--limit", RUN_LIMIT, "--json",
                         "databaseId,status,conclusion,headSha,createdAt,updatedAt"))


def artifacts(run_id):
    result = json.loads(gh("api", f"repos/{REPO}/actions/runs/{int(run_id)}/artifacts?per_page=100"))
    return {x["name"]: x for x in result.get("artifacts", []) if not x.get("expired", True)}


def download_report(run_id, name, filename):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("invalid artifact name")
    with tempfile.TemporaryDirectory() as dest:
        gh("run", "download", int(run_id), "--repo", REPO, "--name", name, "--dir", dest)
        matches = list(Path(dest).rglob(filename))
        if len(matches) != 1:
            raise ValueError(f"expected one {filename}, found {len(matches)}")
        return read_json(matches[0])


def receipt_complete(ep):
    p = ROOT / "published" / f"{ep}.json"
    if not p.exists():
        return False
    r = read_json(p)
    if (r.get("episode") != ep or r.get("publication_state") != "complete" or
        not all(r.get("platforms", {}).get(k, {}).get("status") == "public_verified" for k in PLATFORMS)):
        # Historical or malformed receipt must not cause a fresh render or re-publication.
        raise ValueError("receipt exists but requires independent reconciliation")
    return True


def expected_recipe(state):
    draft = confined(state["draft"], "episodes")
    renderer = confined(state["renderer"], "scripts")
    expected = {"draft_sha256": digest(draft), "renderer_sha256": digest(renderer)}
    if renderer.name in {"render_buffer_R3.py","render_mixed_R3.py"}:
        expected["mechanism_sha256"] = digest(confined("scripts/buffer_mechanisms.py", "scripts"))
    return expected


def mixed_recipe_refresh_required(state, expected):
    """A stale private mixed render is work for the renderer, not semantic QA.

    Never select a published/approved/release-stage episode or change its
    acquisition identity. Missing evidence remains a real blocker.
    """
    candidate = state.get("latest_candidate") or {}
    recipe = candidate.get("recipe")
    acquisition = (state.get("last_source_result") or {}).get("report_sha256")
    return (
        state.get("stage") == "render_qa"
        and state.get("approval") == "pending"
        and state.get("renderer") == "scripts/render_mixed_R3.py"
        and state.get("four_site_public_verified") is not True
        and isinstance(recipe, dict)
        and set(recipe) == set(expected)
        and all(SHA_RE.fullmatch(str(v)) for v in recipe.values())
        and all(SHA_RE.fullmatch(str(v)) for v in expected.values())
        and recipe != expected
        and bool(SHA_RE.fullmatch(str(acquisition or "")))
        and candidate.get("acquisition_report_sha256") == acquisition
        and bool(SHA_RE.fullmatch(str(candidate.get("sha256", ""))))
    )


def recipe_refresh_selftest():
    from copy import deepcopy
    a, b, c, d, e = (x * 64 for x in "abcde")
    old = {"draft_sha256": a, "renderer_sha256": b, "mechanism_sha256": c}
    current = dict(old, renderer_sha256=d)
    state = {"episode": "EP99", "stage": "render_qa", "approval": "pending",
             "renderer": "scripts/render_mixed_R3.py", "four_site_public_verified": False,
             "last_source_result": {"report_sha256": e},
             "latest_candidate": {"recipe": old, "sha256": a,
                                  "acquisition_report_sha256": e}}
    assert mixed_recipe_refresh_required(state, current)
    assert mixed_recipe_refresh_required(state, dict(old, mechanism_sha256=d))
    assert mixed_recipe_refresh_required(state, dict(old, draft_sha256=d))
    assert not mixed_recipe_refresh_required(state, old)
    for patch in ({"stage": "published"}, {"stage": "release_ready"},
                  {"approval": "approved"}, {"four_site_public_verified": True},
                  {"renderer": "scripts/render_buffer_R3.py"},
                  {"last_source_result": {"report_sha256": a}},
                  {"latest_candidate": {}}, {"latest_candidate": dict(state["latest_candidate"], recipe={})}):
        bad = deepcopy(state)
        bad.update(patch)
        assert not mixed_recipe_refresh_required(bad, current)
    assert state["latest_candidate"]["recipe"] == old
    print("MIXED_STALE_RECIPE_RECOVERY_SELFTEST_PASS", flush=True)


def validate_report(report, ep, expected):
    if (report.get("episode") != ep or report.get("published") is not False or
        report.get("qa_approval") != "pending" or
        report.get("status") != "TECHNICAL_QA_PASSED_VISUAL_RIGHTS_REVIEW_PENDING" or
        not all(report.get(k) == v for k, v in expected.items()) or
        not SHA_RE.fullmatch(str(report.get("sha256", ""))) or
        not SHA_RE.fullmatch(str(report.get("acquisition_report_sha256", ""))) or
        report.get("distinct_original_mechanisms") != 3 or
        report.get("caption_word_coverage_exact") is not True or
        not 165 <= float(report.get("duration", 0)) <= 175 or
        report.get("width") != 720 or report.get("height") != 1280):
        return False
    try:
        technical_composition(report)
    except (ValueError,TypeError,KeyError):
        return False
    return True


def newest_candidate(ep, state, evidence):
    recovery = state.get("recovery") or {}
    workflow_path = state.get("render_workflow") or recovery.get("render_workflow")
    workflow = confined(workflow_path, ".github/workflows").name
    media_name = state.get("render_artifact") or recovery.get("render_artifact")
    qa_name = state.get("render_qa_artifact") or recovery.get("render_qa_artifact")
    if not media_name or not qa_name or not media_name.startswith(ep + "_") or not qa_name.startswith(ep + "_"):
        raise ValueError("episode-scoped artifact names unavailable")
    expected = expected_recipe(state)
    recent = runs(workflow)
    evidence["render_runs"] = recent[:5]
    # Private QA can proceed on completed bytes matching the current recipe AND
    # current acquisition digest even if a later scheduled retry/no-op is active.
    # Release checks remain separate and must match the exact chosen candidate.
    expected_acquisition = (state.get("last_source_result") or {}).get("report_sha256")
    if not SHA_RE.fullmatch(str(expected_acquisition or "")):
        evidence["decision"] = "missing_current_acquisition_digest"
        return None
    evidence["current_acquisition_report_sha256"] = expected_acquisition
    evidence["newer_render_active"] = bool(recent and recent[0]["status"] != "completed")
    for run in recent:
        if run.get("status") != "completed" or run.get("conclusion") != "success":
            continue
        available = artifacts(run["databaseId"])
        if media_name not in available or qa_name not in available:
            # A successful reuse/no-op run has no new media. Inspect older actual artifacts.
            continue
        try:
            report = download_report(run["databaseId"], qa_name, f"{ep}_R3_Technical_Source_QA.json")
            if (not validate_report(report, ep, expected) or
                report.get("acquisition_report_sha256") != expected_acquisition):
                continue
        except (ValueError, KeyError, OSError, TypeError) as e:
            evidence.setdefault("rejected_reports", []).append({"run_id": run["databaseId"], "error": str(e)})
            continue
        return {
            "run_id": int(run["databaseId"]), "artifact_id": available[media_name]["id"],
            "qa_artifact_id": available[qa_name]["id"], "artifact_name": media_name,
            "sha256": report["sha256"], "duration_seconds": report["duration"],
            "head_sha": run.get("headSha"),
            "recipe": expected,
            "acquisition_report_sha256": report["acquisition_report_sha256"],
            "status": "technical_candidate_only",
            "media_profile": report.get("media_profile","all_footage_legacy"),
            "real_source_count": report["unique_source_ids"],
        }
    evidence["decision"] = "no_current_recipe_candidate"
    return None


def existing_review(ep, candidate, review_runs):
    name = f"{ep}_INDEPENDENT_SPEECH_QA"
    for run in review_runs:
        if run.get("status") != "completed":
            continue
        if name not in artifacts(run["databaseId"]):
            continue
        try:
            report = download_report(run["databaseId"], name, f"{ep}_Independent_Speech_QA.json")
            if (report.get("episode") == ep and
                report.get("candidate_sha256") == candidate["sha256"] and
                report.get("candidate_run_id") == candidate["run_id"] and
                report.get("speech_machine_gate") in {"pass", "review_required"} and
                report.get("release_approval") == "pending"):
                return {"run_id": run["databaseId"],
                        "status": report["speech_machine_gate"],
                        "aligned_word_fraction": report.get("aligned_word_fraction")}
        except (ValueError, KeyError, OSError, TypeError):
            continue
    return None


def choose():
    rotation = read_json(ROOT / "editorial/Motion_Blueprint_Lab_Rotation.json")
    allowed = {x["episode"] for x in rotation.get("fixed_examples", []) if EP_RE.fullmatch(x.get("episode", ""))}
    pending = []
    for p in sorted((ROOT / "episodes").glob("EP*_Recovery_State.json")):
        s = read_json(p)
        ep = s.get("episode", "")
        if ep not in allowed or p.name != f"{ep}_Recovery_State.json":
            continue
        pending.append((int(ep[2:]), p, s))
    pending.sort()
    # A durable QA status is evidence, not a replacement for canonical episode state.
    evidence = {"checked_utc": datetime.now(timezone.utc).isoformat(), "repo": REPO,
                "publication_allowed": False, "episodes": [], "selected": None}
    review_runs = runs(REVIEW_WORKFLOW)
    selected = None
    for _, p, s in pending:
        ep = s["episode"]
        e = {"episode": ep, "recorded_stage": s.get("stage")}
        evidence["episodes"].append(e)
        try:
            if receipt_complete(ep):
                e["decision"] = "complete_receipt_no_processing"
                continue
            if s.get("stage") in SKIP_STAGES or s.get("approval") == "approved":
                e["decision"] = "release_stage_no_private_rerender"
                continue
            candidate = newest_candidate(ep, s, e)
            if not candidate:
                continue
            e["candidate"] = candidate
            prev = existing_review(ep, candidate, review_runs)
            if prev:
                e["speech_review"] = prev
                e["decision"] = ("speech_pass_visual_rights_pending" if prev["status"] == "pass"
                                 else "speech_defect_needs_recipe_repair")
                continue
            if selected is None:
                selected = (p, s, candidate)
                e["decision"] = "selected_exact_candidate_for_independent_speech_QA"
            else:
                e["decision"] = "queued_next_candidate"
        except (ValueError, KeyError, OSError, RuntimeError, TypeError, subprocess.TimeoutExpired) as ex:
            e["decision"] = "pending_recovery"
            e["error"] = str(ex)[:500]
    output = {"needed": "false"}
    if selected:
        _, state, candidate = selected
        ep = state["episode"]
        # Local-only checkpoint derived from actual artifact evidence; never change source-of-truth approval.
        local = dict(state)
        local.update(stage="render_qa", latest_candidate=candidate, approval="pending",
                     qa_status="independent_speech_qa_pending")
        path = Path("qa") / f"{ep}_Auto_Selected_Checkpoint.json"
        path.write_text(json.dumps(local, indent=2) + "\n", encoding="utf-8")
        evidence["selected"] = ep
        output = {"needed": "true", "episode": ep, "checkpoint": str(path),
                  "source_run": str(candidate["run_id"]), "name": candidate["artifact_name"],
                  "sha": candidate["sha256"]}
    return evidence, output


def main():
    Path("qa").mkdir(exist_ok=True)
    try:
        evidence, output = choose()
    except Exception as ex:
        # Infrastructure failures remain observable and retryable on the next schedule.
        evidence = {"checked_utc": datetime.now(timezone.utc).isoformat(),
                    "publication_allowed": False, "decision": "pending_recovery",
                    "error": str(ex)[:500]}
        Path("qa/MBL_Native_Recovery_Status.json").write_text(json.dumps(evidence, indent=2) + "\n")
        raise
    Path("qa/MBL_Native_Recovery_Status.json").write_text(json.dumps(evidence, indent=2) + "\n")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        for k, v in output.items():
            f.write(f"{k}={v}\n")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
