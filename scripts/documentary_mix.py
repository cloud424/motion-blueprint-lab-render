"""A documentary target is not a substitute for evidence about each scene."""
import math
import re

KINDS=("real","animation","ai_still")
LABEL="AI-GENERATED REENACTMENT"

def check(ok, why):
    if not ok:
        raise ValueError(why)

def digest(x):
    return isinstance(x,str) and re.fullmatch(r"[0-9a-f]{64}",x) is not None

def composition(scenes):
    check(isinstance(scenes,list) and len(scenes)==12,"12-scene documentary evidence missing")
    check(all(s.get("scene",s.get("n"))==i and s.get("kind") in KINDS for i,s in enumerate(scenes,1)),"invalid scene order/type")
    counts={k:sum(s["kind"]==k for s in scenes) for k in KINDS}
    check(counts["animation"]==3,"three distinct scientific animations required")
    return counts

def technical_composition(report):
    """Validate the reported timeline, not a footage quota. No release approval."""
    profile=report.get("media_profile","all_footage_legacy")
    check(profile in ("all_footage_legacy","documentary_mixed_v1"),"unknown documentary profile")
    rows=report.get("edl",[])
    scenes=[dict(s,scene=s.get("scene",i)) for i,s in enumerate(rows,1)]
    counts=composition(scenes)
    check(report.get("unique_source_ids")==counts["real"] and report.get("distinct_original_mechanisms")==counts["animation"],"reported composition count mismatch")
    check(len({s.get("source_id") for s in scenes if s["kind"]=="real"})==counts["real"] and all(s.get("source_id") for s in scenes if s["kind"]=="real"),"repeated or missing real source identity")
    check(len({s.get("mechanism") for s in scenes if s["kind"]=="animation"})==3 and all(s.get("mechanism") for s in scenes if s["kind"]=="animation"),"repeated or missing mechanism")
    mixed=profile=="documentary_mixed_v1"
    check(mixed==(counts["ai_still"]>0),"media profile and scene types disagree")
    stills=[s for s in scenes if s["kind"]=="ai_still"]
    check(len({s.get("asset_sha256") for s in stills})==len(stills),"repeated still identity")
    for s in stills:
        check(digest(s.get("asset_sha256")) and digest(s.get("gap_evidence_sha256")) and digest(s.get("provenance_sha256")) and s.get("label")==LABEL and s.get("count_as_real_motion") is False,"still byte, provenance, gap or disclosure identity missing")
    end=0.;real=0.
    for s in scenes:
        a,b=float(s["start"]),float(s["end"])
        check(math.isfinite(a) and math.isfinite(b) and abs(a-end)<.06 and 10<=b-a<=16,"invalid scene timing")
        if s["kind"]=="real":real+=b-a
        end=b
    duration=float(report["duration"])
    check(math.isfinite(duration) and 165<=duration<=175 and abs(end-duration)<.12,"invalid timeline duration")
    ratio=float(report["real_ratio"])
    check(math.isfinite(ratio) and 0<=ratio<=1 and abs(real/duration-ratio)<.002,"incorrect measured footage ratio")
    return counts

def release_source_count(q):
    ids=q["real_source_ids"]; ledger=q["rights_evidence"]["source_ledger"]
    check(isinstance(ids,list) and isinstance(ledger,list) and len(ids)==len(set(ids))==len(ledger) and {s["id"] for s in ledger}==set(ids),"rights ledger must match every real source")
    mix=q.get("documentary_composition")
    if mix is None:
        check(len(ids)==9,"legacy all-footage candidate requires its original nine-source evidence")
        return len(ids)
    check(mix.get("candidate_sha256")==q.get("source_sha256") and digest(mix.get("candidate_sha256")),"composition candidate mismatch")
    scenes=mix["scenes"]; n=composition(scenes)
    check(n["ai_still"]>0 and n["real"]==len(ids),"mixed scene/source counts do not match")
    footage={s["scene"]:s["source_id"] for s in scenes if s["kind"]=="real"}
    check(len(footage)==len(set(footage.values())) and {s["scene"]:s["id"] for s in ledger}==footage,"scene-specific attribution mismatch")
    check(len({s["mechanism"] for s in scenes if s["kind"]=="animation"})==3,"repeated animation")
    stills=[s for s in scenes if s["kind"]=="ai_still"]
    check(len({s.get("asset_sha256") for s in stills})==len(stills),"repeated still")
    for s in stills:
        check(digest(s.get("asset_sha256")) and digest(s.get("gap_evidence_sha256")) and
              s.get("label")==LABEL and s.get("label_pixel_review")=="passed" and
              s.get("originality_review")=="passed" and s.get("count_as_real_motion") is False,
              "still needs original bytes, documented gap and visible disclosure")
    measured=sum(float(x["duration_used_seconds"]) for x in ledger)/float(q["duration_seconds"])
    fraction=float(mix["actual_real_fraction"])
    check(math.isfinite(fraction) and 0<=fraction<=1 and abs(measured-fraction)<.002,"real footage fraction mismatch")
    return len(ids)

def motion_pass(proof, mix=None):
    if proof.get("motion_signal_gate")!="pass" or proof.get("scene_count")!=12:
        return False
    rows=proof.get("samples",[])
    if len(rows)!=12:
        return False
    if mix is None:
        return proof.get("scene_pass_count")==12 and all(x.get("motion_signal_pass") is True and x.get("kind")!="ai_still" for x in rows)
    expected=mix["scenes"]; counts=composition(expected)
    return (proof.get("scene_pass_count")==12-counts["ai_still"] and
            all(row.get("scene")==s["scene"] and row.get("kind")==s["kind"] and
                (row.get("motion_signal_pass") is False and row.get("identity")==s["asset_sha256"] if s["kind"]=="ai_still"
                 else row.get("motion_signal_pass") is True and row.get("identity")==s.get("source_id",s.get("mechanism")))
                for row,s in zip(rows,expected)))
