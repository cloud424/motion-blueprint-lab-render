"""Bind a reviewed acquisition-only archival scout to the exact episode manifest."""
import hashlib
import json
import re
from pathlib import Path
from bounded_archival_download import validate_batch

HEX = re.compile(r"[0-9a-f]{64}")

def _read(path):
    raw = path.read_bytes()
    if not raw or len(raw) > 1_000_000:
        raise ValueError("invalid source evidence size")
    return json.loads(raw), hashlib.sha256(raw).hexdigest()

def load_sources(manifest):
    manifest = Path(manifest)
    base, base_sha = _read(manifest)
    episode = base["episode"]
    if not re.fullmatch(r"EP[0-9]{2,}", episode) or manifest.name != f"{episode}_Source_Candidates.json":
        raise ValueError("episode manifest scope mismatch")
    rows = base["source_candidates"]
    sidecar = manifest.with_name(f"{episode}_Reviewed_Source_Overlay.json")
    if not sidecar.exists():
        return base, {"candidate_manifest_sha256": base_sha, "effective_candidate_manifest_sha256": base_sha}, False
    cfg, overlay_sha = _read(sidecar)
    if (set(cfg) != {"episode", "base_manifest_sha256", "scout_filename", "scout_sha256", "topic"}
            or cfg["episode"] != episode or cfg["base_manifest_sha256"] != base_sha
            or not base.get("topic") or cfg["topic"] != base["topic"]
            or not re.fullmatch(fr"{episode}_[A-Za-z0-9_]+\.json", cfg["scout_filename"])):
        raise ValueError("archival scout overlay is stale or misbound")
    scout, scout_sha = _read(manifest.parent.parent / "editorial" / cfg["scout_filename"])
    if (scout_sha != cfg["scout_sha256"] or scout.get("episode") != episode
            or scout.get("project") != "Motion Blueprint Lab"):
        raise ValueError("archival scout identity mismatch")
    evidence = scout["source_rows"]
    if not isinstance(evidence, list) or not 0 < len(evidence) <= 2:
        raise ValueError("bounded archive overlay needs one or two exact source rows")
    reviewed = []
    for row in evidence:
        c = row["candidate"]
        q = row["clip_review"]
        digest = row["original_sha256"]
        if (not HEX.fullmatch(digest) or not HEX.fullmatch(q["sha256"])
                or q.get("status") != "candidate_window_visible_not_release_approved"
                or q.get("full_decode_pass") is not True or q.get("source_audio_removed") is not True
                or not c.get("reviewed_large_original") or not c.get("source_window")
                or c.get("page_verified") is not True or not row["attribution"].strip()
                or not row["rights_provenance"].get("historical_context")):
            raise ValueError("archival row lacks exact reviewed acquisition evidence")
        reviewed.append(dict(c, expected_original_sha256=digest, archival_attribution=row["attribution"]))
    combined = [*rows, *reviewed]
    for k in ("id", "slug"):
        if len({x[k] for x in combined}) != len(combined):
            raise ValueError(f"archival overlay collides on {k}")
    validate_batch(combined)
    effective = hashlib.sha256(json.dumps(dict(base, source_candidates=combined), sort_keys=True,
                                           separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    # Never present the overlay as a release candidate. Downstream must opt in
    # to the new effective identity before it can claim acquisition completeness.
    return dict(base, source_candidates=combined), {
        "candidate_manifest_sha256": effective, "base_candidate_manifest_sha256": base_sha,
        "effective_candidate_manifest_sha256": effective, "reviewed_source_overlay_sha256": overlay_sha,
        "reviewed_source_scout_sha256": scout_sha,
    }, True
