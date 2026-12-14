"""Episode-independent private Drive copy lifecycle for the scheduled Make operator."""
import hashlib,re,urllib.parse
from dataclasses import dataclass
from native_drive_stage import PROFILE,EP,SHA,ID,identity,verify
from native_release_bridge import require

@dataclass(frozen=True)
class Delivery:
    episode:str
    sha256:str
    size:int
    source_id:str
    copy_id:str
    url:str
    @property
    def public_evidence(self):
        # CID and fetchable URL never enter source control.
        return {"episode":self.episode,"source_sha256":self.sha256,"bytes":self.size,
                "provider":"google_drive","url_sha256":hashlib.sha256(self.url.encode()).hexdigest()}

def copy_spec(ep,sha):
    _,p=identity(ep,sha)
    return f"{ep}_{sha[:20]}_DELIVERY.mp4",p|{"mblPurpose":"scheduled-single-file-copy"}

def metadata(d,cid):
    require(isinstance(cid,str) and ID.fullmatch(cid),"BAD_DRIVE_OBJECT")
    return d.call("/files/"+cid,query={"fields":"id,name,parents,trashed,ownedByMe,shared,size,sha256Checksum,mimeType,appProperties,resourceKey"})[1]

def prove_copy(d,cid,ep,sha,size):
    name,props=copy_spec(ep,sha)
    m=metadata(d,cid)
    require(m.get("id")==cid and m.get("name")==name and m.get("parents")==[d.folder]
            and m.get("trashed") is False and m.get("ownedByMe") is True and m.get("size")==str(size)
            and m.get("sha256Checksum")==sha and m.get("mimeType")=="video/mp4"
            and m.get("appProperties")==props,"DRIVE_COPY_PROOF_FAILED")
    return m

def permission(d,cid):
    v=d.call("/files/"+cid+"/permissions",query={"fields":"nextPageToken,permissions(id,type,role,allowFileDiscovery)","pageSize":100})[1]
    pp=v.get("permissions")
    require(isinstance(pp,list) and not v.get("nextPageToken") and sum(x.get("role")=="owner" for x in pp)==1,
            "PERMISSION_SET_INCOMPLETE")
    allowed=[]
    for x in pp:
        if x.get("role")=="owner":
            continue
        require(x.get("type")=="anyone" and x.get("role")=="reader" and x.get("allowFileDiscovery") is False
                and isinstance(x.get("id"),str) and re.fullmatch(r"[A-Za-z0-9_-]{1,160}",x["id"]),
                "COPY_HAS_UNEXPECTED_GRANT")
        allowed.append(x["id"])
    require(len(allowed)<=1,"NONUNIQUE_DOWNLOAD_ACCESS")
    return allowed[0] if allowed else None

def revoke(d,ep,sha,size,cid):
    prove_copy(d,cid,ep,sha,size)
    pid=permission(d,cid)
    if pid:
        d.call("/files/"+cid+"/permissions/"+pid,"DELETE")
    require(permission(d,cid) is None and prove_copy(d,cid,ep,sha,size).get("shared") is False,
            "TEMP_ACCESS_REVOCATION_UNCONFIRMED")

def exact_url(cid, m):
    query = {"id": cid, "export": "download", "confirm": "t"}
    key = m.get("resourceKey")
    if key is not None:
        require(isinstance(key,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,160}",key),"INVALID_RESOURCE_KEY")
        query["resourcekey"] = key
    return "https://drive.usercontent.google.com/download?" + urllib.parse.urlencode(query)


def resume_exact_delivery(d, p, intent, queue_url, verify_binary):
    """Recover a proven committed Make row without changing any Drive state."""
    ep,sha,size=(p[k] for k in ("episode","approved_sha256","bytes"))
    src=d.find(identity(ep,sha)[0])
    verify(d.read(src),src,d.folder,ep,sha,size,False)
    cid=d.find(copy_spec(ep,sha)[0])
    require(cid is not None and cid!=src,"EXACT_DELIVERY_COPY_NOT_FOUND")
    current=prove_copy(d,cid,ep,sha,size)
    url=exact_url(cid,current)
    require(current.get("shared") is True and permission(d,cid) is not None
            and url==queue_url and hashlib.sha256(url.encode()).hexdigest()==intent["delivery_url_sha256"],
            "RECOVERY_SCOPED_URL_MISMATCH")
    require(verify_binary(url,sha,size) is True,"ANONYMOUS_COPY_DIFFERS_FROM_APPROVED_BYTES")
    verify(d.read(src),src,d.folder,ep,sha,size,False)
    return Delivery(ep,sha,size,src,cid,url)


def open_for_due_release(d,plan,valid_window,verify_binary):
    ep,sha,size=(plan.get(k) for k in ("episode","approved_sha256","bytes"))
    require(isinstance(ep,str) and EP.fullmatch(ep) and isinstance(sha,str) and SHA.fullmatch(sha)
            and type(size) is int and 0<size<60000000 and plan.get("source_provider")=="google_drive"
            and plan.get("status")=="ELIGIBLE_DRY_RUN_ONLY" and valid_window() is True,"UNAUTHORIZED_DELIVERY_WINDOW")
    src=d.find(identity(ep,sha)[0]);verify(d.read(src),src,d.folder,ep,sha,size,False)
    name,props=copy_spec(ep,sha)
    cid=d.find(name)
    if cid is None:
        cid=d.call("/files/"+src+"/copy","POST",{"fields":"id"},{"name":name,"parents":[d.folder],"appProperties":props})[1].get("id")
    require(cid!=src and isinstance(cid,str) and ID.fullmatch(cid),"WRONG_COPY_SCOPE")
    m=prove_copy(d,cid,ep,sha,size)
    # Reject any previously shared copy by default. A separate reconciliation
    # path must decide if a previous post still fetches it.
    require(m.get("shared") is False and permission(d,cid) is None,"PREVIOUS_TRANSFER_NEEDS_RECONCILIATION")
    try:
        require(valid_window() is True,"DELIVERY_WINDOW_CLOSED")
        d.call("/files/"+cid+"/permissions","POST",{"fields":"id,type,role,allowFileDiscovery"},
               {"type":"anyone","role":"reader","allowFileDiscovery":False})
        m=prove_copy(d,cid,ep,sha,size)
        require(m.get("shared") is True and permission(d,cid),"TEMP_ACCESS_NOT_VERIFIED")
        url=exact_url(cid,m)
        require(verify_binary(url,sha,size) is True,"ANONYMOUS_COPY_DIFFERS_FROM_APPROVED_BYTES")
        verify(d.read(src),src,d.folder,ep,sha,size,False)
        return Delivery(ep,sha,size,src,cid,url)
    except Exception:
        revoke(d,ep,sha,size,cid)
        raise
