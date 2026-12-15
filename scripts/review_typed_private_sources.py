"""Re-read exact private scout files. Never adds candidates or makes release decisions."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import subprocess
import unittest
import tempfile

SHA = re.compile(r"[a-f0-9]{64}")
ROLE = re.compile(r"[a-z][a-z0-9_]{1,40}")
EP = re.compile(r"EP\d{2,5}")
MAX_MEDIA_BYTES = 128 * 1024 * 1024
SAFE_LICENSES = {
    'https://creativecommons.org/licenses/by/3.0',
    'https://creativecommons.org/licenses/by/4.0',
    'https://creativecommons.org/publicdomain/zero/1.0',
}

def no_duplicate(pairs):
    x = {}
    for k, v in pairs:
        if k in x:
            raise ValueError("DUPLICATE_JSON_KEY")
        x[k] = v
    return x

def read_json(path):
    with path.open("rb") as fp:
        b = fp.read(1024 * 1024 + 1)
    if len(b) > 1024 * 1024:
        raise ValueError("JSON_LIMIT")
    return json.loads(b, object_pairs_hook=no_duplicate), hashlib.sha256(b).hexdigest()

def rows_for(manifest, sha, review):
    if (not EP.fullmatch(manifest.get('episode',''))
        or review.get('episode') != manifest['episode']
        or review.get('topic') != manifest.get('topic')
        or not SHA.fullmatch(sha) or review.get('manifest_sha256') != sha):
        raise ValueError("REVIEW_NOT_BOUND_TO_EXACT_EPISODE_AND_MANIFEST")
    if review.get('scope') != 'private_scout_only':
        raise ValueError("NOT_PRIVATE_SCOUT")
    rows = review['assets']
    if not isinstance(rows,list) or not 1 <= len(rows) <= 18:
        raise ValueError("INVALID_ASSET_COUNT")
    seen = set()
    for r in rows:
        name = r['filename']
        if not re.fullmatch(r'[A-Za-z0-9_-]+\.(mp4|png)',name):
            raise ValueError("MUST_BE_LOCAL_SIMPLE_FILENAME")
        if not all(SHA.fullmatch(r[k]) for k in ('sha256','original_sha256','research_blob_sha256')):
            raise ValueError("INVALID_HASH")
        if r['sha256'] == r['original_sha256']:
            raise ValueError("ORIGINAL_AND_DERIVATIVE_MUST_BE_LABELED_DISTINCTLY")
        if any(not isinstance(r.get(k),str) or not r[k].strip() for k in ('credit','source','collection')):
            raise ValueError("NO_PROVENANCE")
        if not r['source'].startswith('https://') or r.get('license','').rstrip('/') not in SAFE_LICENSES:
            raise ValueError("NO_APPROVED_PUBLIC_LICENSE")
        if not ROLE.fullmatch(r['role']):
            raise ValueError("BAD_ROLE")
        kind = r['type']
        if kind not in ('primary_process_motion','site_context_motion','labeled_research_still'):
            raise ValueError("UNKNOWN_CONTENT_CLASS")
        if kind=='primary_process_motion' and r['role'] not in manifest['source_gaps']:
            raise ValueError("PRIMARY_ROLE_NOT_IN_CURRENT_MANIFEST_GAPS")
        if kind=='site_context_motion' and r['role']!='site_context':
            raise ValueError("SITE_CONTEXT_CANNOT_FILL_PROCESS")
        if kind=='labeled_research_still' and ('MODERN LAB STUDY / STILL' != r.get('disclosure') or not name.endswith('.png')):
            raise ValueError("STILL_NEEDS_DISTINCT_INPUT_AND_DISCLOSURE")
        if kind!='labeled_research_still' and not name.endswith('.mp4'):
            raise ValueError("MOTION_NEEDS_VIDEO_INPUT")
        keys = {('derivative',r['sha256']),('source',r['original_sha256']),('file',name)}
        if keys & seen:
            raise ValueError("DUPLICATE_ORIGINAL_OR_DERIVATIVE")
        seen |= keys
    return rows

def call(*args):
    return subprocess.check_output(args,timeout=45,stderr=subprocess.PIPE)

def inspect(media_root,row):
    file = media_root / row['filename']
    if file.is_symlink() or not file.is_file() or not 64<=file.stat().st_size<=MAX_MEDIA_BYTES:
        raise ValueError("MISSING_OR_UNSAFE_PRIVATE_MEDIA")
    with file.open('rb') as fp:
        if hashlib.file_digest(fp, 'sha256').hexdigest()!=row['sha256']:
            raise ValueError("PRIVATE_FILE_BYTES_CHANGED")
    fmt = json.loads(call('ffprobe','-v','error','-show_streams','-show_format','-of','json',str(file)))
    if len(fmt['streams'])!=1 or fmt['streams'][0]['codec_type']!='video':
        raise ValueError("SCOUTS_MUST_BE_MUTE_SINGLE_VISUAL_STREAM")
    s = fmt['streams'][0]
    if [s['width'],s['height']] != [720,1280]:
        raise ValueError("UNEXPECTED_PREVIEW_DIMENSIONS")
    if row['type']=='labeled_research_still':
        if s['codec_name']!='png':
            raise ValueError("STILL_CODEC_NOT_PNG")
        call('ffmpeg','-v','error','-xerror','-i',str(file),'-frames:v','1','-f','null','-')
        return {'video_motion_measured':False,'decoded_still':True,'disclosure_review':'Manually inspected on exact scout; receipt is not a pixel OCR attestation'}
    if s['codec_name']!='h264' or not 5<=float(fmt['format']['duration'])<=30:
        raise ValueError("UNEXPECTED_SCOUT_VIDEO_FORMAT_OR_DURATION")
    call('ffmpeg','-v','error','-xerror','-i',str(file),'-f','null','-')
    raw = call('ffmpeg','-v','error','-xerror','-i',str(file),'-vf','fps=2,scale=48:84,format=gray','-f','rawvideo','-')
    n=48*84
    frames=[raw[k:k+n] for k in range(0,len(raw),n)]
    deltas=[sum(abs(i-j) for i,j in zip(a,b))/n for a,b in zip(frames,frames[1:])]
    changed=sum(d>0.62 for d in deltas)
    if len(deltas)<8 or changed<max(4,len(deltas)//4):
        raise ValueError("NO_ACTUAL_SCOUT_MOTION_AT_SAMPLE_RATE")
    return {'video_motion_measured':True,'sample_pairs':len(deltas),'changed_pairs':changed,'duration_seconds':float(fmt['format']['duration'])}

def provenance_matches(folder, r):
    h=r['research_blob_sha256']
    path=folder/(h+'.json')
    if path.is_symlink() or not path.is_file():
        raise ValueError("PINNED_RESEARCH_SOURCE_MISSING")
    src,digest=read_json(path)
    encoded=json.dumps(src,ensure_ascii=False)
    if digest!=h or any(r[k] not in encoded for k in ('sha256','original_sha256','source')):
        raise ValueError("RESEARCH_PROVENANCE_OR_ASSET_BINDING_MISMATCH")

def build(manifest_path,review_path,media_root,provenance_root):
    manifest,sha=read_json(manifest_path)
    review,_=read_json(review_path)
    rows=rows_for(manifest,sha,review)
    for r in rows: provenance_matches(provenance_root,r)
    proved=[dict(role=r['role'],type=r['type'],sha256=r['sha256'],collection=r['collection'],credit=r['credit'],source=r['source'],license=r['license'],**inspect(media_root,r)) for r in rows]
    primary=[r for r in proved if r['type']=='primary_process_motion']
    return {'episode':manifest['episode'],'topic':manifest['topic'],'manifest_sha256':sha,
            'status':'PRIVATE_SCOUT_BYTES_ONLY','assets':proved,
            'scouted_process_roles':sorted({r['role'] for r in primary}),
            'process_collections':sorted({r['collection'] for r in primary}),
            'still_missing_motion_scout_roles':sorted(set(manifest['source_gaps'])-{r['role'] for r in proved if r['video_motion_measured']}),
            'formal_manifest_changed':False,'formal_qa':False,'topic_switch_authorized':False,'make_or_publication_attempted':False}

class Tests(unittest.TestCase):
    def setUp(self):
        h=lambda c:c*64
        self.m={'episode':'EP01','topic':'Example','source_gaps':['mixing','firing']}
        self.r={'episode':'EP01','topic':'Example','manifest_sha256':h('a'),'scope':'private_scout_only',
             'assets':[{'filename':'work.png','sha256':h('b'),'original_sha256':h('c'),'research_blob_sha256':h('d'),
                    'license':'https://creativecommons.org/licenses/by/4.0','credit':'Example creator','source':'https://example.org/test',
                    'collection':'example','role':'mixing','type':'labeled_research_still','disclosure':'MODERN LAB STUDY / STILL'}]}
        self.sha=h('a')

    def valid(self):
        return rows_for(self.m,self.sha,self.r)[0]

    def test_still_has_separate_class(self):
        self.assertEqual(self.valid()['type'],'labeled_research_still')
    def test_still_cannot_be_motion(self):
        self.r['assets'][0]['type']='primary_process_motion'
        with self.assertRaisesRegex(ValueError,'VIDEO_INPUT'): self.valid()
    def test_no_path_escape(self):
        self.r['assets'][0]['filename']='../work.png'
        with self.assertRaisesRegex(ValueError,'LOCAL_SIMPLE'): self.valid()
    def test_no_unrelated_change(self):
        self.r['topic']='Other'
        with self.assertRaisesRegex(ValueError,'EXACT_EPISODE'): self.valid()
    def test_no_trusting_license_by_domain_only(self):
        self.r['assets'][0]['license']='https://creativecommons.org/licenses/by-nc/4.0'
        with self.assertRaisesRegex(ValueError,'LICENSE'): self.valid()
    def test_same_source_duplicate(self):
        row=dict(self.r['assets'][0],filename='other.png',sha256='f'*64)
        self.r['assets'].append(row)
        with self.assertRaisesRegex(ValueError,'DUPLICATE'): self.valid()
    def test_changed_or_missing_provenance(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)
            with self.assertRaisesRegex(ValueError,'SOURCE_MISSING'):provenance_matches(p,self.valid())
            (p/(self.valid()['research_blob_sha256']+'.json')).write_text('{}')
            with self.assertRaisesRegex(ValueError,'BINDING_MISMATCH'):provenance_matches(p,self.valid())
    def test_wrong_file_bytes(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t); (p/'work.png').write_bytes(b'wrong'*100)
            with self.assertRaisesRegex(ValueError,'BYTES_CHANGED'): inspect(p,self.valid())

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--self-test',action='store_true')
    for n in ('manifest','review','media-root','provenance-root'):p.add_argument('--'+n,type=Path)
    a=p.parse_args()
    if a.self_test: unittest.main(argv=[__file__])
    for field in ('manifest','review','media_root','provenance_root'):
        if not getattr(a,field):p.error('--'+field.replace('_','-')+' is required')
    print(json.dumps(build(a.manifest,a.review,a.media_root,a.provenance_root),sort_keys=True,indent=2))
