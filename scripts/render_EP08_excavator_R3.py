#!/usr/bin/env python3
"""EP08: private excavator hydraulic documentary candidate.

Authentic Pexels film in nine nonrepeating chapters, and three distinct
original moving engineering cutaways. Stages a PRIVATE QA master only.
All scene sources must appear in EP08_Source_Acquisition_Report.json.
"""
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
DOC = pathlib.Path("episodes/EP08_Excavator_R3_Draft.json")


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


def draw_frame(scene, t):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    for x in range(0, W, 58):
        d.line((x,0,x,H), fill="#102a3b", width=1)
    for y in range(0,H,58):
        d.line((0,y,W,y), fill="#102a3b", width=1)
    d.rectangle((0, 0, W, 12), fill=CYAN)
    text(d, 35, 33, "MOTION BLUEPRINT LAB", FL, CYAN)
    text(d, 681, 34, "EP08", FL, GOLD, anchor="ra")
    text(d, 38, 104, scene["title"], FH)
    text(d, 39, 160, scene["subtitle"], F(16 if len(scene["subtitle"])>48 else 19), MUTE)
    d.rounded_rectangle((27,225,693,820),radius=28,fill="#112b40",outline="#41687b",width=3)
    d.rounded_rectangle((53,247,303,285),radius=12,fill="#1e6076")
    text(d, 70, 253, "ORIGINAL CUTAWAY", FL, "#defafd")
    kind = scene["mechanism"]
    if kind == "double_acting_cylinder":
        # Cap-end pressure acts on a moving piston. Return chamber stays distinct.
        phase=min(1.0,t/SCENE_SEC)
        px=int(275+110*phase)
        d.rounded_rectangle((70,340,650,775),radius=22,fill="#102d43",outline=CYAN,width=3)
        text(d,95,370,"DOUBLE-ACTING CYLINDER",F(24,True))
        d.rounded_rectangle((94,462,571,653),radius=15,fill="#547a89",outline="#d8f9fc",width=6)
        d.rectangle((104,472,px-1,642),fill="#a05b36")
        d.rectangle((px+16,472,561,642),fill="#216e85")
        d.rectangle((px+15,540,px+320,576),fill="#d1e3e7",outline=INK,width=3)
        d.rectangle((px,469,px+17,646),fill="#b6ccd1",outline=INK,width=3)
        for k in range(12):
            xx=112+(k*33+t*64)%(max(16,px-117))
            yy=490+(k%4)*39
            circle(d,xx,yy,5,GOLD)
        for k in range(8):
            xx=px+26+(k*25-t*35)%(max(12,546-px))
            circle(d,xx,490+(k%4)*39,4,CYAN)
        arrow(d,(142,423),(142,475),GOLD,7,15)
        arrow(d,(524,475),(524,423),CYAN,7,15)
        text(d,93,405,"PRESSURE",F(17,True),GOLD)
        text(d,480,405,"RETURN",F(17,True),CYAN)
        arrow(d,(px+45,685),(px+142,685),GOLD,8,18)
        text(d,98,733,"F = P x A   (ideal extension)",F(22,True),INK)
    elif kind == "metered_hydraulic_flow":
        # Conceptual four-way circuit, not a manufacturer-specific spool drawing.
        phase=(t/SCENE_SEC)%1
        extend=phase<.5
        travel=(phase*2 if extend else (1-phase)*2)
        px=int(280+100*travel)
        d.rounded_rectangle((70,318,650,802),radius=20,fill="#143444",outline="#55979d",width=3)
        text(d,94,341,"DIRECTIONAL FLOW CONTROL",F(24,True))
        d.rounded_rectangle((117,398,600,526),radius=12,fill="#315e71",outline=INK,width=4)
        d.rectangle((126,408,px,516),fill="#a05b36" if extend else "#216e85")
        d.rectangle((px+13,408,591,516),fill="#216e85" if extend else "#a05b36")
        d.rectangle((px+13,450,px+325,474),fill="#d1e3e7")
        d.rectangle((px,403,px+15,520),fill="#b9d7de",outline=INK,width=2)
        d.rounded_rectangle((240,590,479,670),radius=8,fill="#294a5c",outline=INK,width=3)
        text(d,360,599,"CONTROL VALVE",F(17,True),INK,anchor="ma")
        hot=GOLD;cold=CYAN
        left=hot if extend else cold;right=cold if extend else hot
        d.line((175,523,175,565,280,565,280,590),fill=left,width=10)
        d.line((550,523,550,565,440,565,440,590),fill=right,width=10)
        if extend:
            arrow(d,(280,580),(280,568),hot,7,12);arrow(d,(175,562),(175,529),hot,7,13)
            arrow(d,(550,531),(550,563),cold,7,13);arrow(d,(440,567),(440,587),cold,7,12)
        else:
            arrow(d,(175,531),(175,563),cold,7,13);arrow(d,(280,567),(280,587),cold,7,12)
            arrow(d,(440,580),(440,568),hot,7,12);arrow(d,(550,562),(550,529),hot,7,13)
        for k in range(8):
            xx=187+(k*38+int(t*90))%340
            circle(d,xx,565,4,hot if (xx<360)==extend else cold)
        d.rounded_rectangle((96,706,242,758),radius=9,fill="#65492f",outline=GOLD,width=3)
        d.rounded_rectangle((478,706,624,758),radius=9,fill="#225b73",outline=CYAN,width=3)
        text(d,169,718,"PUMP",F(18,True),GOLD,anchor="ma")
        text(d,551,718,"TANK",F(18,True),CYAN,anchor="ma")
        arrow_curve(d,[(169,706),(169,695),(300,695),(300,670)],GOLD,7)
        arrow_curve(d,[(418,670),(418,695),(551,695),(551,706)],CYAN,7)
        arrow(d,(300,686),(300,672),GOLD,7,12);arrow(d,(551,689),(551,704),CYAN,7,12)
        text(d,95,773,"v = Q / A   (ideal piston speed)",F(20,True))
    elif kind == "hydraulic_rotary_motor":
        # Generic motor symbol: energy conversion, not invented internal gear geometry.
        angle=t*1.85
        d.rounded_rectangle((70,323,650,800),radius=20,fill="#113748",outline=CYAN,width=3)
        text(d,94,348,"HYDRAULIC ROTARY MOTOR",F(24,True))
        d.rounded_rectangle((102,427,260,650),radius=18,fill="#294c5a",outline="#bce8f1",width=4)
        d.rounded_rectangle((459,427,617,650),radius=18,fill="#294c5a",outline="#bce8f1",width=4)
        text(d,181,450,"INLET",F(21,True),GOLD,anchor="ma")
        text(d,538,450,"OUTLET",F(21,True),CYAN,anchor="ma")
        d.line((180,535,266,535),fill=GOLD,width=18)
        d.line((454,535,537,535),fill=CYAN,width=18)
        arrow(d,(199,535),(261,535),GOLD,10,17)
        arrow(d,(458,535),(525,535),CYAN,10,17)
        circle(d,360,535,111,"#254c61")
        circle(d,360,535,111,INK,5)
        for k in range(6):
            a=angle+k*math.pi/3
            circle(d,360+73*math.cos(a),535+73*math.sin(a),13,GOLD if k%2 else CYAN)
            d.line((360,535,360+61*math.cos(a),535+61*math.sin(a)),fill="#9fbfc9",width=6)
        circle(d,360,535,28,"#bdcfd2")
        for k in range(8):
            x=186+(t*80+k*11)%69
            circle(d,x,535,4,"#fff0ba")
            x=468+(t*75+k*12)%65
            circle(d,x,535,4,"#c3ffff")
        arrow_curve(d,[(286,670),(322,692),(369,696),(416,676),(448,639)],GOLD,7)
        arrow(d,(429,666),(448,639),GOLD,8,18)
        text(d,360,729,"PRESSURE DIFFERENCE -> TORQUE",F(20,True),INK,anchor="ma")
        text(d,360,761,"FLOW -> SHAFT SPEED",F(20,True),CYAN,anchor="ma")
    else:
        raise ValueError("Unknown mechanism: "+str(kind))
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
    d.text((37,37),"MOTION BLUEPRINT LAB  EP08",font=F(17,True),fill=(113,228,229,255))
    d.text((35,1154),"REAL ENGINEERING FOOTAGE",font=F(15),fill=(184,237,242,255))
    overlay_path=outdir/f"EP08_film_overlay_{i:02d}.png"
    overlay.save(overlay_path)
    info=probe(input_path)
    dur=float(info["format"]["duration"])
    if dur < SCENE_SEC:
        raise RuntimeError(f"Real clip too short; no retiming or freeze: {input_path}")
    ss=max(0.0,min(float(scene.get("clip_start",0)),dur-SCENE_SEC-.02))
    if scene.get("layout")=="context":
        # Retain wide working geometry, with a dim moving extension of the same footage.
        vf=(f"[0:v]setpts=PTS-STARTPTS,split=2[bg0][fg0];"
            f"[bg0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"boxblur=22:2,eq=brightness=-0.16:saturation=0.8,setsar=1,fps={FPS}[bg];"
            f"[fg0]scale={W}:900:force_original_aspect_ratio=decrease,setsar=1,fps={FPS}[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2-40:shortest=1[base];"
            f"[base][1:v]overlay=0:0:shortest=1[v]")
    else:
        vf=(f"[0:v]setpts=PTS-STARTPTS,scale={W}:{H}:force_original_aspect_ratio=increase,"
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
            f=footage_dir/(slug+(".webm" if r and r.get("source_type")=="wikimedia_commons" else ".mp4"))
            if (r and f.is_file() and f.stat().st_size>100000
               and str(r["pexels_id"]) not in usedids
               and slug not in usedfiles
               and float(r["duration"])>=SCENE_SEC
               and r.get("sha256")==sha256(f)
               and (r.get("original_sha256") or r["sha256"]) not in usedhash):
                match=r;break
        if not match:
            raise RuntimeError("Cannot fill original real scene "+str(scene["n"])+
                               " from available validated sources. BLOCK, no duplicate.")
        selected[scene["n"]]=match
        usedids.add(str(match["pexels_id"]))
        usedfiles.add(match["slug"])
        usedhash.add(match.get("original_sha256") or match["sha256"])
    assert len(selected)==9 and len(usedids)==9
    return selected


def caption_parts(narration):
    # Balanced phrases avoid 1-word tails and preserve every original word.
    words=narration.split()
    if not words:
        raise RuntimeError("Empty narration")
    count=math.ceil(len(words)/9)
    size,extra=divmod(len(words),count)
    parts=[]
    offset=0
    for j in range(count):
        n=size+(j<extra)
        parts.append(" ".join(words[offset:offset+n]))
        offset+=n
    assert " ".join(parts).split()==words
    return parts


def voice_scenes(scenes,outdir):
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
            packets=[np.asarray(w,dtype=np.float32).reshape(-1)
                     for _gr,_ph,w in pipe(phrase,voice="am_michael",speed=1.24)]
            if not packets:
                raise RuntimeError("No audio for phrase "+phrase)
            segment=np.concatenate(packets)
            if len(segment)<int(.2*sr) or not np.isfinite(segment).all():
                raise RuntimeError("Invalid speech for "+phrase)
            samples.append(segment)
        budget=frame_samples-prefix-int(.25*sr)-gap*(len(samples)-1)
        factor=sum(map(len,samples))/budget
        if factor>1:
            factor*=1.015
            if factor>1.36:
                raise RuntimeError(f"Narration scene {s['n']} too long: {factor:.3f}")
            for j,segment in enumerate(samples):
                orig=outdir/f"EP08_voice_orig_{i:02d}_{j:02d}.wav"
                target=outdir/f"EP08_voice_atempo_{i:02d}_{j:02d}.wav"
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
    path=outdir/"EP08_Narration_English_Kokoro.wav"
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
    path=outdir/"EP08_English_Subtitles.srt"
    path.write_text(text_data+"\n",encoding="utf-8")
    return path,len(cues)


def build_mobile_safe_ass(subtitle_srt,outdir):
    """Burn actual English captions in video pixels above the Shorts/Reels UI overlay."""
    from PIL import ImageFont
    font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",40)
    def wrap(txt):
        lines=[];cur=""
        for word in txt.split():
            proposed=(cur+" "+word).strip()
            if font.getlength(proposed)>640 and cur:
                lines.append(cur);cur=word
            else:cur=proposed
        if cur:lines.append(cur)
        if len(lines)>3 or any(font.getlength(line)>640 for line in lines):
            raise RuntimeError("Caption overflow")
        return r"\N".join(lines)
    def conv(ts):
        h,m,x=ts.split(":");sec,ms=x.split(",")
        return f"{int(h)}:{int(m):02}:{int(sec):02}.{int(ms)//10:02}"
    header="""[Script Info]
Title: EP08 Mobile-Safe Hard Captions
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
    dst=outdir/"EP08_R3_MobileSafe_English_Captions.ass"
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
    path=outdir/"EP08_Original_Ambience.wav"
    sf.write(path,a,sr)
    return path


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--source-dir",default="out_EP08_sources")
    ap.add_argument("--out-dir",default="out_EP08_R3")
    args=ap.parse_args()
    raw=json.loads(DOC.read_text(encoding="utf-8"))
    scenes=raw["scenes"]
    assert raw["episode"]=="EP08" and raw["revision"]=="R3" and len(scenes)==12
    assert [x["n"] for x in scenes]==list(range(1,13))
    assert sum(x["type"]=="real" for x in scenes)==9
    assert {x["mechanism"] for x in scenes if x["type"]=="animation"}=={
        "double_acting_cylinder","metered_hydraulic_flow","hydraulic_rotary_motor"}
    footage_dir=pathlib.Path(args.source_dir)
    acq=json.loads((footage_dir/"EP08_Source_Acquisition_Report.json").read_text(encoding="utf-8"))
    assert acq["episode"]=="EP08" and acq["stage_ready"] and acq["QA_APPROVED"] is False
    sources=[z["meta"] for z in acq["outputs"] if z.get("result")=="downloaded_valid_media_not_release_approved"]
    selected=choose_clips(scenes,footage_dir,sources)
    out=pathlib.Path(args.out_dir)
    out.mkdir(parents=True,exist_ok=True)
    # Durable per-scene checkpoint. Reuse only when the actual recipe and bytes match.
    cachepath=out/"EP08_Render_Progress.json"
    signature={"draft_sha256":sha256(DOC),"renderer_sha256":sha256(pathlib.Path(__file__)),
               "acquisition_report_sha256":sha256(footage_dir/"EP08_Source_Acquisition_Report.json")}
    progress={"episode":"EP08","signature":signature,"completed":{},"qa_approval":"pending"}
    if cachepath.exists():
        try:
            old=json.loads(cachepath.read_text(encoding="utf-8"))
            if old.get("signature")==signature and old.get("qa_approval")=="pending":
                progress["completed"]=old.get("completed",{})
        except (OSError,ValueError,TypeError):
            pass
    def save_progress():
        temp=cachepath.with_suffix(".tmp")
        temp.write_text(json.dumps(progress,indent=2),encoding="utf-8")
        temp.replace(cachepath)
    def verify_segment(p):
        x=probe(p)
        v=[z for z in x["streams"] if z.get("codec_type")=="video"]
        assert abs(float(x["format"]["duration"])-SCENE_SEC)<=.09
        assert len(v)==1 and v[0]["width"]==W and v[0]["height"]==H and v[0]["codec_name"]=="h264"
        run(["ffmpeg","-v","error","-xerror","-i",p,"-f","null","-"])
    segments=[]
    for s in scenes:
        n=str(s["n"])
        dest=out/f"EP08_chapter_{s['n']:02d}.mp4"
        saved=progress["completed"].get(n,{})
        reuse=False
        if dest.is_file() and saved.get("sha256"):
            try:
                if sha256(dest)==saved["sha256"]:
                    verify_segment(dest)
                    reuse=True
            except Exception as exc:
                print("CACHE_REJECTED",n,str(exc)[:200],flush=True)
        if not reuse:
            progress["completed"].pop(n,None)
            save_progress()
            dest.unlink(missing_ok=True)
            if s["type"]=="real":
                src=footage_dir/(selected[s["n"]]["slug"]+(".webm" if selected[s["n"]].get("source_type")=="wikimedia_commons" else ".mp4"))
                render_real(s,src,dest,out)
            else:
                render_animation(s,dest)
            verify_segment(dest)
            progress["completed"][n]={"sha256":sha256(dest),"bytes":dest.stat().st_size}
            save_progress()
        else:
            print("REUSED_VERIFIED_RENDER_SCENE",n,flush=True)
        segments.append(dest)
        print("SCENE",s["n"],"OK",dest.stat().st_size,flush=True)
    listfile=out/"EP08_concat.txt"
    listfile.write_text("\n".join("file '"+x.name+"'" for x in segments)+"\n")
    merged=out/"EP08_Merged_Silent.mp4"
    run(["ffmpeg","-hide_banner","-loglevel","error","-y",
         "-f","concat","-safe","0","-i",listfile,
         "-c","copy",merged])
    vox,cues,sr,data=voice_scenes(scenes,out)
    mus=ambience(sr,len(data),out)
    sub,ncues=subtitles(scenes,cues,out)
    ass,hardcues=build_mobile_safe_ass(sub,out)
    assert hardcues==ncues
    final=out/"EP08_Excavator_R3_Documentary_173s_PRIVATE_QA.mp4"
    filt=f"subtitles='{ass}'"
    run(["ffmpeg","-hide_banner","-loglevel","error","-y",
         "-i",merged,"-i",vox,"-i",mus,
         "-filter_complex",f"[0:v]{filt}[v];[1:a]volume=1.35[s];[2:a]volume=0.65[m];[s][m]amix=inputs=2:duration=first:normalize=0[a]",
         "-map","[v]","-map","[a]","-r",str(FPS),
         "-c:v","libx264","-preset","veryfast","-crf","20","-pix_fmt","yuv420p",
         "-c:a","aac","-b:a","160k","-movflags","+faststart",final])
    inf=probe(final)
    duration=float(inf["format"]["duration"])
    v=[s for s in inf["streams"] if s["codec_type"]=="video"]
    a=[s for s in inf["streams"] if s["codec_type"]=="audio"]
    assert 172<duration<175,(duration,inf)
    assert len(v)==1 and v[0]["width"]==720 and v[0]["height"]==1280 and v[0]["codec_name"]=="h264"
    assert len(a)==1 and a[0]["codec_name"]=="aac"
    run(["ffmpeg","-v","error","-xerror","-i",final,"-f","null","-"])
    contact=Image.new("RGB",(720,960),"#142334")
    for k in range(12):
        thumb=out/f"EP08_shot_{k+1:02d}.jpg"
        run(["ffmpeg","-v","error","-y","-ss",f"{(k+.45)*SCENE_SEC:.3f}",
             "-i",final,"-frames:v","1",thumb])
        frame=Image.open(thumb).convert("RGB").resize((180,320))
        contact.paste(frame,((k%4)*180,(k//4)*320))
    contact.save(out/"EP08_R3_Actual12Shot_Storyboard.jpg",quality=94)
    credits=[dict(chapter=n,slug=r["slug"],pexels_id=r["pexels_id"],creator=r["contributor"],
                  source_url=r["page"],asset_url=r["asset_url"],
                  source_sha256=sha256(footage_dir/(r["slug"]+(".webm" if r.get("source_type")=="wikimedia_commons" else ".mp4"))),
                  source_duration=r["duration"],licence_url=r["license"],
                  modification="Reframed, trimmed to one unique scene, source audio discarded")
             for n,r in sorted(selected.items())]
    report={
        "episode":"EP08","revision":"R3","status":"TECHNICAL_QA_PASSED_VISUAL_RIGHTS_REVIEW_PENDING",
        "published":False,"qa_approval":"pending",
        "media":final.name,"sha256":sha256(final),"duration":duration,"width":720,"height":1280,"fps":24,
        "real_seconds":9*SCENE_SEC,"real_ratio":.75,"unique_source_ids":len({r["pexels_id"] for r in selected.values()}),
        "distinct_original_mechanisms":3,"on_screen_caption_events":ncues,"caption_word_coverage_exact":True,"caption_timing":"actual_phrase_audio_samples","burned_caption_profile":{"font_px":40,"black_outline_px":4,"ass_margin_bottom_px":264,"play_res":[720,1280],"pixel_overlay_required":True},
        "scientific_sources":list(raw["sources"].values()),"credits":credits,
        "draft_sha256":sha256(DOC),"renderer_sha256":sha256(pathlib.Path(__file__)),
        "acquisition_report_sha256":sha256(footage_dir/"EP08_Source_Acquisition_Report.json"),
        "notes":["Every source used once; all real footage is actual modern machinery",
                 "Do not imply endorsement or claim footage depicts specific internal hydraulic circuits",
                 "Automatic codec/audio/no-repeat test passed; full human-level visual/rights review still required",
                 "Never publish until authorized by separate review and official links verified"]
    }
    (out/"EP08_R3_Technical_Source_QA.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("EP08_PRIVATE_REVIEW_SUCCESS",final,duration,final.stat().st_size,sha256(final),flush=True)


if __name__=="__main__":
    main()
