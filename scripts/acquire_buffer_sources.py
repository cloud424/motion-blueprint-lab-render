#!/usr/bin/env python3
"""Acquire a small, manually curated licensed episode source set; no publication."""
from __future__ import annotations
import hashlib, json, os, re, subprocess, sys, time, urllib.request, urllib.error, urllib.parse, threading, email.utils
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageDraw, ImageFont
import imageio_ffmpeg
from source_provider_policy import AGENT, CC_LICENSES, DVIDS_TERMS, canonical_commons_asset, retry_seconds, sha1_matches
from public_archive_sources import archive_asset, figshare_asset, identity_matches
from bounded_archival_download import DEFAULT_CAP as MAX, media_cap, validate_batch
from reviewed_source_overlay import load_sources

EP=sys.argv[1]
assert re.fullmatch(r"EP[0-9]{2,}",EP)
ROOT=Path(f"out_{EP}_sources")
ROOT.mkdir(exist_ok=True)
MAN=Path(f"episodes/{EP}_Source_Candidates.json")
REPORT=ROOT/f"{EP}_Source_Acquisition_Report.json"
D, manifest_proof, archival_review_only = load_sources(MAN)
assert D["episode"]==EP
FF=imageio_ffmpeg.get_ffmpeg_exe()
MIN=14.5
validate_batch(D["source_candidates"])
COMMONS_LOCK=threading.Lock()
COMMONS_BLOCKED=False
COMMONS_COOLDOWN_UNTIL=0
COMMONS_COOLDOWN_FILE=Path(os.environ.get('MBL_COMMONS_COOLDOWN_FILE',str(ROOT/'Commons_Provider_Cooldown.json')))
if COMMONS_COOLDOWN_FILE.exists():
    try:
        COMMONS_COOLDOWN_UNTIL=float(json.loads(COMMONS_COOLDOWN_FILE.read_text()).get('retry_not_before_epoch',0))
    except (ValueError,OSError,TypeError): pass

def open_cooldown(error):
    global COMMONS_BLOCKED, COMMONS_COOLDOWN_UNTIL
    COMMONS_BLOCKED=True
    COMMONS_COOLDOWN_UNTIL=max(COMMONS_COOLDOWN_UNTIL,time.time()+retry_seconds(error.headers))
    COMMONS_COOLDOWN_FILE.write_text(json.dumps({'provider':'wikimedia_commons','http_status':error.code,'retry_not_before_epoch':COMMONS_COOLDOWN_UNTIL},indent=2))

def download_official(req, incoming, is_commons, cap=MAX):
    global COMMONS_BLOCKED
    def once():
        with urllib.request.urlopen(req,timeout=35) as response,incoming.open('wb') as out:
            if cap>MAX:
                final=urllib.parse.urlsplit(response.geturl())
                if final.scheme!="https" or final.netloc!="upload.wikimedia.org" or not final.path.startswith("/wikipedia/commons/"):
                    raise ValueError('archival source redirected off the official Commons asset host')
                expected=response.headers.get('Content-Length')
                if expected is not None and int(expected)!=cap:
                    raise ValueError('archival transfer declared a different byte count')
            total=0
            deadline=time.monotonic()+210
            while True:
                if time.monotonic()>deadline: raise ValueError('source transfer exceeded wall time budget')
                b=response.read(524288)
                if not b: break
                total+=len(b)
                if total>cap: raise ValueError('bounded download exceeds limit')
                out.write(b)
    if not is_commons:
        return once()
    with COMMONS_LOCK:
        if COMMONS_BLOCKED or time.time()<COMMONS_COOLDOWN_UNTIL:
            raise ValueError('Commons provider cooldown open; preserve candidate for next scheduled recovery')
        try:
            return once()
        except urllib.error.HTTPError as e:
            if e.code not in (429,503):
                raise
            open_cooldown(e)
            raise
        finally:
            time.sleep(5)

def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1048576),b""): h.update(b)
    return h.hexdigest()

def run(args,timeout=180):
    q=subprocess.run([FF,"-hide_banner",*args],capture_output=True,text=True,timeout=timeout)
    if q.returncode: raise ValueError(q.stderr[-350:])
    return q.stderr

def probe(p):
    s=run(["-i",str(p),"-an","-frames:v","1","-f","null","-"],55)
    d=re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)",s)
    v=re.search(r"Video:\s*([a-zA-Z0-9_]+)[^\n]*?(\d{3,5})x(\d{3,5})",s)
    if not d or not v: raise ValueError("not actual decodable video")
    return dict(duration=int(d[1])*3600+int(d[2])*60+float(d[3]),codec=v[1],width=int(v[2]),height=int(v[3]))

old={}
if REPORT.exists():
    try:
        for r in json.loads(REPORT.read_text())["outputs"]:
            if r["result"]=="downloaded_valid_media_not_release_approved": old[r["meta"]["slug"]]=r["meta"]
    except (ValueError,KeyError,OSError): pass

def source_window(item, duration):
    # One contiguous proxy per original source. Long films must have a
    # documented relevant source interval, not automatically use the intro.
    w=item.get("source_window")
    if w is None:
        if duration>300:
            raise ValueError("long source needs a documented candidate interval")
        return 0.0,float(duration)
    if not isinstance(w,dict) or not str(w.get("basis","")).strip():
        raise ValueError("source window requires evidence")
    start=float(w["start_seconds"]); length=float(w["duration_seconds"])
    if not 0<=start<duration or not MIN<=length<=120 or start+length>duration+.05:
        raise ValueError("candidate interval outside original source")
    return start,min(length,duration-start)

def acquire(item):
    slug=item["slug"]; vid=str(item["id"]); source=item["url"]
    assert re.fullmatch(r"[a-z0-9_]+",slug)
    target=ROOT/(slug+".mp4")
    incoming=ROOT/(slug+".incoming")
    result={"slug":slug,"id":vid,"stage":item["stage"]}
    provider=item.get("source_type")
    pexels_allowed=(provider=="pexels" and re.fullmatch(r"[0-9]+",vid) and re.fullmatch(r"https://www\.pexels\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?video/[a-z0-9-]+-"+re.escape(vid)+r"/",source) and item.get("license")=="https://www.pexels.com/license/")
    commons_allowed=(provider=="wikimedia_commons" and source.startswith("https://commons.wikimedia.org/wiki/File:") and item.get("license") in (*CC_LICENSES,DVIDS_TERMS) and item.get("file_name") and item.get("author"))
    archive_allowed=(provider=="internet_archive" and vid.startswith("archive:") and source.startswith("https://archive.org/details/") and item.get("license") in CC_LICENSES and item.get("provider_metadata"))
    figshare_allowed=(provider=="figshare" and vid.startswith("figshare:") and source.startswith("https://doi.org/") and item.get("license") in CC_LICENSES and item.get("provider_metadata"))
    if not item.get("page_verified") or not (pexels_allowed or commons_allowed or archive_allowed or figshare_allowed):
        return dict(result,result="source_requires_manual_rights_review")
    if item.get("skip_reason"):
        return dict(result,result="excluded_by_review",reason=item["skip_reason"])
    if item.get("duration_hint_seconds",1000)<MIN: return dict(result,result="known_too_short")
    c=old.get(slug)
    if c and target.is_file() and c.get("page")==source and str(c.get("pexels_id"))==vid and c.get("license")==item.get("license") and c.get("contributor")==item.get("author") and c.get("source_type")==provider and c.get("source_window")==item.get("source_window") and (not item.get("expected_original_sha256") or c.get("original_sha256")==item["expected_original_sha256"]):
        try:
            if sha(target)==c["sha256"] and probe(target)["duration"]>=MIN:
                run(["-v","error","-xerror","-i",str(target),"-an","-f","null","-"],180)
                # Reclassification does not replace actual media or rights evidence.
                cached=dict(c,role=item["stage"],rights_qa="pending actual content and third-party rights review",process_visual_qa="pending")
                if item.get("archival_attribution"):cached["archival_attribution"]=item["archival_attribution"]
                if item.get("government_rights_evidence"):cached["government_rights_evidence"]=item["government_rights_evidence"]
                return {"result":"downloaded_valid_media_not_release_approved","meta":cached}
        except (OSError,ValueError,KeyError,subprocess.TimeoutExpired): pass
    url=f"https://www.pexels.com/download/video/{vid}/" if pexels_allowed else None
    official_meta=None
    try:
        # Official provider download endpoint only. Do not evade access restrictions,
        # invent CDN paths, scrape catalogs or retry denied access. For temporary 429/503 honor Retry-After and make at most one bounded retry.
        if commons_allowed:
            with COMMONS_LOCK:
                if COMMONS_BLOCKED or time.time()<COMMONS_COOLDOWN_UNTIL:raise ValueError("Commons provider cooldown open; preserve candidate")
                try:url,official_meta=canonical_commons_asset(item)
                except urllib.error.HTTPError as e:
                    if e.code in (429,503):open_cooldown(e)
                    raise
        if archive_allowed:url,official_meta=archive_asset(item)
        if figshare_allowed:url,official_meta=figshare_asset(item)
        req=urllib.request.Request(url,headers={"User-Agent":AGENT,"Accept":"video/*,application/octet-stream"})
        cap=media_cap(item,official_meta)
        download_official(req, incoming, commons_allowed, cap)
        if official_meta:
            same=(incoming.stat().st_size==int(official_meta["bytes"]) and sha1_matches(incoming,official_meta["sha1"])) if commons_allowed else identity_matches(incoming,official_meta)
            if not same:raise ValueError("Official original media size/checksum mismatch")
        original=probe(incoming)
        if original["duration"]<MIN: return dict(result,result="unavailable_or_short",actual_duration=original["duration"],error="real source shorter than scene")
        original_sha=sha(incoming)
        if item.get("expected_original_sha256") and original_sha!=item["expected_original_sha256"]:
            raise ValueError("Reviewed original SHA-256 mismatch")
        original_bytes=incoming.stat().st_size
        tmp=ROOT/(slug+".proxy.mp4")
        offset,length=source_window(item,original["duration"])
        run(["-loglevel","error","-xerror","-y","-ss",str(offset),"-i",str(incoming),"-t",str(length),"-map","0:v:0","-an","-vf","scale=1280:1280:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,fps=24","-c:v","libx264","-preset","veryfast","-crf","23","-pix_fmt","yuv420p",str(tmp)],240)
        info=probe(tmp)
        if info["duration"]<MIN-0.05: raise ValueError("proxy too short")
        run(["-v","error","-xerror","-i",str(tmp),"-an","-f","null","-"],180)
        os.replace(tmp,target)
        m=dict(slug=slug,pexels_id=vid,page=source,contributor=item["author"],role=item["stage"],license=item["license"],source_type=provider,asset_url=url,sha256=sha(target),bytes=target.stat().st_size,original_sha256=original_sha,original_bytes=original_bytes,original_duration=original["duration"],source_window=item.get("source_window"),source_time_offset_seconds=offset,normalized_edit_proxy=True,rights_qa="pending actual content and third-party rights review",process_visual_qa="pending",audio="source audio removed",**info)
        if official_meta:m["provider_identity"]=official_meta
        if item.get("government_rights_evidence"):m["government_rights_evidence"]=item["government_rights_evidence"]
        if item.get("archival_attribution"):m["archival_attribution"]=item["archival_attribution"]
        return {"result":"downloaded_valid_media_not_release_approved","meta":m}
    except urllib.error.HTTPError as e:
        return dict(result,result="provider_rejected_or_limited",http_status=e.code,error=str(e),retry_after=e.headers.get("Retry-After"))
    except subprocess.TimeoutExpired as e:
        return dict(result,result="transcode_or_probe_timeout",error="Media operation timed out after "+str(e.timeout)+" seconds; original interval remains pending")
    except (OSError,ValueError,KeyError,TypeError) as e:
        return dict(result,result="unavailable_or_short",error=str(e)[:300])
    finally:
        incoming.unlink(missing_ok=True)
        (ROOT/(slug+".proxy.mp4")).unlink(missing_ok=True)

def main():
    ids=[str(x["id"]) for x in D["source_candidates"]]
    assert len(ids)==len(set(ids))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(acquire,D["source_candidates"]))
    good=[x["meta"] for x in results if x["result"]=="downloaded_valid_media_not_release_approved"]
    unique={x["original_sha256"]:x for x in good}
    roles={x["role"] for x in unique.values() if not x["role"].startswith("illustrative")}
    stage_ready=not archival_review_only and len(unique)>=9 and len(roles)>=7
    report=dict(episode=EP,status="private_source_qa_only",provider_cooldowns={"wikimedia_commons":{"retry_not_before_epoch":COMMONS_COOLDOWN_UNTIL}},**manifest_proof,archival_review_only=archival_review_only,acquisition_code_sha256=sha(Path(__file__)),unique_original_hashes=len(unique),unique_downloaded_video_files=len(unique),roles=sorted(roles),ready_to_render=False,QA_APPROVED=False,stage_ready=stage_ready,outputs=results)
    REPORT.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
    if good:
        sheet=Image.new("RGB",(960,210*len(good)),(13,24,37)); draw=ImageDraw.Draw(sheet)
        for i,m in enumerate(good):
            draw.text((10,210*i+6),f"{m['slug']}  {m['duration']:.1f}s  {m['role']}",fill="white")
            for j,fraction in enumerate((.16,.48,.82)):
                jpg=ROOT/(f".preview_{i}_{j}.jpg")
                try:
                    run(["-loglevel","error","-y","-ss",str(m["duration"]*fraction),"-i",str(ROOT/(m["slug"]+".mp4")),"-frames:v","1","-vf","scale=320:174:force_original_aspect_ratio=decrease,pad=320:174:(ow-iw)/2:(oh-ih)/2:black",str(jpg)],45)
                    with Image.open(jpg) as im: sheet.paste(im.convert("RGB"),(320*j,210*i+28))
                except (OSError,ValueError,subprocess.TimeoutExpired):
                    draw.text((320*j+8,210*i+60),"DECODE FAILED",fill="orange")
                finally: jpg.unlink(missing_ok=True)
        sheet.save(ROOT/f"{EP}_Source_RealFrames.jpg",quality=85)
    print(json.dumps({k:report[k] for k in ("episode","stage_ready","unique_downloaded_video_files","roles")}))
    if not stage_ready: raise SystemExit("SOURCE_STAGE_PENDING: keep actual bytes, research alternate licensed clips; no approval or publication.")

if __name__=="__main__": main()

