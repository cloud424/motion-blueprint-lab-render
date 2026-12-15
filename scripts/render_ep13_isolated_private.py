import hashlib,json,pathlib,re,subprocess,sys,textwrap
import numpy as np, soundfile as sf
from PIL import ImageFont
from scipy.signal import resample_poly
import onnxruntime as ort
ort.disable_telemetry_events()
from kokoro_onnx import Kokoro
P=pathlib.Path
models=P(sys.argv[1]).resolve(strict=True)
for leaf, want in {
 'kokoro.onnx':'beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a',
 'voices.bin':'bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d'
}.items():
 with (models/leaf).open('rb') as f:
  if hashlib.file_digest(f,'sha256').hexdigest()!=want: raise SystemExit('VOICE_ASSET_HASH_MISMATCH')
rate=48000; dur=347/24
options=ort.SessionOptions()
options.intra_op_num_threads=2
options.inter_op_num_threads=1
voice=Kokoro.from_session(ort.InferenceSession(str(models/'kokoro.onnx'),sess_options=options,providers=['CPUExecutionProvider']),str(models/'voices.bin'))
sh=lambda f:hashlib.sha256(P(f).read_bytes()).hexdigest()
def ff(*a):subprocess.run(['ffmpeg','-hide_banner','-nostdin','-loglevel','error','-protocol_whitelist','file,pipe','-y',*map(str,a)],check=True)
def tc(t):n=round(t*100);return f'{n//360000}:{n//6000%60:02d}:{n//100%60:02d}.{n%100:02d}'
hdr='''[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 0
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Main,DejaVu Sans,40,&H00FFF9ED,&H00FFF9ED,&H001C1D19,&H001C1D19,-1,0,0,0,100,100,0,0,3,7,0,2,38,38,235,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
'''
plan=json.loads(P('EP13_Source_Led_Plan.json').read_text())
proof=json.loads(P('exact-plan-proof.json').read_text());assert proof['exact_private_role_binding_count']==9
items={x['slug']:x for x in json.loads(P('EP13_Source_Candidates.json').read_text())['source_candidates']}
font='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
face=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',40)
def wrap(text):
 lines=[]
 for w in text.split():
  assert face.getlength(w)<=615, 'CAPTION_TOKEN_TOO_WIDE'
  if lines and face.getlength(lines[-1]+' '+w)<=615:
   lines[-1]+=' '+w
  else:
   lines.append(w)
 return lines
def split(text):
 if len(wrap(text))<=3:
  return [text]
 cuts=[m.end() for m in re.finditer(r'[:,;] ',text)] or [m.end() for m in re.finditer(' ',text)]
 assert cuts,'CAPTION_NO_SPLIT'
 k=min(cuts,key=lambda k:abs(k-len(text)/2))
 return split(text[:k].strip())+split(text[k:].strip())
# Private artifact only; native acceptance, staging and publishing do not consume this branch receipt.
assert all(isinstance(x.get('n'),int) and re.fullmatch(r"[A-Za-z0-9 .,'!?():;–-]+",x['title']) for x in plan['scenes'])

out=[]
for s,e in zip(plan['scenes'],proof['rows'],strict=True):
 n=s['n'];assert n==e['scene']
 sentence=[]
 for phrase in re.split(r'(?<=[.!?]) +',s['narration']):
  sentence.extend(split(phrase))
 v=[]
 for j,sn in enumerate(sentence):
  a,sr=voice.create(sn,voice='am_michael',speed=1.02,lang='en-us');a=np.asarray(a,np.float32)
  nz=np.flatnonzero(np.abs(a)>.008);assert len(nz)>1000
  x=resample_poly(a[max(0,nz[0]-int(.055*sr)):nz[-1]+int(.11*sr)],rate,sr).astype(np.float32)
  f=f'voice_{n:02d}_{j}.wav'; sf.write(f,x,rate);v.append(f)
 raw=sum(sf.info(f).duration for f in v)
 speed=raw/(12.92-.22*(len(sentence)-1))
 assert .55<speed<1.8,(n,speed)
 pos=.32;waves=[];c=hdr; cues=[]
 for j,(f,sn) in enumerate(zip(v,sentence,strict=True)):
  adj=f'adj_{n:02d}_{j}.wav';ff('-i',f,'-af',f'atempo={speed:.9f}','-ac',1,'-ar',rate,adj)
  x,sr=sf.read(adj,dtype='float32');assert sr==rate
  x*=min(.64/(float(np.max(np.abs(x)))+1e-7),.13/(float(np.sqrt(np.mean(x*x)))+1e-7))
  start=round(pos*rate);end=pos+len(x)/rate;waves.append((start,x));pos=end+.22
  cap=wrap(sn)
  assert len(cap)<=3,(n,cap)
  c+=f'Dialogue: 0,{tc(max(.08,start/rate-.055))},{tc(end+.13)},Main,,0,0,0,,'+r'\N'.join(cap)+'\n'
  cues.append(dict(start=start/rate,end=end,text=sn))
 assert 11.5<end<dur-.30,(n,end)
 bed=np.zeros(round(dur*rate),np.float32)
 for i,x in waves:bed[i:i+len(x)]+=x
 af=f'{n:02d}.wav'; cf=f'{n:02d}.ass';sf.write(af,bed,rate);P(cf).write_text(c)
 tr=f'{n:02d}-head.txt'; sub=f'{n:02d}-sub.txt'; cre=f'{n:02d}-credit.txt'
 P(tr).write_text(s['title']);P(sub).write_text(s['subtitle'])
 if 'mechanism' in e:
  f=e['mechanism']+'.mp4';assert sh(f)==e['sha256'];P(cre).write_text('Original technical diagram')
  vf="fps=24,setsar=1"
 else:
  f=f'exact_{n:02d}.mp4';assert sh(f)==e['proxy_sha256'];mi=items[e['slug']]
  author=mi['author'].split(' / ')[0]
  lic='Pexels' if mi['source_type']=='pexels' else ('CC BY 4.0' if '/4.0/' in mi['license'] else 'CC BY 3.0')
  P(cre).write_text(author+' | '+lic)
  vf="fps=24,scale=692:648:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=720:1280:(ow-iw)/2:(oh-ih)/2-30:0x142532,setsar=1"
 vf+=f",drawtext=fontfile={font}:text='MOTION BLUEPRINT LAB  |  EP13':fontcolor=0xC8B78E:fontsize=24:x=(w-tw)/2:y=74,drawtext=fontfile={font}:textfile={tr}:fontcolor=white:fontsize=35:x=(w-tw)/2:y=146,drawtext=fontfile={font}:textfile={sub}:fontcolor=0xD3DED9:fontsize=21:x=(w-tw)/2:y=210,drawtext=fontfile={font}:textfile={cre}:fontcolor=0xD3DED9:fontsize=21:x=(w-tw)/2:y=1193,subtitles={cf}"
 dst=f'native-{n:02d}.mp4'
 ff('-threads',2,'-i',f,'-i',af,'-map','0:v','-map','1:a','-frames:v',347,'-t',dur,'-vf',vf,'-c:v','libx264','-threads',2,'-preset','veryfast','-crf',21,'-pix_fmt','yuv420p','-c:a','aac','-ac',2,dst)
 out.append(dict(e,rendered_sha256=sh(dst),narration_cues=cues,narration_speed=speed))
 print(n,round(end,2),flush=True)
P('native_list.txt').write_text(''.join(f"file 'native-{i:02d}.mp4'\n" for i in range(1,13)))
name='EP13_R3_MobileCaption_PRIVATE_QA.mp4'
# Verify every input segment before preserving a single continuous video filter.
# FFmpeg can reinitialize filters on color metadata even at constant geometry.
def stream_video(f):
 return json.loads(subprocess.check_output(['ffprobe','-v','error','-protocol_whitelist','file,pipe',
   '-select_streams','v:0','-show_entries','stream=width,height,pix_fmt,nb_frames','-of','json',f],timeout=20))['streams'][0]
for i in range(1,13):
 v=stream_video(f'native-{i:02d}.mp4')
 assert (v['width'],v['height'],v['pix_fmt'],int(v['nb_frames']))==(720,1280,'yuv420p',347)
# Append original per-scene PCM samples once; concatenating per-scene AAC packets
# can overlap at codec delay boundaries and yields non-monotonic packet timestamps.
wav='exact-continuous-narration.wav'
with sf.SoundFile(wav,'w',samplerate=rate,channels=1,subtype='PCM_16') as merged:
 for n in range(1,13):
  pcm,sr=sf.read(f'{n:02d}.wav',dtype='int16')
  assert sr==rate and pcm.shape==(347*rate//24,)
  merged.write(pcm)
 assert merged.tell()==12*347*rate//24
ff('-xerror','-reinit_filter','0','-f','concat','-safe',0,'-i','native_list.txt','-i',wav,
   '-map','0:v:0','-map','1:a:0','-vf','setpts=N/(24*TB),format=yuv420p','-fps_mode','cfr',
   '-r','24','-c:v','libx264','-threads','2','-preset','veryfast','-crf','19','-video_track_timescale','12288',
   '-pix_fmt','yuv420p','-c:a','aac','-ac','2','-movflags','+faststart',name)
v=stream_video(name)
assert (v['width'],v['height'],v['pix_fmt'],int(v['nb_frames']))==(720,1280,'yuv420p',4164)
ff('-xerror','-i',name,'-map','0:v','-map','0:a','-f','null','-')
with open('native_render_manifest.json','w') as g:json.dump(dict(episode='EP13',proof_sha256=sh('exact-plan-proof.json'),unique_source_groups=9,diagram_count=3,private_workprint=True,ready_to_publish=False,voice='am_michael',file=name,bytes=P(name).stat().st_size,sha256=sh(name),rows=out),g,ensure_ascii=False,indent=2)
print(name,sh(name))
