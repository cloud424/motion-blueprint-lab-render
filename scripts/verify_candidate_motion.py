#!/usr/bin/env python3
"""Independent motion-signal preflight. Never infer copyright or semantic approval."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

import numpy as np


def req(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):
            h.update(b)
    return h.hexdigest()


def one(root, pattern):
    paths=list(Path(root).rglob(pattern))
    req(len(paths)==1, 'expected exactly one '+pattern)
    return paths[0]


def measures(frames):
    req(len(frames)>=48,'insufficient temporal samples')
    a=frames.astype(np.int16)
    # Compare one second apart. The visual region excludes header, subtitles and footer.
    changed=np.mean(np.max(np.abs(a[6:]-a[:-6]),axis=3)>16,axis=(1,2))
    thirds=np.array_split(changed,3)
    active=float(np.mean(changed>=.008))
    peak=float(np.max(changed))
    coverage=[float(np.mean(z>=.008)) for z in thirds]
    # A deliberately conservative defect screen, not a proof of object movement.
    passed=peak>=.02 and active>=.2 and min(coverage)>=.08
    return {'sample_count':len(frames),'one_second_change_peak':round(peak,5),
            'active_interval_fraction':round(active,5),'third_coverage':[round(x,5) for x in coverage],
            'motion_signal_pass':bool(passed)}


def verify(root, ep, digest):
    req(re.fullmatch(r'EP[0-9]{2,}',ep) and re.fullmatch(r'[a-f0-9]{64}',digest),'invalid episode or digest')
    media=one(root,ep+'_R3_*PRIVATE_QA.mp4')
    manifest=one(root,ep+'_R3_Edit_Manifest_PENDING.json')
    tech=one(root,ep+'_R3_Technical_Source_QA.json')
    m=json.loads(manifest.read_text());t=json.loads(tech.read_text())
    req(sha(media)==digest==t.get('sha256') and m.get('episode')==t.get('episode')==ep,'exact candidate mismatch')
    req(t.get('width')==720 and t.get('height')==1280 and t.get('fps')==24,'unexpected media profile')
    scenes=m.get('scenes',[])
    req(scenes==t.get('edl') and len(scenes)==12,'manifest/report mismatch')
    req(165<=float(t.get('duration',0))<=175,'duration outside gate')
    real=[s for s in scenes if s.get('kind')=='real']; anim=[s for s in scenes if s.get('kind')=='animation']
    req(len(real)==9 and len(anim)==3,'scene count mismatch')
    for key in ('source_id','source_sha256','original_sha256'):
        values=[s.get(key) for s in real]
        req(all(isinstance(v,str) and v for v in values) and len(set(values))==9,'missing or repeated '+key)
    req(len({s.get('mechanism') for s in anim})==3 and all(s.get('mechanism') for s in anim),'animation mechanism repeat')
    end=0.; total_real=0.
    for s in scenes:
        a,b=float(s['start']),float(s['end'])
        req(abs(a-end)<.06 and 10<=b-a<=16,'timeline discontinuity or duration error')
        end=b
        if s['kind']=='real':
            req(float(s['source_start'])>=0 and float(s['source_start'])+(b-a)<=float(s['source_duration'])+.06,'insufficient actual source duration')
            total_real+=b-a
    req(abs(end-float(t['duration']))<.12 and .70<=total_real/end<=.80,'coverage or footage ratio invalid')
    w,h=240,192
    raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(media),'-an','-vf',
        'crop=720:576:0:290,scale=240:192,fps=6','-pix_fmt','rgb24','-f','rawvideo','-'],timeout=180)
    req(len(raw)%(w*h*3)==0,'invalid frame bytes')
    frames=np.frombuffer(raw,np.uint8).reshape(-1,h,w,3)
    req(abs(len(frames)/6-float(t['duration']))<.5,'decode duration mismatch')
    rows=[]
    for i,s in enumerate(scenes,1):
        a,b=float(s['start']),float(s['end'])
        row=measures(frames[int((a+.5)*6):int((b-.5)*6)])
        row.update(scene=i,kind=s['kind'],identity=s.get('source_id',s.get('mechanism')))
        rows.append(row)
    return {'episode':ep,'candidate_sha256':digest,'manifest_sha256':sha(manifest),
            'motion_signal_gate':'pass' if all(r['motion_signal_pass'] for r in rows) else 'review_required',
            'scene_pass_count':sum(r['motion_signal_pass'] for r in rows),'scene_count':len(rows),
            'real_ratio':round(total_real/end,6),'samples':rows,'release_approval':'pending',
            'scope':'Independent temporal pixel variation in main content region, exact EDL/identity/coverage checks. Does not establish genuine source motion, semantic relevance, science, rights, or release approval.'}


def self_test():
    still=np.zeros((84,192,240,3),dtype=np.uint8)
    assert not measures(still)['motion_signal_pass']
    moving=still.copy()
    for i in range(len(moving)):
        x=i*2%140
        moving[i,25:165,x:x+70]=200
    assert measures(moving)['motion_signal_pass']
    print('MOTION_SIGNAL_SELF_TEST_PASS')


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--self-test',action='store_true')
    ap.add_argument('--artifact-dir',type=Path);ap.add_argument('--episode');ap.add_argument('--sha256');ap.add_argument('--output',type=Path)
    a=ap.parse_args()
    if a.self_test:self_test();return
    result=verify(a.artifact_dir,a.episode,a.sha256)
    a.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
    if result['motion_signal_gate']!='pass':raise SystemExit(1)


if __name__=='__main__':main()
