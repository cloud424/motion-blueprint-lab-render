#!/usr/bin/env python3
"""Motion Blueprint Lab native Facebook Reel upload and recovery primitives.

The caller must provide a durable, per-source-key compare-and-swap journal.
The adapter never treats accepted requests as publicly verified, and never
automatically replays an ambiguous START, upload, or FINISH.
"""
import hashlib
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

PAGE = "1440357612492904"
GRAPH = "https://graph.facebook.com/v27.0"
VIDEO_ID = re.compile(r"[0-9]{10,24}\Z")
SOURCE_KEY = re.compile(r"motionblueprintlab:(EP[0-9]{2,4}):[a-z0-9_-]+\Z")
HEX = re.compile(r"[0-9a-f]{64}\Z")


class Blocked(RuntimeError):
    pass


class ApiError(Blocked):
    def __init__(self, status, code=None, subcode=None):
        super().__init__(f"META_HTTP_{status}_CODE_{code}_SUBCODE_{subcode}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def require(ok, reason):
    if not ok:
        raise Blocked(reason)


def check_media(media, source_key, sha256):
    match = SOURCE_KEY.fullmatch(source_key)
    require(match and HEX.fullmatch(sha256) and hashlib.sha256(media).hexdigest() == sha256, "MEDIA_BINDING")
    return match[1]


def identity(api):
    require(str(api.graph("GET", "me?fields=id").get("id")) == PAGE, "WRONG_PAGE_TOKEN")


def publication_evidence(video_id, page_id, reel_list):
    require(VIDEO_ID.fullmatch(video_id) and page_id == PAGE, "WRONG_REEL_SCOPE")
    require(isinstance(reel_list.get("data"), list), "UNAVAILABLE_PUBLIC_LIST")
    paths = {r.get("permalink_url") for r in reel_list["data"] if str(r.get("id")) == video_id}
    if not paths:
        return None
    path = f"/reel/{video_id}/"
    require(paths in ({path}, {path[:-1]}), "PERMALINK_MISMATCH")
    return {"page_id": PAGE, "video_id": video_id, "permalink": "https://www.facebook.com" + path,
            "visibility": "verified_page_reel_list"}


def start_info(response):
    video = str(response.get("video_id", ""))
    require(VIDEO_ID.fullmatch(video), "MISSING_START_ID")
    url = response.get("upload_url", "")
    parts = urlsplit(url)
    require(parts.scheme == "https" and parts.netloc == "rupload.facebook.com"
            and parts.path == f"/video-upload/v27.0/{video}" and not parts.fragment,
            "UNEXPECTED_UPLOAD_URL")
    return video, url


def finish_payload(video_id, title, description, ai_generated):
    require(VIDEO_ID.fullmatch(video_id) and re.match(r"^EP[0-9]{2,4}\b", title)
            and bool(description.strip()) and type(ai_generated) is bool, "INVALID_FINISH_INPUT")
    return {"video_id": video_id, "upload_phase": "finish", "video_state": "PUBLISHED",
            "title": title, "description": description,
            "is_ai_generated": str(ai_generated).lower()}


def advance(api, journal, media, source_key, sha256, title, description, ai_generated):
    """Single safe phase or read-only reconciliation. A CAS conflict must abort.

    journal.read() returns the current dictionary or None. journal.cas(old,new)
    must atomically persist and compare the entire old object before returning.
    A lost response leaves the pre-call intent persisted, not a replayable phase.
    This primitive requires an independently verified release gate upstream.
    """
    episode = check_media(media, source_key, sha256)
    require(title.startswith(episode + " | "), "TITLE_BINDING")
    require(bool(description.strip()) and type(ai_generated) is bool, "MISSING_CREDITS_OR_AI_FLAG")
    identity(api)
    old = journal.read()
    current = {} if old is None else old
    meta = {"source_key": source_key, "sha256": sha256, "page_id": PAGE,
            "bytes": len(media), "copy_sha256": hashlib.sha256(json.dumps(
                [title, description, ai_generated], ensure_ascii=False).encode()).hexdigest()}
    if old is not None:
        require(all(current.get(key) == value for key, value in meta.items()), "STATE_BINDING_MISMATCH")

    def put(prior, **changes):
        rec = {**(prior or {}), **meta, **changes}
        journal.cas(prior, rec)
        return rec

    phase = current.get("phase")
    rows = api.graph("GET", f"{PAGE}/video_reels?fields=id,description,permalink_url&limit=25")
    require(isinstance(rows.get("data"), list), "UNAVAILABLE_PUBLIC_LIST")
    vid = current.get("video_id")
    if vid:
        proof = publication_evidence(vid, PAGE, rows)
        if proof:
            return put(old, phase="listed_public", proof=proof)
    if phase == "listed_public":
        raise Blocked("PUBLIC_RECHECK_INCONCLUSIVE")
    # Do not infer absence from a malformed list, a failed fetch, or an
    # accepted attempt. Visible episode matches halt all mutation.
    for row in rows["data"]:
        copy = row.get("description")
        if isinstance(copy, str) and re.match(rf"^\s*{episode}\b", copy, re.I):
            raise Blocked("EPISODE_ALREADY_LISTED")
    if phase is None:
        # An upstream owner/queue gate must prove initial native dedup and acquire
        # the per-platform claim; a capped list alone is not global absence.
        require(journal.initial_claim_verified(), "INITIAL_NATIVE_CLAIM_REQUIRED")
        intent = put(old, phase="start_intent")
        vid, url = start_info(api.graph("POST", f"{PAGE}/video_reels", {"upload_phase": "start"}))
        return put(intent, phase="started", video_id=vid, upload_url=url)
    if phase == "started":
        vid, url = start_info({"video_id": vid, "upload_url": current.get("upload_url")})
        intent = put(old, phase="upload_intent")
        require(api.upload(url, media).get("success") is True, "UPLOAD_NOT_ACKNOWLEDGED")
        return put(intent, phase="uploaded")
    if phase == "uploaded":
        info = api.graph("GET", f"{vid}?fields=id,status")
        status = info.get("status", {})
        require(str(info.get("id")) == vid and status.get("uploading_phase", {}).get("status") == "complete"
                and status.get("uploading_phase", {}).get("bytes_transferred") == len(media)
                and status.get("publishing_phase", {}).get("status") == "not_started", "UPLOAD_NOT_READY_FOR_FINISH")
        intent = put(old, phase="finish_intent")
        ack = api.graph("POST", f"{PAGE}/video_reels", finish_payload(vid, title, description, ai_generated))
        require(ack.get("success") is True and (ack.get("video_id") is None or str(ack["video_id"]) == vid),
                "FINISH_NEEDS_RECONCILIATION")
        return put(intent, phase="processing", post_id=ack.get("post_id"))
    require(phase in {"start_intent", "upload_intent", "finish_intent", "processing"}, "UNKNOWN_STATE")
    return current


class Meta:
    """Credential is supplied by the caller's secret store; never serialized."""
    def __init__(self, token):
        require(isinstance(token, str) and bool(re.fullmatch(r"[A-Za-z0-9_.-]{20,4096}", token)), "TOKEN_FORMAT")
        self._token = token
        self._opener = build_opener(NoRedirect())

    def _request(self, method, url, authorization, data=None, headers=None):
        values = {"Authorization": authorization, **(headers or {})}
        try:
            with self._opener.open(Request(url, method=method, data=data, headers=values), timeout=180) as res:
                value = json.load(res)
        except HTTPError as err:
            try:
                e = json.load(err).get("error", {})
            except (ValueError, AttributeError):
                e = {}
            raise ApiError(err.code, e.get("code"), e.get("error_subcode")) from None
        require(isinstance(value, dict) and "error" not in value, "META_BODY_NOT_SUCCESS")
        return value

    def graph(self, method, path, form=None):
        allowed = path == "me?fields=id" or path == f"{PAGE}/video_reels" or path == f"{PAGE}/video_reels?fields=id,description,permalink_url&limit=25" or bool(re.fullmatch(r"\d{10,24}\?fields=id,status", path))
        require(allowed and method in {"GET", "POST"}, "UNEXPECTED_GRAPH_PATH")
        return self._request(method, GRAPH + "/" + path, "Bearer " + self._token,
                             None if form is None else urlencode(form).encode("ascii"),
                             None if form is None else {"Content-Type": "application/x-www-form-urlencoded"})

    def upload(self, url, media):
        video = urlsplit(url).path.rsplit("/", 1)[-1]
        start_info({"video_id": video, "upload_url": url})
        return self._request("POST", url, "OAuth " + self._token, media,
                             {"Content-Type": "application/octet-stream", "offset": "0", "file_size": str(len(media))})
