import unittest
from datetime import timedelta

from build_make_drive_handoff import at
from native_drive_stage import identity
from native_release_bridge import Blocked
from retire_expired_drive_ticket import FENCE_PROTOCOL, SITES, fence_key, fingerprint, retire
from scheduled_drive_delivery import copy_spec

NOW = at("2026-12-16T02:26:00+08:00")
EP, SHA, SIZE = "EP13", "a"*64, 120001
SRC, COPY = "private_1234567", "delivery_1234567"
URL = "https://drive.usercontent.google.com/download?id=delivery_1234567&export=download&confirm=t"
T = dict(episode=EP, source_sha256=SHA, bytes=SIZE, source_key="motionblueprintlab:EP13:print",
         queue_key="testkey", delivery_url_sha256=fingerprint(URL), provider="google_drive",
         version=1, status="exact_make_queue_patch_intent", scheduled_slot="2026-12-16T02:00:00+08:00",
         earliest_slot="2026-12-16T02:00:00+08:00")


class Store:
    def __init__(self):
        self.q = dict(key=T["queue_key"], episode=EP, sourceKey=T["source_key"],
                      status="ready_for_autopublish",outputUrl=URL)
        self.locks = {}
        self.master = False
        self.sites = dict.fromkeys(SITES,False)
        self.protocol = FENCE_PROTOCOL
        self.atomic = True
        self.on_claim = None
        self.on_update = None
        self.events = []
    def fence_protocol(self): return self.protocol
    def queue_retirement_is_atomic(self,k):
        assert k == T["queue_key"]
        return self.atomic
    def submission_evidence(self, ep, key):
        assert ep == EP and key == T["source_key"]
        return dict(authoritative=True,master=self.master,sites=self.sites)
    def create_fence_if_absent(self,k,v):
        if self.on_claim: self.on_claim()
        self.locks.setdefault(k,v.copy())
        self.events.append("claim")
    def read_fence(self,k): return self.locks.get(k)
    def read_exact_queue(self,k): return self.q.copy()
    def retire_queue_if_unchanged(self,q,mark):
        if self.on_update: self.on_update()
        if self.q==q:
            self.q.update(status=mark,outputUrl="")
            self.events.append("retire")


class Files:
    folder = "folder_1234567"
    def __init__(self, store):
        self.store=store
        self.source, self.st = identity(EP,SHA)
        self.copy, self.ct = copy_spec(EP,SHA)
        self.shared = True
        self.checksum = SHA
        self.events = []
        self.lose_rename_response = False
    def find(self,n):
        return SRC if n==self.source else COPY if n==self.copy else None
    def read(self,f):
        assert f in {SRC,COPY}
        return dict(id=f,mimeType="video/mp4",size=str(SIZE),parents=[self.folder],
                    name=self.source if f==SRC else self.copy,
                    appProperties=self.st if f==SRC else self.ct,
                    ownedByMe=True,trashed=False,shared=f==COPY and self.shared,
                    sha256Checksum=SHA if f==SRC else self.checksum)
    def call(self,path,method="GET",query=None,obj=None):
        if method!="GET":
            assert self.store.q["status"].startswith("expired_private:") and not self.store.q["outputUrl"]
            assert path.startswith("/files/"+COPY)
            if method=="DELETE":
                self.shared=False
                self.events.append("revoke")
            elif method=="PATCH":
                assert not self.shared
                self.copy=obj["name"]
                self.events.append("rename")
                if self.lose_rename_response:
                    self.lose_rename_response=False
                    raise OSError("lost response")
            return {},{}
        if path.endswith("/permissions"):
            return {},{"permissions":[{"role":"owner"}]+([{"id":"public","role":"reader","type":"anyone","allowFileDiscovery":False}] if self.shared else [])}
        return {},self.read(path.split("/")[-1])


class ExpiredTicketTests(unittest.TestCase):
    def setUp(self): self.s=Store(); self.d=Files(self.s)
    def run_it(self,t=T,now=NOW): return retire(t,self.s,self.d,lambda:now)
    def blocked(self, reason, t=T, now=NOW):
        with self.assertRaisesRegex(Blocked, reason): self.run_it(t,now)
        self.assertFalse(self.d.events)
    def test_private_quarantine_and_idempotence(self):
        p=self.run_it()
        self.assertEqual(self.run_it(),p)
        self.assertEqual(self.d.events,["revoke","rename"])
        self.assertTrue(p["private_master_retained"])
        self.assertNotIn(URL,str(p))
        self.assertIn("EXPIRED",self.d.copy)
        self.assertIsNone(self.d.find(copy_spec(EP,SHA)[0]))
    def test_fence_missing(self):
        self.s.protocol=None
        self.blocked("FENCE_NOT_DEPLOYED")
        self.assertFalse(self.s.events)
    def test_no_atomic_queue_halts_before_irreversible_fence(self):
        for value in (False, None, "verified", 1):
            self.s.atomic = value
            self.blocked("QUEUE_ATOMIC_RETIREMENT_UNPROVEN")
            self.assertFalse(self.s.events)
            self.assertEqual(self.s.q["status"], "ready_for_autopublish")
    def test_submission_starts_during_metadata_reads(self):
        read = self.d.read
        def call(f):
            if f == COPY:
                self.s.sites["facebook"] = True
            return read(f)
        self.d.read = call
        self.blocked("SUBMISSION_NOT_EXCLUDED")
        self.assertNotIn("retire", self.s.events)
        self.assertEqual(self.s.q["outputUrl"], URL)

    def test_still_open_or_drain_period(self):
        self.blocked("WINDOW_NOT_EXPIRED",now=NOW-timedelta(minutes=4))
    def test_pending_or_unknown_site(self):
        self.s.sites["tiktok"]=None
        self.blocked("SUBMISSION_NOT_EXCLUDED")
        self.assertFalse(self.s.events)
    def test_master_already_started(self):
        self.s.master=True
        self.blocked("SUBMISSION_NOT_EXCLUDED")
    def test_dispatcher_wins_atomic_fence_even_before_master_claim(self):
        self.s.on_claim=lambda: self.s.locks.setdefault(fence_key(T),{"kind":"dispatch"})
        self.blocked("TICKET_ALREADY_CLAIMED")
        self.assertEqual(self.s.q["outputUrl"],URL)
    def test_retired_fence_cannot_be_overwritten_by_dispatch(self):
        self.run_it()
        self.s.create_fence_if_absent(fence_key(T),{"kind":"dispatch"})
        self.assertEqual(self.s.read_fence(fence_key(T))["kind"],"retire_unclaimed")
    def test_queue_concurrent_write(self):
        self.s.on_update=lambda:self.s.q.update(outputUrl="unrelated")
        self.blocked("QUEUE_NOT_CONFIRMED_RETIRED")
    def test_mismatched_copy(self):
        self.d.checksum="b"*64
        self.blocked("COPY_IDENTITY_MISMATCH")
        self.assertEqual(self.s.q["outputUrl"],URL)
    def test_shared_make_fence_serialization(self):
        example=dict(T,scheduled_slot="2026-12-18T02:00:00+08:00",delivery_url_sha256="a"*64)
        self.assertEqual(fence_key(example),"drive-ticket:motionblueprintlab:EP13:1797530400:"+"a"*64)
    def test_one_generation_is_not_another(self):
        other=dict(T,scheduled_slot="2026-12-18T02:00:00+08:00")
        self.assertNotEqual(fence_key(T),fence_key(other))
    def test_lost_rename_response(self):
        self.d.lose_rename_response=True
        with self.assertRaises(OSError): self.run_it()
        self.run_it()
        self.assertEqual(self.d.events,["revoke","rename"])

if __name__=="__main__": unittest.main()
