"""Read-only account probes for removing Make from Motion Blueprint Lab."""
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

FB_ID = "1440357612492904"
IG_ID = "17841422263657367"
YT_ID = "UCJuf-bWezi0rsRGY1fIrsTw"
CLOUD = "juhsntij"

class Blocked(ValueError):
    pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def graph_http_reason(url, failure):
    """Log only bounded numeric Graph diagnostics; never emit response strings."""
    reason = f"HTTP_{failure.code}"
    if urllib.parse.urlsplit(url).hostname != "graph.facebook.com":
        return reason
    try:
        raw = failure.read(8193)
        if len(raw) > 8192:
            return reason
        error = json.loads(raw).get("error", {})
        code = error.get("code")
        sub = error.get("error_subcode")
    except (OSError, ValueError, AttributeError, TypeError):
        return reason
    if type(code) is int and 0 < code <= 999999:
        reason += f"_GRAPH_{code}"
        if type(sub) is int and 0 < sub <= 999999:
            reason += f"_SUB_{sub}"
    return reason

def request(url, *, token=None, basic=None, json_body=None, form=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if basic:
        headers["Authorization"] = "Basic " + base64.b64encode(":".join(basic).encode()).decode()
    payload = None
    if json_body is not None:
        payload = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    if form is not None:
        payload = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    try:
        req = urllib.request.Request(url, data=payload, headers=headers)
        opener = urllib.request.build_opener(NoRedirect)
        with opener.open(req, timeout=20) as response:
            data = json.loads(response.read(1024 * 1024 + 1))
        require(isinstance(data, dict) and "error" not in data and not data.get("errors"), "PROVIDER_ERROR")
        return data
    except urllib.error.HTTPError as e:
        raise Blocked(graph_http_reason(url, e)) from None
    except (OSError, UnicodeError, ValueError) as e:
        if isinstance(e, Blocked):
            raise
        raise Blocked("INVALID_OR_UNAVAILABLE_API_RESPONSE") from None

def require(ok, reason):
    if not ok:
        raise Blocked(reason)

def env(config, *keys):
    missing = [k for k in keys if not config.get(k, "").strip()]
    require(not missing, "MISSING_" + ",".join(missing))
    return tuple(config[k].strip() for k in keys)

def cloudinary(config, call):
    key, secret = env(config, "MBL_CLOUDINARY_API_KEY", "MBL_CLOUDINARY_API_SECRET")
    r = call("https://api.cloudinary.com/v1_1/" + CLOUD + "/ping", basic=(key,secret))
    require(r.get("status") == "ok", "CLOUD_NOT_VERIFIED")

def cloudinary_folder_mode(result):
    if not isinstance(result, dict):
        return None
    settings = result.get("settings")
    modes = [result.get("folder_mode")]
    if isinstance(settings, dict):
        modes.append(settings.get("folder_mode"))
    observed = {value for value in modes if isinstance(value, str)}
    if (not any(value is not None and not isinstance(value, str) for value in modes)
            and observed in ({"dynamic"}, {"fixed"})):
        return observed.pop()
    return None

def cloudinary_folder_probe(config, call):
    key, secret = env(config, "MBL_CLOUDINARY_API_KEY", "MBL_CLOUDINARY_API_SECRET")
    result = call(f"https://api.cloudinary.com/v1_1/{CLOUD}/config?settings=true", basic=(key, secret))
    mode = cloudinary_folder_mode(result)
    require(mode is not None, "FOLDER_MODE_UNVERIFIED")
    return mode

def youtube(config, call):
    client, secret, refresh = env(config, "MBL_YOUTUBE_CLIENT_ID", "MBL_YOUTUBE_CLIENT_SECRET", "MBL_YOUTUBE_REFRESH_TOKEN")
    r = call("https://oauth2.googleapis.com/token", form={"client_id":client,"client_secret":secret,
             "refresh_token":refresh,"grant_type":"refresh_token"})
    token = r.get("access_token")
    require(isinstance(token, str) and token, "NO_ACCESS_TOKEN")
    r = call("https://www.googleapis.com/youtube/v3/channels?part=id&mine=true", token=token)
    require([i.get("id") for i in r.get("items", [])] == [YT_ID], "WRONG_OR_AMBIGUOUS_YOUTUBE_CHANNEL")

def meta(config, call):
    (token,) = env(config, "MBL_META_PAGE_ACCESS_TOKEN")
    # A page token must identify the exact Page and its linked professional IG account.
    r = call("https://graph.facebook.com/v27.0/me?fields=id,instagram_business_account", token=token)
    require(r.get("id") == FB_ID, "WRONG_FACEBOOK_PAGE")
    require((r.get("instagram_business_account") or {}).get("id") == IG_ID, "WRONG_OR_UNLINKED_INSTAGRAM_ACCOUNT")
    r = call("https://graph.facebook.com/v27.0/"+IG_ID+"?fields=id,username", token=token)
    require(r.get("id") == IG_ID and str(r.get("username","")).lower() == "motionblueprintlab", "WRONG_INSTAGRAM_PROFILE")

def buffer(config, call):
    key, org, cid = env(config,"MBL_BUFFER_API_KEY","MBL_BUFFER_ORGANIZATION_ID","MBL_BUFFER_TIKTOK_CHANNEL_ID")
    r = call("https://api.buffer.com", token=key, json_body={
        "query":"query Channels($org: OrganizationId!) { channels(input:{organizationId:$org}) { id name service isLocked isDisconnected } }",
        "variables":{"org":org}})
    rr = [c for c in (r.get("data") or {}).get("channels",[]) if c.get("id") == cid]
    require(len(rr) == 1 and str(rr[0].get("service","")).lower() == "tiktok" and
            rr[0].get("isLocked") is False and rr[0].get("isDisconnected") is False and str(rr[0].get("name","")).lower().lstrip("@") == "motionblueprintlab", "WRONG_OR_UNVERIFIED_BUFFER_CHANNEL")

PROBES = (cloudinary, youtube, meta, buffer)

def results(config, call):
    for probe in PROBES:
        try:
            probe(config,call)
        except Blocked as e:
            yield probe.__name__,str(e)
        except (AttributeError, KeyError, TypeError):
            yield probe.__name__,"INVALID_PROVIDER_RESPONSE"
        else:
            yield probe.__name__,"READ_IDENTITY_VERIFIED_NOT_PUBLISH_PERMISSION"

def selftest():
    cfg = dict.fromkeys(["MBL_CLOUDINARY_API_KEY","MBL_CLOUDINARY_API_SECRET","MBL_YOUTUBE_CLIENT_ID",
        "MBL_YOUTUBE_CLIENT_SECRET","MBL_YOUTUBE_REFRESH_TOKEN","MBL_META_PAGE_ACCESS_TOKEN",
        "MBL_BUFFER_API_KEY","MBL_BUFFER_ORGANIZATION_ID","MBL_BUFFER_TIKTOK_CHANNEL_ID"], "fixture")
    responses = {
        "https://api.cloudinary.com/v1_1/"+CLOUD+"/ping":{"status":"ok"},
        "https://oauth2.googleapis.com/token":{"access_token":"fixture"},
        "https://www.googleapis.com/youtube/v3/channels?part=id&mine=true":{"items":[{"id":YT_ID}]},
        "https://graph.facebook.com/v27.0/me?fields=id,instagram_business_account":{
            "id":FB_ID,"instagram_business_account":{"id":IG_ID}},
        "https://graph.facebook.com/v27.0/"+IG_ID+"?fields=id,username":{"id":IG_ID,"username":"motionblueprintlab"},
        "https://api.buffer.com":{"data":{"channels":[{"id":"fixture","service":"tiktok","name":"@motionblueprintlab","isLocked":False,"isDisconnected":False}]}},
    }
    def fixture(url, **kw):
        if "json_body" in kw:
            assert kw["json_body"]["query"].startswith("query") and "mutation" not in kw["json_body"]["query"]
        if "form" in kw:
            assert kw["form"]["grant_type"] == "refresh_token"
        return responses[url]
    assert all(s.startswith("READ_IDENTITY") for _,s in results(cfg,fixture))
    assert len(list(results({},lambda *a,**kw: (_ for _ in ()).throw(AssertionError("network with missing secrets"))))) == 4
    for url, bad, expected in [
        ("https://api.cloudinary.com/v1_1/"+CLOUD+"/ping",{"status":"denied"},"CLOUD_NOT_VERIFIED"),
        ("https://www.googleapis.com/youtube/v3/channels?part=id&mine=true",{"items":[{"id":"wrong"}]},"WRONG_OR_AMBIGUOUS_YOUTUBE_CHANNEL"),
        ("https://graph.facebook.com/v27.0/me?fields=id,instagram_business_account",{"id":"wrong"},"WRONG_FACEBOOK_PAGE"),
        ("https://graph.facebook.com/v27.0/me?fields=id,instagram_business_account",{"id":FB_ID},"WRONG_OR_UNLINKED_INSTAGRAM_ACCOUNT"),
        ("https://api.buffer.com",{"data":{"channels":[{"id":"fixture","service":"tiktok","name":"wrong"}]}},"WRONG_OR_UNVERIFIED_BUFFER_CHANNEL")]:
        saved=responses[url]; responses[url]=bad
        assert expected in dict(results(cfg,fixture)).values()
        responses[url]=saved
    for response, expected in [
        ({"settings": {"folder_mode": "dynamic"}}, "dynamic"),
        ({"folder_mode": "fixed"}, "fixed"),
        ({"folder_mode": "dynamic", "settings": {"folder_mode": "fixed"}}, None),
        ({"folder_mode": ["dynamic"]}, None),
        ({}, None),
    ]:
        def config_reply(url, **kwargs):
            assert url == f"https://api.cloudinary.com/v1_1/{CLOUD}/config?settings=true"
            assert kwargs == {"basic": ("fixture", "fixture")}
            return response
        try:
            assert cloudinary_folder_probe(cfg, config_reply)==expected and expected is not None
        except Blocked as e:
            assert expected is None and str(e)=="FOLDER_MODE_UNVERIFIED"
    import io
    def http(payload):
        return urllib.error.HTTPError("https://example.invalid/", 401, "", {}, io.BytesIO(payload))
    assert graph_http_reason("https://graph.facebook.com/v27.0/me",
        http(b'{"error":{"code":190,"error_subcode":463,"message":"NOT_FOR_LOGS"}}')) == "HTTP_401_GRAPH_190_SUB_463"
    assert graph_http_reason("https://graph.facebook.com/v27.0/me",
        http(b'{"error":{"code":"TOKEN","error_subcode":true}}')) == "HTTP_401"
    assert graph_http_reason("https://api.buffer.com/",
        http(b'{"error":{"code":190,"error_subcode":463}}')) == "HTTP_401"
    assert graph_http_reason("https://graph.facebook.com/v27.0/me",http(b"malformed")) == "HTTP_401"
    assert graph_http_reason("https://graph.facebook.com/v27.0/me",http(b" " * 8193)) == "HTTP_401"
    print("Preflight self-tests passed; no actual requests, uploads, posts or secrets.")

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        selftest()
    elif sys.argv[1:] == ["--read-only"]:
        states = dict(results(os.environ, request))
        for provider, state in states.items():
            print(provider,state)
        mode_verified = False
        if states.get("cloudinary","").startswith("READ_IDENTITY"):
            try:
                mode = cloudinary_folder_probe(os.environ, request)
            except Blocked as e:
                print("cloudinary_folder", str(e), "NO_UPLOAD_PERMISSION_PROOF")
            else:
                print("cloudinary_folder", mode.upper(), "NO_UPLOAD_PERMISSION_PROOF")
                mode_verified = True
        sys.exit(int(not mode_verified or any(not x.startswith("READ_IDENTITY") for x in states.values())))
    else:
        raise SystemExit("Choose --self-test or --read-only")
