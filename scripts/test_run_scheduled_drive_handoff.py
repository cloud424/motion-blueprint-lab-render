import copy
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from run_scheduled_drive_handoff import AUDIT, PUBLISHER, GitLedger, ExactPreparationMake, run, verify_audit_blueprint, verify_buffer_output
from native_release_bridge import Blocked


class RuntimeGuards(unittest.TestCase):
    def setUp(self):
        self.reply={"brand":"Motion Blueprint Lab","accountId":"6af702a562b70b94b019ed62",
                    "service":"tiktok","handle":"motionblueprintlab","paused":"false",
                    "sameHandleCount":"1","sameIdCount":"1","checkedAt":"2026-12-14T15:02:27.299Z"}
        self.flow={"blueprint":{"flow":[{"module":"scenario-service:StartSubscenario"},
            {"module":"http:MakeRequest","mapper":{"url":"https://api.buffer.com","method":"post","allowRedirects":False,
              "jsonStringBodyContent":'{"query":"query CheckChannel { channels(input: { organizationId: \\"6af7011df5147bf43b67ddc7\\" }) { id name service isQueuePaused } }"}'}},
            {"module":"code:ExecuteCode"},{"module":"scenario-service:ReturnData"}]}}

    def test_exact_live_audit_fixture(self):
        self.assertEqual(verify_buffer_output(self.reply)["paused"],False)
        verify_audit_blueprint(self.flow)

    def test_wrong_account_or_stale_malformed_output(self):
        for field,value in {"paused":"true","sameIdCount":"2","handle":"trisportpulse","brand":"different"}.items():
            with self.assertRaisesRegex(Blocked,"IDENTITY"):
                verify_buffer_output(self.reply|{field:value})
        with self.assertRaises(ValueError):
            verify_buffer_output(self.reply|{"checkedAt":"yesterday"})

    def test_cannot_switch_audit_to_mutation(self):
        copyflow=copy.deepcopy(self.flow)
        copyflow["blueprint"]["flow"][1]["mapper"]["jsonStringBodyContent"]='{"query":"mutation CreatePost { attempted }"}'
        with self.assertRaisesRegex(Blocked,"FIXED_READONLY"):verify_audit_blueprint(copyflow)
        copyflow=copy.deepcopy(self.flow)
        copyflow["blueprint"]["flow"][1]["onerror"]=[{"module":"http:MakeRequest"}]
        with self.assertRaisesRegex(Blocked,"SCOPE"):verify_audit_blueprint(copyflow)

    def test_adapter_does_not_allow_publisher_request(self):
        api=ExactPreparationMake("fixture-only")
        for id in [PUBLISHER,7024536,7035615]:
            with self.assertRaisesRegex(Blocked,"SCOPE"):api.api_read_or_audit("POST",id)
        with self.assertRaisesRegex(Blocked,"READ_ONLY_ONLY"):api.scenario(7035615,{"episode":"EP13"})
        with self.assertRaisesRegex(Blocked,"PREPARE_ONLY_PATCH"):
            api.patch("fixture",{"status":"published_verify"})

    def test_workflow_disallows_pr_wrong_repo_and_old_episode(self):
        for env in ({},{"GITHUB_ACTIONS":"true","GITHUB_REF":"refs/heads/feature","GITHUB_EVENT_NAME":"workflow_dispatch",
                       "GITHUB_REPOSITORY":"cloud424/motion-blueprint-lab-render","MBL_DRIVE_QUEUE_PREPARER_ARMED":"true"}):
            with self.assertRaisesRegex(Blocked,"TRUSTED_MAIN"):run(Path("."),env)
        for ep in ("EP12","../EP13"):
            with self.assertRaisesRegex(Blocked,"NOT_FUTURE"):GitLedger.name(ep)
        self.assertEqual(str(GitLedger.name("EP13")),"episodes/EP13_Make_Drive_Intent.json")

    def test_ledger_absence_requires_current_remote_and_tracked_local_bytes(self):
        with TemporaryDirectory() as zone:
            path=Path(zone)
            bare=path/"origin.git"
            first=path/"first"
            second=path/"second"
            def git(cwd,*args):
                return subprocess.run(["git","-c","user.email=fixture@example.org","-c","user.name=Fixture",
                    *args],cwd=cwd,check=True,capture_output=True,text=True).stdout
            git(path,"init","--bare","--initial-branch=main",str(bare))
            git(path,"clone",str(bare),str(first))
            (first/"episodes").mkdir()
            (first/"README").write_text("fixture")
            git(first,"add","README");git(first,"commit","-m","first")
            git(first,"push","origin","HEAD:refs/heads/main")
            git(path,"clone",str(bare),str(second))
            recent, stale=GitLedger(first),GitLedger(second)
            self.assertIsNone(stale.load_intent("EP13"))
            doc={"episode":"EP13","provider":"google_drive","delivery_url_sha256":"f"*64}
            git(first,"config","user.email","fixture@example.org")
            git(first,"config","user.name","Fixture")
            recent.persist_intent("EP13",doc)
            self.assertEqual(recent.load_intent("EP13"),doc)
            with self.assertRaisesRegex(Blocked,"MAIN_MOVED"):
                stale.load_intent("EP13")
            (first/recent.name("EP13")).unlink()
            with self.assertRaisesRegex(Blocked,"TRACKED_PREPARE_INTENT"):
                recent.load_intent("EP13")

if __name__=="__main__":
    unittest.main()
