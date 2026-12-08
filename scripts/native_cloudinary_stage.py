"""Upload only an already approved exact MP4, with no Make or public GitHub release."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request

from native_service_preflight import CLOUD, NoRedirect, cloudinary_folder_mode

API = f"https://api.cloudinary.com/v1_1/{CLOUD}"
CDN = f"https://res.cloudinary.com/{CLOUD}/video/upload"
ASSET_FOLDER = "motionblueprintlab"
MAX_BYTES = 90 * 1024 * 1024  # Stay under the API's standard upload ceiling.
OPENER = urllib.request.build_opener(NoRedirect)

def check(ok, message):
    if not ok:
        raise ValueError(message)

def public_id(ep, digest, length):
    check(isinstance(ep, str) and re.fullmatch(r"EP[0-9]{2,}", ep),"INVALID_EPISODE")
    check(isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}",digest),"INVALID_APPROVED_SHA")
    check(type(length) is int and 0 < length <= MAX_BYTES,"INVALID_APPROVED_SIZE")
    return f"{ASSET_FOLDER}/{ep}_R3_{digest[:16]}_FINAL"

def delivery_url(asset, pid, expected_size):
    check(isinstance(asset, dict) and "error" not in asset and asset.get("public_id")==pid
          and asset.get("resource_type")=="video" and asset.get("type")=="upload"
          and asset.get("format")=="mp4" and asset.get("bytes")==expected_size,"INVALID_CLOUDINARY_RECEIPT")
    url=asset.get("secure_url")
    check(isinstance(url,str) and re.fullmatch(re.escape(CDN)+r"/v[0-9]+/"+re.escape(pid)+r"\.mp4",url),
          "UNEXPECTED_CLOUDINARY_DELIVERY_URL")
    return url

def credentials(config):
    key,secret=(config.get(x,"").strip() for x in ("MBL_CLOUDINARY_API_KEY","MBL_CLOUDINARY_API_SECRET"))
    check(key and secret,"DIRECT_CLOUDINARY_SECRETS_MISSING")
    return "Basic "+base64.b64encode(f"{key}:{secret}".encode()).decode()

def provider(url, authorization, payload=None, content_type=None, *, absent_ok=False):
    headers={"Authorization":authorization,"Accept":"application/json"}
    if content_type:
        headers["Content-Type"]=content_type
    req=urllib.request.Request(url,data=payload,headers=headers)
    try:
        with OPENER.open(req,timeout=70) as r:
            value=json.loads(r.read(1024*1024+1))
            check(isinstance(value,dict) and "error" not in value,"CLOUDINARY_API_ERROR")
            return value
    except urllib.error.HTTPError as e:
        if absent_ok and e.code==404:
            return None
        raise ValueError(f"CLOUDINARY_HTTP_{e.code}_RECHECK_BEFORE_RETRY") from None
    except (OSError, ValueError):
        raise ValueError("CLOUDINARY_RESULT_UNKNOWN_RECHECK_BEFORE_RETRY") from None

def folder_mode(api, auth):
    result = api(f"{API}/config?settings=true", auth)
    mode = cloudinary_folder_mode(result)
    check(mode is not None, "CLOUDINARY_FOLDER_MODE_UNVERIFIED")
    return mode

def multipart(pid, video, mode):
    token=secrets.token_hex(24)
    parts=[]
    fields = [("public_id", pid), ("overwrite", "false"), ("type", "upload")]
    if mode == "dynamic":
        fields += [("asset_folder", ASSET_FOLDER), ("use_asset_folder_as_public_id_prefix", "false")]
    for k,v in fields:
        parts.append(f'--{token}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.extend([f'--{token}\r\nContent-Disposition: form-data; name="file"; filename="candidate.mp4"\r\nContent-Type: video/mp4\r\n\r\n'.encode(),
                  video, f"\r\n--{token}--\r\n".encode()])
    return b"".join(parts),f"multipart/form-data; boundary={token}"

def readback(url, size):
    # No credentials to CDN; bound reads and reject all redirects.
    h=hashlib.sha256()
    count=0
    try:
        with OPENER.open(url,timeout=45) as response:
            while True:
                chunk=response.read(min(1024*1024,size-count+1))
                if not chunk:
                    break
                count+=len(chunk)
                check(count<=size,"CLOUDINARY_READBACK_TOO_LARGE")
                h.update(chunk)
    except OSError:
        raise ValueError("CLOUDINARY_READBACK_NOT_AVAILABLE") from None
    return h.hexdigest(),count

def stage(video_path, ep, digest, expected_size, *, config=os.environ, api=provider, verify=readback):
    pid=public_id(ep,digest,expected_size)
    auth=credentials(config)
    path=Path(video_path)
    with path.open("rb") as stream:
        video=stream.read(expected_size+1)
    check(len(video)==expected_size and hashlib.sha256(video).hexdigest()==digest,"APPROVED_ARTIFACT_BYTES_MISMATCH")
    admin=f"{API}/resources/video/upload/{urllib.parse.quote(pid,safe='')}"
    mode = folder_mode(api, auth)
    a=api(admin, auth, absent_ok=True)
    if a is None:
        data,ctype=multipart(pid,video,mode)
        # A single attempted write. The next run reconciles the same ID first.
        upload=api(f"{API}/video/upload",auth,data,ctype)
        delivery_url(upload,pid,expected_size)
        a=api(admin,auth)
    if mode == "dynamic":
        check(isinstance(a,dict) and a.get("asset_folder")==ASSET_FOLDER,
              "CLOUDINARY_ASSET_FOLDER_MISMATCH")
    url=delivery_url(a,pid,expected_size)
    check(verify(url,expected_size)==(digest,expected_size),"CLOUDINARY_READBACK_SHA_MISMATCH")
    return url

def selftest():
    import tempfile
    video=b'\x00fake-MP4\x80\xff'
    digest=hashlib.sha256(video).hexdigest()
    pid=public_id("EP99",digest,len(video))
    url=f"{CDN}/v42/{pid}.mp4"
    asset=dict(public_id=pid,secure_url=url,resource_type="video",type="upload",format="mp4",bytes=len(video))
    config=dict(MBL_CLOUDINARY_API_KEY="test-key",MBL_CLOUDINARY_API_SECRET="test-secret")
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"test.mp4";p.write_bytes(video)
        def exercise(*,existing=False,response=None,expected=None,withdrawn=False,source=digest,env=config,errors=None,mode="fixed",bad_config=False, wrong_folder=False):
            calls=[]
            uploaded=False
            def fixture(endpoint, auth, data=None, ctype=None, *, absent_ok=False):
                nonlocal uploaded
                if endpoint == f"{API}/config?settings=true":
                    calls.append("config")
                    return {"settings": {"folder_mode": mode}, **({"folder_mode":"dynamic"} if bad_config else {})}
                calls.append("upload" if data else "lookup")
                assert auth.startswith("Basic ")
                if data:
                    assert endpoint==f"{API}/video/upload" and video in data and ctype.startswith("multipart/form-data")
                    assert b'name="overwrite"\r\n\r\nfalse' in data
                    target = b'name="asset_folder"\r\n\r\nmotionblueprintlab'
                    auto_prefix = b'name="use_asset_folder_as_public_id_prefix"\r\n\r\nfalse'
                    assert (target in data) == (mode == "dynamic")
                    assert (auto_prefix in data) == (mode == "dynamic")
                    if errors:
                        raise ValueError(errors)
                    uploaded=True
                    return response or asset
                assert absent_ok == (not uploaded) and endpoint.endswith(urllib.parse.quote(pid,safe=""))
                if not (existing or uploaded):
                    return None
                received=response or asset
                if mode=="dynamic":
                    received=received|{"asset_folder": "" if wrong_folder else ASSET_FOLDER}
                return received
            try:
                assert stage(p,"EP99",source,len(video),config=env,api=fixture,
                             verify=lambda *_: ("bad",1) if withdrawn else (digest,len(video)))==url
            except ValueError as e:
                assert str(e)==expected, str(e)
            else:
                assert expected is None
            return calls
        assert exercise()==["config","lookup","upload","lookup"]
        assert exercise(existing=True)==["config","lookup"]
        assert exercise(existing=True,response=asset|{"secure_url":"https://wrong.example/incorrect.mp4"},
                        expected="UNEXPECTED_CLOUDINARY_DELIVERY_URL")==["config","lookup"]
        assert exercise(existing=True,withdrawn=True,expected="CLOUDINARY_READBACK_SHA_MISMATCH")==["config","lookup"]
        assert exercise(source="a"*64,expected="APPROVED_ARTIFACT_BYTES_MISMATCH")==[]
        assert exercise(env={},expected="DIRECT_CLOUDINARY_SECRETS_MISSING")==[]
        assert exercise(errors="UNKNOWN",expected="UNKNOWN")==["config","lookup","upload"]
        assert exercise(mode="dynamic")==["config","lookup","upload","lookup"]
        assert exercise(mode="dynamic",existing=True)==["config","lookup"]
        assert exercise(mode="dynamic",existing=True,wrong_folder=True,
                        expected="CLOUDINARY_ASSET_FOLDER_MISMATCH")==["config","lookup"]
        assert exercise(mode="dynamic",wrong_folder=True,
                        expected="CLOUDINARY_ASSET_FOLDER_MISMATCH")==["config","lookup","upload","lookup"]
        assert exercise(mode="unknown",expected="CLOUDINARY_FOLDER_MODE_UNVERIFIED")==["config"]
        assert exercise(bad_config=True,expected="CLOUDINARY_FOLDER_MODE_UNVERIFIED")==["config"]
    print("DIRECT_STAGING_SELFTEST_PASS 13 fixture cases; no credentials, upload or network")

if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--self-test"]:
        selftest()
    else:
        raise SystemExit("Only --self-test available outside the gated workflow")
