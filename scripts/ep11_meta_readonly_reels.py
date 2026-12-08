"""Read-only Meta preflight for Motion Blueprint Lab EP11. Never uploads."""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

GRAPH = "https://graph.facebook.com/v27.0"
FB = "1440357612492904"
IG = "17841422263657367"
MARKER = re.compile(r"(?<![A-Z0-9])EP[\s_-]*0*11(?![A-Z0-9])|how people turned plant fibers into paper", re.I)
MAX_PAGES = 5

class ProbeError(Exception):
    pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def request_reader(token):
    opener = urllib.request.build_opener(NoRedirect())
    def get(edge, params):
        req = urllib.request.Request(GRAPH + edge + "?" + urllib.parse.urlencode(params),
                                     method="GET", headers={"Authorization": "Bearer " + token})
        try:
            with opener.open(req, timeout=18) as result:
                payload = json.loads(result.read(2_000_001))
        except urllib.error.HTTPError as error:
            try:
                code = json.loads(error.read(65536))["error"]["code"]
            except (ValueError, TypeError, KeyError, OSError):
                code = None
            suffix = f"_GRAPH_{code}" if type(code) is int and 0 <= code <= 10_000_000 else ""
            raise ProbeError(f"HTTP_{error.code}" + suffix) from None
        except (ValueError, OSError):
            raise ProbeError("READ_TRANSPORT_OR_RESPONSE_ERROR") from None
        if not isinstance(payload, dict) or "error" in payload:
            raise ProbeError("UNEXPECTED_PAYLOAD")
        return payload
    return get

def verify_identity(get):
    page = get("/me", {"fields": "id,instagram_business_account"})
    if page.get("id") != FB or page.get("instagram_business_account") != {"id": IG}:
        raise ProbeError("PAGE_OR_INSTAGRAM_LINK_MISMATCH")
    ig = get("/"+IG, {"fields":"id,username"})
    if ig.get("id") != IG or str(ig.get("username","")).lower() != "motionblueprintlab":
        raise ProbeError("INSTAGRAM_PROFILE_MISMATCH")

def scan(get, edge, fields, keys):
    params = {"fields": fields, "limit": 25}
    seen = set()
    count = 0
    for page in range(1, MAX_PAGES + 1):
        result = get(edge, params)
        rows = result.get("data")
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ProbeError("INVALID_FEED")
        count += len(rows)
        if any(MARKER.search(str(row.get(k) or "")) for row in rows for k in keys):
            return "EP11_CANDIDATE_REQUIRES_RECONCILIATION", count
        paging = result.get("paging") or {}
        if not isinstance(paging, dict):
            raise ProbeError("INVALID_PAGING")
        if not paging.get("next"):
            return "NO_EP11_MARKER_IN_VISIBLE_FEED_NOT_DEDUP_PROOF", count
        cursors = paging.get("cursors") or {}
        after = cursors.get("after") if isinstance(cursors,dict) else None
        if not isinstance(after, str) or re.fullmatch(r"[A-Za-z0-9_=-]{1,512}", after) is None or after in seen:
            return "INCOMPLETE_FEED_NOT_DEDUP_PROOF", count
        seen.add(after)
        params["after"] = after
    return "INCOMPLETE_FEED_NOT_DEDUP_PROOF", count

def run(get):
    verify_identity(get)
    print("META_IDENTITY_VERIFIED")
    edges = (("FACEBOOK", "/"+FB+"/video_reels", "id,title,description", ("title","description")),
             ("INSTAGRAM", "/"+IG+"/media", "id,caption", ("caption",)))
    success = True
    for label, edge, fields, keys in edges:
        try:
            status, rows = scan(get, edge, fields, keys)
            print(f"{label} {status} ROWS={rows}")
        except ProbeError as error:
            print(f"{label} READ_FAILED_{error}")
            success = False
    try:
        limit = get("/"+IG+"/content_publishing_limit", {"fields":"quota_usage"})
        rows = limit.get("data")
        if not isinstance(rows, list) or not rows or type(rows[0].get("quota_usage")) is not int:
            raise ProbeError("INVALID_QUOTA")
        print("INSTAGRAM_QUOTA_READ_OK_NOT_PUBLISH_PERMISSION")
    except (AttributeError, ProbeError):
        print("INSTAGRAM_QUOTA_READ_NOT_VERIFIED")
        success = False
    print("NO_UPLOAD_OR_PUBLISH_ATTEMPTED")
    return 0 if success else 1

def self_test():
    assert MARKER.search("EP011: Traditional paper")
    assert not MARKER.search("EP110")
    assert MARKER.search("How People Turned Plant Fibers Into Paper")
    calls = []
    def paged(edge, params):
        calls.append(dict(params))
        if "after" not in params:
            return {"data":[{"caption":"EP10"}],"paging":{"next":"https://ignore.invalid/?secret=do-not-use","cursors":{"after":"Z25y"}}}
        return {"data":[{"caption":"EP11"}]}
    assert scan(paged, "/fixed", "caption", ("caption",)) == ("EP11_CANDIDATE_REQUIRES_RECONCILIATION",2)
    assert calls[1]["after"] == "Z25y"
    assert scan(lambda e,p: {"data":[]}, "/x", "caption", ("caption",))[0].endswith("NOT_DEDUP_PROOF")
    assert scan(lambda e,p: {"data":[],"paging":{"next":"x"}}, "/x", "caption", ("caption",))[0].startswith("INCOMPLETE")
    assert scan(lambda e,p: {"data":[],"paging":{"next":"x","cursors":{"after":"z"}}}, "/x", "caption", ("caption",))[0].startswith("INCOMPLETE")
    try:
        verify_identity(lambda e,p: {"id":"1234"})
    except ProbeError:
        pass
    else:
        raise AssertionError("Wrong identity accepted")
    verify_identity(lambda e,p: {"id":FB,"instagram_business_account":{"id":IG}} if e=="/me" else {"id":IG,"username":"motionblueprintlab"})
    print("9 offline assertions passed")

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif sys.argv[1:] == ["--read-only"]:
        token = os.environ.get("MBL_META_PAGE_ACCESS_TOKEN","")
        if not token:
            print("META_SECRET_NOT_CONFIGURED")
            sys.exit(1)
        try:
            sys.exit(run(request_reader(token)))
        except ProbeError as error:
            print(f"META_READ_FAILED_{error}")
            sys.exit(1)
    else:
        sys.exit("Specify --self-test or --read-only")
