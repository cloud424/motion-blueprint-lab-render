from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlsplit

from native_drive_stage import Drive, PROFILE, FOLDER_NAME, ACCOUNT, identity, cleanup_match

FOLDER = "fixturefolder123456"
FID = "fixturevideo1234567"
DATA = b"test-only"
DIGEST = hashlib.sha256(DATA).hexdigest()
SIZE = len(DATA)
SECRETS = dict.fromkeys(("MBL_DRIVE_CLIENT_ID","MBL_DRIVE_CLIENT_SECRET","MBL_DRIVE_REFRESH_TOKEN"), "fixture")
EP = "EP10"


class API:
    def __init__(self, existing=False):
        self.account = ACCOUNT
        self.shared = False
        self.file = None
        self.writes = []
        self.two = False
        self.bad_session = False
        if existing:
            self.make_video()

    def make_video(self):
        name, props = identity(EP,DIGEST)
        self.file = dict(id=FID,name=name,appProperties=props,parents=[FOLDER],mimeType="video/mp4",
                         sha256Checksum=DIGEST,size=str(SIZE),shared=False,trashed=False)

    def __call__(self,url,method,data,headers):
        u = urlsplit(url)
        if u.netloc == "oauth2.googleapis.com":
            return {}, {"access_token":"fixture-token"}
        if u.path.endswith("/about"):
            return {}, {"user":{"emailAddress":self.account}}
        if u.path.endswith("/"+FOLDER):
            return {}, {"id":FOLDER,"name":FOLDER_NAME,"mimeType":"application/vnd.google-apps.folder",
                        "trashed":False,"ownedByMe":True,"shared":self.shared,"capabilities":{"canAddChildren":True}}
        if u.path.endswith("/"+FID):
            if method == "PATCH":
                self.writes.append(method)
                assert json.loads(data) == {"trashed":True}
                self.file["trashed"] = True
            return {}, dict(self.file)
        if method == "POST":
            self.writes.append(method)
            assert json.loads(data)["parents"] == [FOLDER]
            host = "example.com" if self.bad_session else "www.googleapis.com"
            return {"Location":"https://"+host+"/upload/drive/v3/files?upload_id=fixture"}, {}
        if method == "PUT":
            assert data == DATA
            self.writes.append(method)
            self.make_video()
            return {}, {"id":FID}
        assert method == "GET"
        records = [{"id":FID}] if self.file and not self.file["trashed"] else []
        return {}, {"files":records*2 if self.two else records}


class StageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"example.mp4"
        self.path.write_bytes(DATA)
        self.receipt = json.loads((Path(__file__).resolve().parents[1]/"published"/"EP10.json").read_text())
        self.receipt["source_sha256"] = DIGEST
        self.stage = {"schema":PROFILE,"episode":EP,"source_sha256":DIGEST,"bytes":SIZE,
                      "stage_state":"private_exact_verified"}

    def drive(self, api):
        return Drive(FOLDER,api,SECRETS,lambda fid, headers, size: hashlib.sha256(DATA).hexdigest())

    def test_new_then_exact_retry(self):
        api = API()
        d = self.drive(api)
        for _ in range(2):
            self.assertEqual(d.stage(self.path,EP,DIGEST,SIZE), self.stage)
        self.assertEqual(api.writes,["POST","PUT"])

    def test_authenticated_binary_checked_even_if_metadata_is_correct(self):
        api = API(True)
        calls = []
        def wrong(fid, headers, size):
            calls.append((fid, headers.get("Authorization"), size))
            return "0"*64
        with self.assertRaisesRegex(ValueError, "BINARY_HASH_MISMATCH"):
            Drive(FOLDER,api,SECRETS,wrong).stage(self.path,EP,DIGEST,SIZE)
        self.assertEqual(calls, [(FID,"Bearer fixture-token",SIZE)])
        self.assertEqual(api.writes, [])

    def test_wrong_account_or_shared_folder(self):
        for account, shared in [("other@example.org",False),(ACCOUNT,True)]:
            api = API(); api.account, api.shared = account, shared
            with self.assertRaises(ValueError):
                self.drive(api)
            self.assertEqual(api.writes,[])

    def test_missing_credentials(self):
        api = API()
        with self.assertRaisesRegex(ValueError,"OAUTH_MISSING"):
            Drive(FOLDER,api,{})
        self.assertEqual(api.writes,[])

    def test_bad_upload_session_not_followed(self):
        api = API(); api.bad_session = True
        with self.assertRaisesRegex(ValueError,"SESSION_INVALID"):
            self.drive(api).stage(self.path,EP,DIGEST,SIZE)
        self.assertEqual(api.writes,["POST"])

    def test_local_bytes_must_match(self):
        api = API()
        with self.assertRaisesRegex(ValueError,"LOCAL_HASH_MISMATCH"):
            self.drive(api).stage(self.path,EP,"0"*64,SIZE)
        self.assertEqual(api.writes,[])

    def test_duplicate_and_corrupt_existing_do_not_overwrite(self):
        for key,value in [("sha256Checksum","0"*64),("shared",True),("parents",["wrong"]),("appProperties",{})]:
            api = API(True); api.file[key] = value
            with self.assertRaisesRegex(ValueError,"READBACK_MISMATCH"):
                self.drive(api).stage(self.path,EP,DIGEST,SIZE)
            self.assertEqual(api.writes,[])
        api = API(True); api.two = True
        with self.assertRaisesRegex(ValueError,"NAME_AMBIGUOUS"):
            self.drive(api).stage(self.path,EP,DIGEST,SIZE)
        self.assertEqual(api.writes,[])

    def test_exact_trash_and_repeat(self):
        api = API(True)
        d = self.drive(api)
        self.assertTrue(d.trash(self.stage,self.receipt))
        self.assertFalse(d.trash(self.stage,self.receipt))
        self.assertTrue(api.file["trashed"])
        self.assertEqual(api.writes,["PATCH"])

    def test_incomplete_wrong_episode_wrong_hash_wrong_account_keep(self):
        for edit in (
            lambda r:r["platforms"]["instagram"].update(status="pending"),
            lambda r:r["platforms"]["tiktok"].update(private=True),
            lambda r:r.update(source_sha256="0"*64),
            lambda r:r.update(episode="EP11"),
            lambda r:r["platforms"]["facebook"].update(page_id="wrong"),
            lambda r:r.update(source_key="other:EP10:foo"),
        ):
            receipt = deepcopy(self.receipt); edit(receipt)
            api = API(True)
            with self.assertRaises(ValueError):
                self.drive(api).trash(self.stage,receipt)
            self.assertEqual(api.writes,[])
            self.assertFalse(api.file["trashed"])

    def test_moved_file_is_retained_even_with_complete_proof(self):
        api = API(True)
        api.file["parents"] = ["otherparent"]
        with self.assertRaisesRegex(ValueError,"READBACK_MISMATCH"):
            self.drive(api).trash(self.stage,self.receipt)
        self.assertEqual(api.writes,[])


if __name__ == "__main__":
    unittest.main()
