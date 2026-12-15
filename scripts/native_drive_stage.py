#!/usr/bin/env python3
"""Private, exact-binary staging for Motion Blueprint Lab. Never share or hard-delete."""
import argparse
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from cleanup_published_artifacts import verified_receipt

PROFILE = "motion-blueprint-lab-stage-v1"
FOLDER_NAME = "Motion Blueprint Lab｜發布暫存"
ACCOUNT = "liton.yan.640424@gmail.com"
API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3"
FIELDS = "id,name,parents,mimeType,size,sha256Checksum,trashed,appProperties,shared"
ID = re.compile(r"[A-Za-z0-9_-]{12,160}")
EP = re.compile(r"EP[0-9]{2,}")
SHA = re.compile(r"[0-9a-f]{64}")


def check(ok, message):
    if not ok:
        raise ValueError(message)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http(url, method, data, headers):
    req = urllib.request.Request(url, method=method, data=data, headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=180) as resp:
            return resp.headers, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        # URLs/response bodies can contain session tokens. Report status only.
        raise ValueError(f"DRIVE_HTTP_{exc.code}") from None
    except (OSError, ValueError):
        raise ValueError("DRIVE_RESPONSE_UNAVAILABLE") from None


def binary_sha256(file_id, headers, expected_size, *, sink=None):
    check(isinstance(file_id, str) and ID.fullmatch(file_id), "DRIVE_INVALID_FILE_ID")
    req = urllib.request.Request(API + "/files/" + file_id + "?alt=media",
                                 headers=headers, method="GET")
    count = 0
    sha = hashlib.sha256()
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=180) as resp:
            while True:
                data = resp.read(min(1024 * 1024, expected_size - count + 1))
                if not data:
                    break
                count += len(data)
                check(count <= expected_size, "DRIVE_BINARY_SIZE_MISMATCH")
                sha.update(data)
                if sink is not None:
                    sink.write(data)
    except urllib.error.HTTPError as exc:
        raise ValueError(f"DRIVE_BINARY_HTTP_{exc.code}") from None
    except OSError:
        raise ValueError("DRIVE_BINARY_READ_UNAVAILABLE") from None
    check(count == expected_size, "DRIVE_BINARY_SIZE_MISMATCH")
    return sha.hexdigest()


class Drive:
    def __init__(self, folder, request=http, env=None, binary_reader=binary_sha256, *, folder_name=FOLDER_NAME):
        env = os.environ if env is None else env
        check(ID.fullmatch(folder or ""), "DRIVE_STAGE_FOLDER_MISSING_OR_INVALID")
        keys = ("MBL_DRIVE_CLIENT_ID", "MBL_DRIVE_CLIENT_SECRET", "MBL_DRIVE_REFRESH_TOKEN")
        check(all(env.get(k) for k in keys), "DRIVE_STAGE_OAUTH_MISSING")
        self.folder, self.request, self.binary_reader = folder, request, binary_reader
        form = dict(zip(("client_id", "client_secret", "refresh_token"), (env[k] for k in keys)))
        form["grant_type"] = "refresh_token"
        _, result = request("https://oauth2.googleapis.com/token", "POST",
                            urllib.parse.urlencode(form).encode(),
                            {"Content-Type": "application/x-www-form-urlencoded"})
        token = result.get("access_token")
        check(isinstance(token, str) and token and not any(c.isspace() for c in token), "DRIVE_TOKEN_MISSING")
        self.headers = {"Authorization": "Bearer " + token}
        _, account = self.call("/about", query={"fields":"user(emailAddress)"})
        check(account.get("user", {}).get("emailAddress", "").lower() == ACCOUNT, "DRIVE_ACCOUNT_MISMATCH")
        _, target = self.call("/files/" + folder, query={
            "fields":"id,name,mimeType,trashed,shared,ownedByMe,capabilities(canAddChildren)"})
        check(target.get("id") == folder and target.get("name") == folder_name
              and target.get("mimeType") == "application/vnd.google-apps.folder"
              and target.get("trashed") is False and target.get("shared") is False
              and target.get("ownedByMe") is True
              and target.get("capabilities", {}).get("canAddChildren") is True, "DRIVE_FOLDER_NOT_PRIVATE_WRITABLE")

    def call(self, path, method="GET", query=None, obj=None, host=API, headers=None):
        h = self.headers | (headers or {})
        data = None if obj is None else json.dumps(obj).encode()
        if data is not None:
            h["Content-Type"] = "application/json; charset=UTF-8"
        uri = host + path + ("?" + urllib.parse.urlencode(query) if query else "")
        return self.request(uri, method, data, h)

    def read(self, file_id):
        check(isinstance(file_id, str) and ID.fullmatch(file_id), "DRIVE_INVALID_FILE_ID")
        return self.call("/files/" + file_id, query={"fields":FIELDS})[1]

    def find(self, name):
        _, result = self.call("/files", query={
            "q": f"'{self.folder}' in parents and trashed = false and name = '{name}'",
            "fields":"nextPageToken,files(id)", "spaces":"drive", "pageSize":100})
        check(not result.get("nextPageToken") and isinstance(result.get("files"), list)
              and len(result["files"]) <= 1, "DRIVE_STAGE_NAME_AMBIGUOUS")
        return result["files"][0]["id"] if result["files"] else None

    def stage(self, path, ep, digest, size):
        name, props = identity(ep, digest)
        check(type(size) is int and 0 < size <= 256 * 1024 * 1024, "DRIVE_INVALID_APPROVED_SIZE")
        path = Path(path)
        check(path.is_file() and path.stat().st_size == size, "DRIVE_LOCAL_SIZE_MISMATCH")
        data = path.read_bytes()
        check(len(data) == size and hashlib.sha256(data).hexdigest() == digest, "DRIVE_LOCAL_HASH_MISMATCH")
        file_id = self.find(name)
        if file_id is None:
            meta = {"name":name, "mimeType":"video/mp4", "parents":[self.folder], "appProperties":props}
            response, _ = self.call("/files", "POST", {"uploadType":"resumable","fields":"id"}, meta,
                                    UPLOAD, {"X-Upload-Content-Type":"video/mp4",
                                             "X-Upload-Content-Length":str(size)})
            location = response.get("Location") or response.get("location")
            u = urllib.parse.urlsplit(location or "")
            check(u.scheme == "https" and u.netloc == "www.googleapis.com"
                  and u.path == "/upload/drive/v3/files" and not u.fragment
                  and bool(urllib.parse.parse_qs(u.query).get("upload_id")), "DRIVE_UPLOAD_SESSION_INVALID")
            # Do not retry an ambiguous PUT. Next serialized run reconciles by name.
            _, created = self.request(location, "PUT", data,
                                      self.headers | {"Content-Type":"video/mp4","Content-Length":str(size)})
            file_id = created.get("id")
        verify(self.read(file_id), file_id, self.folder, ep, digest, size, False)
        check(self.binary_reader(file_id, self.headers, size) == digest, "DRIVE_BINARY_HASH_MISMATCH")
        verify(self.read(file_id), file_id, self.folder, ep, digest, size, False)
        return {"schema":PROFILE,"episode":ep,"source_sha256":digest,"bytes":size,
                "stage_state":"private_exact_verified"}

    def trash(self, stage, receipt):
        ep, digest, size = cleanup_match(stage, receipt)
        fid = self.find(identity(ep, digest)[0])
        if fid is None:
            return False
        current = self.read(fid)
        verify(current, fid, self.folder, ep, digest, size, current.get("trashed") is True)
        if current["trashed"] is False:
            self.call("/files/" + fid, "PATCH", {"fields":"id,trashed"}, {"trashed":True})
            verify(self.read(fid), fid, self.folder, ep, digest, size, True)
        return True


def identity(ep, digest):
    check(isinstance(ep, str) and EP.fullmatch(ep) and isinstance(digest, str)
          and SHA.fullmatch(digest), "DRIVE_INVALID_EPISODE_OR_SHA")
    return f"{ep}_R3_{digest[:20]}_PUBLISH.mp4", {
        "mblProfile":PROFILE, "mblEpisode":ep, "mblSHA256":digest}


def verify(record, fid, folder, ep, digest, size, trashed):
    name, props = identity(ep, digest)
    check(record.get("id") == fid and record.get("name") == name
          and record.get("parents") == [folder] and record.get("mimeType") == "video/mp4"
          and record.get("sha256Checksum") == digest and record.get("size") == str(size)
          and record.get("appProperties") == props and record.get("shared") is False
          and record.get("trashed") is trashed, "DRIVE_STAGE_READBACK_MISMATCH")


def cleanup_match(stage, receipt):
    ep, digest, size = (stage.get(k) for k in ("episode","source_sha256","bytes"))
    identity(ep, digest)
    check(stage.get("schema") == PROFILE and stage.get("stage_state") == "private_exact_verified"
          and type(size) is int and size > 0,
          "DRIVE_CLEANUP_INVALID_STAGE")
    ok, _ = verified_receipt(receipt)
    check(ok and receipt.get("episode") == ep and receipt.get("source_sha256") == digest
          and str(receipt.get("source_key","")).startswith("motionblueprintlab:" + ep + ":"),
          "DRIVE_CLEANUP_NO_EXACT_FOUR_SITE_RECEIPT")
    p = receipt["platforms"]
    check(p["youtube"].get("channel_id") == "UCJuf-bWezi0rsRGY1fIrsTw"
          and str(p["facebook"].get("page_id")) == "1440357612492904"
          and str(p["instagram"].get("account_id")) == "17841422263657367"
          and p["tiktok"].get("author") == "motionblueprintlab"
          and p["tiktok"].get("private") is False, "DRIVE_CLEANUP_WRONG_PLATFORM_ACCOUNT")
    return ep, digest, size


def save_stage(ep, record):
    p = Path("episodes") / f"{ep}_Drive_Staging.json"
    payload = json.dumps(record,sort_keys=True,indent=2) + "\n"
    if not p.exists() or p.read_text() != payload:
        p.write_text(payload)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("probe","cleanup"))
    args = parser.parse_args()
    if args.action == "probe":
        Drive(os.environ.get("MBL_DRIVE_STAGE_FOLDER_ID"))
        print("DRIVE_STAGE_AUTH_AND_PRIVATE_FOLDER_VERIFIED")
        return
    matches = []
    for path in sorted(Path("episodes").glob("EP*_Drive_Staging.json")):
        ep = path.name.split("_")[0]
        if not EP.fullmatch(ep):
            continue
        proof = Path("published") / f"{ep}.json"
        if not proof.is_file():
            continue
        stage, receipt = (json.loads(p.read_text()) for p in (path,proof))
        if stage.get("episode") != ep or receipt.get("episode") != ep:
            continue
        try:
            cleanup_match(stage, receipt)
        except ValueError as error:
            print(ep, "DRIVE_CLEANUP_RETAINED", error)
            continue
        matches.append((stage,receipt))
    if not matches:
        print("DRIVE_CLEANUP_NO_ELIGIBLE_MEDIA")
        return
    drive = Drive(os.environ.get("MBL_DRIVE_STAGE_FOLDER_ID"))
    for stage, receipt in matches:
        done = drive.trash(stage, receipt)
        print(stage["episode"], "DRIVE_TEMP_MEDIA_TRASHED_VERIFIED" if done else "DRIVE_TEMP_MEDIA_NOT_FOUND_NO_CHANGE")


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        raise SystemExit(str(error)) from None
