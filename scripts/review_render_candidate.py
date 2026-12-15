#!/usr/bin/env python3
"""Independent speech/technical QA of an existing exact private candidate. Never releases."""
import argparse,difflib,hashlib,json,re,subprocess,shutil
from pathlib import Path

def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for x in iter(lambda:f.read(1048576),b""): h.update(x)
    return h.hexdigest()

def words(s):
    return re.findall(r"[a-z0-9]+",s.lower().replace("’","'").replace("'",""))

def ts(s):
    a,b,c=s.replace(",",".").split(":")
    return int(a)*3600+int(b)*60+float(c)

def main():
    a=argparse.ArgumentParser()
    a.add_argument("--episode",required=True)
    a.add_argument("--checkpoint",type=Path,required=True)
    a.add_argument("--artifact-dir",type=Path,required=True)
    a.add_argument("--output",type=Path,required=True)
    a.add_argument("--offline-model-dir",type=Path)
    a.add_argument("--offline-vendor-git",type=Path)
    args=a.parse_args()
    if bool(args.offline_model_dir) != bool(args.offline_vendor_git):
        a.error("both offline model directory and pinned vendor Git evidence are required")
    if args.episode=="EP13" and not args.offline_model_dir:
        a.error("EP13 requires pinned offline base.en weights; no automatic download")
    model_proof=None
    if args.offline_model_dir:
        from local_asr_model_pin import verify
        model_proof=verify(args.offline_vendor_git,args.offline_model_dir)
    state=json.loads(args.checkpoint.read_text())
    assert state["episode"]==args.episode and state["stage"]=="render_qa"
    c=state["latest_candidate"]
    candidates=list(args.artifact_dir.rglob("*_PRIVATE_QA.mp4"))
    assert len(candidates)==1, "exactly one candidate MP4 required"
    video=candidates[0]
    assert sha(video)==c["sha256"], "exact candidate SHA mismatch"
    draft=json.loads(Path(state["draft"]).read_text())
    assert draft["episode"]==args.episode
    scenes=draft["scenes"]
    assert len(scenes)==12
    srts=list(args.artifact_dir.rglob("*_English_Subtitles.srt"))
    assert len(srts)==1
    srt=srts[0]
    cues=[]
    for block in re.split(r"\n\s*\n",srt.read_text(encoding="utf-8-sig").strip()):
        lines=block.splitlines()
        m=re.fullmatch(r"(\d\d:\d\d:\d\d,\d\d\d) --> (\d\d:\d\d:\d\d,\d\d\d)",lines[1].strip())
        assert m, "bad SRT"
        cues.append({"start":ts(m[1]),"end":ts(m[2]),"text":" ".join(lines[2:])})
    expected=words(" ".join(s["narration"] for s in scenes))
    caption_words=words(" ".join(c["text"] for c in cues))
    caption_exact=expected==caption_words
    assert caption_exact and len(cues)>=30, "captions missing words"
    assert all(0<=c["start"]<c["end"]<=174.5 for c in cues)
    assert all(a["end"]<=b["start"]+.001 for a,b in zip(cues,cues[1:]))
    ff=lambda cmd:subprocess.run(cmd,check=True,capture_output=True)
    binary=shutil.which("ffmpeg")
    if not binary:
        if model_proof is not None: raise RuntimeError("system FFmpeg required for offline review")
        import imageio_ffmpeg
        binary=imageio_ffmpeg.get_ffmpeg_exe()
    import numpy as np
    if shutil.which("ffprobe"):
        media=json.loads(ff(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(video)]).stdout)
        duration=float(media["format"]["duration"])
        v=[x for x in media["streams"] if x["codec_type"]=="video"]
        au=[x for x in media["streams"] if x["codec_type"]=="audio"]
        assert len(v)==len(au)==1 and v[0]["codec_name"]=="h264" and v[0]["width"]==720 and v[0]["height"]==1280 and au[0]["codec_name"]=="aac"
    else:
        header=ff([binary,"-hide_banner","-i",str(video),"-frames:v","1","-an","-f","null","-"]).stderr.decode(errors="replace")
        before=header.split("Output #0")[0]
        m=re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)",before)
        assert m and re.search(r"Video:\s*h264[^\n]*\b720x1280\b",before) and re.search(r"Audio:\s*aac\b",before)
        duration=int(m[1])*3600+int(m[2])*60+float(m[3])
    assert 165<=duration<=175
    ff([binary,"-v","error","-xerror","-i",str(video),"-f","null","-"])
    raw=ff([binary,"-v","error","-i",str(video),"-vn","-ac","1","-ar","16000","-f","f32le","-"]).stdout
    audio=np.frombuffer(raw,dtype="<f4").copy()
    assert audio.size>16000*165
    peak=float(np.max(np.abs(audio)))
    rms=float(np.sqrt(np.mean(audio**2)))
    assert .03<peak<1 and rms>.003
    # Independent recognition: do NOT prompt with narration or expected words.
    from faster_whisper import WhisperModel
    model_name=str(args.offline_model_dir.resolve(strict=True)) if args.offline_model_dir else "base.en"
    model=WhisperModel(model_name,device="cpu",compute_type="int8",cpu_threads=4,
                       local_files_only=model_proof is not None)
    segments,info=model.transcribe(audio,language="en",beam_size=5,word_timestamps=True,condition_on_previous_text=False,vad_filter=False)
    heard=[]
    for segment in segments:
        for word in segment.words or []:
            for w in words(word.word):
                heard.append({"word":w,"start":round(word.start,3),"end":round(word.end,3),"prob":round(word.probability,3)})
    observed=[w["word"] for w in heard]
    sm=difflib.SequenceMatcher(None,expected,observed,autojunk=False)
    aligned=0; misses=[]; timings=[]
    expected_cues=[]
    for cue in cues:
        expected_cues.extend([cue]*len(words(cue["text"])))
    for tag,i,j,k,l in sm.get_opcodes():
        if tag=="equal":
            aligned+=j-i
            for ei,oi in zip(range(i,j),range(k,l)):
                cue=expected_cues[ei]; w=heard[oi]
                timings.append(max(cue["start"]-w["start"],w["end"]-cue["end"],0))
        else:
            misses.append({"kind":tag,"expected":" ".join(expected[i:j]),"observed":" ".join(observed[k:l])})
    coverage=aligned/max(1,len(expected))
    extra=max(0,len(observed)-aligned)/max(1,len(expected))
    timing90=float(np.percentile(timings,90)) if timings else 999
    # Machine evidence, not a substitute for visual/rights/editorial QA.
    passed=coverage>=.94 and extra<=.08 and timing90<=.70
    report={"episode":args.episode,"candidate_run_id":c["run_id"],"candidate_sha256":c["sha256"],"full_decode_pass":True,"caption_word_coverage_exact":caption_exact,"caption_events":len(cues),"expected_words":len(expected),"recognized_words":len(observed),"aligned_word_fraction":coverage,"extra_word_fraction":extra,"caption_word_timing_p90_seconds":timing90,"audio_peak":peak,"audio_rms":rms,"asr_model":"faster-whisper base.en independent CPU","asr_text":" ".join(observed),"differences":misses,"recognized_word_timing":heard,"speech_machine_gate":"pass" if passed else "review_required","release_approval":"pending","note":"Independent automated recognition is evidence; still requires visual/factual/rights review, not release authorization."}
    if model_proof is not None:
        from local_asr_model_pin import verify
        assert verify(args.offline_vendor_git,args.offline_model_dir)==model_proof, "offline model changed during speech QA"
        report["verified_offline_model"]=model_proof
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k not in ("recognized_word_timing","asr_text","differences")}))
    if not passed: raise SystemExit("SPEECH_REVIEW_REQUIRED: preserve exact video and report, diagnose before any rerender")
if __name__=="__main__":
    main()
