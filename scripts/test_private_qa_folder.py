import unittest
from private_qa_folder import FOLDER_TYPE,ROLE,STAGE,FOLDER,read_qa_child,reserve_qa_child_id,commit_reserved_qa_child

ROOT="StageParentID01234"
KID="OwnedQaChildID0123"
OTHER="ForeignQaKidID0123"
DRIVE_PROPS={"mimeType":FOLDER_TYPE,"ownedByMe":True,"shared":False,"trashed":False,
             "capabilities":{"canAddChildren":True}}
def row(fid,**changes):
    return DRIVE_PROPS|{"id":fid,"name":FOLDER,"parents":[ROOT],"appProperties":ROLE}|changes

class Provider:
    folder=ROOT
    def __init__(self):
        self.root=DRIVE_PROPS|{"id":ROOT,"name":STAGE}
        self.children={}
        self.calls=[]
        self.ambiguous=False
        self.hard_failure=False
        self.next_page=None
    def call(self,path,method="GET",query=None,obj=None):
        self.calls.append((method,path))
        if path=="/files/"+ROOT:
            return {},self.root
        if path=="/files/generateIds":
            return {},{"ids":[KID]}
        if path=="/files" and method=="GET":
            return {},{"files":[{"id":k} for k in self.children],"nextPageToken":self.next_page}
        if path=="/files" and method=="POST":
            assert obj=={"id":KID,"name":FOLDER,"mimeType":FOLDER_TYPE,"parents":[ROOT],"appProperties":ROLE}
            if self.hard_failure:
                raise ValueError("DRIVE_HTTP_503")
            self.children[KID]=row(KID)
            if self.ambiguous:
                raise ValueError("DRIVE_RESPONSE_UNAVAILABLE")
            return {},{"id":KID}
        child=self.children.get(path.split("/")[-1])
        if child is None:
            raise ValueError("DRIVE_HTTP_404")
        return {},child

class Tests(unittest.TestCase):
    def test_readonly_discovery_does_not_create_or_allocate(self):
        f=Provider();self.assertIsNone(read_qa_child(f))
        self.assertEqual(f.calls,[("GET","/files/"+ROOT),("GET","/files")])
    def test_valid_existing_child_is_reused(self):
        f=Provider();f.children[KID]=row(KID)
        self.assertEqual(reserve_qa_child_id(f),{"stage_parent":ROOT,"qa_folder":KID})
        self.assertEqual(commit_reserved_qa_child(f,{"stage_parent":ROOT,"qa_folder":KID},on_main_verified_runtime=True),KID)
        self.assertFalse(any(m=="POST" or p.endswith("generateIds") for m,p in f.calls))
    def test_shared_root_or_foreign_child_fails(self):
        f=Provider();f.root["shared"]=True
        with self.assertRaisesRegex(ValueError,"PARENT_NOT_PRIVATE"):read_qa_child(f)
        f=Provider()
        for bad in ({"shared":True},{"driveId":"shareddrive"},{"appProperties":{}},{"parents":["somewhereelse"]},
                    {"ownedByMe":False},{"capabilities":{"canAddChildren":False}}):
            f.children[KID]=row(KID,**bad)
            with self.assertRaisesRegex(ValueError,"CHILD_NOT_PRIVATE"):read_qa_child(f)
    def test_does_not_choose_among_duplicate_or_partial_results(self):
        f=Provider();f.children={KID:row(KID),OTHER:row(OTHER)}
        with self.assertRaisesRegex(ValueError,"DUPLICATE"):read_qa_child(f)
        del f.children[OTHER];f.next_page="still-more"
        with self.assertRaisesRegex(ValueError,"INCOMPLETE"):read_qa_child(f)
    def test_id_reserved_before_private_create_and_ambiguous_response_reuses_exact(self):
        f=Provider();f.ambiguous=True
        r=reserve_qa_child_id(f)
        self.assertFalse(any(m=="POST" for m,p in f.calls))
        with self.assertRaisesRegex(ValueError,"NOT_ARMED"):commit_reserved_qa_child(f,r)
        for _ in range(2):
            self.assertEqual(commit_reserved_qa_child(f,r,on_main_verified_runtime=True),KID)
        self.assertEqual(f.calls.count(("POST","/files")),1)
        self.assertEqual(f.calls.count(("GET","/files/generateIds")),1)
    def test_id_conflict_and_unobserved_server_failure_do_not_retry_as_new(self):
        f=Provider();r=reserve_qa_child_id(f);f.children[OTHER]=row(OTHER)
        with self.assertRaisesRegex(ValueError,"DIFFERENT_EXISTING"):commit_reserved_qa_child(f,r,on_main_verified_runtime=True)
        f.children.clear();f.hard_failure=True
        with self.assertRaisesRegex(ValueError,"503"):commit_reserved_qa_child(f,r,on_main_verified_runtime=True)
        self.assertEqual(f.calls.count(("POST","/files")),1)
        self.assertEqual(f.calls.count(("GET","/files/generateIds")),1)
if __name__=="__main__": unittest.main(verbosity=2)
