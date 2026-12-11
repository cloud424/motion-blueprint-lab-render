"""A documentary target is not a substitute for evidence about each scene."""
import math
import re
from urllib.parse import urlsplit

KINDS=("real","animation","ai_still","sourced_still")
STILLS=frozenset(("ai_still","sourced_still"))
PHOTO_PROFILE="documentary_mixed_sourced_still_v1"
PHOTO_LABELS=("DOCUMENTARY PHOTOGRAPH | ","ARCHIVAL PHOTOGRAPH | ")
LABEL="AI-GENERATED REENACTMENT"

def check(ok, why):
    if not ok:
        raise ValueError(why)

def digest(x):
    return isinstance(x,str) and re.fullmatch(r"[0-9a-f]{64}",x) is not None

def still_count(counts):
    return counts["ai_still"]+counts.get("sourced_still",0)

def scene_profile(counts):
    return PHOTO_PROFILE if counts.get("sourced_still") else "documentary_mixed_v1" if counts["ai_still"] else "all_footage_legacy"

def photo_identity(row):
    check(all(digest(row.get(k)) for k in ("asset_sha256","original_sha256","provenance_sha256")),
          "photo original, crop or provenance hash missing")
    label=row.get("label")
    check(isinstance(label,str) and label.startswith(PHOTO_LABELS) and len(label)>=28 and
          row.get("count_as_real_motion") is False and
          not any(k in row for k in ("generation_provenance","mechanism","source_id")),
          "photo disclosure missing or photo misclassified")

def photo_files(ep, row, root):
    """Validate exact original/provenance/crop in an extracted candidate bundle."""
    import hashlib, json
    from pathlib import Path
    from PIL import Image
    check(re.fullmatch(r"EP[0-9]{2,}",ep) and type(row["scene"]) is int and 1<=row["scene"]<=12,"invalid photo path scope")
    photo_identity(row)
    n=row["scene"]; root=Path(root)
    names=(f"{ep}_Photo_{n:02d}.png",f"{ep}_Photo_{n:02d}_Original.jpg",f"{ep}_Photo_{n:02d}_Provenance.json")
    paths=[root/x for x in names]
    for f,key in zip(paths,("asset_sha256","original_sha256","provenance_sha256")):
        check(f.is_file() and not f.is_symlink() and 0<f.stat().st_size<=24_000_000 and
              hashlib.sha256(f.read_bytes()).hexdigest()==row[key],"photo archive bytes missing or changed")
    proof=json.loads(paths[2].read_bytes())
    check(proof["scene"]==n and proof["original_sha256"]==row["original_sha256"] and
          proof["asset_sha256"]==row["asset_sha256"] and proof["source_url"]==row["source_url"],
          "photo provenance not bound to source")
    box=proof["crop_box"]
    with Image.open(paths[1]) as original,Image.open(paths[0]) as crop:
        check(original.format=="JPEG" and crop.format=="PNG" and original.width*original.height<=30_000_000 and
              len(box)==4 and all(type(z) is int for z in box) and 0<=box[0]<box[2]<=original.width and
              0<=box[1]<box[3]<=original.height and tuple(crop.size)==(box[2]-box[0],box[3]-box[1]),"photo source/crop geometry unsupported")
        check(original.convert("RGB").crop(box).tobytes()==crop.convert("RGB").tobytes(),
              "crop pixels are not derived from the original")
    return paths

def photo_rights(q, photos):
    rows=q["rights_evidence"].get("sourced_still_ledger",[])
    check(isinstance(rows,list) and len(rows)==len(photos) and
          {r.get("scene") for r in rows}=={s["scene"] for s in photos}, "one exact rights record required per photo")
    by={r["scene"]:r for r in rows}
    originals=set()
    for s in photos:
        photo_identity(s)
        r=by[s["scene"]]
        check(r.get("candidate_sha256")==q.get("source_sha256") and
              all(r.get(k)==s[k] for k in ("asset_sha256","original_sha256","provenance_sha256","label")),
              "photo rights belong to other material or film")
        check(r.get("rights_review")==r.get("third_party_review")==r.get("label_pixel_review")=="passed",
              "photo permissions, third-party or encoded disclosure review pending")
        check(all(isinstance(r.get(k),str) and len(r[k].strip())>=n and
                  not re.search(r"[\x00-\x1f\x7f]",r[k]) for k,n in
                  (("creator",1),("modification",8),("rights_evidence",24),("territory_evidence",24),
                   ("third_party_evidence",24),("label_pixel_evidence",24))), "substantive photo review missing")
        for key in ("url","license"):
            v=r.get(key)
            u=urlsplit(v) if isinstance(v,str) else None
            check(u is not None and u.scheme=="https" and u.hostname and not u.username and not u.password and
                  not re.search(r"\s",v), "photo source or rights URL missing")
        samples=r.get("label_frame_sha256s",[])
        check(isinstance(samples,list) and len(samples)==6 and all(digest(x) for x in samples) and
              len(set(samples))>=2, "photo encoded disclosure needs six bound samples")
        check(r["original_sha256"] not in originals,"photo original reused")
        originals.add(r["original_sha256"])
    return rows

def composition(scenes):
    check(isinstance(scenes,list) and len(scenes)==12,"12-scene documentary evidence missing")
    check(all(s.get("scene",s.get("n"))==i and s.get("kind") in KINDS for i,s in enumerate(scenes,1)),"invalid scene order/type")
    counts={k:sum(s["kind"]==k for s in scenes) for k in KINDS}
    for row in scenes:
        if row["kind"]=="sourced_still":photo_identity(row)
    if not counts["sourced_still"]:counts.pop("sourced_still")
    check(counts["animation"]==3,"three distinct scientific animations required")
    return counts

def technical_composition(report):
    """Validate the reported timeline, not a footage quota. No release approval."""
    profile=report.get("media_profile","all_footage_legacy")
    check(profile in ("all_footage_legacy","documentary_mixed_v1",PHOTO_PROFILE),"unknown documentary profile")
    rows=report.get("edl",[])
    scenes=[dict(s,scene=s.get("scene",i)) for i,s in enumerate(rows,1)]
    counts=composition(scenes)
    check(report.get("unique_source_ids")==counts["real"] and report.get("distinct_original_mechanisms")==counts["animation"],"reported composition count mismatch")
    check(len({s.get("source_id") for s in scenes if s["kind"]=="real"})==counts["real"] and all(s.get("source_id") for s in scenes if s["kind"]=="real"),"repeated or missing real source identity")
    check(len({s.get("mechanism") for s in scenes if s["kind"]=="animation"})==3 and all(s.get("mechanism") for s in scenes if s["kind"]=="animation"),"repeated or missing mechanism")
    check(profile==scene_profile(counts),"media profile and scene types disagree")
    stills=[s for s in scenes if s["kind"] in STILLS]
    check(len({s.get("asset_sha256") for s in stills})==len(stills),"repeated still identity")
    for s in stills:
        if s["kind"]=="sourced_still":continue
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
        check(not q["rights_evidence"].get("sourced_still_ledger"),"unexpected photo rights in legacy episode")
        check(len(ids)==9,"legacy all-footage candidate requires its original nine-source evidence")
        return len(ids)
    check(mix.get("candidate_sha256")==q.get("source_sha256") and digest(mix.get("candidate_sha256")),"composition candidate mismatch")
    scenes=mix["scenes"]; n=composition(scenes)
    check(still_count(n)>0 and n["real"]==len(ids),"mixed scene/source counts do not match")
    footage={s["scene"]:s["source_id"] for s in scenes if s["kind"]=="real"}
    check(len(footage)==len(set(footage.values())) and {s["scene"]:s["id"] for s in ledger}==footage,"scene-specific attribution mismatch")
    check(len({s["mechanism"] for s in scenes if s["kind"]=="animation"})==3,"repeated animation")
    stills=[s for s in scenes if s["kind"] in STILLS]
    check(len({s.get("asset_sha256") for s in stills})==len(stills),"repeated still")
    for s in stills:
        if s["kind"]=="sourced_still":continue
        check(digest(s.get("asset_sha256")) and digest(s.get("gap_evidence_sha256")) and
              s.get("label")==LABEL and s.get("label_pixel_review")=="passed" and
              s.get("originality_review")=="passed" and s.get("count_as_real_motion") is False,
              "still needs original bytes, documented gap and visible disclosure")
    photo_rights(q,[s for s in stills if s["kind"]=="sourced_still"])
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
        return proof.get("scene_pass_count")==12 and all(x.get("motion_signal_pass") is True and x.get("kind") not in STILLS for x in rows)
    expected=mix["scenes"]; counts=composition(expected)
    return (proof.get("scene_pass_count")==12-still_count(counts) and
            all(row.get("scene")==s["scene"] and row.get("kind")==s["kind"] and
                (row.get("motion_signal_pass") is False and row.get("identity")==s["asset_sha256"] if s["kind"] in STILLS
                 else row.get("motion_signal_pass") is True and row.get("identity")==s.get("source_id",s.get("mechanism")))
                for row,s in zip(rows,expected)))
