#!/usr/bin/env python3
"""Produce only private, report-bound original-still fallback candidates.
No public posting, paid API, guessed rights, or technical-to-release promotion.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, tempfile
from pathlib import Path
from datetime import datetime, timezone
from select_private_candidate import (gh, artifacts, runs, digest, newest_candidate,
                                      expected_recipe, mixed_recipe_refresh_required,
                                      recipe_refresh_selftest)
from provision_source_led_draft import choose, reviewed_window, exact_source_archive, distinct_role_coverage
from native_dispatch import persist
from documentary_mix import LABEL
ROOT=Path("episodes")
WORK=Path("out_mixed")
MODEL="stable-diffusion-v1-5/stable-diffusion-v1-5"
WORKFLOW="render_mixed_R3.yml"
def req(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(Path(p).read_text())
def write(p,obj):Path(p).write_text(json.dumps(obj,indent=2,sort_keys=True,ensure_ascii=False)+"\n")
def key(x):return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def artwork_revision(s,gp):
    """Apply a visual rejection only to the exact original artwork revision."""
    ep=s["episode"]
    p=ROOT/f"{ep}_Artwork_Review.json"
    dp=ROOT/f"{ep}_SourceLed_R3_Draft.json"
    if not p.is_file() or not dp.is_file():return None
    r=read(p)
    if r.get("status")!="rework_required":return None
    req(r.get("episode")==ep and r.get("scope")=="exact_generated_artwork_visual_review" and r.get("release_authorized") is False,"invalid artwork review scope")
    req(r.get("source_report_sha256")==read(gp)["report_sha256"] and re.fullmatch(r"[a-f0-9]{64}",str(r.get("base_request_signature",""))),"artwork review belongs to different acquisition")
    d=read(dp)
    rows={x["n"]:x for x in d["scenes"] if x["type"]=="ai_still"}
    targets=r["rejected"]
    req(isinstance(targets,list) and targets and len({x["scene"] for x in targets})==len(targets),"invalid artwork rejection list")
    if not all(x["scene"] in rows and all(rows[x["scene"]].get(k)==x.get(k) for k in ("asset_sha256","provenance_sha256","work_key")) for x in targets):
        return None # this exact rejection was already superseded
    req(all(all(isinstance(x.get(k),str) and len(x[k].strip())>=20 for k in ("observation","replacement_prompt","negative_prompt")) for x in targets),"replacement guidance incomplete")
    req(not (ROOT/f"{ep}_R3_Release_QA.json").exists(),"do not replace a formally reviewed release")
    return r

def frozen_request_signature(s,gp,pp):
    revision=artwork_revision(s,gp)
    if revision is not None:
        return key({"episode":s["episode"],"source_report_sha256":revision["source_report_sha256"],"artwork_rejection":key(revision),"base_signature":revision["base_request_signature"],"model":MODEL})
    # Worker code updates and audio-only repairs must not change an existing
    # artwork request or regenerate its bound original images.
    if s.get("stage")!="source_acquisition":
        old=s.get("mixed_request_signature","")
        req(isinstance(old,str) and re.fullmatch(r"[a-f0-9]{64}",old),"frozen request identity missing")
        return old
    return key({"episode":s["episode"],"gap":digest(gp),"plan":digest(pp),"model":MODEL,"recipe":digest(Path(__file__))})

def exact_motion_failure(s):
    """Select only a current independently failed real scene, never a still."""
    ep=s["episode"]
    if s.get("stage")!="render_qa" or s.get("renderer")!="scripts/render_mixed_R3.py":
        return None
    if (ROOT/f"{ep}_R3_Release_QA.json").exists() or Path("published",ep+".json").exists():
        return None
    mp=ROOT/f"{ep}_Motion_Signal_QA.json"
    if not mp.is_file():return None
    from select_private_candidate import expected_recipe
    c=s.get("latest_candidate",{});p=read(mp)
    if not c or c.get("recipe")!=expected_recipe(s):return None
    if not (p.get("episode")==ep and p.get("candidate_sha256")==c.get("sha256")
            and p.get("candidate_run_id")==c.get("run_id") and p.get("candidate_artifact_id")==c.get("artifact_id")
            and p.get("release_approval")=="pending" and p.get("motion_signal_gate")=="review_required"
            and p.get("verifier_sha256")==digest(Path("scripts/verify_candidate_mixed_motion.py"))
            and p.get("legacy_measure_verifier_sha256")==digest(Path("scripts/verify_candidate_motion.py"))
            and c.get("acquisition_report_sha256")==s.get("last_source_result",{}).get("report_sha256")):
        return None
    rows=p.get("samples",[])
    if len(rows)!=12 or [x.get("scene") for x in rows]!=list(range(1,13)):return None
    failures=[x for x in rows if x.get("kind") in ("real","animation") and x.get("motion_signal_pass") is False]
    if not failures or any(x.get("kind")!="real" for x in failures):return None
    return p,failures

MOTION_RATES=(1.10,1.0,.90,.80,.70,.60,.50)
def motion_windows(lo,hi,seconds):
    # All trials are one contiguous interval of the SAME reviewed source.
    # Never loop, reverse, inject moving overlays or synthesize source motion.
    import math
    for rate in MOTION_RATES:
        last=hi-seconds*rate-.06
        if last<lo:continue
        starts={round(lo,3),math.floor(last*1000)/1000}
        starts.update(round(lo+i*.5,3) for i in range(int((last-lo)/.5)+1))
        for start in sorted(starts):
            if start>=lo-.000001 and start+seconds*rate+.02<=hi:
                yield start,rate

def restore_motion_scene(base,bound):
    """Rebuild from the canonical plan, accepting only a previously scoped trim."""
    import copy
    ev=bound.get("motion_recovery")
    if ev is None:return base
    win=base.get("reviewed_proxy_window",{})
    req(base["type"]=="real" and ev.get("original_window")==win and ev.get("source_candidates")==base.get("clip_candidates"),"motion recovery source changed")
    candidate=copy.deepcopy(base)
    for k in ("clip_start","source_playback_rate","source_note","reviewed_proxy_window","motion_recovery"):
        candidate[k]=bound[k]
    req(candidate==bound,"motion recovery changed unrelated editorial fields")
    start=float(bound["clip_start"]);rate=float(bound["source_playback_rate"])
    w=bound["reviewed_proxy_window"]
    req(.5<=rate<=1.12 and win["start_seconds"]<=start and start+(347/24)*rate+.02<=win["end_seconds"]+.001
        and w==dict(win,start_seconds=start),"motion recovery escaped reviewed source window")
    req(ev.get("trial_measurement",{}).get("motion_signal_pass") is True,"motion recovery lacks actual passing trial")
    return candidate

def recover_real_motion(ep,scene,meta,source,proof,row):
    """Measure source frames, then render and remeasure actual encoded trial.
    Independent final whole-film verification remains mandatory.
    """
    import copy, numpy as np
    import render_mixed_R3 as renderer
    from verify_candidate_motion import measures
    renderer.EP=ep
    previous=scene.get("motion_recovery",{})
    win=previous.get("original_window",scene.get("reviewed_proxy_window"))
    req(isinstance(win,dict) and win.get("sha256")==meta["sha256"]==digest(source)
        and win.get("original_sha256")==meta["original_sha256"]
        and row["identity"]==str(meta["pexels_id"]),"failed scene source identity changed")
    lo,hi=float(win["start_seconds"]),float(win["end_seconds"])
    req(0<=lo<hi<=float(meta["duration"])+.001 and hi-lo<=90,"reviewed window unavailable or unbounded")
    # Use the same visual composition and content region as the final gate.
    if scene.get("layout")=="context":
        vf=("[0:v]setpts=PTS-STARTPTS,split=2[bg0][fg0];"
            "[bg0]scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,"
            "boxblur=22:2,eq=brightness=-0.16:saturation=0.8,setsar=1,fps=24[bg];"
            "[fg0]scale=720:900:force_original_aspect_ratio=decrease,setsar=1,fps=24[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2-40:shortest=1,crop=720:576:0:290,scale=240:192[v]")
    else:
        vf=("[0:v]setpts=PTS-STARTPTS,scale=720:1280:force_original_aspect_ratio=increase,"
            "crop=720:1280,setsar=1,fps=24,crop=720:576:0:290,scale=240:192[v]")
    raw=subprocess.check_output(["ffmpeg","-v","error","-xerror","-ss",str(lo),"-i",str(source),"-t",str(hi-lo),
        "-filter_complex",vf,"-map","[v]","-an","-pix_fmt","rgb24","-f","rawvideo","-"],timeout=180)
    frames=np.frombuffer(raw,np.uint8).reshape(-1,192,240,3)
    times=np.arange(.5,renderer.SCENE_SEC-.5,1/6)
    tried={(round(float(scene["clip_start"]),3),round(float(scene["source_playback_rate"]),6))}
    tried.update((float(x["start"]),float(x["rate"])) for x in previous.get("failed_final_variants",[]))
    ranked=[]
    for start,rate in motion_windows(lo,hi,renderer.SCENE_SEC):
        if (start,rate) in tried:continue
        ix=np.rint((start-lo+times*rate)*24).astype(int)
        if ix[-1]>=len(frames):continue
        m=measures(frames[ix])
        ranked.append((m["motion_signal_pass"],min(m["third_coverage"]),m["active_interval_fraction"],-abs(1-rate),start,rate,m))
    ranked.sort(key=lambda x:x[:4],reverse=True)
    req(ranked,"no new reviewed contiguous motion window")
    history=list(previous.get("failed_final_variants",[]))
    history.append({"start":round(float(scene["clip_start"]),3),"rate":round(float(scene["source_playback_rate"]),6),"candidate_sha256":proof["candidate_sha256"]})
    diagnostics=[]
    with tempfile.TemporaryDirectory() as td:
        work=Path(td)
        for _,_,_,_,start,rate,estimate in ranked[:5]:
            trial=copy.deepcopy(scene)
            trial.update(clip_start=start,source_playback_rate=rate,reviewed_proxy_window=dict(win,start_seconds=start))
            note=scene["source_note"].split(" | RETIMED")[0]
            trial["source_note"]=note+(" | RETIMED" if rate!=1 else "")
            dst=work/"trial.mp4"
            renderer.render_real(trial,source,dst,work)
            data=subprocess.check_output(["ffmpeg","-v","error","-xerror","-i",str(dst),"-an","-vf",
                "crop=720:576:0:290,scale=240:192,fps=6","-pix_fmt","rgb24","-f","rawvideo","-"],timeout=90)
            f=np.frombuffer(data,np.uint8).reshape(-1,192,240,3)
            m=measures(f[int(.5*6):int((renderer.SCENE_SEC-.5)*6)])
            diagnostics.append({"start":start,"rate":rate,"measurement":m})
            if m["motion_signal_pass"]:
                trial["motion_recovery"]={"original_window":win,"source_candidates":scene["clip_candidates"],
                    "failed_candidate_sha256":proof["candidate_sha256"],"failed_verification_run_id":proof["verification_run_id"],
                    "failed_final_variants":history,"trial_measurement":m,"trial_sha256":digest(dst),
                    "scope":"Same licensed source, continuous reviewed interval, exact encoded trial only; final independent motion and all release QA required."}
                print("REAL_SCENE_MOTION_REPAIR_TRIAL_PASS",ep,scene["n"],json.dumps(diagnostics),flush=True)
                return trial
    print("REAL_SCENE_MOTION_REPAIR_TRIALS_BLOCKED",ep,scene["n"],json.dumps(diagnostics),flush=True)
    raise ValueError("no tested contiguous reviewed window passed unchanged motion gate; review different eligible source")

def motion_selftest():
    import copy
    v=list(motion_windows(0,16,347/24))
    assert v and all(s>=0 and s+(347/24)*r+.02<=16 and .5<=r<=1.12 for s,r in v)
    assert not list(motion_windows(0,2,347/24))
    a={"type":"real","clip_candidates":["source"],"clip_start":0,"source_playback_rate":1,
       "source_note":"REAL","reviewed_proxy_window":{"start_seconds":0,"end_seconds":16,"sha256":"a"*64,"original_sha256":"b"*64},"narration":"same"}
    b=copy.deepcopy(a);b.update(clip_start=1,source_playback_rate=.5,reviewed_proxy_window=dict(a["reviewed_proxy_window"],start_seconds=1),source_note="REAL | RETIMED")
    b["motion_recovery"]={"original_window":a["reviewed_proxy_window"],"source_candidates":["source"],"trial_measurement":{"motion_signal_pass":True}}
    assert restore_motion_scene(a,b)==b
    for bad in (dict(b,clip_start=20),dict(b,narration="changed"),dict(b,clip_candidates=["other"])):
        try:restore_motion_scene(a,bad)
        except ValueError:continue
        raise AssertionError("unsafe trim accepted")
    print("MIXED_REAL_MOTION_RECOVERY_SELFTEST_PASS",flush=True)

def candidates():
    for sp in sorted(ROOT.glob("EP*_Recovery_State.json")):
        s=read(sp);ep=s["episode"]
        if not re.fullmatch(r"EP[0-9]{2,}",ep) or s.get("approval")!="pending" or Path("published",ep+".json").exists():continue
        stage=s.get("stage")
        if stage not in ("source_acquisition","mixed_artwork_pending","render_pending","render_qa"):continue
        if stage=="render_pending" and s.get("renderer")!="scripts/render_mixed_R3.py":continue
        gp=ROOT/f"{ep}_Source_Role_Gaps.json";pp=Path("editorial",f"{ep}_Source_Led_Plan.json")
        if not gp.is_file() or not pp.is_file():continue
        g=read(gp);plan=read(pp);proof=s.get("last_source_result",{})
        h=g.get("still_fallback",{})
        if not h.get("requests") or g.get("conflict_roles"):continue
        if g.get("report_sha256")!=proof.get("report_sha256") or h.get("source_report_sha256")!=proof.get("report_sha256"):continue
        revision=artwork_revision(s,gp)
        if stage=="render_qa" and revision is None:
            motion_failure=exact_motion_failure(s)
            refresh=(s.get("renderer")=="scripts/render_mixed_R3.py" and
                     mixed_recipe_refresh_required(s,expected_recipe(s)))
            if motion_failure is None and not refresh:continue
            if refresh:
                from release_revision import current_release_record
                prior=ROOT/f"{ep}_R3_Release_QA.json"
                if prior.exists() and current_release_record(s,read(prior),ROOT):continue
                # Avoid duplicating an exact replacement already waiting for the
                # independent speech selector. An unavailable API is not proof
                # of absence; fail closed and let the next scheduled run retry.
                if newest_candidate(ep,s,{}):
                    print("MIXED_RECIPE_REFRESH_ALREADY_RENDERED",ep,flush=True)
                    continue
                print("MIXED_STALE_RECIPE_RECOVERY_SELECTED",ep,
                      json.dumps({"old":s["latest_candidate"]["recipe"],
                                  "current":expected_recipe(s),
                                  "publication_allowed":False}),flush=True)
        if stage=="render_pending" and revision is None:
            try:
                if newest_candidate(ep,s,{}):continue
            except (OSError,ValueError,KeyError,RuntimeError):pass
        yield sp,s,gp,g,pp,plan
def select():
    recipe_refresh_selftest()
    motion_selftest()
    artwork_preflight_selftest()
    chosen=next(candidates(),None)
    values={"needed":"false"}
    if chosen:
        sp,s,gp,g,pp,plan=chosen
        ep=s["episode"]
        sig=frozen_request_signature(s,gp,pp)
        values.update(needed="true",episode=ep,asset_key=sig[:20])
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:
        for k,v in values.items():f.write(k+"="+v+"\n")
    print("MIXED_WORK_SELECTION",values,flush=True)
def evidence_ok(asset,prov,w,sig):
    if not asset.is_file() or not prov.is_file():return False
    try:
        a=read(prov)
        return a.get("asset_sha256")==digest(asset) and a.get("work_key")==w["work_key"] and a.get("request_signature")==sig and a.get("generator")==MODEL and a.get("commercial_use_allowed") is True and a.get("original_generated_artwork") is True and a.get("paid_generation") is False
    except (ValueError,OSError):return False
def recover_art(ep,sig,art,works,prior=None,expected_signatures=None):
    expected_signatures=expected_signatures or {w["scene"]:sig for w in works}
    # Fetch only trusted workflow artifacts of the exact request/recipe.
    from prepare_review_packet import download
    name=f"{ep}_MIXED_ARTWORK_{sig[:20]}"
    recent=runs(WORKFLOW)
    if prior and isinstance(prior.get("run_id"),int):
        recent=[{"databaseId":prior["run_id"],"status":"completed"}]+[r for r in recent if r["databaseId"]!=prior["run_id"]]
    for run in recent:
        if run.get("status")!="completed":continue
        ar=artifacts(run["databaseId"]).get(name)
        if not ar:continue
        try:
            with tempfile.TemporaryDirectory() as td:
                tmp=Path(td);download(int(run["databaseId"]),ar["id"],name,tmp)
                for w in works:
                    i=w["scene"];a=tmp/f"{ep}_Still_{i:02d}.png";p=tmp/f"{ep}_Still_{i:02d}_Provenance.json"
                    if evidence_ok(a,p,w,expected_signatures[i]):
                        for f in (a,p):shutil.copyfile(f,art/f.name)
                if all(evidence_ok(art/f'{ep}_Still_{w["scene"]:02d}.png',art/f'{ep}_Still_{w["scene"]:02d}_Provenance.json',w,expected_signatures[w["scene"]]) for w in works):return
        except (ValueError,KeyError,OSError,RuntimeError,subprocess.SubprocessError) as e:
            print("ARTWORK_RECOVERY_PENDING",str(e)[:180],flush=True)
def bound_artifact_candidates(ep, sig, signatures, prior):
    """Find recipe-named artifacts even after many retries push out the original run."""
    from select_private_candidate import REPO
    req(re.fullmatch(r"EP[0-9]{2,}",ep),"invalid episode")
    keys={sig,*signatures.values()}
    req(all(re.fullmatch(r"[a-f0-9]{64}",x) for x in keys),"invalid request recipe hash")
    names={f"{ep}_MIXED_ARTWORK_{x[:20]}" for x in keys}
    def valid(r):
        return (r.get("name") in names and type(r.get("id")) is int and r["id"]>0 and
                r.get("expired") is False and type(r.get("size_in_bytes")) is int and
                0<r["size_in_bytes"]<=40*1024*1024)
    seen=set()
    old=prior.get("run_id") if prior else None
    recent=[r for r in runs(WORKFLOW) if r.get("status")=="completed"]
    recent.sort(key=lambda r:r["databaseId"]!=old)
    for run in recent:
        rid=run["databaseId"]
        try:
            for a in artifacts(rid).values():
                if valid(a) and a["id"] not in seen:
                    seen.add(a["id"]);yield rid,a["id"],a["name"]
        except (ValueError,TypeError,KeyError,OSError,RuntimeError,subprocess.SubprocessError) as e:
            print("BOUND_ARTWORK_RECOVERY_PENDING",str(e)[:180],flush=True)
    # Retried no-op runs may outnumber the rolling recent history. Search exact
    # names in this repository, then qualify the numerical workflow and run.
    meta=json.loads(gh("api",f"repos/{REPO}/actions/workflows/{WORKFLOW}"))
    wid=meta.get("id")
    req(type(wid) is int and wid>0 and meta.get("path")==f".github/workflows/{WORKFLOW}","could not verify artwork workflow")
    qualified={}
    for name in sorted(names,key=lambda n:(n==f"{ep}_MIXED_ARTWORK_{sig[:20]}",n)):
        result=json.loads(gh("api",f"repos/{REPO}/actions/artifacts?name={name}&per_page=100"))
        for a in result.get("artifacts",[]):
            if not valid(a) or a["name"]!=name or a["id"] in seen:continue
            rid=(a.get("workflow_run") or {}).get("id")
            if type(rid) is not int or rid<=0:continue
            if rid not in qualified:
                row=json.loads(gh("api",f"repos/{REPO}/actions/runs/{rid}"))
                qualified[rid]=(row.get("id")==rid and row.get("workflow_id")==wid and
                    row.get("status")=="completed" and row.get("repository",{}).get("full_name")==REPO and
                    row.get("head_repository",{}).get("full_name")==REPO and row.get("head_branch")=="main" and
                    row.get("event") in {"workflow_dispatch","schedule","workflow_run"})
            if not qualified[rid]:continue
            seen.add(a["id"]);yield rid,a["id"],name

def recover_bound_art(ep, sig, art, works, prior, expected_signatures, bound, gp):
    """Recover only previously bound bytes, even under an older archive name."""
    from prepare_review_packet import download
    rows={r["n"]:r for r in bound["scenes"] if r.get("type")=="ai_still"}
    wanted={w["scene"] for w in works}
    gap_sha=digest(gp)
    req(set(rows)==wanted and all(rows[i].get("gap_evidence_sha256")==gap_sha for i in wanted),
        "bound role gap evidence changed")
    prefix=f"{ep}_MIXED_ARTWORK_"
    def exact(folder,w):
        i=w["scene"];r=rows[i]
        a=folder/f"{ep}_Still_{i:02d}.png";p=folder/f"{ep}_Still_{i:02d}_Provenance.json"
        return evidence_ok(a,p,w,expected_signatures[i]) and digest(a)==r["asset_sha256"] and digest(p)==r["provenance_sha256"]
    def done():
        return all(exact(art,w) for w in works)
    if done():return
    for rid,aid,name in bound_artifact_candidates(ep,sig,expected_signatures,prior):
        try:
            with tempfile.TemporaryDirectory() as td:
                tmp=Path(td)
                download(rid,aid,name,tmp)
                if not (tmp/gp.name).is_file() or digest(tmp/gp.name)!=gap_sha:continue
                for w in works:
                    if exact(art,w) or not exact(tmp,w):continue
                    i=w["scene"]
                    for name2 in (f"{ep}_Still_{i:02d}.png",f"{ep}_Still_{i:02d}_Provenance.json"):
                        shutil.copyfile(tmp/name2,art/name2)
            if done():return
        except (ValueError,KeyError,OSError,RuntimeError,subprocess.SubprocessError) as e:
            print("BOUND_ARTWORK_RECOVERY_PENDING",str(e)[:180],flush=True)
def artwork_preflight(image, models, contract):
    """Screen actual original and predicted visible content BEFORE full encoding.

    This mirrors render_still's fit(720,640), y=215 and the independent
    frame crop (0,290,720,825). Actual encoded-frame QA remains mandatory.
    """
    from PIL import Image, ImageOps
    layout=ImageOps.fit(image.convert("RGB"),(720,640),method=Image.Resampling.LANCZOS).crop((0,75,720,610))
    original=models.inspect(image,contract)
    visible=models.inspect(layout,contract)
    outcomes=(original["verdict"],visible["verdict"])
    verdict=("screen_pass" if outcomes==("screen_pass","screen_pass") else
             "private_reject" if "reject" in outcomes else "private_review_pending")
    return {"original":original,"layout":visible,
            "verdict":verdict,"release_authorized":False}

def artwork_preflight_selftest():
    from PIL import Image
    class Probe:
        def __init__(self,decision):self.decision=iter(decision);self.sizes=[]
        def inspect(self,image,contract):
            self.sizes.append(image.size)
            return {"verdict":next(self.decision)}
    image=Image.new("RGB",(576,512))
    p=Probe(["screen_pass","screen_pass"])
    result=artwork_preflight(image,p,{})
    assert p.sizes==[(576,512),(720,535)] and result["verdict"]=="screen_pass" and result["release_authorized"] is False
    for pending in (["screen_pass","uncertain"],["uncertain","uncertain"]):
        result=artwork_preflight(image,Probe(pending),{})
        assert result["verdict"]=="private_review_pending" and result["release_authorized"] is False
    for bad in (["reject","screen_pass"],["reject","uncertain"],["reject","reject"]):
        assert artwork_preflight(image,Probe(bad),{})["verdict"]=="private_reject"
    print("ARTWORK_PREFLIGHT_LAYOUT_AND_FAIL_CLOSED_SELFTEST_PASS",flush=True)

def generate(ep,sig,art,works,expected_signatures=None,overrides=None):
    expected_signatures=expected_signatures or {w["scene"]:sig for w in works}
    overrides=overrides or {}
    from PIL import Image
    from verify_artwork_semantics import identity, calibration, calibrate, Models, contract, RULES
    # A cached replacement must have exact preflight evidence under the current
    # verifier/rules. Previously bound non-rejected originals remain immutable.
    def usable(w):
        i=w["scene"];a=art/f"{ep}_Still_{i:02d}.png";p=art/f"{ep}_Still_{i:02d}_Provenance.json"
        if not evidence_ok(a,p,w,expected_signatures[i]):return False
        if i not in overrides:return True
        proof=read(p).get("preflight",{})
        outcomes=(proof.get("original",{}).get("verdict"),proof.get("layout",{}).get("verdict"))
        disposition=("screen_pass" if outcomes==("screen_pass","screen_pass") else
                     "private_review_pending" if all(x in ("screen_pass","uncertain") for x in outcomes) else "private_reject")
        return (disposition in ("screen_pass","private_review_pending") and proof.get("verdict")==disposition
                and proof.get("release_authorized") is False and
                proof.get("asset_sha256")==digest(a) and proof.get("identity")==identity())
    missing=[w for w in works if not usable(w)]
    req(all(expected_signatures[w["scene"]]==sig for w in missing),"preserved artwork missing; never regenerate retained originals")
    if not missing:return
    screen_dir=art.parent/"artwork_screen"
    screen_dir.mkdir(parents=True,exist_ok=True)
    policy=read(RULES);cal=calibration();models=None
    # The same actual-image control regression and dual models are used for
    # new candidates. Do not trust a failed/stale calibration.
    if any(w["scene"] in overrides for w in missing):
        models=Models(policy,cal["models"] if cal else None)
        if cal is None:cal=calibrate(models,policy)
        write(screen_dir/"preflight_calibration.json",cal)
        req(cal.get("status")=="pass","preflight calibration failed; no replacement or film authorized")
    import torch
    from huggingface_hub import HfApi, hf_hub_download
    from diffusers import StableDiffusionPipeline, DPMSolverMultistepScheduler
    info=HfApi().model_info(MODEL)
    license_name=getattr(info.card_data,"license",None)
    req(license_name=="creativeml-openrail-m" and re.fullmatch(r"[a-f0-9]{40}",str(info.sha)),"public model commercial-use license/revision not verified")
    revision=info.sha
    card=Path(hf_hub_download(MODEL,"README.md",revision=revision)).read_text()
    req("creativeml-openrail-m" in card.lower(),"model license declaration missing")
    torch.set_num_threads(min(4,os.cpu_count() or 2))
    pipe=StableDiffusionPipeline.from_pretrained(MODEL,revision=revision,torch_dtype=torch.float32,use_safetensors=True)
    pipe.scheduler=DPMSolverMultistepScheduler.from_config(pipe.scheduler.config)
    pipe=pipe.to("cpu");pipe.enable_attention_slicing()
    details={
        "fiber_prep":"close-up of wet pale bast fibers and clean linen rags in separate wooden tubs, craftsperson rinsing fibers in clear water, natural workshop light",
        "beating":"wooden pestle and shallow heavy stone mortar filled with damp white plant-fiber pulp, traditional hand papermaking workshop, realistic wooden implements",
        "drying":"rows of distinct wet handmade ivory paper sheets carefully hung over wooden drying poles in a traditional craft workshop, diffuse daylight, no printing or writing"
    }
    for w in missing:
        i=w["scene"];role=w["role"]
        prompt="Photorealistic cinematic documentary reenactment, historically plausible handcraft, "+details.get(role,w["subject"]+". "+w["visual_fact"])+", natural realistic materials, well lit, detailed composition, no text, no watermark, no logos, anonymous adult craftspeople if needed"
        negative="cartoon, CGI, diagram, blurry, text, watermark, modern branding, distorted anatomy"
        override=overrides.get(i)
        if override:
            prompt=override["replacement_prompt"]
            negative+=", "+override["negative_prompt"]
        # Only rejected scenes get the new adaptive candidate search. Work on
        # exact layout aspect, multiple compositions and fresh seeds. Never
        # encode a full film just to discover that the replacement is wrong.
        run_id=os.environ.get("GITHUB_RUN_ID","local")
        run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT","1")
        preflight=None;image=None
        a=art/f"{ep}_Still_{i:02d}.png";p=art/f"{ep}_Still_{i:02d}_Provenance.json"
        if override:
            # Clear only this worktree's unbound replacement, not any archive
            # or retained original. Failed alternatives go to a separate artifact.
            a.unlink(missing_ok=True);p.unlink(missing_ok=True)
            co=contract(w,policy)
            choices=[{"prompt":prompt,"negative":override["negative_prompt"]}]
            choices.extend(v for v in co["variants"] if v["prompt"]!=prompt)
            width,height=576,512
            deferred=[]
            for trial in range(3):
                v=choices[trial%len(choices)]
                prompt=v["prompt"]
                negative="cartoon, CGI, diagram, blurry, text, watermark, modern branding, distorted anatomy, "+v["negative"]
                seed=int(key({"work_key":w["work_key"],"revision":sig,"run_id":run_id,"run_attempt":run_attempt,"trial":trial})[:8],16)
                steps=28+trial*4;guidance=(6.5,7.0,7.5)[trial]
                output=pipe(prompt,negative_prompt=negative,width=width,height=height,num_inference_steps=steps,guidance_scale=guidance,generator=torch.Generator(device="cpu").manual_seed(seed))
                req(output.nsfw_content_detected is not None and not any(output.nsfw_content_detected),"model safety result unavailable or flagged")
                candidate=output.images[0].convert("RGB")
                req(candidate.size==(width,height),"unexpected generated dimensions")
                alternative=screen_dir/f"scene_{i:02d}_trial_{trial+1}.png"
                candidate.save(alternative)
                proof=artwork_preflight(candidate,models,co)
                proof.update(scene=i,trial=trial+1,seed=seed,asset_sha256=digest(alternative),identity=identity(),models=models.meta,
                             prompt=prompt,negative_prompt=negative,generation_settings={"steps":steps,"width":width,"height":height,"guidance_scale":guidance},
                             scope="pre-render private screen only; actual encoded QA still required")
                write(alternative.with_suffix(".json"),proof)
                print("ARTWORK_PRE_RENDER_SCREEN",ep,i,trial+1,proof["verdict"],flush=True)
                if proof["asset_sha256"]==override["asset_sha256"]:continue
                if proof["verdict"]=="screen_pass":
                    image=candidate;preflight=proof;shutil.copyfile(alternative,a);break
                if proof["verdict"]=="private_review_pending":
                    # Prefer the strongest minimum observed similarity; never
                    # translate this ranking into an approval or screen pass.
                    score=min(float(proof[x]["similarity_margin"]) for x in ("original","layout"))
                    deferred.append((score,trial,alternative,proof))
            if image is None and deferred:
                _,_,alternative,preflight=max(deferred,key=lambda x:(x[0],-x[1]))
                with Image.open(alternative) as im:image=im.convert("RGB")
                prompt=preflight["prompt"];negative=preflight["negative_prompt"];seed=preflight["seed"]
                steps=preflight["generation_settings"]["steps"];guidance=preflight["generation_settings"]["guidance_scale"]
                shutil.copyfile(alternative,a)
                print("ARTWORK_PRIVATE_REVIEW_PENDING_NOT_APPROVED",ep,i,preflight["asset_sha256"],flush=True)
            req(image is not None,"All replacement trials have a real model rejection; retain evidence and retry through native recovery")
        else:
            seed=int(w["work_key"][:8],16);steps=20;width,height=768,512;guidance=7.0
            output=pipe(prompt,negative_prompt=negative,width=width,height=height,num_inference_steps=steps,guidance_scale=guidance,generator=torch.Generator(device="cpu").manual_seed(seed))
            req(output.nsfw_content_detected is not None and not any(output.nsfw_content_detected),"model safety result unavailable or flagged")
            image=output.images[0].convert("RGB")
            req(image.size==(width,height),"unexpected generated dimensions")
            image.save(a)
        with Image.open(a) as im:im.verify()
        write(p,{"episode":ep,"scene":i,"work_key":w["work_key"],"request_signature":sig,"asset_sha256":digest(a),"generator":MODEL,"generation_reference":f"https://huggingface.co/{MODEL}/tree/{revision}","model_revision":revision,"model_card_sha256":hashlib.sha256(card.encode()).hexdigest(),"model_license":license_name,"rights_basis":"CreativeML Open RAIL-M public model license permits commercial output use subject to license restrictions and third-party rights; original text-to-image with no supplied third-party image. Semantic and third-party review remains pending.","commercial_use_allowed":True,"original_generated_artwork":True,"paid_generation":False,"prompt":prompt,"seed":seed,"generation_settings":{"steps":steps,"width":width,"height":height,"guidance_scale":guidance},"preflight":preflight,"source_role":role,"label":LABEL,"review":"pending"})
        print("ORIGINAL_ARTWORK_BYTES",ep,i,digest(a),flush=True)
def produce(ep,shortsig):
    chosen=next((x for x in candidates() if x[1]["episode"]==ep),None)
    req(chosen is not None,"mixed request changed or already rendered")
    sp,s,gp,g,pp,plan=chosen;proof=s["last_source_result"]
    revision=artwork_revision(s,gp)
    motion_failure=exact_motion_failure(s) if revision is None else None
    sig=frozen_request_signature(s,gp,pp)
    req(sig[:20]==shortsig,"request changed")
    works=g["still_fallback"]["requests"];by_scene={x["scene"]:x for x in works}
    req(len(by_scene)==len(works) and all(x["episode"]==ep and x["paid_generation_allowed"] is False and x["on_screen_disclosure"]==LABEL and x["count_as_real_motion"] is False and g["source_role_coverage"][str(x["scene"])]["actual_options"]==0 for x in works),"still request not justified")
    base=WORK/ep;art=base/"artwork";src=base/"sources";out=base/"candidate"
    for d in (art,src,out):d.mkdir(parents=True,exist_ok=True)
    exact_source_archive(proof["run_id"],proof["artifact_id"],s["source_artifact"],src)
    rp=src/f"{ep}_Source_Acquisition_Report.json";report=read(rp);manifest=Path(s["source_candidates_document"])
    req(digest(rp)==proof["report_sha256"]==g["report_sha256"] and report["candidate_manifest_sha256"]==digest(manifest) and report["QA_APPROVED"] is False,"source checkpoint mismatch")
    items={x["slug"]:x for x in read(manifest)["source_candidates"] if not x.get("skip_reason")}
    rows=[]
    for v in report["outputs"]:
        if v.get("result")!="downloaded_valid_media_not_release_approved":continue
        m=v["meta"];item=items.get(m["slug"])
        if not item:continue
        f=src/(m["slug"]+".mp4")
        req(f.is_file() and f.stat().st_size==m["bytes"] and digest(f)==m["sha256"] and str(m["pexels_id"])==str(item["id"]) and m["page"]==item["url"] and m["license"]==item["license"] and m["contributor"]==item["author"],"source identity mismatch")
        if m["duration"]>=14.5 and item.get("page_verified") is True:rows.append(m)
    coverage=distinct_role_coverage(plan["scenes"],rows,items)
    req(not coverage["conflict_roles"] and {x["role"] for x in works}==set(coverage["missing_roles"]),"source gaps no longer current")
    selected,_=choose([x for x in plan["scenes"] if x["n"] not in by_scene],rows,items)
    req(selected is not None and len(selected)+len(works)==9,"distinct source assignment incomplete")
    expected_signatures={w["scene"]:s.get("mixed_artwork_signatures",{}).get(str(w["scene"]),s.get("mixed_request_signature",sig)) for w in works}
    overrides={x["scene"]:x for x in revision["rejected"]} if revision else {}
    if revision:
        for i in overrides:expected_signatures[i]=sig
        req(read(sp)==s,"checkpoint advanced before artwork repair")
        s.update(stage="mixed_artwork_pending",mixed_request_signature=sig,
                 mixed_artwork_signatures={str(i):v for i,v in expected_signatures.items()},
                 artwork_repair_pending={"rejection_sha256":key(revision),"base_request_signature":revision["base_request_signature"],"scenes":sorted(overrides)},
                 qa_status="artwork_semantic_repair_pending",next_action="Replace only exact rejected artwork; retain source clips, factual narration and original motion. New independent QA required.")
        persist(sp,s)
    # Freeze this exact report so a concurrent source poll cannot change the draft.
    elif s["stage"]=="source_acquisition":
        expected_signatures={w["scene"]:sig for w in works}
        req(read(sp)==s,"checkpoint advanced")
        s.update(stage="mixed_artwork_pending",render_provisioning="original_stills_pending",mixed_request_signature=sig,next_action="Generate original report-bound cinematic stills; retain six distinct real roles and three mechanisms. No release approval.")
        persist(sp,s)
    else:req(s.get("mixed_request_signature")==sig,"request revision changed; reconcile prior artwork")
    shutil.copyfile(gp,art/gp.name)
    dp=ROOT/f"{ep}_SourceLed_R3_Draft.json"
    bound=read(dp) if dp.exists() else None
    if bound is not None and not revision:
        recover_bound_art(ep,sig,art,works,s.get("latest_candidate"),expected_signatures,bound,gp)
    else:
        recover_art(ep,sig,art,works,s.get("latest_candidate"),expected_signatures)
    if revision:
        # The current review is bound to actual previous artwork. Preserve any
        # non-rejected originals using its exact archive, not a new generation.
        retained=[w for w in works if w["scene"] not in overrides]
        if retained:
            from prepare_review_packet import download
            with tempfile.TemporaryDirectory() as td:
                tmp=Path(td)
                download(revision["reviewed_artwork_run_id"],revision["reviewed_artwork_artifact_id"],revision["reviewed_artwork_name"],tmp)
                for w in retained:
                    i=w["scene"];a=tmp/f"{ep}_Still_{i:02d}.png";p=tmp/f"{ep}_Still_{i:02d}_Provenance.json";row=bound["scenes"][i-1]
                    req(evidence_ok(a,p,w,expected_signatures[i]) and digest(a)==row["asset_sha256"] and digest(p)==row["provenance_sha256"],"retained original artwork changed")
                    for f in (a,p):shutil.copyfile(f,art/f.name)
        generate(ep,sig,art,works,expected_signatures,overrides)
        for i,x in overrides.items():req(digest(art/f"{ep}_Still_{i:02d}.png")!=x["asset_sha256"],"regeneration returned rejected image")
        print("ARTWORK_SEMANTIC_REPAIR_GENERATED",ep,sorted(overrides),"NEW_VISUAL_REVIEW_PENDING",flush=True)
    elif bound is not None:
        # Reuse the exact original artwork bytes. A missing bound still cannot
        # be silently regenerated under an already approved provenance hash.
        for w in works:
            i=w["scene"];a=art/f"{ep}_Still_{i:02d}.png";p=art/f"{ep}_Still_{i:02d}_Provenance.json"
            row=bound["scenes"][i-1]
            req(evidence_ok(a,p,w,expected_signatures[i]) and digest(a)==row["asset_sha256"] and digest(p)==row["provenance_sha256"] and digest(gp)==row["gap_evidence_sha256"],"bound artwork missing or changed; retain exact original evidence")
        print("EXACT_BOUND_ARTWORK_REUSED",ep,len(works),flush=True)
    else:
        generate(ep,sig,art,works,expected_signatures)
    scenes=[]
    for x in plan["scenes"]:
        n=x["n"];v={k:z for k,z in x.items() if k not in ("aliases","role")}
        if n in by_scene:
            w=by_scene[n];a=art/f"{ep}_Still_{n:02d}.png";p=art/f"{ep}_Still_{n:02d}_Provenance.json"
            req(evidence_ok(a,p,w,expected_signatures[n]),"artwork file/provenance invalid")
            v.update(type="ai_still",label=LABEL,asset_sha256=digest(a),provenance_sha256=digest(p),gap_evidence_sha256=digest(gp),work_key=w["work_key"],count_as_real_motion=False,source_role=w["role"],source_note=LABEL)
            for f in (a,p):shutil.copyfile(f,src/f.name)
        elif x["type"]=="real":
            m=selected[n];item=items[m["slug"]];r=reviewed_window(m,item);req(r is not None,"source review changed")
            v.update(clip_candidates=[m["slug"]],clip_start=r["start_seconds"],source_note=r["source_note"],source_role=x["role"],source_selection_basis=r["basis"])
            if r["basis"]=="exact_proxy_visual_review":
                v["reviewed_proxy_window"]={"sha256":m["sha256"],"original_sha256":m["original_sha256"],"start_seconds":r["start_seconds"],"end_seconds":r["end_seconds"]}
                # Use the reviewed window without duplicating footage. Modest speed-up
                # for an extended window is explicitly recorded in the edit manifest.
                v["source_playback_rate"]=min(1.12,max(1.0,(r["end_seconds"]-r["start_seconds"]-.06)/(347/24)))
        if bound is not None and v["type"]=="real":
            v=restore_motion_scene(v,bound["scenes"][n-1])
        scenes.append(v)
    shutil.copyfile(gp,src/gp.name)
    draft={k:v for k,v in plan.items() if k!="scenes"}
    draft.update(scenes=scenes,media_profile="documentary_mixed_v1",stage="private_draft_pending_actual_render_and_QA",selected_acquisition_report_sha256=digest(rp),selected_source_run_id=proof["run_id"],selected_source_artifact_id=proof["artifact_id"],source_role_selection_only=True)
    if bound is not None:
        from recover_speech_recipe import content_id
        req(read(dp)==bound,"mixed draft changed during recovery")
        if revision:
            import copy
            a,b=copy.deepcopy(bound),copy.deepcopy(draft)
            for i in overrides:
                for field in ("asset_sha256","provenance_sha256"):
                    a["scenes"][i-1].pop(field,None);b["scenes"][i-1].pop(field,None)
            req(content_id(a)==content_id(b),"artwork repair must not change sources, science, timeline or narration")
            for field in ("voice_speed","auto_speech_recovery","speech_repair"):
                if field in bound:draft[field]=bound[field]
            persist(dp,draft)
        else:
            req(content_id(bound)==content_id(draft),"existing mixed draft content differs; retain exact old bytes")
            print("EXACT_MIXED_CONTENT_REUSED",ep,"voice_speed",bound.get("voice_speed",1.24),flush=True)
            if motion_failure is not None:
                import copy
                draft=copy.deepcopy(bound)
                motion_proof,failures=motion_failure
                for row in failures:
                    n=row["scene"];m=selected[n]
                    draft["scenes"][n-1]=recover_real_motion(ep,draft["scenes"][n-1],m,src/(m["slug"]+".mp4"),motion_proof,row)
                # Recheck exact current recipe and proof before changing draft.
                req(read(sp)==s and read(dp)==bound and exact_motion_failure(s)==motion_failure,"motion recovery evidence advanced")
                persist(dp,draft)
    else:persist(dp,draft)
    current=read(sp)
    req(current.get("approval")=="pending" and current.get("mixed_request_signature")==sig and current["last_source_result"]["report_sha256"]==proof["report_sha256"],"current checkpoint changed")
    current.update(stage="render_pending",draft=str(dp),renderer="scripts/render_mixed_R3.py",render_workflow=".github/workflows/render_mixed_R3.yml",render_artifact=f"{ep}_R3_PRIVATE_QA",render_qa_artifact=f"{ep}_R3_QA_EVIDENCE",selected_real_source_count=len(selected),render_provisioning="mixed_original_artwork_bound",next_action="Render and independently verify the exact mixed documentary. Native AI disclosure and rights review remain mandatory.")
    if motion_failure is not None:
        current["motion_repair_pending"]={"from_sha256":motion_failure[0]["candidate_sha256"],"from_run_id":motion_failure[0]["candidate_run_id"],"verification_run_id":motion_failure[0]["verification_run_id"],"scenes":[{"scene":x["scene"],"evidence":draft["scenes"][x["scene"]-1]["motion_recovery"]} for x in motion_failure[1]],"draft_sha256":digest(dp),"release_approval":"pending"}
        current["qa_status"]="independent_motion_retry_pending"
    persist(sp,current)
    print("MIXED_DRAFT_BOUND",ep,len(selected),len(works),digest(dp),flush=True)
    subprocess.run(["python","scripts/render_mixed_R3.py","--episode",ep,"--draft",str(dp),"--source-dir",str(src),"--out-dir",str(out)],check=True)
    from documentary_mix import technical_composition
    q=read(out/f"{ep}_R3_Technical_Source_QA.json")
    counts=technical_composition(q)
    req(q["sha256"]==digest(out/q["media"]) and counts["real"]==len(selected) and counts["ai_still"]==len(works),"render bytes/composition mismatch")
    print("PRIVATE_MIXED_RENDER_READY",ep,q["sha256"],counts,"NO_RELEASE_APPROVAL",flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--select",action="store_true");p.add_argument("--episode");p.add_argument("--asset-key");a=p.parse_args()
    if a.select:select()
    else:produce(a.episode,a.asset_key)
