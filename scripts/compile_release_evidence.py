#!/usr/bin/env python3
"""Assemble a release QA record only from current, reviewed, byte-bound evidence.
The editorial review input is explicit evidence, not a machine-generated pass.
No publication calls. Live Make read-only dedup is mandatory.
"""
import argparse, hashlib, json, os, re, subprocess, tempfile
from pathlib import Path
from datetime import datetime, timezone
import select_private_candidate as selector
from prepare_review_packet import technical, download, req, sha
from native_release_bridge import MakeApi, QUEUE, YT_DEDUP, OTHER_DEDUP
from publication_copy import build as public_copy, fingerprint
from release_revision import current_release_record
from documentary_mix import composition, motion_pass, release_source_count, digest as valid_digest, LABEL, STILLS, still_count, scene_profile, photo_files, photo_rights

ROOT=Path("episodes")
SITES=("youtube","facebook","instagram","tiktok")
def read(p):return json.loads(Path(p).read_text(encoding="utf-8"))
def digest_text(s):return hashlib.sha256(s.encode("utf-8")).hexdigest()
def nonempty(s,n=8):return isinstance(s,str) and len(s.strip())>=n
def review_rows(packet,review):
    req(review.get("scope")=="exact_candidate_editorial_review" and review.get("publication_allowed") is False,"wrong review scope")
    req(packet.get("full_semantic_factual_rights_review")=="pending" and packet.get("publication_allowed") is False,"invalid source packet")
    keys=("episode","candidate_sha256","candidate_run_id","candidate_artifact_id","recipe","acquisition_report_sha256")
    req(all(review.get(k)==packet.get(k) for k in keys),"stale editorial evidence")
    req(review.get("review_method")=="full_decode_independent_speech_motion_and_temporal_visual_samples","review method not established")
    req(review.get("actual_full_decode_pass") is True and review.get("visual_sample_count")==72,"incomplete actual review")
    req(len(packet["scenes"])==12 and packet["temporal_frame_count"]==72 and len(review["scenes"])==12,"missing scene evidence")
    refs=review["science_references"]
    req(isinstance(refs,list) and len(set(refs))>=3 and all(isinstance(x,str) and x.startswith("https://") for x in refs),"insufficient science reference set")
    counts=composition(packet["scenes"])
    req(packet.get("media_profile","all_footage_legacy")==scene_profile(counts),"review packet profile mismatch")
    ledger=[];mechanisms=[];observations=[];stills=[]
    for i,(s,e) in enumerate(zip(packet["scenes"],review["scenes"]),1):
        req(s["scene"]==e["scene"]==i and s["kind"]==e["kind"],"scene sequence mismatch")
        req(e["narration_sha256"]==digest_text(s["narration"]) and e["review_sheet_sha256"]==s["review_sheet_sha256"],"scene narration/image mismatch")
        req(e["semantic_review"]=="passed" and e["factual_review"]=="passed" and nonempty(e["observation"],30) and nonempty(e["fact_basis"],25),"scene review incomplete")
        req(isinstance(e["science_references"],list) and e["science_references"] and set(e["science_references"]).issubset(refs),"scene references missing")
        observations.append({"scene":i,"observation":e["observation"],"fact_basis":e["fact_basis"],"science_references":e["science_references"]})
        if s["kind"]=="real":
            req(e["source_id"]==s["source_id"] and e["source_sha256"]==s["source_sha256"] and e["original_sha256"]==s["original_sha256"],"source bytes not reviewed")
            req(e["source_url"]==s["url"] and e["license"]==s["license"] and e["creator"]==s["creator"],"source rights identity mismatch")
            req(e["rights_review"]=="passed" and e["third_party_review"]=="passed" and nonempty(e["page_evidence"],30) and nonempty(e["third_party_evidence"],20),"rights evidence incomplete")
            req(s.get("source_audio")=="source audio removed","source audio evidence missing")
            ledger.append({"id":s["source_id"],"creator":e["creator"],"url":s["url"],"license":s["license"],"scene":i,
                "source_start_seconds":s["source_start_seconds"],"duration_used_seconds":s["duration_used_seconds"],"modification":s["modification"],
                "page_review":e["page_evidence"],"visual_review":e["observation"],"third_party_review":e["third_party_evidence"],
                "source_sha256":s["source_sha256"],"original_sha256":s["original_sha256"],"source_group":s["source_group"]})
        elif s["kind"]=="animation":
            req(e["mechanism"]==s["mechanism"] and e["originality_review"]=="passed" and nonempty(e["originality_evidence"],20),"animation review incomplete")
            mechanisms.append(s["mechanism"])
        elif s["kind"]=="sourced_still":
            shared=("asset_sha256","original_sha256","provenance_sha256","label","count_as_real_motion")
            req(all(s[k]==e[k] for k in shared) and s["source_url"]==e["url"],"photo review identity changed")
            req(e["label_frame_sha256s"]==[x["sha256"] for x in s["temporal_frames"]],"photo review not tied to exact encoded frames")
            record_keys=("creator","url","license","modification","rights_review","third_party_review",
                "label_pixel_review","rights_evidence","territory_evidence","third_party_evidence",
                "label_pixel_evidence","label_frame_sha256s")
            stills.append({"scene":i,"kind":"sourced_still",**{k:s[k] for k in shared},
                **{k:e[k] for k in record_keys},"candidate_sha256":packet["candidate_sha256"]})
        else:
            req(s["kind"]=="ai_still","unknown scene kind")
            fields=("asset_sha256","gap_evidence_sha256","provenance_sha256","work_key")
            req(all(valid_digest(s.get(k)) and e.get(k)==s[k] for k in fields),"still original bytes/gap evidence not reviewed")
            req(s.get("label")==e.get("label")==LABEL and s.get("count_as_real_motion") is False and e.get("count_as_real_motion") is False,"still disclosure/classification mismatch")
            req(e.get("label_pixel_review")=="passed" and e.get("label_frame_sha256s")==[x["sha256"] for x in s["temporal_frames"]] and nonempty(e.get("label_pixel_evidence"),25),"actual encoded disclosure not reviewed")
            req(e.get("originality_review")=="passed" and e.get("rights_review")=="passed" and e.get("third_party_review")=="passed" and all(nonempty(e.get(k),25) for k in ("originality_evidence","rights_evidence","third_party_evidence")),"still provenance/rights review incomplete")
            stills.append({"scene":i,"kind":"ai_still",**{k:s[k] for k in fields},"label":LABEL,"label_pixel_review":"passed","originality_review":"passed","rights_review":"passed","third_party_review":"passed","count_as_real_motion":False,"label_pixel_evidence":e["label_pixel_evidence"],"originality_evidence":e["originality_evidence"],"rights_evidence":e["rights_evidence"],"third_party_evidence":e["third_party_evidence"],"generation_provenance":s["generation_provenance"]})
    req(len(ledger)==len({x["id"] for x in ledger})==len({x["original_sha256"] for x in ledger})==len({x["source_group"] for x in ledger})==counts["real"] and len(set(mechanisms))==3 and len(stills)==len({x["asset_sha256"] for x in stills})==still_count(counts),"independent typed source/mechanism count")
    photos=[s for s in stills if s["kind"]=="sourced_still"]
    photo_rights({"source_sha256":packet["candidate_sha256"],"rights_evidence":{"sourced_still_ledger":photos}},photos)
    req(nonempty(review.get("third_party_summary"),40) and review.get("no_endorsement") is True and isinstance(review.get("required_disclaimers"),list),"third party summary incomplete")
    return ledger,mechanisms,observations,stills

def verify_packet_files(root,packet):
    names=set()
    for i,row in enumerate(packet["scenes"],1):
        req(row["scene"]==i and len(row["temporal_frames"])==6,"sample count mismatch")
        for image in [*row["temporal_frames"],{"file":row["review_sheet"],"sha256":row["review_sheet_sha256"]}]:
            n=image["file"];req(re.fullmatch(r"scene_[0-9]{2}_(?:[0-9]{2}|sheet)\.jpg",n) and n not in names,"duplicate/unsafe frame")
            p=Path(root,n);req(p.is_file() and sha(p)==image["sha256"],"review image hash mismatch");names.add(n)
    req(len(names)==84,"review images incomplete")
    for row in packet["scenes"]:
        if row["kind"]=="sourced_still":photo_files(packet["episode"],row,root)
        if row["kind"]!="ai_still":continue
        ep=packet["episode"];i=row["scene"]
        for field,name,h in (("original_asset",f"{ep}_Still_{i:02d}.png","asset_sha256"),("provenance_file",f"{ep}_Still_{i:02d}_Provenance.json","provenance_sha256"),("gap_file",f"{ep}_Source_Role_Gaps.json","gap_evidence_sha256")):
            req(row.get(field)==name and Path(root,name).is_file() and sha(Path(root,name))==row[h],"still review evidence missing or changed")

def compile_one(ep,state,review,packet):
    c,a,p,m=technical(state,ep)
    req(review["candidate_sha256"]==c["sha256"] and packet["candidate_sha256"]==c["sha256"] and packet["recipe"]==c["recipe"],"stale current recipe")
    req(packet["pixel_proof_sha256"]==sha(ROOT/f"{ep}_Caption_Pixel_QA.json") and packet["motion_proof_sha256"]==sha(ROOT/f"{ep}_Motion_Signal_QA.json"),"independent evidence changed")
    req(packet["speech_review"]==a and packet["source_run_id"]==state["last_source_result"]["run_id"] and packet["source_artifact_id"]==state["last_source_result"]["artifact_id"],"packet source/speech changed")
    req(165<=packet["duration_seconds"]<=175 and 0<=packet["real_ratio"]<=1 and 100000<packet["actual_bytes"]<60000000,"media profile invalid")
    counts=composition(packet["scenes"])
    mixed=still_count(counts)>0
    req(c.get("media_profile","all_footage_legacy")==scene_profile(counts),"candidate profile changed")
    req(motion_pass(m,{"scenes":packet["scenes"]} if mixed else None),"typed independent motion evidence mismatch")
    ledger,mechs,observations,stills=review_rows(packet,review)
    req(abs(sum(x["duration_used_seconds"] for x in ledger)/packet["duration_seconds"]-packet["real_ratio"])<.002,"actual footage ratio mismatch")
    # Check all already-approved/released source identities, including old
    # prefixed Pexels IDs, as well as original hashes when available.
    normalize=lambda x:str(x).removeprefix("pexels:")
    ids={normalize(x["id"]) for x in ledger};hashes={x["original_sha256"] for x in ledger}
    for path in ROOT.glob("EP*_R3_Release_QA.json"):
        prior=read(path)
        if prior.get("episode")==ep:continue
        req(not(ids & {normalize(x) for x in prior.get("real_source_ids",[])}),"source previously used")
        req(not(hashes & {x.get("original_sha256") for x in prior.get("rights_evidence",{}).get("source_ledger",[])}),"original bytes previously used")
        req(not({x["asset_sha256"] for x in stills} & {x.get("asset_sha256") for x in prior.get("documentary_composition",{}).get("scenes",[]) if x.get("kind") in STILLS}),"original still previously used")
        req(not({x["original_sha256"] for x in stills if x["kind"]=="sourced_still"} & {x.get("original_sha256") for x in prior.get("rights_evidence",{}).get("sourced_still_ledger",[])}),"photo original previously used")
    slug=review["slug"];req(re.fullmatch(r"[a-z0-9_-]+",slug),"invalid episode slug")
    key=f"motionblueprintlab:{ep}:{slug}"
    token=os.environ.get("MBL_MAKE_API_TOKEN","").strip();req(bool(token),"Make credential unavailable")
    api=MakeApi(token)
    r=api.queue_record(state,ep,key);req(r["data"]["approval"]=="pending","queue approval not pending")
    api.dedup_absent(key)
    req(not any(x["key"] in {site+":"+key for site in SITES} for x in api.records(218326)),"prior platform attempt")
    q={"episode":ep,"revision":"R3","release_authorized":True,"published":False,"source_sha256":c["sha256"],
       "duration_seconds":packet["duration_seconds"],"on_screen_cue_count":p["cue_count"],
       "actual_media":{"width":720,"height":1280,"video_codec":"h264","audio_codec":"aac","fps":24,"format":"MP4","bytes":packet["actual_bytes"],
          "full_decode":"passed","narration":"Kokoro English; independent actual speech review","music":"Original synthesized ambience per renderer",
          "visual_inspection":review["review_scope_description"],"subtitle_profile":{"font_px":40,"outline_px":4,"ass_bottom_margin_px":264}},
       **{k:"passed" for k in ("final_real_pixel_caption_review","real_scene_visual_review","rights_and_creator_review","history_and_science_review","complete_audio_video_review","originality_review")},
       "native_dedup_preflight":"verified","upload_state":"exact_sha_approved_for_staging_only","real_source_ids":[x["id"] for x in ledger],
       "rights_evidence":{"source_ledger":ledger,"source_audio_removed":True,"source_proxies_all_sha_matched":True,
          "acquisition_report_sha256":packet["acquisition_report_sha256"],"all_real_source_pages_verified":True,"real_source_count":len(ledger),
          "third_party_review":review["third_party_summary"],"no_endorsement":True,"required_disclaimers":review["required_disclaimers"]},
       "science_references":review["science_references"],"science_review":observations,"speech_review":a,
       "independent_caption_evidence":{"run_id":p["verification_run_id"],"proof_sha256":packet["pixel_proof_sha256"]},
       "independent_motion_evidence":{"run_id":m["verification_run_id"],"proof_sha256":packet["motion_proof_sha256"]},
       "editorial_evidence":{"packet_run_id":review["packet_run_id"],"packet_artifact_id":review["packet_artifact_id"],"packet_sha256":review["packet_sha256"],"review_sha256":sha(ROOT/f"{ep}_Editorial_Review.json"),"review_scope":review["review_scope_description"]},
       "production":{"source_run_id":packet["source_run_id"],"source_artifact_id":packet["source_artifact_id"],"final_render_run_id":c["run_id"],"final_artifact_id":c["artifact_id"],"original_animation_mechanisms":mechs,"actual_edit_seconds_real":sum(x["duration_used_seconds"] for x in ledger),"real_ratio":packet["real_ratio"]},
       "idempotency_preflight":{"source_queue_key":r["key"],"youtube_dedup_store":YT_DEDUP,"crossplatform_dedup_store":OTHER_DEDUP,"attempt_lock_store":218326,"current_match_count":0,"public_receipt_absent":True,"sourceKey":key,"checked_utc":datetime.now(timezone.utc).isoformat()},
       "publication_copy":{"title":review["title"],"sourceKey":key,"sourceUrl":f"https://github.com/{selector.REPO}/blob/main/episodes/{ep}_R3_Release_QA.json"},
       "staging_note":"Exact candidate approved for staging only; the single native dispatcher still enforces predecessor complete receipt, scheduled slot, live dedup, and exact Cloudinary readback. Not a public receipt."}
    if mixed:
        photos=[s for s in stills if s["kind"]=="sourced_still"]
        if photos:q["rights_evidence"]["sourced_still_ledger"]=photos
        still_by_scene={s["scene"]:s for s in stills}
        scenes=[]
        for row in packet["scenes"]:
            if row["kind"] in STILLS:scenes.append(still_by_scene[row["scene"]])
            elif row["kind"]=="real":scenes.append({"scene":row["scene"],"kind":"real","source_id":row["source_id"]})
            else:scenes.append({"scene":row["scene"],"kind":"animation","mechanism":row["mechanism"]})
        q["documentary_composition"]={"candidate_sha256":c["sha256"],"actual_real_fraction":packet["real_ratio"],"scenes":scenes}
    release_source_count(q)
    t,d,u=public_copy(ep,q);q["publication_copy"]["description"]=d;q["publication_copy"]["sha256"]=fingerprint(t,d,u)
    return q

def main():
    errors=[]
    for rp in sorted(ROOT.glob("EP*_Editorial_Review.json")):
        review=read(rp);ep=review.get("episode","")
        if not re.fullmatch(r"EP[0-9]{2,}",ep) or rp.name!=ep+"_Editorial_Review.json":continue
        qp=ROOT/f"{ep}_R3_Release_QA.json"
        if Path("published",ep+".json").exists():continue
        try:
            state=read(ROOT/f"{ep}_Recovery_State.json")
            if qp.exists() and current_release_record(state,read(qp),ROOT):continue
            req(state.get("approval")=="pending" and state.get("stage")=="render_qa","episode not pending technical QA")
            latest=state.get("latest_candidate",{})
            if (review.get("candidate_sha256")!=latest.get("sha256") or
                review.get("candidate_run_id")!=latest.get("run_id") or
                review.get("candidate_artifact_id")!=latest.get("artifact_id")):
                print(ep,"WAIT_CURRENT_EXACT_EDITORIAL_REVIEW","old approval cannot be reused");continue
            with tempfile.TemporaryDirectory() as td:
                download(review["packet_run_id"],review["packet_artifact_id"],review["packet_artifact_name"],td)
                p=Path(td,f"{ep}_Semantic_Review_Packet.json");req(p.is_file() and sha(p)==review["packet_sha256"],"exact packet SHA mismatch")
                packet=read(p);verify_packet_files(td,packet);q=compile_one(ep,state,review,packet)
            # Do not rebase stale evidence into current main.
            base=subprocess.check_output(["git","rev-parse","HEAD"],text=True,timeout=30).strip()
            subprocess.run(["git","fetch","origin","main"],check=True,timeout=60)
            req(subprocess.check_output(["git","rev-parse","origin/main"],text=True,timeout=30).strip()==base,"main advanced; recheck evidence next run")
            qp.write_text(json.dumps(q,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            subprocess.run(["git","add","--",str(qp)],check=True,timeout=30)
            subprocess.run(["git","commit","-m",ep+" compile exact fully reviewed release evidence; staging only"],check=True,timeout=30)
            subprocess.run(["git","push","origin","HEAD:main"],check=True,timeout=90)
            print(ep,"EXACT_RELEASE_EVIDENCE_COMPILED",q["source_sha256"],"caption characters",len(q["publication_copy"]["description"]),"NO_SOCIAL_CALL")
            return
        except (ValueError,KeyError,TypeError,OSError,RuntimeError,subprocess.SubprocessError) as ex:
            errors.append(ep);print(ep,"RELEASE_EVIDENCE_PENDING",str(ex)[:250])
    if errors:raise SystemExit("RELEASE_EVIDENCE_PENDING")
    print("NO_NEW_ELIGIBLE_EDITORIAL_REVIEW")

def selftest():
    p={"episode":"EP99","candidate_sha256":"a"*64,"candidate_run_id":1,"candidate_artifact_id":2,"recipe":{},"acquisition_report_sha256":"b"*64,"full_semantic_factual_rights_review":"pending","publication_allowed":False,"temporal_frame_count":72}
    r={k:p[k] for k in ("episode","candidate_sha256","candidate_run_id","candidate_artifact_id","recipe","acquisition_report_sha256")}
    r.update(scope="exact_candidate_editorial_review",publication_allowed=False,review_method="full_decode_independent_speech_motion_and_temporal_visual_samples",actual_full_decode_pass=True,visual_sample_count=72,science_references=["https://example.org/a","https://example.org/b","https://example.org/c"],third_party_summary="Actual visual evidence and incidental brand scope independently inspected.",no_endorsement=True,required_disclaimers=[],scenes=[])
    p["scenes"]=[]
    for i in range(1,13):
        kind="animation" if i in (3,7,10) else "real"
        s={"scene":i,"kind":kind,"narration":"A moving example.","review_sheet_sha256":"c"*64,"source_id":str(i),"source_sha256":str(i)*32,"original_sha256":str(i)*32,"source_group":str(i),"creator":"Creator","url":"https://example.org/"+str(i),"license":"https://creativecommons.org/licenses/by/4.0/","source_audio":"source audio removed","source_start_seconds":0,"duration_used_seconds":14.4,"modification":"trimmed","mechanism":"k"+str(i)}
        e={**s,"narration_sha256":digest_text(s["narration"]),"semantic_review":"passed","factual_review":"passed","observation":"Actual frame shows a physically moving relevant machine.","fact_basis":"Authoritative process reference supports the stated mechanism.","science_references":r["science_references"][:1],"source_url":s["url"],"rights_review":"passed","third_party_review":"passed","page_evidence":"Original creator and license were explicitly verified.","third_party_evidence":"Incidental branding with no endorsement.","originality_review":"passed","originality_evidence":"Original moving mechanism inspected in rendered frames."}
        p["scenes"].append(s);r["scenes"].append(e)
    assert len(review_rows(p,r)[0])==9
    # Synthetic regression only: never stored as actual episode review.
    from copy import deepcopy
    def rejected(packet,review):
        try:review_rows(packet,review)
        except ValueError:return True
        return False
    for indices in ((2,), (2,4,11), (1,2,4,5,6)):
        mp,mr=deepcopy(p),deepcopy(r)
        mp["media_profile"]="documentary_mixed_v1"
        for i in indices:
            s=mp["scenes"][i-1];e=mr["scenes"][i-1]
            fields={"kind":"ai_still","asset_sha256":hashlib.sha256(str(i).encode()).hexdigest(),"gap_evidence_sha256":"d"*64,"provenance_sha256":"e"*64,"work_key":"f"*64,"label":LABEL,"count_as_real_motion":False}
            s.update(fields,temporal_frames=[{"sha256":"c"*64}]*6,generation_provenance={"fixture":"synthetic"})
            e.update(fields,label_pixel_review="passed",label_frame_sha256s=["c"*64]*6,label_pixel_evidence="Original encoded label visibly checked in every sampled frame.",rights_evidence="Original artwork provenance and permitted use independently reviewed.",third_party_evidence="No unlicensed third party image was included.")
        live,mechs,_,stills=review_rows(mp,mr)
        assert len(live)==9-len(indices) and len(stills)==len(indices) and len(mechs)==3
        mr["scenes"][indices[0]-1]["label_pixel_review"]="pending"
        assert rejected(mp,mr)
        mr["scenes"][indices[0]-1]["label_pixel_review"]="passed"
        mr["scenes"][indices[0]-1]["gap_evidence_sha256"]="0"*64
        assert rejected(mp,mr)
    print("MIXED_REVIEW_COMPILER_REGRESSION_PASS")
    r["scenes"][0]["source_sha256"]="wrong"
    try:review_rows(p,r)
    except ValueError:pass
    else:raise AssertionError("stale source accepted")
    r["scenes"][0]["source_sha256"]=p["scenes"][0]["source_sha256"];r["scenes"][0]["rights_review"]="pending"
    try:review_rows(p,r)
    except ValueError:pass
    else:raise AssertionError("unreviewed source accepted")
    assert not current_release_record({"episode":"EP99","latest_candidate":{"sha256":"b"*64}},{"episode":"EP99","source_sha256":"a"*64})
    print("RELEASE_EVIDENCE_COMPILER_SELF_TEST_PASS")

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--self-test",action="store_true")
    if ap.parse_args().self_test:selftest()
    else:main()
