#!/usr/bin/env python3
"""Private R3 rolling-buffer renderer. Independent episode content, no public release."""
import argparse
import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import sys

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 720, 1280, 24
SCENE_FRAMES = 347
SCENE_SEC = SCENE_FRAMES / FPS
FONT_DIR = "/usr/share/fonts/truetype/dejavu"
FONT_NORMAL = FONT_DIR + "/DejaVuSans.ttf"
FONT_BOLD = FONT_DIR + "/DejaVuSans-Bold.ttf"
BG = "#081a2b"
CYAN = "#51e0e5"
INK = "#eaf6f7"
GOLD = "#f7c36c"
MUTE = "#acc6d1"
EP = None
DOC = None
import buffer_mechanisms


def run(cmd):
    print("RUN", " ".join(map(str, cmd[:7])), flush=True)
    subprocess.run(list(map(str, cmd)), check=True)


def probe(path):
    try:
        p = subprocess.check_output([
            "ffprobe", "-v", "error", "-show_format", "-show_streams",
            "-of", "json", str(path)
        ])
        return json.loads(p)
    except FileNotFoundError:
        # The portable PyPI ffmpeg bundle does not ship a separate ffprobe.
        # Read the stream header using exactly the bundled ffmpeg binary instead.
        q=subprocess.run(["ffmpeg","-hide_banner","-i",str(path),
                          "-frames:v","1","-an","-f","null","-"],
                         capture_output=True,text=True,timeout=45)
        head=q.stderr
        d=re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)",head)
        v=re.search(r"Video:\s*([a-zA-Z0-9_]+)[^\n]*?(\d{3,5})x(\d{3,5})",head)
        a=re.search(r"Audio:\s*([a-zA-Z0-9_]+)",head)
        if q.returncode or not d or not v:
            raise RuntimeError("portable ffmpeg metadata verification failed: "+head[-600:])
        duration=int(d.group(1))*3600+int(d.group(2))*60+float(d.group(3))
        streams=[{"codec_type":"video","codec_name":v.group(1),
                  "width":int(v.group(2)),"height":int(v.group(3))}]
        if a:
            streams.append({"codec_type":"audio","codec_name":a.group(1)})
        return {"format":{"duration":str(duration)},"streams":streams}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            part = f.read(4 * 1024 * 1024)
            if not part:
                break
            h.update(part)
    return h.hexdigest()


def F(px, bold=False):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_NORMAL, px)


FT = F(27, True)
FS = F(22)
FL = F(19)
FH = F(33, True)
FLL = F(17)


def text(d, x, y, value, font=FS, color=INK, anchor=None):
    d.text((int(x), int(y)), value, font=font, fill=color, anchor=anchor)


def circle(d, x, y, r, color, width=None):
    a = (int(x-r), int(y-r), int(x+r), int(y+r))
    if width is None:
        d.ellipse(a, fill=color)
    else:
        d.ellipse(a, outline=color, width=width)


def arrow(d, a, b, color=CYAN, width=7, head=17):
    ax, ay = a
    bx, by = b
    dx, dy = bx-ax, by-ay
    dist = max(1, math.hypot(dx, dy))
    ux, uy = dx/dist, dy/dist
    px, py = -uy, ux
    d.line((int(ax), int(ay), int(bx), int(by)), fill=color, width=width)
    d.polygon([
        (int(bx), int(by)),
        (int(bx-ux*head+px*head*.48), int(by-uy*head+py*head*.48)),
        (int(bx-ux*head-px*head*.48), int(by-uy*head-py*head*.48))
    ], fill=color)


def arrow_curve(d, pts, color=CYAN, width=7):
    d.line([(int(x),int(y)) for x,y in pts], fill=color, width=width, joint="curve")


def draw_frame(scene,t):
    img=Image.new("RGB",(W,H),BG)
    d=ImageDraw.Draw(img)
    for x in range(0,W,58): d.line((x,0,x,H),fill="#102a3b",width=1)
    for y in range(0,H,58): d.line((0,y,W,y),fill="#102a3b",width=1)
    d.rectangle((0,0,W,12),fill=CYAN)
    text(d,35,33,"MOTION BLUEPRINT LAB",FL,CYAN)
    text(d,681,34,EP,FL,GOLD,anchor="ra")
    title=scene["title"]; subtitle=scene["subtitle"]
    text(d,38,104,title,F(28 if len(title)>27 else 33,True))
    text(d,39,160,subtitle,F(16 if len(subtitle)>48 else 19),MUTE)
    d.rounded_rectangle((27,225,693,820),radius=28,fill="#112b40",outline="#41687b",width=3)
    d.rounded_rectangle((53,247,303,285),radius=12,fill="#1e6076")
    text(d,70,253,"ORIGINAL CUTAWAY",FL,"#defafd")
    buffer_mechanisms.draw(d,scene["mechanism"],t,SCENE_SEC)
    d.rectangle((0,1239,W,H),fill="#081c2c")
    d.rectangle((31,1259,689,1267),fill="#23475e")
    d.rectangle((31,1259,31+int(658*t/SCENE_SEC),1267),fill=CYAN)
    return img

def render_animation(scene, dest):
    cmd=["ffmpeg","-hide_banner","-loglevel","error","-y","-f","rawvideo",
         "-pixel_format","rgb24","-video_size",f"{W}x{H}",
         "-framerate",str(FPS),"-i","-","-an",
         "-c:v","libx264","-preset","ultrafast","-crf","22",
         "-pix_fmt","yuv420p","-r",str(FPS),str(dest)]
    process=subprocess.Popen(cmd,stdin=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        for f in range(SCENE_FRAMES):
            process.stdin.write(draw_frame(scene,f/FPS).tobytes())
        process.stdin.close()
        err=process.stderr.read()
        if process.wait()!=0:
            raise RuntimeError("draw ffmpeg failed "+err.decode(errors="replace")[-1000:])
    finally:
        if process.poll() is None:process.kill()


def render_real(scene, input_path, dest, outdir):
    i=scene["n"]
    # Draw all captions as an original alpha PNG; portable FFmpeg does not have
    # drawtext and must NOT depend on Apt packages during unattended runs.
    overlay=Image.new("RGBA",(W,H),(0,0,0,0))
    d=ImageDraw.Draw(overlay)
    d.rectangle((0,0,W,225),fill=(7,27,43,206))
    d.rectangle((0,1129,W,H),fill=(7,27,43,177))
    title_font=F(35 if len(scene["title"])<25 else 29,True)
    d.text((35,106),scene["title"],font=title_font,fill=(255,255,255,255))
    d.text((38,165),scene["subtitle"],font=F(17 if len(scene["subtitle"])>45 else 20),fill=(205,229,236,255))
    d.text((37,37),f"MOTION BLUEPRINT LAB  {EP}",font=F(17,True),fill=(113,228,229,255))
    d.text((35,1154),scene.get("source_note","REAL ENGINEERING FOOTAGE"),font=F(15),fill=(184,237,242,255))
    overlay_path=outdir/f"{EP}_film_overlay_{i:02d}.png"
    overlay.save(overlay_path)
    info=probe(input_path)
    dur=float(info["format"]["duration"])
    if dur < SCENE_SEC:
        raise RuntimeError(f"Real clip too short; no retiming or freeze: {input_path}")
    ss=checked_clip_start(scene,dur)

    rate=float(scene.get("source_playback_rate",1))
    if scene.get("layout")=="context":
        # Retain wide working geometry, with a dim moving extension of the same footage.
        vf=(f"[0:v]setpts=(PTS-STARTPTS)/{rate:.8f},split=2[bg0][fg0];"
            f"[bg0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"boxblur=22:2,eq=brightness=-0.16:saturation=0.8,setsar=1,fps={FPS}[bg];"
            f"[fg0]scale={W}:900:force_original_aspect_ratio=decrease,setsar=1,fps={FPS}[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2-40:shortest=1[base];"
            f"[base][1:v]overlay=0:0:shortest=1[v]")
    else:
        vf=(f"[0:v]setpts=(PTS-STARTPTS)/{rate:.8f},scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},setsar=1,fps={FPS}[base];"
            f"[base][1:v]overlay=0:0:shortest=1[v]")
    run(["ffmpeg","-hide_banner","-loglevel","error","-y",
         "-ss",f"{ss:.3f}","-i",input_path,"-loop","1","-i",overlay_path,
         "-t",str(SCENE_SEC),"-filter_complex",vf,
         "-map","[v]","-an","-c:v","libx264","-crf","21","-preset","veryfast",
         "-pix_fmt","yuv420p","-r",str(FPS),str(dest)])
    dat=probe(dest)
    duration=float(dat["format"]["duration"])
    if abs(duration-SCENE_SEC)>.08:
        raise RuntimeError(f"Unexpected film scene duration {i}: {duration}")

def render_still(scene,footage,dest,outdir):
    from PIL import ImageOps
    i=scene["n"]
    asset=footage/f"{EP}_Still_{i:02d}.png"
    prov=footage/f"{EP}_Still_{i:02d}_Provenance.json"
    gap=footage/f"{EP}_Source_Role_Gaps.json"
    assert sha256(asset)==scene["asset_sha256"] and sha256(prov)==scene["provenance_sha256"] and sha256(gap)==scene["gap_evidence_sha256"]
    assert scene["label"]=="AI-GENERATED REENACTMENT" and scene["count_as_real_motion"] is False
    with Image.open(asset) as im:
        art=ImageOps.fit(im.convert("RGB"),(720,640),method=Image.Resampling.LANCZOS)
    img=Image.new("RGB",(W,H),BG)
    img.paste(art,(0,215))
    d=ImageDraw.Draw(img)
    text(d,37,36,f"MOTION BLUEPRINT LAB  {EP}",F(19,True),CYAN)
    text(d,35,98,scene["title"],F(31,True),INK)
    text(d,35,154,scene["subtitle"],F(19),MUTE)
    d.rounded_rectangle((23,238,697,287),radius=10,fill="#101820")
    text(d,360,263,scene["label"],F(29,True),GOLD,anchor="mm")
    text(d,35,1110,"Original illustrative scene - not archival footage",F(20),MUTE)
    still=outdir/f"{EP}_still_composite_{i:02d}.png"
    img.save(still)
    run(["ffmpeg","-v","error","-y","-loop","1","-framerate",str(FPS),"-i",still,"-frames:v",str(SCENE_FRAMES),"-an","-c:v","libx264","-preset","veryfast","-crf","21","-pix_fmt","yuv420p",dest])

def checked_clip_start(scene,duration,record=None):
    start=float(scene.get("clip_start",0))
    proof=scene.get("reviewed_proxy_window")
    if proof is None:
        return max(0.0,min(start,duration-SCENE_SEC-.02))
    if record is not None and (proof.get("sha256")!=record.get("sha256") or proof.get("original_sha256")!=record.get("original_sha256")):
        raise RuntimeError("Reviewed proxy identity changed")
    if abs(start-float(proof["start_seconds"]))>1e-6 or not (0<=start and start+SCENE_SEC*float(scene.get("source_playback_rate",1))+.02<=float(proof["end_seconds"])+.001 and float(proof["end_seconds"])<=duration+.001):
        raise RuntimeError("Reviewed proxy interval invalid; never clamp into unreviewed footage")
    return start

def choose_clips(scenes, footage_dir, records):
    byslug={r["slug"]:r for r in records}
    usedids=set()
    usedfiles=set()
    usedhash=set()
    selected={}
    for scene in scenes:
        if scene["type"]!="real":
            continue
        match=None
        for slug in scene["clip_candidates"]:
            r=byslug.get(slug)
            f=footage_dir/(slug+".mp4")
            if (r and f.is_file() and f.stat().st_size>100000
               and str(r["pexels_id"]) not in usedids
               and slug not in usedfiles
               and float(r["duration"])>=SCENE_SEC
               and r.get("sha256")==sha256(f)
               and (r.get("original_sha256") or r["sha256"]) not in usedhash):
                checked_clip_start(scene,float(r['duration']),r)
                match=r;break
        if not match:
            raise RuntimeError("Cannot fill original real scene "+str(scene["n"])+
                               " from available validated sources. BLOCK, no duplicate.")
        selected[scene["n"]]=match
        usedids.add(str(match["pexels_id"]))
        usedfiles.add(match["slug"])
        usedhash.add(match.get("original_sha256") or match["sha256"])
    assert len(selected)==sum(x["type"]=="real" for x in scenes)==len(usedids)
    return selected


CAPTION_MAX_WIDTH = 600
CAPTION_MAX_LINES = 3

# Visual-only recipe hash: subtitle/narration changes do not invalidate
# already decoded, exact-hash chapters. Keep full renderer hash for final QA.
def visual_recipe_signature():
    body=pathlib.Path(__file__).read_bytes()
    prefix, marker, _=body.partition(b"\nCAPTION_MAX_WIDTH = ")
    if not marker:raise RuntimeError("Visual recipe boundary missing")
    return hashlib.sha256(prefix+b"\n").hexdigest()


def caption_lines(txt, font):
    lines=[]; cur=""
    for word in txt.split():
        if font.getlength(word)>CAPTION_MAX_WIDTH:
            raise RuntimeError("Caption token exceeds safe width: "+word)
        proposed=(cur+" "+word).strip()
        if cur and font.getlength(proposed)>CAPTION_MAX_WIDTH:
            lines.append(cur);cur=word
        else:cur=proposed
    if cur:lines.append(cur)
    return lines


def caption_parts(narration):
    # Preserve words, font and actual phrase-level timing. Split BEFORE TTS.
    words=narration.split()
    if not words:raise RuntimeError("Empty narration")
    font=ImageFont.truetype(FONT_BOLD,40)
    count=math.ceil(len(words)/9)
    size,extra=divmod(len(words),count)
    parts=[];offset=0
    for j in range(count):
        n=size+(j<extra)
        batch=words[offset:offset+n];offset+=n
        while batch:
            end=len(batch)
            while end>0 and len(caption_lines(" ".join(batch[:end]),font))>CAPTION_MAX_LINES:
                end-=1
            if not end:raise RuntimeError("Cannot fit safe caption phrase")
            if len(batch)-end==1 and end>2:end-=1
            parts.append(" ".join(batch[:end]));batch=batch[end:]
    assert " ".join(parts).split()==words
    assert all(1<=len(caption_lines(p,font))<=CAPTION_MAX_LINES for p in parts)
    return parts


def voice_scenes(scenes,outdir,voice_speed=1.24):
    voice_speed=float(voice_speed)
    if not math.isfinite(voice_speed) or not 1.0<=voice_speed<=1.24:
        raise RuntimeError('Voice speed outside approved range')
    from kokoro import KPipeline
    pipe=KPipeline(lang_code="a",repo_id="hexgrad/Kokoro-82M")
    sr=24000
    prefix=int(.45*sr)
    gap=int(.07*sr)
    frame_samples=round(SCENE_SEC*sr)
    all_audio=[]
    cues=[]
    for i,s in enumerate(scenes):
        parts=caption_parts(s["narration"])
        samples=[]
        for phrase in parts:
            phash=hashlib.sha256((f"Kokoro-82M|am_michael|{voice_speed:.2f}|"+phrase).encode()).hexdigest()
            cp=outdir/f"{EP}_phrase_{phash}.wav"
            marker=cp.with_suffix(".sha256")
            segment=None
            if cp.exists() and marker.exists():
                try:
                    if marker.read_text().strip()==sha256(cp):
                        candidate,cs=sf.read(cp,dtype="float32")
                        if cs==sr and candidate.ndim==1 and len(candidate)>=int(.2*sr) and np.isfinite(candidate).all():
                            segment=candidate
                            print("REUSED_VOICE",phash[:12],flush=True)
                except (OSError,ValueError,RuntimeError): pass
            if segment is None:
                packets=[np.asarray(w,dtype=np.float32).reshape(-1)
                         for _gr,_ph,w in pipe(phrase,voice="am_michael",speed=voice_speed)]
                if not packets: raise RuntimeError("No audio for phrase "+phrase)
                segment=np.concatenate(packets)
                if len(segment)<int(.2*sr) or not np.isfinite(segment).all():
                    raise RuntimeError("Invalid speech for "+phrase)
                sf.write(cp,segment,sr,subtype="FLOAT")
                marker.write_text(sha256(cp))
            samples.append(segment)
        budget=frame_samples-prefix-int(.25*sr)-gap*(len(samples)-1)
        factor=sum(map(len,samples))/budget
        if factor>1:
            factor*=1.015
            if factor>1.36:
                raise RuntimeError(f"Narration scene {s['n']} too long: {factor:.3f}")
            for j,segment in enumerate(samples):
                orig=outdir/f"{EP}_voice_orig_{i:02d}_{j:02d}.wav"
                target=outdir/f"{EP}_voice_atempo_{i:02d}_{j:02d}.wav"
                sf.write(orig,segment,sr)
                run(["ffmpeg","-v","error","-y","-i",orig,"-af",f"atempo={factor:.6f}","-ar",str(sr),target])
                segment,sr2=sf.read(target,dtype="float32")
                if sr2!=sr:raise RuntimeError("Voice resample mismatch")
                samples[j]=segment
        scene_audio=np.zeros(frame_samples,dtype=np.float32)
        cursor=prefix
        for j,(phrase,segment) in enumerate(zip(parts,samples)):
            end=cursor+len(segment)
            if end>frame_samples-int(.12*sr):
                raise RuntimeError(f"Speech scene {s['n']} exceeds safe duration")
            scene_audio[cursor:end]=segment
            cues.append(((i*frame_samples+cursor)/sr,(i*frame_samples+end)/sr,phrase))
            cursor=end+gap
        all_audio.append(scene_audio)
        print("VOICE",s["n"],"phrases",len(parts),"seconds",round(cursor/sr,2),flush=True)
    full=np.concatenate(all_audio)
    path=outdir/f"{EP}_Narration_English_Kokoro.wav"
    sf.write(path,full,sr)
    return path,cues,sr,full


def SRT_TIME(t):
    msec=round(1000*t)
    hour,ms=divmod(msec,3600000)
    minute,ms=divmod(ms,60000)
    sec,ms=divmod(ms,1000)
    return f"{hour:02}:{minute:02}:{sec:02},{ms:03}"


def subtitles(scenes, cues, outdir):
    expected=" ".join(s["narration"] for s in scenes).split()
    actual=" ".join(p for _,_,p in cues).split()
    if expected!=actual:
        raise RuntimeError("Caption words differ from narration")
    previous=0
    for start,end,_ in cues:
        if start<previous or end<=start or end>len(scenes)*SCENE_SEC+.01:
            raise RuntimeError("Invalid caption timing")
        previous=end
    text_data="\n\n".join(f"{i}\n{SRT_TIME(start)} --> {SRT_TIME(end)}\n{line}"
                           for i,(start,end,line) in enumerate(cues,1))
    path=outdir/f"{EP}_English_Subtitles.srt"
    path.write_text(text_data+"\n",encoding="utf-8")
    return path,len(cues)


def build_mobile_safe_ass(subtitle_srt,outdir):
    """Burn actual English captions in video pixels above the Shorts/Reels UI overlay."""
    from PIL import ImageFont
    font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",40)
    def wrap(txt):
        lines=caption_lines(txt,font)
        if not 1<=len(lines)<=CAPTION_MAX_LINES:
            raise RuntimeError("Caption overflow after preflight")
        return r"\N".join(lines)
    def conv(ts):
        h,m,x=ts.split(":");sec,ms=x.split(",")
        return f"{int(h)}:{int(m):02}:{int(sec):02}.{int(ms)//10:02}"
    header=f"""[Script Info]
Title: {EP} Mobile-Safe Hard Captions
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,DejaVu Sans,40,&H00FFFFFF,&H000000FF,&H00000000,&H66000000,-1,0,0,0,100,100,0,0,1,4,1,2,45,45,264,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events=[]
    for block in re.split(r"\n\s*\n",subtitle_srt.read_text(encoding="utf-8-sig").strip()):
        q=block.splitlines()
        if len(q)<3:continue
        begin,end=q[1].split(" --> ")
        events.append(f"Dialogue: 0,{conv(begin)},{conv(end)},Main,,0,0,0,,{wrap(' '.join(q[2:]))}")
    if len(events)<30:raise RuntimeError("Too few caption events: block publication")
    dst=outdir/f"{EP}_R3_MobileSafe_English_Captions.ass"
    dst.write_text(header+"\n".join(events)+"\n",encoding="utf-8")
    return dst,len(events)

def ambience(sr,n,outdir):
    t=np.arange(n,dtype=np.float32)/sr
    a=np.zeros(n,dtype=np.float32)
    for freq,amp in [(73.42,.005),(110,.005),(146.83,.004),(220,.002)]:
        a+=amp*np.sin(2*np.pi*freq*t+.5*np.sin(2*np.pi*.027*t))
    for beat in range(0,int(n/sr),4):
        z=beat*sr
        m=min(sr//2,n-z)
        if m>0:
            tau=np.arange(m,dtype=np.float32)/sr
            a[z:z+m]+=.008*np.exp(-15*tau)*np.sin(2*np.pi*98*tau)
    a*=np.minimum(1,t/2.5)*np.minimum(1,(n/sr-t)/3)
    path=outdir/f"{EP}_Original_Ambience.wav"
    sf.write(path,a,sr)
    return path


def render_photo(scene,source_dir,dest,outdir):
    from PIL import ImageOps
    from documentary_mix import photo_files
    n=scene["n"]
    photo=photo_files(EP,dict(scene,scene=n,kind="sourced_still"),source_dir)[0]
    with Image.open(photo) as im:
        art=ImageOps.contain(im.convert("RGB"),(720,640),method=Image.Resampling.LANCZOS)
    canvas=Image.new("RGB",(W,H),BG)
    canvas.paste(art,((W-art.width)//2,215+(640-art.height)//2))
    painter=ImageDraw.Draw(canvas)
    text(painter,37,36,f"MOTION BLUEPRINT LAB  {EP}",F(19,True),CYAN)
    text(painter,35,98,scene["title"],F(31,True),INK)
    label=scene["label"];font=F(24,True)
    if font.getlength(label)>660:raise RuntimeError("Photo disclosure too long")
    painter.rounded_rectangle((23,231,697,278),radius=10,fill="#101820")
    text(painter,360,254,label,font,GOLD,anchor="mm")
    text(painter,35,1110,"Sourced photograph; not moving footage",F(20),MUTE)
    png=outdir/f"{EP}_photo_composite_{n:02d}.png"
    canvas.save(png)
    run(["ffmpeg","-v","error","-y","-loop","1","-framerate",str(FPS),"-i",png,"-frames:v",str(SCENE_FRAMES),"-an","-c:v","libx264","-preset","veryfast","-crf","21","-pix_fmt","yuv420p",dest])

def main():
    from documentary_mix import composition,scene_profile,STILLS,photo_files
    global EP,DOC
    ap=argparse.ArgumentParser()
    ap.add_argument("--episode",required=True)
    ap.add_argument("--draft",type=pathlib.Path,required=True)
    ap.add_argument("--source-dir",type=pathlib.Path,required=True)
    ap.add_argument("--out-dir",type=pathlib.Path,required=True)
    args=ap.parse_args()
    EP=args.episode;DOC=args.draft
    assert re.fullmatch(r"EP\d{2,}",EP)
    raw=json.loads(DOC.read_text(encoding="utf-8"))
    scenes=raw["scenes"]
    assert raw["episode"]==EP and raw["revision"]=="R3" and len(scenes)==12
    assert [x["n"] for x in scenes]==list(range(1,13))
    typed=[dict(x,scene=x["n"],kind=x["type"]) for x in scenes]
    profile=scene_profile(composition(typed))
    assert profile!="all_footage_legacy"
    assert len({x["asset_sha256"] for x in scenes if x["type"] in STILLS})==sum(x["type"] in STILLS for x in scenes)
    mechanisms={x["mechanism"] for x in scenes if x["type"]=="animation"}
    assert len(mechanisms)==3 and mechanisms<=buffer_mechanisms.SUPPORTED
    footage=args.source_dir
    for x in typed:
        if x["kind"]=="sourced_still":photo_files(EP,x,footage)
    acq_path=footage/f"{EP}_Source_Acquisition_Report.json"
    acq=json.loads(acq_path.read_text())
    assert acq["episode"]==EP and acq["QA_APPROVED"] is False
    records=[r["meta"] for r in acq["outputs"] if r.get("result")=="downloaded_valid_media_not_release_approved"]
    for scene in scenes:
        caption_parts(scene["narration"])
    print("CAPTION_PIXEL_PREFLIGHT_PASS",EP,flush=True)
    selected=choose_clips(scenes,footage,records)
    out=args.out_dir;out.mkdir(parents=True,exist_ok=True)
    cache=out/f"{EP}_Render_Progress.json"
    sig={"draft_sha256":sha256(DOC),"renderer_sha256":sha256(pathlib.Path(__file__)),"mechanism_sha256":sha256(pathlib.Path(buffer_mechanisms.__file__)),"acquisition_report_sha256":sha256(acq_path)}
    sig["visual_recipe_sha256"]=visual_recipe_signature()
    progress={"episode":EP,"signature":sig,"completed":{},"qa_approval":"pending"}
    if cache.exists():
        try:
            prev=json.loads(cache.read_text())
            if prev.get("episode")==EP and prev.get("qa_approval")=="pending":progress["completed"]=prev.get("completed",{})
        except (OSError,ValueError):pass
    def save():
        tmp=cache.with_suffix(".tmp")
        tmp.write_text(json.dumps(progress,indent=2));tmp.replace(cache)
    def verify(p):
        x=probe(p);v=[z for z in x["streams"] if z.get("codec_type")=="video"]
        assert abs(float(x["format"]["duration"])-SCENE_SEC)<=.09
        assert len(v)==1 and v[0]["width"]==W and v[0]["height"]==H and v[0]["codec_name"]=="h264"
        run(["ffmpeg","-v","error","-xerror","-i",p,"-f","null","-"])
    segments=[]
    for scene in scenes:
        n=scene["n"];k=str(n);p=out/f"{EP}_chapter_{n:02d}.mp4"
        visual={k:v for k,v in scene.items() if k!="narration"}
        visual["renderer_sha256"]=sig["visual_recipe_sha256"]
        if scene["type"]=="animation":visual["mechanism_sha256"]=sig["mechanism_sha256"]
        elif scene["type"] in STILLS:
            visual["asset_sha256"]=scene["asset_sha256"]
            if scene["type"]=="sourced_still":visual["renderer_sha256"]=sig["renderer_sha256"]
        else:visual["source_sha256"]=selected[n]["sha256"]
        visual_key=hashlib.sha256(json.dumps(visual,sort_keys=True).encode()).hexdigest()
        r=progress["completed"].get(k,{})
        accepted_keys={visual_key}
        # One-time migration from exact previous renderer (actual EP10 checkpoint).
        # Only accept legacy visual keys while the original visual prefix is unchanged.
        if sig["visual_recipe_sha256"]=="8d0877d83b58d62d2e9eb5e18c7df66245ec81a2d10a84d0c10515e2d69d63be":
            legacy_visual=dict(visual,renderer_sha256="1aebc07fd9536f645b0f078e252b13a04a657eac99033cf7547a3057eff6902b")
            accepted_keys.add(hashlib.sha256(json.dumps(legacy_visual,sort_keys=True).encode()).hexdigest())
        ok=False
        if p.exists() and r.get("visual_key") in accepted_keys and r.get("sha256")==sha256(p):
            try:verify(p);ok=True
            except Exception as e:print("CACHE_REJECTED",k,str(e)[:200],flush=True)
        if not ok:
            progress["completed"].pop(k,None);save();p.unlink(missing_ok=True)
            if scene["type"]=="animation":render_animation(scene,p)
            elif scene["type"]=="ai_still":render_still(scene,footage,p,out)
            elif scene["type"]=="sourced_still":render_photo(scene,footage,p,out)
            else:render_real(scene,footage/(selected[n]["slug"]+".mp4"),p,out)
            verify(p)
            progress["completed"][k]={"visual_key":visual_key,"sha256":sha256(p),"bytes":p.stat().st_size};save()
        else:
            progress["completed"][k]={"visual_key":visual_key,"sha256":sha256(p),"bytes":p.stat().st_size};save()
            print("REUSED_VERIFIED_VISUAL",k,flush=True)
        segments.append(p)
    lst=out/f"{EP}_concat.txt";lst.write_text("\n".join("file '"+x.name+"'" for x in segments)+"\n")
    merged=out/f"{EP}_Merged_Silent.mp4"
    run(["ffmpeg","-v","error","-y","-f","concat","-safe","0","-i",lst,"-c","copy",merged])
    vox,cues,sr,data=voice_scenes(scenes,out,raw.get('voice_speed',1.24))
    mus=ambience(sr,len(data),out)
    sub,nc=subtitles(scenes,cues,out);ass,hard=build_mobile_safe_ass(sub,out);assert nc==hard
    final=out/f"{EP}_R3_Documentary_173s_PRIVATE_QA.mp4"
    run(["ffmpeg","-v","error","-y","-i",merged,"-i",vox,"-i",mus,"-filter_complex",f"[0:v]subtitles='{ass}'[v];[1:a]volume=1.35[s];[2:a]volume=0.65[m];[s][m]amix=inputs=2:duration=first:normalize=0[a]","-map","[v]","-map","[a]","-r",str(FPS),"-c:v","libx264","-preset","veryfast","-crf","20","-pix_fmt","yuv420p","-c:a","aac","-b:a","160k","-movflags","+faststart",final])
    inf=probe(final);duration=float(inf["format"]["duration"])
    v=[s for s in inf["streams"] if s["codec_type"]=="video"];a=[s for s in inf["streams"] if s["codec_type"]=="audio"]
    assert 165<=duration<=175 and len(v)==len(a)==1 and v[0]["width"]==720 and v[0]["height"]==1280 and v[0]["codec_name"]=="h264" and a[0]["codec_name"]=="aac"
    run(["ffmpeg","-v","error","-xerror","-i",final,"-f","null","-"])
    contact=Image.new("RGB",(720,960),"#142334")
    for k in range(12):
        thumb=out/f"{EP}_shot_{k+1:02d}.jpg"
        run(["ffmpeg","-v","error","-y","-ss",f"{(k+.45)*SCENE_SEC:.3f}","-i",final,"-frames:v","1",thumb])
        with Image.open(thumb) as im:contact.paste(im.convert("RGB").resize((180,320)),((k%4)*180,(k//4)*320))
    contact.save(out/f"{EP}_R3_Actual12Shot_Storyboard.jpg",quality=94)
    edl=[]
    for s in scenes:
        n=s["n"];row={"scene":n,"start":(n-1)*SCENE_SEC,"end":n*SCENE_SEC,"kind":s["type"],"motion_confirmed":False}
        if s["type"]=="real":
            r=selected[n];row.update(source_id=str(r["pexels_id"]),source_url=r["page"],source_sha256=r["sha256"],original_sha256=r.get("original_sha256"),creator=r["contributor"],license_url=r["license"],source_duration=r.get("original_duration",r["duration"]),source_start=float(r.get("source_time_offset_seconds",0))+checked_clip_start(s,float(r["duration"]),r),proxy_duration=r["duration"],proxy_start=checked_clip_start(s,float(r["duration"]),r),source_time_offset_seconds=float(r.get("source_time_offset_seconds",0)),source_window=r.get("source_window"),licensed=False,modification="trimmed, reframed, original audio removed; original narration and captions added")
            row["source_playback_rate"]=float(s.get("source_playback_rate",1))
            if row["source_playback_rate"]!=1:row["modification"]+=f'; source playback rate {row["source_playback_rate"]:.5f}x'
        elif s["type"]=="animation":row["mechanism"]=s["mechanism"]
        elif s["type"]=="sourced_still":
            row.update({k:s[k] for k in ("asset_sha256","original_sha256","provenance_sha256","source_url","label","count_as_real_motion")})
        else:
            row.update({k:s[k] for k in ("asset_sha256","gap_evidence_sha256","provenance_sha256","label","work_key","count_as_real_motion")})
        edl.append(row)
    (out/f"{EP}_R3_Edit_Manifest_PENDING.json").write_text(json.dumps({"episode":EP,"media_profile":profile,"duration_seconds":duration,"scenes":edl,"status":"pending independent rights and motion review"},indent=2))
    import shutil
    if any(s["type"]=="ai_still" for s in scenes):shutil.copyfile(footage/f"{EP}_Source_Role_Gaps.json",out/f"{EP}_Source_Role_Gaps.json")
    for scene in scenes:
        if scene["type"]=="ai_still":
            i=scene["n"]
            for name in (f"{EP}_Still_{i:02d}.png",f"{EP}_Still_{i:02d}_Provenance.json"):
                shutil.copyfile(footage/name,out/name)
    for x in typed:
        if x["kind"]=="sourced_still":
            for f in photo_files(EP,x,footage):shutil.copyfile(f,out/f.name)
    report={"episode":EP,"revision":"R3","status":"TECHNICAL_QA_PASSED_VISUAL_RIGHTS_REVIEW_PENDING","qa_approval":"pending","published":False,"media":final.name,"sha256":sha256(final),"duration":duration,"width":720,"height":1280,"fps":24,"media_profile":profile,"real_seconds":len(selected)*SCENE_SEC,"real_ratio":len(selected)/12,"unique_source_ids":len(selected),"distinct_original_mechanisms":3,"on_screen_caption_events":nc,"caption_word_coverage_exact":True,"caption_timing":"actual_phrase_audio_samples","burned_caption_profile":{"font_px":40,"black_outline_px":4,"ass_margin_bottom_px":264,"play_res":[720,1280]},"scientific_sources":raw.get("sources",[]),"edl":edl,**sig}
    (out/f"{EP}_R3_Technical_Source_QA.json").write_text(json.dumps(report,indent=2,ensure_ascii=False))
    print("PRIVATE_CANDIDATE_READY",EP,sha256(final),final.stat().st_size,flush=True)
if __name__=="__main__":main()
