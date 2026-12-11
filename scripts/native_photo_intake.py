"""Admit an exact sourced-photo cut into private technical review only.

The caller supplies an authenticated, already extracted media directory and an
out-of-band SHA pin. No networking, upload, credentials, release record, or
publishing side effects are permitted by this entry point.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from documentary_mix import PHOTO_PROFILE, photo_files, technical_composition
from verify_candidate_mixed_motion import verify as verify_motion
from verify_candidate_pixels import verify as verify_captions

def require(ok, message):
    if not ok:
        raise ValueError(message)

def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def bound(root,name,limit):
    require(root.is_dir() and not root.is_symlink(),"private intake directory missing")
    path=root/name
    require(path.is_file() and not path.is_symlink() and 0<path.stat().st_size<=limit,"missing or unsafe intake file: "+name)
    return path

def precheck(root, ep, pin, manifest_pin):
    require(re.fullmatch(r"EP[0-9]{2,}",ep) and all(re.fullmatch(r"[a-f0-9]{64}",x) for x in (pin,manifest_pin)),
            "episode and expected MP4 and manifest SHA required")
    root=Path(root)
    media=bound(root,f"{ep}_R3_Exact_PRIVATE_QA.mp4",60_000_000)
    manifest=bound(root,f"{ep}_R3_Edit_Manifest_PENDING.json",1_000_000)
    tech=bound(root,f"{ep}_R3_Technical_Source_QA.json",1_000_000)
    require(sha(media)==pin and sha(manifest)==manifest_pin,"candidate MP4 or manifest off trusted pin")
    edl=json.loads(manifest.read_bytes());report=json.loads(tech.read_bytes())
    require(edl.get("episode")==report.get("episode")==ep and report.get("sha256")==pin and
            edl.get("media_profile")==report.get("media_profile")==PHOTO_PROFILE and edl.get("scenes")==report.get("edl"),
            "EDL and technical input disagree")
    require(not any(report.get(k) not in (None, False) for k in ("published","release_authorized")) and
            report.get("qa_approval") in (None,"pending"),"pre-approval claims are not intake evidence")
    counts=technical_composition(report)
    files=[media,manifest,tech,bound(root,f"{ep}_English_Subtitles.srt",1_000_000),bound(root,f"{ep}_R3_MobileSafe_English_Captions.ass",1_000_000)]
    for row in edl["scenes"]:
        if row["kind"]=="sourced_still":
            files+=photo_files(ep,row,root)
    return counts,files

def admit(root,ep,pin,manifest_pin):
    counts,files=precheck(root,ep,pin,manifest_pin)
    before={p.name:sha(p) for p in files}
    import shutil
    # Narrow snapshot avoids unintended files, wildcard duplicate matches and late substitutions.
    with tempfile.TemporaryDirectory(prefix="mbl-photo-intake-") as td:
        work=Path(td)
        for src in files:
            dst=work/src.name
            shutil.copyfile(src,dst)
            require(sha(dst)==before[src.name],"source changed during staging")
        media=work/files[0].name
        probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(media)],timeout=40))
        streams=probe["streams"];v=[x for x in streams if x["codec_type"]=="video"];a=[x for x in streams if x["codec_type"]=="audio"]
        require(len(streams)==2 and len(v)==len(a)==1 and (v[0]["codec_name"],v[0]["width"],v[0]["height"],v[0]["avg_frame_rate"],a[0]["codec_name"])==("h264",720,1280,"24/1","aac"),
                "wrong encoded video/audio format")
        require(165<=float(probe["format"]["duration"])<=175,"encoded duration outside gate")
        subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-i",str(media),"-f","null","-"],timeout=120,check=True)
        captions=verify_captions(work,ep,pin)
        motion=verify_motion(work,ep,pin)
        require(captions.get("caption_pixel_gate")=="pass" and captions.get("cue_count")==captions.get("cue_pass_count") and
                captions.get("cue_count",0)>=30,"real encoded caption check did not pass")
        require(motion.get("motion_signal_gate")=="pass" and motion["scene_pass_count"]==counts["real"]+counts["animation"],
                "independent motion check did not pass")
    return {"schema":"native_sourced_photo_intake_v1","episode":ep,"candidate_sha256":pin,"manifest_sha256":manifest_pin,
        "status":"private_technical_review_received","asset_and_evidence_hashes":before,"scene_counts":counts,
        "complete_decode_pass":True,"captions":captions,"motion":motion,"independent_speech_review":"pending",
        "editorial_and_rights_review":"pending","release_authorized":False,"published":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--artifact-dir",type=Path,required=True)
    p.add_argument("--episode",required=True)
    p.add_argument("--sha256",required=True)
    p.add_argument("--manifest-sha256",required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    report=admit(a.artifact_dir,a.episode,a.sha256,a.manifest_sha256)
    require(not a.output.exists(),"refusing to replace an intake receipt")
    with a.output.open("x",encoding="utf-8") as out:
        json.dump(report,out,indent=2);out.write("\n")
    print(a.episode,report["status"],report["scene_counts"],"RELEASE_NOT_AUTHORIZED")

if __name__=="__main__":
    main()
