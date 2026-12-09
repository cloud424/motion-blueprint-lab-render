"""Exact approval identity: stale documents are retained, not treated as current."""
import hashlib
import json
import re
from pathlib import Path

def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def current_release_record(state, q, root=Path("episodes")):
    """An old approved SHA must never suppress QA of a newer private candidate."""
    try:
        ep=state["episode"]
        if not re.fullmatch(r"EP[0-9]{2,}",ep):return False
        c=state["latest_candidate"];p=q["production"]
        if not (q.get("episode")==ep and q.get("release_authorized") is True and
                q.get("published") is False and q.get("source_sha256")==c["sha256"] and
                p["final_render_run_id"]==c["run_id"] and p["final_artifact_id"]==c["artifact_id"]):
            return False
        if not all(q.get(k)=="passed" for k in ("final_real_pixel_caption_review","real_scene_visual_review","rights_and_creator_review","history_and_science_review","complete_audio_video_review","originality_review")):
            return False
        for name,proof in (("Caption_Pixel_QA","independent_caption_evidence"),("Motion_Signal_QA","independent_motion_evidence"),("Editorial_Review","editorial_evidence")):
            path=Path(root)/f"{ep}_{name}.json"
            row=json.loads(path.read_text(encoding="utf-8"))
            expected=q[proof]["review_sha256" if name=="Editorial_Review" else "proof_sha256"]
            if (digest(path)!=expected or row.get("candidate_sha256")!=c["sha256"] or
                row.get("candidate_run_id")!=c["run_id"] or row.get("candidate_artifact_id")!=c["artifact_id"]):
                return False
        return True
    except (KeyError,TypeError,ValueError,OSError):
        return False
