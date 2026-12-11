"""Owner-run desktop setup for Motion Blueprint Lab. Does not upload or publish."""
import argparse
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import re
import secrets
import shutil
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import webbrowser

REPO = "cloud424/motion-blueprint-lab-render"
CHANNEL = "UCJuf-bWezi0rsRGY1fIrsTw"
SCOPES = tuple("https://www.googleapis.com/auth/youtube." + suffix
               for suffix in ("readonly", "upload"))
REDIRECT = "http://127.0.0.1:8766/oauth"

class Stop(Exception):
    pass

def require(ok, reason):
    if not ok:
        raise Stop(reason)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def google(url, *, form=None, token=None):
    headers = {"Accept": "application/json"}
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with build_opener(NoRedirect).open(
            Request(url, data=None if form is None else urlencode(form).encode(), headers=headers),
            timeout=25,
        ) as response:
            result = json.loads(response.read(1024 * 1024 + 1))
    except HTTPError as exc:
        raise Stop("GOOGLE_HTTP_" + str(exc.code)) from None
    require(isinstance(result, dict) and "error" not in result, "GOOGLE_INVALID_RESPONSE")
    return result

def gh(*args, value=None):
    result = subprocess.run(
        [shutil.which("gh") or "gh", *args], input=value or "", encoding="utf-8",
        capture_output=True, timeout=40, check=False,
    )
    require(result.returncode == 0, "GITHUB_COMMAND_FAILED_" + args[0].upper())
    return result.stdout.strip()

def client_fields(data):
    require(isinstance(data, dict) and set(data) == {"installed"}, "USE_DESKTOP_OAUTH_JSON")
    c = data["installed"]
    require(isinstance(c, dict) and all(isinstance(c.get(k), str) and c[k]
                                       for k in ("client_id", "client_secret")),
            "DESKTOP_FIELDS_MISSING")
    require(re.fullmatch(r"[0-9]+-[A-Za-z0-9_-]+\.apps\.googleusercontent\.com", c["client_id"]),
            "UNEXPECTED_GOOGLE_CLIENT_ID")
    return c

def callback(path, host, state):
    p = urlsplit(path)
    if host != "127.0.0.1:8766" or p.scheme or p.netloc or p.path != "/oauth":
        return None
    q = parse_qs(p.query)
    if len(q.get("state", [])) != 1 or not secrets.compare_digest(q["state"][0], state):
        return None
    if "error" in q:
        return ("error", None)
    return ("code", q["code"][0]) if len(q.get("code", [])) == 1 else None

def authorize(c):
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    result = {}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            reply = callback(self.path, self.headers.get("Host"), state)
            self.send_response(200 if reply and reply[0] == "code" else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if reply:
                result["reply"] = reply
            self.wfile.write(("已收到 Google 回覆，請回到 PowerShell 查看結果。" if reply else "無效的授權回覆。").encode())
    query = urlencode({
        "client_id": c["client_id"], "redirect_uri": REDIRECT, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent select_account",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })
    with HTTPServer(("127.0.0.1", 8766), Handler) as h:
        h.timeout = 1
        print("在瀏覽器登入並選 Motion Blueprint Lab 頻道；不要選其他品牌。", flush=True)
        require(webbrowser.open("https://accounts.google.com/o/oauth2/v2/auth?" + query),
                "COULD_NOT_OPEN_BROWSER")
        until = time.monotonic() + 300
        while time.monotonic() < until and "reply" not in result:
            h.handle_request()
    require("reply" in result, "YOUTUBE_CONSENT_TIMEOUT")
    require(result["reply"][0] == "code", "GOOGLE_CONSENT_NOT_GRANTED")
    return google("https://oauth2.googleapis.com/token", form={
        "code": result["reply"][1], "client_id": c["client_id"], "client_secret": c["client_secret"],
        "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": REDIRECT,
    })

def validate_and_save(c, grant, call=google, runner=gh):
    for k in ("access_token", "refresh_token", "scope"):
        require(isinstance(grant.get(k), str) and grant[k], "TOKEN_FIELDS_MISSING")
    require(set(SCOPES).issubset(grant["scope"].split()), "YOUTUBE_SCOPES_NOT_GRANTED")
    form = dict(client_id=c["client_id"], client_secret=c["client_secret"],
                refresh_token=grant["refresh_token"], grant_type="refresh_token")
    refreshed = call("https://oauth2.googleapis.com/token", form=form)
    token = refreshed.get("access_token")
    require(isinstance(token, str) and token, "YOUTUBE_REFRESH_TEST_FAILED")
    mine = call("https://www.googleapis.com/youtube/v3/channels?part=id&mine=true", token=token)
    items = mine.get("items")
    require(isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict)
            and items[0].get("id") == CHANNEL, "WRONG_YOUTUBE_CHANNEL_NO_SECRETS_CHANGED")
    for name, value in (("MBL_YOUTUBE_CLIENT_ID", c["client_id"]),
                        ("MBL_YOUTUBE_CLIENT_SECRET", c["client_secret"]),
                        ("MBL_YOUTUBE_REFRESH_TOKEN", grant["refresh_token"])):
        runner("secret", "set", name, "--repo", REPO, value=value)

def selftest():
    c = client_fields({"installed":{"client_id":"752232551608-fixture.apps.googleusercontent.com","client_secret":"fake"}})
    writes = []
    def local(*args, value):
        assert value not in args
        writes.append(args[2])
    def api(url, **kwargs):
        if url.endswith("/token"):
            assert kwargs["form"]["grant_type"] == "refresh_token"
            return {"access_token": "fake"}
        assert kwargs["token"] == "fake"
        return {"items": [{"id": CHANNEL}]}
    grant = {"access_token": "fake", "refresh_token": "fake", "scope": " ".join(SCOPES)}
    validate_and_save(c, grant, api, local)
    assert len(writes) == 3 and writes[-1] == "MBL_YOUTUBE_REFRESH_TOKEN"
    writes.clear()
    for candidate, transport in (
        (dict(grant, scope=SCOPES[0]), api),
        (grant, lambda url, **kw: api(url, **kw) if url.endswith("/token") else {"items":[{"id":"wrong"}]}),
        (grant, lambda url, **kw: {})):
        try:
            validate_and_save(c, candidate, transport, local)
        except Stop:
            assert not writes
        else:
            raise AssertionError("unsafe authorization accepted")
    for host, path in (("evil.test", "/oauth?state=test&code=abc"), ("127.0.0.1:8766", "/oauth?state=wrong&code=abc"),
                       ("127.0.0.1:8766", "/oauth?state=test&code=a&code=b")):
        assert callback(path, host, "test") is None
    assert callback("/oauth?state=test&code=abc", "127.0.0.1:8766", "test") == ("code", "abc")
    print("YOUTUBE_SETUP_SELF_TEST_PASS")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("desktop_json", nargs="?")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        selftest()
        return
    require(a.desktop_json, "DESKTOP_OAUTH_JSON_PATH_REQUIRED")
    require(shutil.which("gh"), "GITHUB_CLI_REQUIRED")
    require(gh("api", "repos/" + REPO, "--jq", ".permissions.admin") == "true", "REPO_ADMIN_REQUIRED")
    with open(a.desktop_json, encoding="utf-8-sig") as handle:
        c = client_fields(json.load(handle))
    validate_and_save(c, authorize(c))
    print("YOUTUBE_AUTH_SAVED. No files uploaded or published.", flush=True)
    gh("workflow", "run", "direct_service_preflight.yml", "--repo", REPO, "--ref", "main")
    print("YOUTUBE_PREFLIGHT_DISPATCHED")

if __name__ == "__main__":
    try:
        main()
    except Stop as exc:
        sys.exit("STOPPED: " + str(exc))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit("STOPPED: " + type(exc).__name__)
