#!/usr/bin/env python3
"""Independent image understanding, exact-byte checks, calibrated private repair.

This is not a release signer. A screen pass is visual relevance evidence only.
No paid inference, remote image upload, fabricated rights or approval flags.
"""
import argparse, copy, hashlib, io, json, math, os, re, subprocess, tempfile
from pathlib import Path
from datetime import datetime, timezone
from PIL import Image
from select_private_candidate import digest, expected_recipe
from prepare_review_packet import download, one

ROOT=Path("episodes")
RULES=Path("editorial/Artwork_Semantic_Rules.json")
FIXTURES=Path("editorial/Artwork_Semantic_Calibration.json")
CAL=Path("editorial/Artwork_Semantic_Calibration_Result.json")
OUT=Path("artwork_semantic_evidence")
HEX=re.compile(r"[a-f0-9]{64}")
def req(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(Path(p).read_text(encoding="utf-8"))
def write(p,d):
    Path(p).parent.mkdir(parents=True,exist_ok=True)
    Path(p).write_text(json.dumps(d,ensure_ascii=False,sort_keys=True,indent=2)+"\n",encoding="utf-8")
def stable(d):return hashlib.sha256(json.dumps(d,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def utc():return datetime.now(timezone.utc).isoformat()
def identity():return {"verifier_sha256":digest(Path(__file__)),"rules_sha256":digest(RULES),"calibration_manifest_sha256":digest(FIXTURES)}
def contract(w,policy):
    role=w["role"];r=policy["role_rules"].get(role)
    if r and r["subject_match"]==w["subject"]:return dict(r,calibrated_role=True)
    # A different topic can provide its own factual visual checklist in the
    # report-bound request. Do not transfer the paper-specific rule by role name.
    explicit=w.get("semantic_contract")
    if isinstance(explicit,dict) and all(isinstance(explicit.get(k),list) and explicit[k] for k in ("required","forbidden","positive","negative","variants")):
        return dict(explicit,calibrated_role=False)
    title=w["subject"];fact=w.get("visual_fact","")
    return {"calibrated_role":False,
        "required":[f"Does the photograph clearly depict the physical subject or operation called {title}?",f"Can you see actual objects and their physical relationship that demonstrate this statement: {fact}"],
        "forbidden":["Is the main image an unrelated object, confusing abstract close-up, montage, or unrelated process?"],
        "positive":[f"a documentary photograph clearly showing {title}",f"a realistic view of the physical process {title}"],
        "negative":["an unrelated abstract texture or isolated object","a collage of unrelated tools and materials","a generic unrelated workshop scene"],
        "variants":[{"prompt":f"A single coherent medium-wide documentary reenactment photograph of {title}. Visibly demonstrate this fact: {fact}. Include identifiable materials, equipment and their physical relationship in context, natural light, no labels.","negative":"isolated macro, ambiguous texture, unrelated props, collage, text, logos"}]}
def answer(raw):
    m=re.match(r"^\s*(yes|no|unsure)\b",str(raw),re.I)
    return m.group(1).lower() if m else "unsure"
def verdict(required,forbidden,margin,threshold):
    req(required and forbidden and math.isfinite(margin),"invalid visual decisions")
    if all(x=="yes" for x in required) and all(x=="no" for x in forbidden) and margin>=threshold:return "screen_pass"
    if (any(x=="no" for x in required) or any(x=="yes" for x in forbidden)) and margin<0:return "reject"
    return "uncertain"
def screen_disposition(outcomes, calibrated_role):
    """Disagreement is evidence to review, not proof of a wrong image.

    Only a calibrated, consistent rejection of original AND both encoded
    crops justifies automatic regeneration. Any other non-pass keeps exact
    bytes for independent editorial adjudication. Never grants release.
    """
    req(len(outcomes)==3 and all(x in {"screen_pass","reject","uncertain"} for x in outcomes),
        "invalid artwork screen outcomes")
    if all(x=="screen_pass" for x in outcomes):
        return "screen_pass" if calibrated_role else "screen_pass_uncalibrated_role"
    if calibrated_role and all(x=="reject" for x in outcomes):
        return "private_rework_candidate"
    return "independent_editorial_review_required"


def screen_disposition_selftest():
    assert screen_disposition(["screen_pass"]*3,True)=="screen_pass"
    assert screen_disposition(["screen_pass"]*3,False)=="screen_pass_uncalibrated_role"
    assert screen_disposition(["reject"]*3,True)=="private_rework_candidate"
    assert screen_disposition(["reject"]*3,False)=="independent_editorial_review_required"
    for x in (["uncertain"]*3,["screen_pass","reject","reject"],
              ["reject","uncertain","reject"],["screen_pass","uncertain","screen_pass"]):
        assert screen_disposition(x,True)=="independent_editorial_review_required"
    print("ARTWORK_UNCERTAINTY_NOT_DEFECT_SELFTEST_PASS",flush=True)


def exact_mixed_edl(root, ep, qa):
    # The mixed renderer publishes one canonical R3 manifest. Its scene
    # entries are also embedded in the verified candidate technical report.
    manifest=read(one(root,f"{ep}_R3_Edit_Manifest_PENDING.json"))
    scenes=manifest.get("scenes")
    req(manifest.get("episode")==qa.get("episode")==ep and
        manifest.get("media_profile")==qa.get("media_profile")=="documentary_mixed_v1" and
        isinstance(scenes,list) and bool(scenes) and scenes==qa.get("edl"),
        "exact mixed edit manifest identity or scene evidence mismatch")
    return scenes
def test_exact_mixed_edl():
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)
        ep="EP99"
        scenes=[{"kind":"ai_still","scene":1,"asset_sha256":"a"*64}]
        qa={"episode":ep,"media_profile":"documentary_mixed_v1","edl":scenes}
        exact=root/f"{ep}_R3_Edit_Manifest_PENDING.json"
        manifest={"episode":ep,"media_profile":"documentary_mixed_v1","scenes":scenes}
        def rejected():
            try:exact_mixed_edl(root,ep,qa)
            except ValueError:return
            raise AssertionError("bad mixed provenance accepted")
        write(root/f"{ep}_Edit_Manifest_PENDING.json",manifest)
        rejected()
        write(exact,manifest)
        assert exact_mixed_edl(root,ep,qa)==scenes
        write(exact,dict(manifest,scenes=[dict(scenes[0],scene=2)]))
        rejected()
        write(exact,dict(manifest,episode="EP98"))
        rejected()
        write(exact,dict(manifest,media_profile="all_footage_legacy"))
        rejected()
        write(exact,manifest)
        write(root/"duplicate"/exact.name,manifest)
        rejected()
    print("ARTWORK_CANONICAL_MIXED_MANIFEST_SELFTEST_PASS",flush=True)
def selftest():
    test_exact_mixed_edl()
    semantic_state_guard_selftest()
    screen_disposition_selftest()
    assert answer("Yes.")=="yes" and answer("No, the object is not present.")=="no"
    assert answer("I think yes")=="unsure" and answer("Unknown")=="unsure"
    assert verdict(["yes","yes"],["no"],1.,.25)=="screen_pass"
    assert verdict(["yes","no"],["no"],-1.,.25)=="reject"
    assert verdict(["yes","yes"],["yes"],1.,.25)=="uncertain"
    assert verdict(["yes","unsure"],["no"],2.,.25)=="uncertain"
    assert verdict(["yes","yes"],["no"],.1,.25)=="uncertain"
    print("ARTWORK_SEMANTIC_DECISION_SELFTEST_PASS",flush=True)
class Models:
    def __init__(self,policy,pinned=None):
        import torch
        from huggingface_hub import HfApi
        from transformers import AutoProcessor, AutoModelForVision2Seq, SiglipModel
        self.torch=torch;self.policy=policy;self.meta={}
        torch.set_num_threads(min(4,os.cpu_count() or 2))
        torch.manual_seed(0)
        for k,model in policy["models"].items():
            info=HfApi().model_info(model,revision=(pinned or {}).get(k,{}).get("revision"))
            rev=info.sha;license_name=getattr(info.card_data,"license",None)
            req(re.fullmatch(r"[a-f0-9]{40}",str(rev)) and license_name=="apache-2.0","unverified open model license/revision: "+model)
            self.meta[k]={"model":model,"revision":rev,"license":license_name}
            if pinned:req(self.meta[k]==pinned[k],"calibrated model identity changed")
        v=self.meta["vision"];s=self.meta["similarity"]
        self.vp=AutoProcessor.from_pretrained(v["model"],revision=v["revision"],trust_remote_code=False)
        self.vm=AutoModelForVision2Seq.from_pretrained(v["model"],revision=v["revision"],torch_dtype=torch.float32,trust_remote_code=False).eval().to("cpu")
        self.sp=AutoProcessor.from_pretrained(s["model"],revision=s["revision"],trust_remote_code=False)
        self.sm=SiglipModel.from_pretrained(s["model"],revision=s["revision"],torch_dtype=torch.float32).eval().to("cpu")
        print("OPEN_CPU_VISUAL_MODELS_LOADED",json.dumps(self.meta),flush=True)
    def ask(self,image,question):
        text="Inspect the actual photograph. Answer YES, NO, or UNSURE based only on visible evidence. Do not infer what should be there. "+question
        messages=[{"role":"user","content":[{"type":"image"},{"type":"text","text":text}]}]
        prompt=self.vp.apply_chat_template(messages,add_generation_prompt=True)
        inputs=self.vp(text=prompt,images=[image],return_tensors="pt")
        with self.torch.inference_mode():
            ids=self.vm.generate(**inputs,do_sample=False,max_new_tokens=8)
        raw=self.vp.batch_decode(ids[:,inputs["input_ids"].shape[1]:],skip_special_tokens=True)[0].strip()[:200]
        return {"question":question,"answer":answer(raw),"raw":raw}
    def inspect(self,image,c):
        image=image.convert("RGB");image.thumbnail((768,768))
        yes=[self.ask(image,q) for q in c["required"]]
        no=[self.ask(image,q) for q in c["forbidden"]]
        prompts=c["positive"]+c["negative"]
        inp=self.sp(text=prompts,images=image,padding="max_length",truncation=True,return_tensors="pt")
        with self.torch.inference_mode():
            scores=self.sm(**inp).logits_per_image[0].detach().cpu().tolist()
        req(len(scores)==len(prompts) and all(math.isfinite(x) for x in scores),"nonfinite visual similarity")
        n=len(c["positive"]);margin=max(scores[:n])-max(scores[n:])
        d={"required":yes,"forbidden":no,"similarity":[{"description":p,"logit":float(v),"expected":i<n} for i,(p,v) in enumerate(zip(prompts,scores))],"similarity_margin":margin}
        d["verdict"]=verdict([x["answer"] for x in yes],[x["answer"] for x in no],margin,self.policy["minimum_similarity_margin"])
        return d
def calibrate(models,policy):
    controls=[]
    for archive in read(FIXTURES)["archives"]:
        ep=archive["episode"]
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            download(archive["run_id"],archive["artifact_id"],archive["artifact_name"],root)
            for w in archive["rows"]:
                path=one(root,f"{ep}_Still_{w['scene']:02d}.png")
                req(digest(path)==w["asset_sha256"],"calibration image bytes changed")
                with Image.open(path) as im:d=models.inspect(im,contract(w,policy))
                ok=d["verdict"]=="screen_pass" if w["expected"]=="pass" else d["verdict"]!="screen_pass"
                row={**w,"artifact_id":archive["artifact_id"],"result":d,"expected_met":ok}
                controls.append(row)
                print("ARTWORK_KNOWN_CONTROL",ep,w["scene"],w["asset_sha256"][:12],w["expected"],d["verdict"],"margin",round(d["similarity_margin"],3),flush=True)
    # A classifier that says no to everything is not calibrated. At least one
    # accepted positive and all known wrong-image negatives must discriminate.
    req(any(x["expected"]=="pass" for x in controls) and any(x["expected"]=="not_pass" for x in controls),"incomplete control set")
    status="pass" if all(x["expected_met"] for x in controls) else "review_required"
    return {**identity(),"models":models.meta,"status":status,"controls":controls,"checked_utc":utc(),
            "scope":"Limited actual-image control regression; visual screening only, not proof of general accuracy, rights or release.","release_authorized":False}
def calibration():
    if not CAL.exists():return None
    x=read(CAL)
    return x if all(x.get(k)==v for k,v in identity().items()) else None
def current_candidate():
    for sp in sorted(ROOT.glob("EP*_Recovery_State.json")):
        s=read(sp);ep=s.get("episode","");c=s.get("latest_candidate",{})
        if not re.fullmatch(r"EP[0-9]{2,}",ep) or sp.name!=f"{ep}_Recovery_State.json":continue
        if s.get("stage")!="render_qa" or s.get("approval")!="pending" or c.get("media_profile")!="documentary_mixed_v1":continue
        if Path("published",ep+".json").exists() or (ROOT/f"{ep}_R3_Release_QA.json").exists():continue
        dp=Path(s["draft"]);gp=ROOT/f"{ep}_Source_Role_Gaps.json";rp=ROOT/f"{ep}_Artwork_Review.json"
        if not dp.exists() or not gp.exists() or c.get("recipe")!=expected_recipe(s):continue
        if rp.exists() and read(rp).get("reviewed_candidate_sha256")==c["sha256"] and read(rp).get("status")=="rework_required":continue
        out=ROOT/f"{ep}_Artwork_Semantic_Screen.json"
        if out.exists():
            old=read(out)
            if old.get("candidate_sha256")==c["sha256"] and old.get("candidate_run_id")==c["run_id"] and old.get("candidate_artifact_id")==c["artifact_id"] and all(old.get(k)==v for k,v in identity().items()):continue
        yield sp,s,dp,gp,rp,out
def frame(video,ts):
    raw=subprocess.check_output(["ffmpeg","-v","error","-xerror","-ss",f"{ts:.6f}","-i",str(video),"-frames:v","1","-threads","1","-f","image2pipe","-vcodec","png","pipe:1"],timeout=40)
    im=Image.open(io.BytesIO(raw)).convert("RGB")
    req(im.size==(720,1280),"unexpected actual frame dimensions")
    # Remove title, generated-image label and subtitles so the models cannot
    # answer the scene title instead of looking at the image content.
    crop=im.crop((0,290,720,825))
    return crop,hashlib.sha256(raw).hexdigest(),hashlib.sha256(crop.tobytes()).hexdigest()
def semantic_state_identity(s):
    """Only fields that determine exact semantic eligibility and media identity.

    Independent speech/pixel checkpoints and heartbeat timestamps may advance
    concurrently. A different draft, source, artwork, candidate or approval may not.
    """
    fields=("episode","stage","approval","four_site_public_verified","latest_candidate",
            "last_source_result","draft","renderer","mixed_request_signature","mixed_artwork_signatures",
            "artwork_repair_pending","licenseVerified","qualityVerified","uniqueVerified","originalityVerified")
    return {k:s.get(k) for k in fields}

def semantic_state_guard_selftest():
    state={"episode":"EP99","stage":"render_qa","approval":"pending",
           "four_site_public_verified":False,"latest_candidate":{"sha256":"a"*64,"run_id":1,"artifact_id":2},
           "mixed_request_signature":"b"*64}
    same=dict(state,last_checked_utc="later",independent_speech_review={"status":"pass"},qa_status="speech_pass")
    assert semantic_state_identity(state)==semantic_state_identity(same)
    for changed in (dict(state,approval="approved"),dict(state,stage="published"),
                    dict(state,latest_candidate={"sha256":"c"*64,"run_id":2}),
                    dict(state,mixed_request_signature="d"*64),
                    dict(state,four_site_public_verified=True)):
        assert semantic_state_identity(state)!=semantic_state_identity(changed)
    print("ARTWORK_CONCURRENT_SEMANTIC_STATE_GUARD_SELFTEST_PASS",flush=True)

def git(*args,check=True):
    return subprocess.run(["git",*args],check=check,capture_output=True,timeout=90)
def commit_exact(docs,guards,state_guards=None):
    # Recompute eligibility on the latest trusted main before every attempt.
    # A speech-only update is harmless; a new media identity, approval, source,
    # review, rule or receipt is not. Never force-push stale evidence.
    state_guards=state_guards or {}
    for attempt in range(4):
        git("fetch","origin","main")
        for p,expected in guards.items():
            r=git("show",f"origin/main:{p}",check=False)
            current=hashlib.sha256(r.stdout).hexdigest() if r.returncode==0 else None
            req(current==expected,"checkpoint advanced before semantic write: "+str(p))
        for p,expected in state_guards.items():
            r=git("show",f"origin/main:{p}",check=False)
            req(r.returncode==0 and semantic_state_identity(json.loads(r.stdout))==expected,
                "exact semantic candidate or eligibility advanced: "+str(p))
        # This is the disposable Actions checkout; no user files are touched.
        # Keep actual untracked observations in OUT, reconstruct only docs.
        git("reset","--hard","origin/main")
        for p,d in docs.items():write(p,d)
        git("add","--",*map(str,docs))
        if git("diff","--cached","--quiet",check=False).returncode==0:return
        git("commit","-m","Record exact independent artwork screen and scoped private repair")
        if git("push","origin","HEAD:main",check=False).returncode==0:
            print("ARTWORK_SEMANTIC_WRITE_CURRENT_MAIN_PASS",flush=True)
            return
        print("ARTWORK_SEMANTIC_WRITE_RACED_RECHECK_EXACT_GUARDS",attempt+1,flush=True)
    raise ValueError("semantic evidence push raced; preserve observations for native recovery")
def screen(chosen,models,policy,cal):
    sp,s,dp,gp,rp,out=chosen;ep=s["episode"];c=s["latest_candidate"]
    d=read(dp);g=read(gp);requests={w["scene"]:w for w in g["still_fallback"]["requests"]}
    req(g["report_sha256"]==s["last_source_result"]["report_sha256"]==c["acquisition_report_sha256"],"source report mismatch")
    stills=[x for x in d["scenes"] if x["type"]=="ai_still"]
    req(stills and {x["n"] for x in stills}==set(requests),"still request identities incomplete")
    guards={p:digest(p) if p.exists() else None for p in (dp,gp,rp,out,CAL,RULES,FIXTURES,Path("scripts/verify_artwork_semantics.py"),Path("published",ep+".json"),ROOT/f"{ep}_R3_Release_QA.json")}
    state_guards={sp:semantic_state_identity(s)}
    results=[];rejected=[]
    previous=read(rp) if rp.exists() else {}
    history=copy.deepcopy(previous.get("automatic_repair_history",[]))
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);download(c["run_id"],c["artifact_id"],c["artifact_name"],root)
        qa=read(one(root,f"{ep}_R3_Technical_Source_QA.json"))
        video=one(root,qa["media"])
        req(digest(video)==qa["sha256"]==c["sha256"],"actual candidate SHA changed")
        edl=exact_mixed_edl(root,ep,qa)
        gap=one(root,f"{ep}_Source_Role_Gaps.json")
        req(digest(gap)==digest(gp),"exact source gap bytes changed")
        for row in stills:
            i=row["n"];w=requests[i];co=contract(w,policy)
            asset=one(root,f"{ep}_Still_{i:02d}.png");prov=one(root,f"{ep}_Still_{i:02d}_Provenance.json")
            e=edl[i-1];p=read(prov)
            req(e["kind"]=="ai_still" and e.get("scene")==i and all(e.get(k)==row[k] for k in ("asset_sha256","provenance_sha256","gap_evidence_sha256","work_key")),"EDL still identity mismatch")
            req(digest(asset)==row["asset_sha256"]==p["asset_sha256"] and digest(prov)==row["provenance_sha256"] and digest(gap)==row["gap_evidence_sha256"] and p["work_key"]==w["work_key"]==row["work_key"],"actual still/provenance bytes changed")
            with Image.open(asset) as im:original=models.inspect(im,co)
            # Static still, but verify actual encoded pixels at two separated
            # times to detect composition/crop errors. No use of labels as input.
            a=float(e["start"]);b=float(e["end"]);frames=[]
            for frac in (.28,.72):
                im,fh,ch=frame(video,a+(b-a)*frac)
                result=models.inspect(im,co);frames.append({"fraction":frac,"frame_sha256":fh,"content_rgb_sha256":ch,"result":result})
            outcomes=[original["verdict"]]+[f["result"]["verdict"] for f in frames]
            decision=screen_disposition(outcomes,co["calibrated_role"])
            evidence={"scene":i,"role":w["role"],"asset_sha256":row["asset_sha256"],"provenance_sha256":row["provenance_sha256"],"gap_evidence_sha256":row["gap_evidence_sha256"],"work_key":w["work_key"],"contract_sha256":stable(co),"original":original,"encoded":frames,"decision":decision,"role_calibrated":co["calibrated_role"]}
            results.append(evidence)
            print("ARTWORK_CURRENT_VISUAL_SCREEN",ep,i,decision,outcomes,flush=True)
            if decision=="private_rework_candidate":
                # A consistent calibrated negative is a repair request, not
                # a release judgment. Conflicting/uncertain evidence is retained
                # for the existing independent exact-candidate editorial gate.
                variants=co["variants"];prior_n=sum(x.get("scene")==i for x in history);v=variants[prior_n%len(variants)]
                req(isinstance(v.get("prompt"),str) and len(v["prompt"])>=20 and isinstance(v.get("negative"),str) and len(v["negative"])>=20,"invalid alternate composition")
                obs=("Independent visual screening could not establish the intended subject and process in the actual original and encoded content. "
                     +"Decisions: "+", ".join(outcomes)+". Failed/uncertain required observations: "
                     +"; ".join(x["question"]+" => "+x["answer"] for x in original["required"] if x["answer"]!="yes")
                     +". This is a private replacement request, not a definitive historical or rights judgment.")
                rejected.append({"scene":i,"asset_sha256":row["asset_sha256"],"provenance_sha256":row["provenance_sha256"],"work_key":w["work_key"],"observation":obs,"replacement_prompt":v["prompt"],"negative_prompt":v["negative"]})
                history.append({"scene":i,"asset_sha256":row["asset_sha256"],"candidate_sha256":c["sha256"],"variant_index":prior_n%len(variants),"screen_result":decision})
    status=("rework_required" if rejected else
            "independent_editorial_review_required" if any(x["decision"]=="independent_editorial_review_required" for x in results) else
            "screen_pass" if all(x["role_calibrated"] for x in results) else "screen_pass_uncalibrated_roles")
    ev={**identity(),"episode":ep,"candidate_sha256":c["sha256"],"candidate_run_id":c["run_id"],"candidate_artifact_id":c["artifact_id"],"recipe":c["recipe"],"calibration_sha256":digest(CAL),"models":models.meta,"status":status,"scenes":results,"checked_utc":utc(),"release_authorized":False,
        "scope":"Original and actual encoded image visual relevance. Full independent editorial, factual, copyright, originality, disclosure and release QA remain mandatory."}
    write(OUT/f"{ep}_Artwork_Semantic_Screen.json",ev)
    docs={out:ev}
    if rejected:
        docs[rp]={"episode":ep,"status":"rework_required","scope":"exact_generated_artwork_visual_review","source_report_sha256":g["report_sha256"],"base_request_signature":s["mixed_request_signature"],"reviewed_candidate_sha256":c["sha256"],"reviewed_artwork_run_id":c["run_id"],"reviewed_artwork_artifact_id":c["artifact_id"],"reviewed_artwork_name":c["artifact_name"],"reviewed_utc":utc(),"rejected":rejected,"automatic_repair_history":history,"screen_sha256":stable(ev),"review_method":"Independent locally executed calibrated visual-language and similarity models read the original PNG and two actual encoded content crops; consistent calibrated rejection requests a new private candidate; uncertainty is retained for independent editorial review. No release approval.","release_authorized":False}
    commit_exact(docs,guards,state_guards)
    print("ARTWORK_SCREEN_COMMITTED",ep,status,"RELEASE_APPROVAL_FALSE",flush=True)
    return bool(rejected)
def main():
    p=argparse.ArgumentParser();p.add_argument("--select",action="store_true");p.add_argument("--self-test",action="store_true");a=p.parse_args()
    selftest()
    if a.self_test:return
    policy=read(RULES);cal=calibration()
    chosen=next(current_candidate(),None)
    if a.select:
        needed=(cal is None or (cal["status"]=="pass" and chosen is not None))
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:f.write("needed="+str(needed).lower()+"\n")
        print("ARTWORK_SEMANTIC_SELECTION",{"needed":needed,"calibration":cal["status"] if cal else "new","episode":chosen[1]["episode"] if chosen else None},flush=True)
        return
    if cal is not None and cal["status"]!="pass":
        print("ARTWORK_CALIBRATION_REQUIRES_MODEL_OR_RULE_REPAIR",flush=True);return
    models=Models(policy,cal["models"] if cal else None)
    if cal is None:
        cal=calibrate(models,policy)
        write(OUT/"Artwork_Semantic_Calibration_Result.json",cal)
        commit_exact({CAL:cal},{p:digest(p) if p.exists() else None for p in (CAL,RULES,FIXTURES,Path("scripts/verify_artwork_semantics.py"))})
        print("ARTWORK_ACTUAL_CONTROL_REGRESSION",cal["status"],sum(x["expected_met"] for x in cal["controls"]),"/",len(cal["controls"]),flush=True)
        if cal["status"]!="pass":raise SystemExit("Visual calibration did not pass; no automatic accept/rework")
    chosen=next(current_candidate(),None)
    if chosen and screen(chosen,models,policy,cal):
        # Durable exact rework is picked up by the existing native mixed worker
        # on its next recovery tick. Do not make a failing model or no-op run
        # recursively enqueue more workers.
        print("PRIVATE_ARTWORK_REWORK_RECORDED_FOR_NATIVE_RETRY",flush=True)
if __name__=="__main__":main()
