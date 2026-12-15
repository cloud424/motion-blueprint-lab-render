"""Restore the exact licensed-source checkpoint and bind its reviewed editorial roles."""
from pathlib import Path
from zipfile import ZipFile
import argparse, hashlib, json, re, shutil, stat, subprocess

def require(ok, why):
    if not ok: raise ValueError(why)
def sha(p):
    with Path(p).open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
PINS = {
 'archive':'c5b9699ce46d5f42d75ae6caf4a46a1f544aeb16118524ca689e57ca48eb4f32',
 'report':'79bd54b41de52c2c7685103802d68e9ef4185b2ae294d0ab2ae4534fbee396d6',
 'manifest':'0e04a6d88fd8b01798b778f9ddc2b034a63689adaee845d19b7ba2db4b10796f',
}
def bind(plan, slots, manifest, reported):
    require(plan['episode']=='EP13' and plan['topic']=='weaving' and manifest['episode']=='EP13' and reported['episode']=='EP13',
            'WRONG_EPISODE_OR_TOPIC')
    require(reported['stage_ready'] is True and reported['QA_APPROVED'] is False
            and reported['candidate_manifest_sha256']==PINS['manifest'],'SOURCE_REPORT_NOT_PRIVATE_OR_STALE')
    sources={x['slug']:x for x in manifest['source_candidates'] if not x.get('skip_reason')}
    selected=[x['meta'] for x in reported['outputs'] if x['result']=='downloaded_valid_media_not_release_approved']
    downloaded={x['slug']:x for x in selected}
    require(len(downloaded)==len(selected)==12,'DUPLICATED_OR_WRONG_SOURCE_INVENTORY')
    require(len(plan['scenes'])==12 and [s['n'] for s in plan['scenes']]==list(range(1,13)), 'WRONG_SCENE_ORDER')
    require(set(slots)=={str(s['n']) for s in plan['scenes'] if s['type']=='real'} and len(slots)==9,
            'BAD_SLOT_SET')
    groups, originals, mechanisms, rows=set(),set(),set(),[]
    for s in plan['scenes']:
        n=s['n']
        if s['type']=='animation':
            k=s['mechanism']
            require(k in {'loom_shed','loom_shuttle','loom_reed'} and k not in mechanisms,'BAD_MECHANISM')
            mechanisms.add(k); rows.append({'scene':n,'mechanism':k})
            continue
        slug=slots[str(n)]
        require(s['type']=='real' and s.get('allowed_source_slugs')==[slug] and re.fullmatch(r'[a-z0-9_]{1,75}',slug),
                'EDITORIAL_SLOT_MISMATCH')
        a=sources[slug]; b=downloaded[slug]
        require(b['role'] in s['aliases'] and a['stage']==b['role'] and a['license']==b['license'] and
                a['author']==b['contributor'] and a['source_type']==b['source_type'] and a['page_verified'] is True,
                'SOURCE_PROVENANCE_MISMATCH')
        require(re.fullmatch(r'[a-f0-9]{64}',b['sha256']) and re.fullmatch(r'[a-f0-9]{64}',b['original_sha256']) and
                (not a.get('expected_original_sha256') or b['original_sha256']==a['expected_original_sha256']) and b['original_sha256'] not in originals and
                a['source_group'] not in groups and b['normalized_edit_proxy'] is True and
                type(b['bytes']) is int and 0 < b['bytes'] < 26_000_000,'SOURCE_NOT_INDEPENDENT_OR_UNPINNED')
        groups.add(a['source_group']); originals.add(b['original_sha256'])
        rows.append(dict(scene=n,slug=slug,proxy_sha256=b['sha256'],original_sha256=b['original_sha256'],
                         source_group=a['source_group'],proxy_bytes=b['bytes'],page=b['page'],private_only=True))
    require(len(groups)==9 and len(mechanisms)==3,'REAL_MOTION_OR_MECHANISM_FLOOR_MISSING')
    return rows

def restore(archive, manifest, plan, slots, out):
    require(not out.exists(),'OUTPUT_MUST_BE_NEW')
    require(archive.stat().st_size<85_000_000 and sha(archive)==PINS['archive'],'NEW_SOURCE_ARTIFACT_REVIEW_NEEDED')
    require(sha(manifest)==PINS['manifest'],'CURRENT_MANIFEST_CHANGED')
    with ZipFile(archive) as z:
        names={}
        for n in z.infolist():
            require(re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',n.filename)
                    and n.filename not in {'.','..'} and n.filename not in names
                    and not n.is_dir() and not stat.S_ISLNK(n.external_attr>>16)
                    and n.file_size<26_000_000,'UNEXPECTED_ARCHIVE_MEMBER')
            names[n.filename]=n
        require(len(names)==14 and sum(n.file_size for n in names.values())<85_000_000,'ARCHIVE_INVENTORY_INVALID')
        member='EP13_Source_Acquisition_Report.json'; data=z.read(member)
        require(len(data)<120_000 and hashlib.sha256(data).hexdigest()==PINS['report'],'REPORT_HASH_MISMATCH')
        plan_json=json.loads(plan.read_text()); manifest_json=json.loads(manifest.read_text())
        approved=json.loads(slots.read_text())
        require(approved['scope']=='private_target_intent_unpublished','INCORRECT_SLOT_SCOPE')
        rows=bind(plan_json,approved['slot_source_slugs'],manifest_json,json.loads(data))
        out.mkdir(parents=False)
        shutil.copyfile(manifest,out/'EP13_Source_Candidates.json')
        shutil.copyfile(plan,out/'EP13_Source_Led_Plan.json')
        (out/member).write_bytes(data)
        for x in rows:
            if 'slug' not in x: continue
            file=x['slug']+'.mp4'
            require(names[file].file_size==x['proxy_bytes'],'SOURCE_SIZE_MISMATCH')
            target=out/f"exact_{x['scene']:02d}.mp4"
            with z.open(names[file]) as a, target.open('xb') as b: shutil.copyfileobj(a,b)
            require(sha(target)==x['proxy_sha256'],'SOURCE_HASH_MISMATCH')
            subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-protocol_whitelist','file,pipe','-i',str(target),
                            '-map','0:v:0','-f','null','-'],check=True)
    proof=dict(episode='EP13',source_run_id=49541727483,source_artifact_id=16880348084,exact_private_role_binding_count=9,
               manifest_sha256=PINS['manifest'],artifact_sha256=PINS['archive'],report_sha256=PINS['report'],
               approved_for_release=False,public_release_attempted=False,rows=rows)
    (out/'exact-plan-proof.json').write_text(json.dumps(proof,indent=2,ensure_ascii=False)+'\n')
    print('EXACT_9_SOURCE_BYTES_AND_12_EDITORIAL_SLOTS_PASS')

def diagrams(out):
    from PIL import Image,ImageDraw
    import buffer_mechanisms as b
    p=out/'exact-plan-proof.json'; proof=json.loads(p.read_text())
    for row in proof['rows']:
        if 'mechanism' not in row:continue
        name=row['mechanism']; dst=out/(name+'.mp4'); hashes=set()
        args=['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file,pipe','-f','rawvideo','-pix_fmt','rgb24',
              '-s','720x1280','-r','24','-i','pipe:0','-an','-c:v','libx264','-threads','2','-pix_fmt','yuv420p',str(dst)]
        with subprocess.Popen(args,stdin=subprocess.PIPE) as child:
            for n in range(347):
                im=Image.new('RGB',(720,1280),'#142532');b.draw(ImageDraw.Draw(im),name,n/24,347/24); data=im.tobytes()
                if 25<=n<=325 and (n-25)%30==0:hashes.add(hashlib.sha256(data).hexdigest())
                child.stdin.write(data)
            child.stdin.close(); require(child.wait()==0 and len(hashes)>5,'MECHANISM_NOT_DISTINCT_MOTION')
        row.update(sha256=sha(dst),sampled_frame_signatures=len(hashes),frames=347)
    p.write_text(json.dumps(proof,indent=2,ensure_ascii=False)+'\n')
    print('THREE_ORIGINAL_LOCAL_ANIMATIONS_PASS')

if __name__=='__main__':
    a=argparse.ArgumentParser(); a.add_argument('--out',required=True,type=Path)
    a.add_argument('--archive',type=Path); a.add_argument('--manifest',type=Path); a.add_argument('--plan',type=Path)
    a.add_argument('--slots',type=Path); a.add_argument('--diagrams',action='store_true')
    v=a.parse_args()
    if v.diagrams: diagrams(v.out)
    else:
        require(all([v.archive,v.manifest,v.plan,v.slots]),'PROVENANCE_INPUTS_REQUIRED')
        restore(v.archive,v.manifest,v.plan,v.slots,v.out)
