"""Subdirectory custody using the existing restricted Drive app.

No new OAuth scopes, permission edits, release queue, cleanup, or Make call.
Remote acquisition/init are deliberately separate so the caller can persist
the same reservation before creating (and never allocate a replacement on a retry).
"""
from native_drive_stage import FOLDER_NAME as STAGE, ID, Drive, check
from private_drive_candidate import FOLDER, CandidateDrive, match

FOLDER_TYPE="application/vnd.google-apps.folder"
ROLE={"mblProfile":"motion-blueprint-lab-private-qa-folder-v1","mblPurpose":"review-only"}
INFO="id,name,mimeType,parents,shared,ownedByMe,trashed,driveId,appProperties,capabilities(canAddChildren)"

def _stage(engine):
    fid=engine.folder
    check(match(ID,fid),"QA_PARENT_INVALID_ID")
    _, row=engine.call("/files/"+fid,query={"fields":INFO})
    check(row.get("id")==fid and row.get("name")==STAGE and row.get("mimeType")==FOLDER_TYPE and
          row.get("shared") is False and row.get("ownedByMe") is True and row.get("trashed") is False
          and row.get("capabilities",{}).get("canAddChildren") is True and not row.get("driveId"),
          "QA_PARENT_NOT_PRIVATE_EXACT")
    return fid

def _verify_child(engine,parent,fid):
    check(match(ID,fid) and fid!=parent,"QA_CHILD_INVALID_ID")
    _, row=engine.call("/files/"+fid,query={"fields":INFO})
    check(row.get("id")==fid and row.get("name")==FOLDER and row.get("mimeType")==FOLDER_TYPE and
          row.get("parents")==[parent] and row.get("ownedByMe") is True and row.get("shared") is False and
          row.get("trashed") is False and row.get("appProperties")==ROLE and
          row.get("capabilities",{}).get("canAddChildren") is True and not row.get("driveId"),
          "QA_CHILD_NOT_PRIVATE_OR_NOT_OWNED_BY_APP")
    return fid

def read_qa_child(engine):
    """Read-only discovery. Never adopt another application's folder or shared copy."""
    parent=_stage(engine)
    _, page=engine.call("/files",query={"q":f"'{parent}' in parents and trashed = false and name = '{FOLDER}'",
         "fields":"nextPageToken,files(id)","spaces":"drive","pageSize":100})
    slots=page.get("files")
    check(isinstance(slots,list) and len(slots)<=1 and not page.get("nextPageToken"),
          "QA_CHILD_DUPLICATE_OR_INCOMPLETE_LIST")
    if not slots:
        return None
    check(isinstance(slots[0],dict),"QA_CHILD_LIST_MALFORMED")
    return _verify_child(engine,parent,slots[0].get("id"))

def reserve_qa_child_id(engine):
    """Reserve, but don't create a folder. Save the ID privately before commit.
    Never allocate a new ID merely because a create/read response was ambiguous."""
    parent=_stage(engine)
    existing=read_qa_child(engine)
    if existing:
        return {"stage_parent":parent,"qa_folder":existing}
    _, q=engine.call("/files/generateIds",query={"count":1,"space":"drive"})
    ids=q.get("ids")
    check(isinstance(ids,list) and len(ids)==1 and match(ID,ids[0]) and ids[0]!=parent,
          "QA_CHILD_PROVIDER_RESERVATION_INVALID")
    return {"stage_parent":parent,"qa_folder":ids[0]}

def commit_reserved_qa_child(engine,reservation, *, on_main_verified_runtime=False):
    """Provision private resources only; no promotion to release staging.
    This primitive is not wired to a workflow or callable from a release job."""
    check(on_main_verified_runtime is True, "QA_FOLDER_PROVISIONING_NOT_ARMED")
    parent=_stage(engine)
    check(isinstance(reservation,dict) and reservation.keys()=={"stage_parent","qa_folder"}
          and reservation["stage_parent"]==parent and match(ID,reservation["qa_folder"])
          and reservation["qa_folder"]!=parent,"QA_FOLDER_RESERVATION_MISMATCH")
    fid=reservation["qa_folder"]
    existing=read_qa_child(engine)
    if existing:
        check(existing==fid,"QA_FOLDER_DIFFERENT_EXISTING_ID")
        return _verify_child(engine,parent,fid)
    try:
        return _verify_child(engine,parent,fid)
    except ValueError as e:
        # Only known 404 means the exact pre-reserved ID has no visible record.
        if str(e)!="DRIVE_HTTP_404":
            raise
    try:
        _, obj=engine.call("/files",method="POST",query={"fields":"id"},obj={
            "id":fid,"name":FOLDER,"mimeType":FOLDER_TYPE,"parents":[parent],"appProperties":ROLE})
    except ValueError as e:
        if str(e) not in {"DRIVE_HTTP_409","DRIVE_RESPONSE_UNAVAILABLE"}:
            raise
        return _verify_child(engine,parent,fid)
    check(obj.get("id")==fid,"QA_FOLDER_PROVIDER_WRONG_ID")
    return _verify_child(engine,parent,fid)

def candidate_drive_on_existing(stage_folder, *, env=None, request=None, binary_reader=None):
    """Connect from known authorized root; reads only, never provisions."""
    kw={"env":env}
    if request is not None:
        kw["request"]=request
    if binary_reader is not None:
        kw["binary_reader"]=binary_reader
    root=Drive(stage_folder,**kw)
    kid=read_qa_child(root)
    check(kid is not None,"QA_FOLDER_NOT_ACTUALLY_PROVISIONED")
    child=CandidateDrive(kid,**kw)
    _verify_child(child,_stage(root),kid)
    return child
