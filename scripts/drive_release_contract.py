"""Provider and recipient validation for every scheduled Motion Blueprint Lab episode.
This module is read-only; a matching channel is not proof of posting."""
import re
from datetime import datetime
from native_dispatch import select_head, require, EP, valid_receipt
from native_release_bridge import exact_qa, Blocked
from native_drive_stage import PROFILE

def next_drive_release(policy, rotation, load_receipt, load_episode, now):
    require(isinstance(now,datetime) and now.tzinfo is not None,"NEED_REAL_TIMEZONE")
    require(policy.get("project")=="Motion Blueprint Lab","WRONG_CHANNEL_POLICY")
    episode,slot=select_head(policy,rotation,load_receipt)
    require(EP.fullmatch(episode) and episode in {x["episode"] for x in rotation["fixed_examples"]},"NO_NEXT_EPISODE")
    require(now>=slot,"FUTURE_SLOT")
    state,q,receipt=load_episode(episode)
    sha,size,key=exact_qa(episode,state,q)
    require(receipt=={"schema":PROFILE,"episode":episode,"source_sha256":sha,"bytes":size,"stage_state":"private_exact_verified"},"PRIVATE_DRIVE_VERSION_NOT_APPROVED")
    return {"episode":episode,"slot":slot.isoformat(),"sha256":sha,"bytes":size,"sourceKey":key,"provider":"google_drive"}

def exact_buffer_channel(channels):
    require(isinstance(channels,list),"BUFFER_CHANNELS_UNVERIFIED")
    matches=[c for c in channels if isinstance(c,dict) and c.get("service")=="tiktok" and
        isinstance(c.get("name"),str) and re.fullmatch(r"@?motionblueprintlab",c["name"].strip(),re.I)]
    require(len(matches)==1,"CONNECT_EXACT_MOTION_BLUEPRINT_LAB_TIKTOK_NO_PUBLISH")
    cid=matches[0].get("id","")
    require(isinstance(cid,str) and re.fullmatch(r"[a-f0-9]{24}",cid)
            and sum(isinstance(x,dict) and x.get("id")==cid for x in channels)==1,
            "INVALID_OR_DUPLICATE_BUFFER_CHANNEL")
    return cid

def test():
    def expect_blocked(fn,*a):
        try:fn(*a)
        except ValueError:return
        except Blocked:return
        raise AssertionError("fail-closed check did not block")
    a={"service":"tiktok","name":"@motionblueprintlab","id":"a"*24}
    b={"service":"tiktok","name":"trisportpulse","id":"b"*24}
    c={"service":"tiktok","name":"juanzhoustoryverse","id":"c"*24}
    assert exact_buffer_channel([b,c,a])==exact_buffer_channel([a,b,c])=="a"*24
    expect_blocked(exact_buffer_channel,[b,c])
    expect_blocked(exact_buffer_channel,[a,a,b])
    expect_blocked(exact_buffer_channel,[a|{"service":"youtube"},b])
    expect_blocked(exact_buffer_channel,[a,b|{"id":"a"*24}])
    print("BUFFER_BRAND_GUARD_POSITION_INDEPENDENT_PASS")

if __name__=="__main__":
    test()
