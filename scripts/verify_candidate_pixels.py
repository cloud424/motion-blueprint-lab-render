#!/usr/bin/env python3
"""Check actual caption glyph pixels and safe zone against exact SRT/ASS.
This is technical evidence only, never release approval or semantic review.
"""
from __future__ import annotations
import argparse, hashlib, json, re, shutil, subprocess, tempfile
from pathlib import Path
import numpy as np
from candidate_frame_fence import probe as probe_frame_fence

def require(ok, reason):
    if not ok: raise ValueError(reason)

def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()

def ts(s):
    h,m,sec=s.replace(',','.').split(':')
    return int(h)*3600+int(m)*60+float(sec)

def one(root,pattern):
    p=list(root.rglob(pattern));require(len(p)==1,'Expected one '+pattern);return p[0]

def frames(ff,inputs,filters,count):
    cmd=[ff,'-v','error','-filter_threads','1',*inputs,'-an','-vf',filters,'-fps_mode','passthrough','-pix_fmt','gray','-f','rawvideo','-']
    raw=subprocess.check_output(cmd,timeout=180)
    require(len(raw)==count*720*1280,'Decoded selected frame count mismatch')
    return np.frombuffer(raw,dtype=np.uint8).reshape(count,1280,720)

def select(ns):
    return "select='"+'+'.join(f'eq(n,{n})' for n in ns)+"'"

def verify(root,ep,digest):
    video=one(root,f'{ep}*_PRIVATE_QA.mp4');srt=one(root,f'{ep}_English_Subtitles.srt');ass=one(root,f'{ep}*_MobileSafe_English_Captions.ass')
    require(sha(video)==digest,'Candidate SHA mismatch')
    a=ass.read_text(encoding='utf-8-sig');s=srt.read_text(encoding='utf-8-sig')
    require('PlayResX: 720' in a and 'PlayResY: 1280' in a,'ASS resolution mismatch')
    style=next(x for x in a.splitlines() if x.startswith('Style: Main,')).split(',')
    require(float(style[2])>=40 and float(style[16])>=4 and int(style[21])>=230,'Caption font, outline or margin below required profile')
    events=[l[len('Dialogue: '):].split(',',9) for l in a.splitlines() if l.startswith('Dialogue: ')]
    cues=[]
    for b in re.split(r'\n\s*\n',s.strip()):
        l=b.splitlines();require(len(l)>=3,'Malformed SRT')
        begin,end=l[1].split(' --> ');cues.append((ts(begin),ts(end),' '.join(l[2:]).split()))
    require(len(events)==len(cues)>=30,'ASS/SRT cue count mismatch')
    ns=[]
    for (st,en,words),e in zip(cues,events):
        require(len(e)==10 and e[3]=='Main' and not re.search(r'[{}]',e[9]),'Unexpected ASS override')
        require(e[9].replace(r'\N',' ').split()==words,'ASS/SRT words mismatch')
        require(abs(ts(e[1])-st)<=.011 and abs(ts(e[2])-en)<=.011,'ASS/SRT time mismatch')
        require(st>=0 and en>st and len(e[9].split(r'\N'))<=3,'Invalid caption event')
        ns.append(round((st+en)*12))
    require(ns==sorted(set(ns)),'Overlapping or duplicate sample frames')
    ff=shutil.which('ffmpeg')
    if not ff:
        import imageio_ffmpeg
        ff=imageio_ffmpeg.get_ffmpeg_exe()
    ffprobe=shutil.which('ffprobe');require(ffprobe,'Missing independent frame layout probe')
    frame_fence=probe_frame_fence(ffprobe,video,ns)
    # Changing container color tags must not reset select(n) after every scene.
    # The independent probe above requires every frame to retain identical geometry,
    # sample format and progressive cadence before changing this decoder setting.
    actual=frames(ff,['-protocol_whitelist','file,pipe','-reinit_filter','0','-i',str(video)],select(ns),len(ns))
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/'captions.ass';p.write_text(a,encoding='utf-8')
        mask=frames(ff,['-f','lavfi','-i',f'color=c=0x808080:s=720x1280:r=24:d={(ns[-1]+2)/24:.6f}'],f"subtitles='{p}':fontsdir=/usr/share/fonts/truetype/dejavu,"+select(ns),len(ns))
    rows=[]
    for i,(m,v) in enumerate(zip(mask,actual)):
        white=m>=225;black=m<=35
        ys,xs=np.where(white|black)
        require(ys.size>=150,'Empty reference glyph mask')
        bbox=[int(xs.min()),int(ys.min()),int(xs.max()),int(ys.max())]
        white_n=int(white.sum());black_n=int(black.sum())
        require(white_n>=100 and black_n>=100,'Reference glyph or outline missing')
        hit=float(np.mean(v[white]>=200));outline=float(np.mean(v[black]<=65))
        shifted=np.roll(white,19,axis=1)
        wrong=float(np.mean(v[shifted]>=200))
        safe=bbox[0]>=35 and bbox[2]<=685 and bbox[1]>=825 and bbox[3]<1060
        passed=safe and hit>=.85 and outline>=.75 and hit-wrong>=.20
        rows.append({'cue':i+1,'sample_sec':ns[i]/24,'bbox':bbox,'white_hit':round(hit,4),'outline_hit':round(outline,4),'shifted_negative_hit':round(wrong,4),'pass':bool(passed)})
    return {'episode':ep,'candidate_sha256':digest,'srt_sha256':sha(srt),'ass_sha256':sha(ass),'frame_fence':frame_fence,'frame_fence_source_sha256':sha(Path(__file__).with_name('candidate_frame_fence.py')),'caption_pixel_gate':'pass' if all(x['pass'] for x in rows) else 'review_required','cue_count':len(rows),'cue_pass_count':sum(x['pass'] for x in rows),'samples':rows,'release_approval':'pending','scope':'Actual final encoded caption pixels vs expected libass reference at every cue midpoint; semantic, full-motion, rights and final visual review remain mandatory.'}

def main():
    p=argparse.ArgumentParser();p.add_argument('--episode',required=True);p.add_argument('--artifact-dir',type=Path,required=True);p.add_argument('--sha256',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    require(re.fullmatch(r'EP\d{2,}',a.episode) and re.fullmatch(r'[a-f0-9]{64}',a.sha256),'Invalid EP or digest')
    result=verify(a.artifact_dir,a.episode,a.sha256)
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,indent=2)+'\n')
    print('CAPTION_PIXEL_GATE',result['episode'],result['caption_pixel_gate'],result['cue_pass_count'],'/',result['cue_count'])
    if result['caption_pixel_gate']!='pass':raise SystemExit(1)

if __name__=='__main__':main()
