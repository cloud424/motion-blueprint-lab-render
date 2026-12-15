"""Strict frame-index contract for decoding fixed-layout video QA."""
from fractions import Fraction
import json
import subprocess

def validate_frame_fence(payload, index):
    if not isinstance(payload,dict):
        raise ValueError("VIDEO_FRAME_FENCE_UNEXPECTED_PROBE")
    streams=payload.get("streams") or []
    frames=payload.get("frames") or []
    if len(streams)!=1 or not 1<=len(frames)<=7200:
        raise ValueError("VIDEO_FRAME_FENCE_INCOMPLETE")
    if int(streams[0]["nb_frames"])!=len(frames):
        raise ValueError("VIDEO_FRAME_FENCE_COUNT_MISMATCH")
    time=Fraction(streams[0]["time_base"])
    if time<=0 or Fraction(streams[0]["avg_frame_rate"])!=24:
        raise ValueError("VIDEO_FRAME_FENCE_RATE_MISMATCH")
    origin=int(frames[0]["best_effort_timestamp"])
    if origin != int(streams[0]["start_pts"]) or not 0<=origin*time<Fraction(1,24):
        raise ValueError("VIDEO_FRAME_FENCE_ORIGIN_MISMATCH")
    if index!=sorted(set(index)) or not index or index[0]<0 or index[-1]>=len(frames):
        raise ValueError("VIDEO_FRAME_FENCE_SAMPLE_OUTSIDE")
    for i,f in enumerate(frames):
        if (f["width"],f["height"],f["pix_fmt"],f["interlaced_frame"])!=(720,1280,"yuv420p",0):
            raise ValueError("VIDEO_FRAME_FENCE_LAYOUT_CHANGED")
        if (int(f["best_effort_timestamp"])-origin)*time!=Fraction(i,24):
            raise ValueError("VIDEO_FRAME_FENCE_PTS_DISCONTINUITY")
    return {"fixed_width":720,"fixed_height":1280,"fixed_fps":24,"frames":len(frames),
            "pix_fmt":"yuv420p","progressive":True,"first_pts_ticks":origin,"time_base":str(time)}

def probe(ffprobe, path, index):
    data=subprocess.check_output([ffprobe,"-v","error","-protocol_whitelist","file,pipe",
        "-select_streams","v:0","-show_streams","-show_frames","-show_entries",
        "stream=time_base,start_pts,avg_frame_rate,nb_frames:frame=best_effort_timestamp,width,height,pix_fmt,interlaced_frame",
        "-of","json",str(path)],timeout=130)
    if len(data)>7_000_000:
        raise ValueError("VIDEO_FRAME_FENCE_OUTPUT_OVERSIZE")
    return validate_frame_fence(json.loads(data),index)
