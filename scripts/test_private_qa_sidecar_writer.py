"""Deterministic transport emulator: no sockets, OAuth secrets or real writes."""
import copy
from email import policy
from email.parser import BytesParser
import hashlib,json,unittest

from native_drive_stage import UPLOAD
from private_drive_candidate import SCHEMA as VIDEO, proof_fields
from private_qa_sidecars import AUX
from private_qa_sidecar_writer import RESERVATION_SCHEMA,upload_reserved_private_sidecars

H=lambda b:hashlib.sha256(b).hexdigest()
SHA="a"*64
RAW={"technical_report":json.dumps(dict(episode="EP13",sha256=SHA,bytes=81,published=False)).encode(),
     "edit_manifest":b'{"episode":"EP13"}',"captions_ass":b"[Script Info]","captions_srt":b"00:00:00"}

class Fake:
    folder="appPrivateQaFolder0001"; headers={"Authorization":"fake"}
    def __init__(self,video):
        self.files={};self.blobs={};self.posts=[];self.reads=0;self.video=video
        self.pre_disconnect=False;self.post_disconnect=False;self.alias={};self.cross_id=False
        self.during_read=None;self.n=0;self.video_bad=False;self.video_mutation_after_first=False
    def verify_reserved(self,reservation):
        self.n+=1
        if self.video_bad or (self.video_mutation_after_first and self.n>1):raise ValueError("VIDEO_NOT_PINNED")
        assert reservation["file_id"]==self.video["file_id"]
        return self.video
    def find(self,name):
        matches=[r["id"] for r in self.files.values() if r["name"]==name]
        if len(matches)>1:raise ValueError("DRIVE_STAGE_NAME_AMBIGUOUS")
        return self.alias.get(name,matches[0] if matches else None)
    def call(self,path,*,query):
        fid=path.split("/")[-1]
        if fid not in self.files:raise ValueError("DRIVE_HTTP_404")
        return {},copy.deepcopy(self.files[fid])
    def request(self,url,method,data,headers):
        self.posts.append(url)
        assert url==UPLOAD+"/files?uploadType=multipart&fields=id" and method=="POST"
        assert int(headers["Content-Length"])==len(data)
        if self.pre_disconnect:
            self.pre_disconnect=False
            raise ValueError("DRIVE_RESPONSE_UNAVAILABLE")
        m=BytesParser(policy=policy.default).parsebytes(("Content-Type: "+headers["Content-Type"]+"\r\n\r\n").encode()+data)
        meta,body=m.iter_parts()
        row=json.loads(meta.get_payload(decode=True));blob=body.get_payload(decode=True)
        id=row["id"];self.blobs[id]=blob
        self.files[id]=row|dict(size=str(len(blob)),ownedByMe=True,shared=False,trashed=False,sha256Checksum=H(blob),version="1")
        if self.post_disconnect:
            self.post_disconnect=False
            raise ValueError("DRIVE_RESPONSE_UNAVAILABLE")
        return {},{"id":id if not self.cross_id else "WrongObjectId12345"}
    def read(self,id,headers,size,*,sink):
        self.reads+=1;blob=self.blobs[id];sink.write(blob)
        if self.during_read:
            self.during_read(id)
        return H(blob)

class Tests(unittest.TestCase):
    def setUp(self):
        self.pins={k:H(v) for k,v in RAW.items()}
        base=dict(schema=VIDEO,episode="EP13",commit_sha="0"*40,render_run_id=1,run_attempt=1,source_sha256=SHA,
                  bytes=81,technical_report_sha256=self.pins["technical_report"],file_id="candidateVideoFileId01")
        self.receipt=proof_fields(base)|{"file_id":base["file_id"]}
        self.r={"schema":RESERVATION_SCHEMA,"candidate_ref":self.receipt["candidate_ref"],
                "producer_sha256":dict(self.pins),
                "entries":{k:{"id":f"privateSidecarTestId{x}","bytes":len(RAW[k])} for x,k in enumerate(AUX)}}
        self.d=Fake(self.receipt)
    def run_seal(self,data=None):
        return upload_reserved_private_sidecars(self.d,self.receipt,self.r,RAW if data is None else data,
                                                 trusted_producer_pins=self.pins,reader=self.d.read)
    def test_four_exact_verify_recovers_no_extra_posts(self):
        result=self.run_seal()
        self.assertFalse(result["publication_allowed"]); self.assertNotIn("file_id",result)
        self.assertEqual(len(self.d.posts),4); self.assertEqual(self.d.reads,4)
        self.assertEqual(self.run_seal(),result); self.assertEqual(len(self.d.posts),4)
    def test_unknown_commit_recovers_same_file(self):
        self.d.post_disconnect=True; self.assertFalse(self.run_seal()["publication_allowed"]);self.assertEqual(len(self.d.posts),4)
    def test_unknown_commit_before_write_stops_without_second_post(self):
        self.d.pre_disconnect=True
        with self.assertRaisesRegex(ValueError,"COMMIT_UNCONFIRMED"):self.run_seal()
        self.assertEqual(len(self.d.posts),1);self.assertFalse(self.d.files)
    def test_stale_candidate_no_network(self):
        self.r["candidate_ref"]="c"*64
        with self.assertRaisesRegex(ValueError,"RESERVED_SCOPE"):self.run_seal()
        self.assertFalse(self.d.posts)
    def test_corrupt_last_sidecar_no_side_effects(self):
        with self.assertRaisesRegex(ValueError,"SIDECAR_BYTES"):self.run_seal(RAW|{"captions_ass":b"incorrect"})
        self.assertFalse(self.d.posts)
    def test_duplicate_sidecar_id(self):
        self.r["entries"]["captions_ass"]["id"]=self.r["entries"]["captions_srt"]["id"]
        with self.assertRaisesRegex(ValueError,"RESERVED_ITEM"):self.run_seal()
        self.assertFalse(self.d.posts)
    def test_cannot_self_promote_receipt(self):
        self.receipt["publication_allowed"]=True
        with self.assertRaisesRegex(ValueError,"RECEIPT_SCOPE"):self.run_seal()
        self.assertFalse(self.d.posts)
    def test_shared_existing_file_blocks_all_writes(self):
        self.run_seal();self.d.posts.clear();self.d.files[self.r["entries"]["captions_ass"]["id"]]["shared"]=True
        with self.assertRaisesRegex(ValueError,"METADATA_MISMATCH"):self.run_seal()
        self.assertFalse(self.d.posts)
    def test_wrong_owner_video_blocks_before_any_write(self):
        self.d.video_bad=True
        with self.assertRaisesRegex(ValueError,"VIDEO_NOT_PINNED"):self.run_seal()
        self.assertFalse(self.d.posts)
    def test_video_changes_after_staging_not_accepted(self):
        self.d.video_mutation_after_first=True
        with self.assertRaisesRegex(ValueError,"VIDEO_NOT_PINNED"):self.run_seal()
    def test_alias_cannot_adopt_named_unknown_object(self):
        self.d.alias["EP13_"+self.receipt["candidate_ref"]+AUX["captions_ass"][0]]="ForeignOutsideId123"
        with self.assertRaisesRegex(ValueError,"NAME_CONFLICT"):self.run_seal()
        self.assertFalse(self.d.posts)
    def test_wrong_provider_id_cannot_promote(self):
        self.d.cross_id=True
        with self.assertRaisesRegex(ValueError,"RETURNED_WRONG_ID"):self.run_seal()
        self.assertEqual(len(self.d.posts),1)
    def test_readback_changed_revision_blocks(self):
        self.d.during_read=lambda id:self.d.files[id].update(version="2")
        with self.assertRaisesRegex(ValueError,"REVISION_CHANGED"):self.run_seal()

if __name__=="__main__":unittest.main()
