#!/usr/bin/env python3
"""Assemble exact private-film source, narration, technical and temporal evidence.
This job does not decide copyright, scientific correctness, or release approval.
"""
import argparse, hashlib, json, os, re, subprocess, tempfile
from pathlib import Path, PurePosixPath
import shutil, zipfile, stat
from release_revision import current_release_record
from documentary_mix import technical_composition, composition, motion_pass, digest as valid_digest, LABEL, STILLS, PHOTO_PROFILE, still_count, scene_profile, photo_files
from datetime import datetime,timezone
from PIL import Image,ImageDraw
import select_private_candidate as selector

ROOT=Path("episodes")
WORKFLOW="prepare_review_packet.yml"
def read(p):return json.loads(Path(p).read_text(encoding="utf-8"))
def sha(p):return selector.digest(p)
def req(ok,msg):
    if not ok:raise ValueError(msg)
def one(root,name):
    paths=list(Path(root).rglob(name));req(len(paths)==1,"expected exactly one "+name);return paths[0]
def exact_proof(d,c,ep):
    return d.get("episode")==ep and d.get("candidate_sha256")==c.get("sha256") and d.get("candidate_run_id")==c.get("run_id") and d.get("candidate_artifact_id")==c.get("artifact_id") and d.get("release_approval")=="pending"
def technical(s,ep):
    c=s["latest_candidate"];a=s["independent_speech_review"]
    req(c.get("recipe")==selector.expected_recipe(s),"candidate recipe no longer current")
    req(c.get("acquisition_report_sha256")==s["last_source_result"]["report_sha256"],"source report no longer current")
    req(a.get("candidate_sha256")==c["sha256"] and a.get("candidate_run_id")==c["run_id"] and a.get("status")=="pass","independent speech proof stale or failed")
    req(a["aligned_word_fraction"]>=.94 and a["extra_word_fraction"]<=.08 and a["caption_word_timing_p90_seconds"]<=.70 and a["caption_word_coverage_exact"] is True and a["full_decode_pass"] is True,"independent speech gate not satisfied")
    p=read(ROOT/f"{ep}_Caption_Pixel_QA.json");m=read(ROOT/f"{ep}_Motion_Signal_QA.json")
    req(exact_proof(p,c,ep) and exact_proof(m,c,ep),"pixel or motion proof candidate mismatch")
    req(p.get("verifier_sha256")==sha(Path("scripts/verify_candidate_pixels.py")) and p.get("caption_pixel_gate")=="pass" and p.get("cue_count")==p.get("cue_pass_count")==a["caption_events"] and p["cue_count"]>=30 and len(p["samples"])==p["cue_count"] and all(x.get("pass") is True for x in p["samples"]),"pixel gate not satisfied")
    profile=c.get("media_profile","all_footage_legacy")
    req(profile in ("all_footage_legacy","documentary_mixed_v1",PHOTO_PROFILE),"unknown candidate media profile")
    mixed=profile!="all_footage_legacy"
    legacy=Path("scripts/verify_candidate_motion.py")
    verifier=Path("scripts/verify_candidate_mixed_motion.py") if mixed else legacy
    req(m.get("verifier_sha256")==sha(verifier) and m.get("motion_signal_gate")=="pass","motion verifier stale or failed")
    if mixed:
        req(m.get("legacy_measure_verifier_sha256")==sha(legacy),"mixed measurement verifier stale")
        rows=m["samples"];static=sum(x["kind"] in STILLS for x in rows)
        req(static>0 and len(rows)==12 and m["scene_count"]==12 and m["scene_pass_count"]==12-static and all(x.get("motion_signal_pass") is (x["kind"] not in STILLS) for x in rows),"mixed moving/still signal mismatch")
    else:
        req(motion_pass(m),"motion gate not satisfied")
    return c,a,p,m

def download(run,aid,name,dest):
    req(type(run) is int and run>0 and type(aid) is int and aid>0,"invalid artifact identity")
    req(re.fullmatch(r"EP[0-9]{2,}_[A-Za-z0-9_]+",name),"invalid artifact scope")
    # A workflow re-run can leave multiple artifacts with the same name.
    # Bind the actual archive to its numeric ID, not a name-keyed dictionary.
    listing=json.loads(selector.gh("api",f"repos/{selector.REPO}/actions/runs/{run}/artifacts?per_page=100"))
    exact=[x for x in listing.get("artifacts",[]) if x.get("id")==aid and x.get("name")==name and x.get("expired") is False]
    req(len(exact)==1,"exact artifact missing, expired or changed")
    dest=Path(dest);dest.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive=Path(tmp)/"artifact.zip"
        with archive.open("wb") as out:
            subprocess.run(["gh","api",f"repos/{selector.REPO}/actions/artifacts/{aid}/zip"],stdout=out,check=True,timeout=240)
        signed=exact[0].get("digest")
        if signed:req(signed=="sha256:"+sha(archive),"artifact archive digest mismatch")
        with zipfile.ZipFile(archive) as z:
            entries=[i for i in z.infolist() if not i.is_dir()]
            req(len(entries)<=1000 and sum(i.file_size for i in entries)<=2*1024**3,"artifact archive exceeds private review bounds")
            seen=set()
            for i in entries:
                path=PurePosixPath(i.filename)
                req(not path.is_absolute() and all(x not in ("..",".","") for x in path.parts) and "\\" not in i.filename and not stat.S_ISLNK(i.external_attr>>16),"unsafe artifact member")
                target=dest.joinpath(*path.parts)
                req(target not in seen and not target.exists(),"duplicate artifact member")
                seen.add(target);target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(i) as src,target.open("xb") as dst:shutil.copyfileobj(src,dst)

def still_input(ep,i,s,b,final_root,report_sha,out):
    """Read original artwork and documented search gap; never manufacture review flags."""
    req(final_root is not None and out is not None,"mixed candidate original assets unavailable")
    fields=("asset_sha256","gap_evidence_sha256","provenance_sha256","label","work_key","count_as_real_motion")
    req(all(s.get(k)==b.get(k) for k in fields),"still draft/EDL identity mismatch")
    req(all(valid_digest(b.get(k)) for k in ("asset_sha256","gap_evidence_sha256","provenance_sha256","work_key")) and b["label"]==LABEL and b["count_as_real_motion"] is False,"still identity incomplete")
    gap=one(final_root,f"{ep}_Source_Role_Gaps.json")
    prov=one(final_root,f"{ep}_Still_{i:02d}_Provenance.json")
    asset=one(final_root,f"{ep}_Still_{i:02d}.png")
    req(sha(gap)==b["gap_evidence_sha256"] and sha(prov)==b["provenance_sha256"] and sha(asset)==b["asset_sha256"],"still original/gap/provenance bytes changed")
    g=read(gap);a=read(prov)
    req(g.get("episode")==ep and g.get("report_sha256")==report_sha and g.get("still_fallback",{}).get("source_report_sha256")==report_sha,"gap belongs to another acquisition")
    matches=[x for x in g["still_fallback"]["requests"] if x.get("scene")==i and x.get("work_key")==b["work_key"]]
    req(len(matches)==1,"exact still request missing")
    work=matches[0]
    role=work.get("role")
    req(work.get("episode")==ep and role in g.get("missing_roles",[]) and g["source_role_coverage"][str(i)]["actual_options"]==0 and work.get("on_screen_disclosure")==LABEL and work.get("count_as_real_motion") is False,"unsubstantiated source gap")
    req(a.get("episode")==ep and a.get("scene")==i and a.get("work_key")==b["work_key"] and a.get("asset_sha256")==b["asset_sha256"] and a.get("original_generated_artwork") is True and a.get("commercial_use_allowed") is True,"artwork origin/rights record incomplete")
    req(all(isinstance(a.get(k),str) and len(a[k].strip())>=3 for k in ("generator","generation_reference","rights_basis")),"artwork generation provenance missing")
    with Image.open(asset) as im:
        req(im.format=="PNG" and min(im.size)>=512,"original artwork dimensions/format invalid")
        im.verify()
    for path in (asset,prov,gap):
        dst=out/path.name
        if dst.exists():req(sha(dst)==sha(path),"conflicting still evidence file")
        else:shutil.copyfile(path,dst)
    return {**{k:b[k] for k in fields},"source_role":role,"original_asset":asset.name,"provenance_file":prov.name,"gap_file":gap.name,"generation_provenance":a,"label_pixel_review":"pending","originality_review":"pending","rights_and_third_party_review":"pending"}

def ledger(ep,d,t,e,report,items,source_root,final_root=None,out=None,report_sha=None):
    req(d["episode"]==t["episode"]==e["episode"]==report["episode"]==ep,"episode mismatch")
    req(report["QA_APPROVED"] is False and t["qa_approval"]=="pending" and t["published"] is False,"invalid private evidence")
    req(t["edl"]==e["scenes"] and len(e["scenes"])==len(d["scenes"])==12,"timeline mismatch")
    rows={x["meta"]["slug"]:x["meta"] for x in report["outputs"] if x.get("result")=="downloaded_valid_media_not_release_approved"}
    counts=technical_composition(t)
    ids=set();hashes=set();groups=set();mechanisms=set();still_hashes=set();result=[]
    for i,(s,b) in enumerate(zip(d["scenes"],e["scenes"]),1):
        req(s["n"]==i and s["type"]==b["kind"],"scene type mismatch")
        start=float(b["start"]);end=float(b["end"]);req(abs(start-(i-1)*347/24)<.06 and abs(end-i*347/24)<.06,"timeline drift")
        z={"scene":i,"kind":b["kind"],"start":start,"end":end,"narration":s["narration"],"title":s["title"],"source_note":s.get("source_note"),"semantic_review":"pending","factual_review":"pending"}
        if b["kind"]=="real":
            req(len(s["clip_candidates"])==1,"ambiguous clip")
            slug=s["clip_candidates"][0];req(re.fullmatch(r"[a-z0-9_]+",slug),"invalid source slug")
            v=rows[slug];item=items[slug]
            req(not item.get("skip_reason") and item.get("page_verified") is True,"excluded/unverified source")
            sid=str(v["pexels_id"]);h=v["original_sha256"];group=item.get("source_group") or sid
            req(sid not in ids and h not in hashes and group not in groups,"duplicate source identity or group")
            req(str(item["id"])==sid==b["source_id"] and item["author"]==v["contributor"]==b["creator"] and item["url"]==v["page"]==b["source_url"] and item["license"]==v["license"]==b["license_url"],"source attribution mismatch")
            path=one(source_root,slug+".mp4")
            req(path.stat().st_size==v["bytes"] and sha(path)==v["sha256"]==b["source_sha256"] and h==b["original_sha256"],"source bytes/EDL mismatch")
            begin=float(b["proxy_start"]);rate=float(b.get("source_playback_rate",1))
            req(.25<=rate<=4 and begin>=0 and begin+(end-start)*rate<=float(v["duration"])+.05,"source time outside proxy")
            req(abs(float(b["source_start"])-begin-float(v.get("source_time_offset_seconds",0)))<.05,"original timestamp mismatch")
            ids.add(sid);hashes.add(h);groups.add(group)
            z.update(source_id=sid,source_group=group,source_slug=slug,creator=v["contributor"],url=v["page"],license=v["license"],source_sha256=v["sha256"],original_sha256=h,source_start_seconds=b["source_start"],proxy_start_seconds=begin,duration_used_seconds=end-start,modification=b["modification"],provider_identity=v.get("provider_identity"),source_audio=v.get("audio"),source_selection_basis=s.get("source_selection_basis"),prior_window_review=item.get("reviewed_proxy_window"),rights_and_third_party_review="pending",source_metadata_verified=True)
        elif b["kind"]=="animation":
            k=s["mechanism"];req(k==b["mechanism"] and k not in mechanisms,"animation identity mismatch");mechanisms.add(k);z.update(mechanism=k,originality_review="pending")
        elif b["kind"]=="sourced_still":
            fields=("asset_sha256","original_sha256","provenance_sha256","source_url","label","count_as_real_motion")
            req(all(s.get(k)==b.get(k) for k in fields),"photo draft/EDL mismatch")
            files=photo_files(ep,b,final_root)
            for f in files:shutil.copyfile(f,out/f.name)
            z.update({k:b[k] for k in fields})
            req(z["asset_sha256"] not in still_hashes,"repeated photo")
            still_hashes.add(z["asset_sha256"])
        else:
            req(b["kind"]=="ai_still" and b.get("scene")==i,"unknown scene kind")
            z.update(still_input(ep,i,s,b,final_root,report_sha,out))
            req(z["asset_sha256"] not in still_hashes,"repeated still")
            still_hashes.add(z["asset_sha256"])
        result.append(z)
    req(len(ids)==len(hashes)==len(groups)==counts["real"] and len(mechanisms)==3 and len(still_hashes)==still_count(counts),"independent typed scene count")
    return result

def frame_sheets(video,rows,out):
    for row in rows:
        n=row["scene"];sheet=Image.new("RGB",(810,1000),"#101820");draw=ImageDraw.Draw(sheet);samples=[]
        for j in range(6):
            t=row["start"]+(row["end"]-row["start"])*(j+.5)/6
            p=out/f"scene_{n:02}_{j+1:02}.jpg"
            subprocess.run(["ffmpeg","-v","error","-y","-ss",f"{t:.6f}","-i",str(video),"-frames:v","1","-vf","scale=270:480","-q:v","3",str(p)],check=True,timeout=30)
            with Image.open(p) as im:
                req(im.size==(270,480),"wrong review frame size")
                x=(j%3)*270;y=(j//3)*500;sheet.paste(im.convert("RGB"),(x,y));draw.text((x+5,y+481),f"Scene {n} / {t:.2f}s",fill="white")
            samples.append({"timestamp_seconds":t,"file":p.name,"sha256":sha(p)})
        q=out/f"scene_{n:02}_sheet.jpg";sheet.save(q,quality=92)
        row.update(temporal_frames=samples,review_sheet=q.name,review_sheet_sha256=sha(q))

def build(ep,s,c,a,p,m,out):
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        td=Path(td);f=td/"final";src=td/"source";f.mkdir();src.mkdir()
        download(c["run_id"],c["artifact_id"],c["artifact_name"],f)
        proof=s["last_source_result"]
        download(proof["run_id"],proof["artifact_id"],s["source_artifact"],src)
        video=one(f,"*_PRIVATE_QA.mp4");t=read(one(f,f"{ep}_R3_Technical_Source_QA.json"));edlp=one(f,f"{ep}_R3_Edit_Manifest_PENDING.json");e=read(edlp)
        req(sha(video)==t["sha256"]==c["sha256"] and sha(edlp)==m["manifest_sha256"],"final video/EDL bytes changed")
        req(sha(one(f,f"{ep}_English_Subtitles.srt"))==p["srt_sha256"] and sha(one(f,f"{ep}_R3_MobileSafe_English_Captions.ass"))==p["ass_sha256"],"caption bytes changed")
        counts=technical_composition(t)
        profile=c.get("media_profile","all_footage_legacy")
        req(t.get("media_profile","all_footage_legacy")==profile and e.get("media_profile","all_footage_legacy")==profile and t["width"]==720 and t["height"]==1280 and t["on_screen_caption_events"]==p["cue_count"],"final profile mismatch")
        req(motion_pass(m,{"scenes":e["scenes"]} if still_count(counts) else None),"exact typed motion proof mismatch")
        req(all(t.get(k)==v for k,v in c["recipe"].items()) and t["acquisition_report_sha256"]==proof["report_sha256"],"technical recipe mismatch")
        rp=one(src,f"{ep}_Source_Acquisition_Report.json");r=read(rp);manifest=Path(s["source_candidates_document"]);req(sha(rp)==proof["report_sha256"] and r["candidate_manifest_sha256"]==sha(manifest),"source manifest/report mismatch")
        items={v["slug"]:v for v in read(manifest)["source_candidates"]}
        d=read(Path(s["draft"]));rows=ledger(ep,d,t,e,r,items,src,f,out,proof["report_sha256"])
        frame_sheets(video,rows,out)
        result={"episode":ep,"candidate_sha256":c["sha256"],"candidate_run_id":c["run_id"],"candidate_artifact_id":c["artifact_id"],"recipe":c["recipe"],"acquisition_report_sha256":proof["report_sha256"],"source_artifact_id":proof["artifact_id"],"source_run_id":proof["run_id"],"actual_bytes":video.stat().st_size,"duration_seconds":t["duration"],"real_ratio":t["real_ratio"],"speech_review":a,"pixel_proof_sha256":sha(ROOT/f"{ep}_Caption_Pixel_QA.json"),"motion_proof_sha256":sha(ROOT/f"{ep}_Motion_Signal_QA.json"),"science_reference_candidates":d.get("sources",[]),"scenes":rows,"temporal_frame_count":72,"full_semantic_factual_rights_review":"pending","release_approval":"pending","publication_allowed":False,"method":"Six actual final encoded frames per scene, exact original/proxy identities, EDL, caption and motion evidence. This is not continuous visual review, legal clearance or final release approval."}
        if still_count(counts):
            result.update(media_profile=profile,scene_counts=counts)
        (out/f"{ep}_Semantic_Review_Packet.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def semantic_artifact_key(ep,c,speech,pixel_sha,motion_sha,worker_sha):
    # The release compiler compares the entire independent speech object, not
    # just its candidate hash. A new verifier run on identical media therefore
    # invalidates a prior packet, even if the visual proof bytes stayed fixed.
    proof_binding=json.dumps({"speech":speech,"pixel_sha256":pixel_sha,
                              "motion_sha256":motion_sha},sort_keys=True,
                             separators=(",",":"),ensure_ascii=False).encode("utf-8")
    return f"{ep}_SEMANTIC_REVIEW_{c['sha256'][:16]}_{worker_sha[:10]}_{hashlib.sha256(proof_binding).hexdigest()[:16]}"

def main():
    output={"needed":"false"};evidence=[]
    for path in sorted(ROOT.glob("EP*_Recovery_State.json")):
        s=read(path);ep=s.get("episode","")
        if not re.fullmatch(r"EP[0-9]{2,}",ep) or path.name!=ep+"_Recovery_State.json":continue
        if s.get("approval")!="pending" or s.get("stage")!="render_qa" or Path("published",ep+".json").exists():continue
        try:
            prior=ROOT/f"{ep}_R3_Release_QA.json"
            if prior.exists() and current_release_record(s,read(prior),ROOT):
                evidence.append({"episode":ep,"decision":"exact_current_release_evidence_exists"});continue
            # A stale mixed render is an expected upstream recovery condition,
            # not a failed semantic review. The existing mixed render worker
            # selects this exact pending episode at its next native invocation.
            # Never build/reuse a review packet or authorize release from it.
            candidate=s.get("latest_candidate") or {}
            if s.get("renderer")=="scripts/render_mixed_R3.py":
                expected=selector.expected_recipe(s)
                if selector.mixed_recipe_refresh_required(s,expected):
                    evidence.append({"episode":ep,"decision":"awaiting_current_recipe_render",
                                     "old_recipe":candidate["recipe"],"current_recipe":expected,
                                     "recovery_workflow":"render_mixed_R3.yml",
                                     "release_approval":"pending","publication_allowed":False})
                    continue
            c,a,p,m=technical(s,ep)
            key=semantic_artifact_key(ep,c,a,sha(ROOT/f"{ep}_Caption_Pixel_QA.json"),
                                      sha(ROOT/f"{ep}_Motion_Signal_QA.json"),sha(Path(__file__)))
            existing=False
            for run in selector.runs(WORKFLOW):
                if run.get("status")=="completed" and run.get("conclusion")=="success" and key in selector.artifacts(run["databaseId"]):
                    existing=True;break
            if existing:evidence.append({"episode":ep,"decision":"exact_packet_exists"});continue
            out=Path("review_packet");build(ep,s,c,a,p,m,out);output={"needed":"true","artifact":key};evidence.append({"episode":ep,"decision":"actual_review_packet_ready","artifact":key,"release_approval":"pending"});break
        except (ValueError,KeyError,OSError,RuntimeError,TypeError,subprocess.SubprocessError) as ex:
            evidence.append({"episode":ep,"decision":"review_packet_blocked","error":str(ex)[:350]})
    print(json.dumps(evidence,ensure_ascii=False))
    # Persist explicit deferred reasons in the Actions summary; real review
    # failures below still fail the job. This is not a QA-pass or release flag.
    summary=os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary,"a",encoding="utf-8") as f:
            f.write("### Exact semantic evidence status (not release approval)\n\n")
            for row in evidence:
                f.write("- `"+row["episode"]+"`: "+row["decision"]+
                        (" — "+row["error"] if row.get("error") else "")+"\n")
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:
        for k,v in output.items():f.write(k+"="+v+"\n")
    if any(x["decision"]=="review_packet_blocked" for x in evidence) and output["needed"]=="false":raise SystemExit("Review packet blocked; retain exact evidence for recovery")

def selftest():
    selector.recipe_refresh_selftest()
    c={"sha256":"a"*64,"run_id":1,"artifact_id":2}
    d={"episode":"EP99","candidate_sha256":c["sha256"],"candidate_run_id":1,"candidate_artifact_id":2,"release_approval":"pending"}
    assert exact_proof(d,c,"EP99")
    assert not exact_proof(dict(d,candidate_run_id=3),c,"EP99")
    assert not exact_proof(dict(d,release_approval="approved"),c,"EP99")
    assert not current_release_record({"episode":"EP99","latest_candidate":c},{"episode":"EP99","source_sha256":"b"*64})
    a={"status":"pass","run_id":100,"artifact_id":200,"full_decode_pass":True}
    k=semantic_artifact_key("EP99",c,a,"b"*64,"c"*64,"d"*64)
    assert k==semantic_artifact_key("EP99",c,dict(reversed(list(a.items()))),"b"*64,"c"*64,"d"*64)
    assert k!=semantic_artifact_key("EP99",c,dict(a,run_id=101),"b"*64,"c"*64,"d"*64)
    assert k!=semantic_artifact_key("EP99",c,dict(a,artifact_id=201),"b"*64,"c"*64,"d"*64)
    assert k!=semantic_artifact_key("EP99",c,dict(a,full_decode_pass=False),"b"*64,"c"*64,"d"*64)
    assert k!=semantic_artifact_key("EP99",c,a,"e"*64,"c"*64,"d"*64)
    assert k!=semantic_artifact_key("EP99",c,a,"b"*64,"e"*64,"d"*64)
    print("SEMANTIC_PACKET_EXACT_SPEECH_CACHE_REGRESSION_PASS")
    print("SEMANTIC_REVIEW_PACKET_SELF_TEST_PASS")
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--self-test",action="store_true")
    if ap.parse_args().self_test:selftest()
    else:main()
