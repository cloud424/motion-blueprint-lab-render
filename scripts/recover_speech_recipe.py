#!/usr/bin/env python3
"""Recover failed exact speech QA by changing supported synthesis parameters only.
No semantic rewriting, paid calls, approval flags or social mutations.
A new independent final-video QA is required after every repair.
"""
import argparse, copy, difflib, hashlib, json, math, os, re, subprocess
from pathlib import Path
from datetime import datetime, timezone
import select_private_candidate as selector
from reconcile_native_checkpoint import verify_speech, state_eligible
from documentary_mix import composition, digest as is_digest, LABEL

SPEEDS=(1.18,1.12,1.06,1.00,1.24)
ROOT=Path("episodes")

def read(p):return json.loads(Path(p).read_text(encoding="utf-8"))
def digest_obj(d):return hashlib.sha256(json.dumps(d,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
def words(s):return re.findall(r"[a-z0-9]+",s.lower().replace("’","'").replace("'",""))
def utc():return datetime.now(timezone.utc).isoformat()
def content_id(d):
    # Deliberately exclude synthesis and retry metadata; preserve all actual
    # narration, source windows, science references and animation instructions.
    return digest_obj({k:v for k,v in d.items() if k not in {"voice_speed","auto_speech_recovery","speech_repair"}})

def diagnostic(d,report):
    expected=[];scene=[]
    for s in d["scenes"]:
        a=words(s["narration"]);expected+=a;scene += [s["n"]]*len(a)
    observed=[x["word"] for x in report.get("recognized_word_timing",[]) if isinstance(x,dict) and isinstance(x.get("word"),str)]
    counts={n:{"words":scene.count(n),"unmatched":0,"segments":[]} for n in set(scene)}
    for tag,i,j,k,l in difflib.SequenceMatcher(None,expected,observed,autojunk=False).get_opcodes():
        if tag=="equal":continue
        for n in sorted(set(scene[i:j])):
            counts[n]["unmatched"]+=sum(scene[z]==n for z in range(i,j))
            counts[n]["segments"].append({"expected":" ".join(expected[i:j]),"recognized":" ".join(observed[k:l])})
    return sorted([{"scene":n,**v} for n,v in counts.items() if v["unmatched"]],key=lambda x:-x["unmatched"])

def repair(d,c,proof,report):
    ep=d.get("episode")
    try:
        rows=[dict(x,kind=x["type"]) for x in d["scenes"]]
        counts=composition(rows)
        mixed=d.get("media_profile","all_footage_legacy")=="documentary_mixed_v1"
        if mixed!=(counts["ai_still"]>0):raise ValueError("profile mismatch")
        if any(not all(is_digest(x.get(k)) for k in ("asset_sha256","provenance_sha256","gap_evidence_sha256","work_key")) or x.get("label")!=LABEL or x.get("count_as_real_motion") is not False for x in rows if x["kind"]=="ai_still"):raise ValueError("unbound still")
    except (ValueError,KeyError,TypeError):
        return None,{"decision":"unsupported_recipe"}
    v=verify_speech(report,ep,c)
    if not v or v["status"]!="review_required" or any(v[k]!=proof.get(k) for k in ("status","candidate_sha256","candidate_run_id","aligned_word_fraction","extra_word_fraction","caption_word_timing_p90_seconds")):
        return None,{"decision":"proof_not_exact_failed_speech"}
    expected_count=sum(len(words(x["narration"])) for x in d["scenes"])
    if report.get("expected_words")!=expected_count or not report.get("recognized_word_timing"):return None,{"decision":"speech_report_missing_exact_word_evidence"}
    key=content_id(d)
    old=d.get("auto_speech_recovery",{})
    history=list(old.get("failed_variants",[])) if old.get("content_sha256")==key else []
    speed=round(float(d.get("voice_speed",1.24)),2)
    if not math.isfinite(speed) or not 1<=speed<=1.24:return None,{"decision":"unsupported_voice_speed"}
    if any(x.get("candidate_sha256")==c["sha256"] for x in history):
        return None,{"decision":"already_repaired_exact_failure"}
    item={"voice_speed":speed,"candidate_sha256":c["sha256"],"render_run_id":c["run_id"],"speech_run_id":proof["run_id"],"aligned_word_fraction":v["aligned_word_fraction"],"extra_word_fraction":v["extra_word_fraction"],"caption_word_timing_p90_seconds":v["caption_word_timing_p90_seconds"]}
    history.append(item)
    tried={x["voice_speed"] for x in history}
    # Slower first, then alternative supported speed if compression could have
    # offset a slower synthesis. Do not re-render identical known failures.
    choices=sorted((x for x in SPEEDS if x not in tried),key=lambda x:(x>=speed,abs(x-speed),x))
    evidence={"episode":ep,"candidate_sha256":c["sha256"],"content_sha256":key,"failed_variants":history,"scene_diagnostics":diagnostic(d,report),"release_approval":"pending"}
    if not choices:
        evidence.update(decision="all_supported_speed_variants_have_evidence",next_action="Investigate exact scene diagnostics and pronunciation or fact-preserving editorial repair. Continue scheduled exact-evidence recheck; never repeat known identical recipes or waive QA.")
        return None,evidence
    new=copy.deepcopy(d);new["voice_speed"]=choices[0]
    new["auto_speech_recovery"]={"content_sha256":key,"failed_variants":history,"next_speed":choices[0],"reason":"exact independent speech defect; synthesis-only repair; full QA pending"}
    assert content_id(new)==key and new["scenes"]==d["scenes"]
    evidence.update(decision="repair_voice_speed",next_speed=choices[0])
    return new,evidence

def run():
    evidence=[]
    mutation_failed=False
    for p in sorted(ROOT.glob("EP*_Recovery_State.json")):
        s=read(p);ep=s.get("episode","")
        if not re.fullmatch(r"EP[0-9]{2,}",ep) or p.name!=ep+"_Recovery_State.json":continue
        if (Path("published")/(ep+".json")).exists() or (ROOT/(ep+"_R3_Release_QA.json")).exists() or not state_eligible(s,ep):continue
        if s.get("qa_status")!="speech_defect_needs_review":continue
        if s.get("renderer") not in {"scripts/render_buffer_R3.py","scripts/render_mixed_R3.py"}:continue
        c=s.get("latest_candidate",{});proof=s.get("independent_speech_review",{})
        try:
            dp=selector.confined(s["draft"],"episodes")
            if dp.name!=ep+"_SourceLed_R3_Draft.json" or c.get("recipe")!=selector.expected_recipe(s) or c.get("acquisition_report_sha256")!=s.get("last_source_result",{}).get("report_sha256"):
                evidence.append({"episode":ep,"decision":"wait_current_recipe_or_source"});continue
            if not isinstance(proof.get("run_id"),int):raise ValueError("missing review run")
            name=ep+"_INDEPENDENT_SPEECH_QA";a=selector.artifacts(proof["run_id"]).get(name)
            if not a or (proof.get("artifact_id") and a["id"]!=proof["artifact_id"]):raise ValueError("exact failed QA artifact unavailable")
            report=selector.download_report(proof["run_id"],name,ep+"_Independent_Speech_QA.json")
            new,e=repair(read(dp),c,proof,report);e["episode"]=ep;evidence.append(e)
            if new is None:continue
            # No rebase of a stale mutation; the next scheduled run re-evaluates
            # against current main. Only the exact eligible private draft changes.
            base=subprocess.check_output(["git","rev-parse","HEAD"],text=True,timeout=30).strip()
            subprocess.run(["git","fetch","origin","main"],check=True,timeout=60)
            if subprocess.check_output(["git","rev-parse","origin/main"],text=True,timeout=30).strip()!=base:
                e["decision"]="current_main_advanced_recompute_next_run";break
            mutation_failed=True
            dp.write_text(json.dumps(new,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            # Mixed rendering must re-enter the existing private worker instead
            # of remaining stuck in render_qa with an obsolete recipe.
            paths=[str(dp)]
            if s["renderer"]=="scripts/render_mixed_R3.py":
                req_sig=s.get("mixed_request_signature","")
                if not is_digest(req_sig) or new.get("media_profile")!="documentary_mixed_v1":
                    raise ValueError("mixed artwork request not frozen")
                next_state=copy.deepcopy(s)
                next_state.update(stage="render_pending",qa_status="independent_speech_retry_pending",
                    next_action="Reuse the exact frozen artwork/source assets, render the new synthesis recipe, and repeat independent QA.",
                    last_checked_utc=utc())
                next_state["speech_repair_pending"]={"from_sha256":c["sha256"],"from_run_id":c["run_id"],"voice_speed":new["voice_speed"],"request_signature":req_sig}
                p.write_text(json.dumps(next_state,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
                paths.append(str(p))
            subprocess.run(["git","add","--",*paths],check=True,timeout=30)
            subprocess.run(["git","commit","-m",ep+" recover exact failed speech recipe; no approval"],check=True,timeout=30)
            subprocess.run(["git","push","origin","HEAD:main"],check=True,timeout=90)
            e["persisted"]=True
            mutation_failed=False
            break
        except (ValueError,KeyError,OSError,RuntimeError,TypeError,subprocess.SubprocessError) as exc:
            evidence.append({"episode":ep,"decision":"recheck_next_run","error":str(exc)[:350]})
            # Do not continue after an uncertain local Git mutation.
            if mutation_failed:break
    out={"checked_utc":utc(),"release_approval":"pending","decisions":evidence}
    Path("qa").mkdir(exist_ok=True);Path("qa/MBL_Auto_Speech_Recovery.json").write_text(json.dumps(out,indent=2)+"\n")
    print(json.dumps(out,ensure_ascii=False))
    if mutation_failed:raise SystemExit("AUTO_SPEECH_RECOVERY_WRITE_NOT_VERIFIED")

def selftest():
    ep="EP99";d={"episode":ep,"scenes":[{"n":n,"narration":"A real moving machine makes a part.","type":"animation" if n in (3,7,10) else "real"} for n in range(1,13)]}
    c={"sha256":"a"*64,"run_id":1};report={"episode":ep,"candidate_sha256":c["sha256"],"candidate_run_id":1,"release_approval":"pending","full_decode_pass":True,"caption_word_coverage_exact":True,"caption_events":36,"aligned_word_fraction":.9,"extra_word_fraction":.02,"caption_word_timing_p90_seconds":0,"speech_machine_gate":"review_required","expected_words":84,"recognized_word_timing":[{"word":w} for w in words("A real moving machine makes part. "*12)]}
    proof=verify_speech(report,ep,c);proof["run_id"]=2
    n,e=repair(d,c,proof,report);assert n["voice_speed"]==1.18 and n["scenes"]==d["scenes"]
    assert repair(n,c,proof,report)[0] is None
    assert repair(d,c,dict(proof,aligned_word_fraction=.5),report)[0] is None
    assert repair(d,c,proof,dict(report,release_approval="approved"))[0] is None
    assert repair(d,c,proof,dict(report,expected_words=83))[0] is None
    for i in range(4):
        cc={"sha256":str(i+2)*64,"run_id":i+2}
        rr=dict(report,candidate_sha256=cc["sha256"],candidate_run_id=cc["run_id"])
        pp=verify_speech(rr,ep,cc);pp["run_id"]=i+10
        next_d,e=repair(n,cc,pp,rr)
        if i<3:assert next_d and next_d["scenes"]==d["scenes"];n=next_d
        else:assert next_d is None and e["decision"]=="all_supported_speed_variants_have_evidence"
    mixed=copy.deepcopy(d);mixed["media_profile"]="documentary_mixed_v1"
    for i in (2,4,11):
        mixed["scenes"][i-1].update(type="ai_still",asset_sha256="a"*64,provenance_sha256="b"*64,gap_evidence_sha256="c"*64,work_key="d"*64,label=LABEL,count_as_real_motion=False)
    repaired,ev=repair(mixed,c,proof,report)
    assert repaired and repaired["voice_speed"]==1.18 and repaired["scenes"]==mixed["scenes"]
    broken=copy.deepcopy(mixed);broken["scenes"][1]["asset_sha256"]="missing"
    assert repair(broken,c,proof,report)[0] is None
    print("MIXED_SPEECH_REPAIR_REGRESSION_PASS")
    print("AUTO_SPEECH_RECOVERY_SELF_TEST_PASS")

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--self-test",action="store_true")
    if ap.parse_args().self_test:selftest()
    else:run()
