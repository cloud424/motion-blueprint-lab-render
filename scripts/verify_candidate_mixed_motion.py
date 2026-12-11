#!/usr/bin/env python3
"""Exact-pixel motion evidence for mixed documentaries; never authorizes release."""
import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np

from documentary_mix import composition, digest, motion_pass, still_count, scene_profile
import verify_candidate_motion as legacy


def verify(root, ep, candidate_sha):
    req = legacy.req
    req(re.fullmatch(r'EP[0-9]{2,}', ep) and digest(candidate_sha), 'invalid episode or digest')
    media = legacy.one(root, ep+'_R3_*PRIVATE_QA.mp4')
    manifest = legacy.one(root, ep+'_R3_Edit_Manifest_PENDING.json')
    technical = legacy.one(root, ep+'_R3_Technical_Source_QA.json')
    m, t = (json.loads(p.read_text()) for p in (manifest, technical))
    req(legacy.sha(media) == candidate_sha == t.get('sha256'), 'media digest mismatch')
    req(m.get('episode') == t.get('episode') == ep, 'episode mismatch')
    req(m.get('media_profile') == t.get('media_profile'), 'mixed format disagrees with canonical EDL')
    req((t['width'], t['height'], t['fps']) == (720,1280,24), 'unexpected media profile')
    scenes = m['scenes']
    req(scenes == t['edl'], 'edit manifest and report disagree')
    counts = composition(scenes)
    req(still_count(counts) > 0 and m.get('media_profile')==scene_profile(counts), 'mixed scene type/profile mismatch')
    rq = {'samples': [], 'scene_count': len(scenes)}
    duration = float(t['duration'])
    req(math.isfinite(duration) and 165 <= duration <= 175, 'unexpected duration')
    end = total_real = 0.
    groups = {k: set() for k in ('source_id','source_sha256','original_sha256','mechanism','asset_sha256')}
    ids = []
    for i,s in enumerate(scenes,1):
        a,b = float(s['start']),float(s['end'])
        req(s.get('scene') == i and abs(a-end) < .06 and 10 <= b-a <= 16,'invalid edit timing')
        end = b
        kind = s['kind']
        keys = {'real':('source_id','source_sha256','original_sha256'),
                'animation':('mechanism',),'ai_still':('asset_sha256',),'sourced_still':('asset_sha256','original_sha256')}[kind]
        for key in keys:
            x = s.get(key)
            req((digest(x) if key.endswith('sha256') else isinstance(x,str) and bool(x.strip()))
                and x not in groups[key], f'invalid or repeated {key}')
            groups[key].add(x)
        ids.append(s[keys[0]])
        if kind == 'real':
            rate = float(s.get('source_playback_rate',1))
            start,limit = float(s['source_start']),float(s['source_duration'])
            req(.25 <= rate <= 4 and 0 <= start and math.isfinite(limit)
                and start+(b-a)*rate <= limit+.06,'insufficient source duration')
            total_real += b-a
    req(abs(end-duration) < .12, 'edit duration differs from candidate')
    w,h = 240,192
    raw = subprocess.check_output(['ffmpeg','-v','error','-xerror','-i',str(media),'-an','-vf',
        'crop=720:576:0:290,scale=240:192,fps=6','-pix_fmt','rgb24','-f','rawvideo','-'],timeout=180)
    req(len(raw)%(w*h*3)==0, 'unexpected decoded frame size')
    frames = np.frombuffer(raw,np.uint8).reshape(-1,h,w,3)
    req(abs(len(frames)/6-duration)<.5,'decoded duration differs from candidate')
    for s,identity in zip(scenes,ids):
        a,b=float(s['start']),float(s['end'])
        row=legacy.measures(frames[int((a+.5)*6):int((b-.5)*6)])
        row.update(scene=s['scene'],kind=s['kind'],identity=identity)
        rq['samples'].append(row)
    rq.update(episode=ep,candidate_sha256=candidate_sha,manifest_sha256=legacy.sha(manifest),
        motion_signal_gate='pass',scene_pass_count=sum(r['motion_signal_pass'] for r in rq['samples']),
        real_ratio=round(total_real/duration,6),release_approval='pending',
        legacy_measure_verifier_sha256=legacy.sha(Path(legacy.__file__)),
        scope='Exact temporal pixel signal; stills must not qualify as movement. No semantic, label, rights, or publication approval inferred.')
    if not motion_pass(rq,{'scenes':scenes}):
        rq['motion_signal_gate']='review_required'
    return rq


if __name__ == '__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--artifact-dir',type=Path,required=True)
    p.add_argument('--episode',required=True)
    p.add_argument('--sha256',required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    result=verify(a.artifact_dir,a.episode,a.sha256)
    a.output.write_text(json.dumps(result,indent=2)+'\n')
    print(result['episode'],result['motion_signal_gate'],result['scene_pass_count'])
    raise SystemExit(result['motion_signal_gate'] != 'pass')
