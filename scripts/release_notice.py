#!/usr/bin/env python3
"""Motion Blueprint Lab release emails. Never dispatches or mutates a publisher."""
import argparse
import hashlib
import json
import os
import re
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

from native_dispatch import (POLICY, REPO, TZ, SITES, DispatchApi, QUEUE,
                             load_receipt, next_slot, persist, read, select_head,
                             valid_receipt)

LEDGER = Path("notices")
ROTATION = Path("editorial/Motion_Blueprint_Lab_Rotation.json")
GRACE = timedelta(hours=1)
FIRST_SLOT = datetime(2026, 12, 7, 2, tzinfo=TZ)
CONFIG = ("MBL_MAIL_HOST", "MBL_MAIL_USER", "MBL_MAIL_PASSWORD", "MBL_MAIL_TO")
RETRY = {"retryable", "missing"}
HOLD_DESCRIPTION = {
    "buffer_source_research_pending": "實拍素材不足或未完成查核。",
    "render_qa_pending": "成片驗收尚未通過。",
    "render_qa_pending_visual_rights_review": "畫面與授權驗收尚未通過。",
    "cloudinary_staging": "成片上傳或檔案驗證仍待完成。",
    "ready_for_autopublish": "已排入發布，但尚無四站公開憑證。",
    "dispatch_in_progress": "發布處理中，尚無四站公開憑證。",
    "dispatched_pending_public_verification": "已送出，尚未確認四站都已公開。",
}

def candidates(policy, rotation, receipt, now):
    head, slot = select_head(policy, rotation, receipt)
    anchor = policy["anchor"]
    due = datetime.fromisoformat(anchor["scheduled_slot"]).astimezone(TZ)
    out = []
    for n in range(int(anchor["episode"][2:]), int(head[2:])):
        ep = f"EP{n:02d}"
        p = receipt(ep)
        assert valid_receipt(ep, p)
        verified = datetime.fromisoformat(p["verified_at"]).astimezone(TZ)
        if due >= FIRST_SLOT:
            out.append((ep, due, "recovered" if verified >= due + GRACE else "published", p))
        due = next_slot(max(verified, due))
    if slot >= FIRST_SLOT and now >= slot + GRACE:
        out.append((head, slot, "missed", None))
    return out

def keypath(ep, slot, kind):
    return LEDGER / f"{ep}-{slot:%Y%m%d}-{kind}.json"

def mail_config():
    vals = tuple(os.environ.get(k, "").strip() for k in CONFIG)
    if not all(vals):
        return None
    host,user,password,recipient = vals
    simple = r"[^\s<>@,;]+@[^\s<>@,;]+\.[^\s<>@,;]+"
    if not re.fullmatch(r"[a-zA-Z0-9.-]+",host) or not re.fullmatch(simple,user) or not re.fullmatch(simple,recipient):
        raise ValueError("MAIL_CONFIG_INVALID")
    return vals

def compose(ep, slot, kind, proof, status, config, now):
    _, sender, _, recipient = config
    stamp = slot.strftime("%m/%d %H:%M")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Date"] = sender, recipient, format_datetime(now)
    # Stable identity for accidental repeats; no address in durable state.
    ident = hashlib.sha256(f"{ep}:{slot.isoformat()}:{kind}".encode()).hexdigest()[:24]
    msg["Message-ID"] = f"<mbl-release-{ident}@{sender.split('@')[-1]}>"
    if kind == "missed":
        msg["Subject"] = f"【Motion Blueprint Lab】{ep} 未按時完成發布"
        reason = HOLD_DESCRIPTION.get(status, "尚未取得四站公開憑證；請查發布紀錄。")
        body = f"{ep} 原定台灣時間 {stamp} 上片，{reason}\n未驗收不強制發布，也不跳集。完成四站公開後會另行通知。"
    else:
        label = "補發完成" if kind == "recovered" else "四站發布完成"
        msg["Subject"] = f"【Motion Blueprint Lab】{ep} {label}"
        urls = "\n".join(f"{site}: {proof['platforms'][site]['url']}" for site in SITES)
        body = f"{ep} 原定台灣時間 {stamp} 上片，現在已確認四個平台都公開：\n{urls}"
    msg.set_content(body)
    return msg

def deliver(config, msg):
    host,user,password,to = config
    # Failure before the mail transaction cannot have accepted the message.
    try:
        smtp = smtplib.SMTP_SSL(host, 465, timeout=20, context=ssl.create_default_context())
    except (OSError, smtplib.SMTPException):
        return "retryable"
    try:
        try:
            smtp.login(user, password)
        except (OSError, smtplib.SMTPException):
            return "retryable"
        try:
            refused = smtp.send_message(msg, from_addr=user, to_addrs=[to])
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError):
            return "retryable"
        except (OSError, smtplib.SMTPException):
            # Connection loss after DATA is ambiguous; do not resend.
            return "needs_reconciliation"
        return "retryable" if refused else "accepted"
    finally:
        smtp.close()

def main(preview):
    policy,rotation = read(POLICY),read(ROTATION)
    if policy.get("project") != "Motion Blueprint Lab" or policy.get("enabled") is not True:
        raise ValueError("NOTICE_POLICY_SCOPE")
    now=datetime.now(TZ)
    events=candidates(policy,rotation,load_receipt,now)
    config=mail_config()
    if not events:
        print("NO_OVERDUE_OR_RECOVERY_NOTICE")
        return
    api=None
    for ep,slot,kind,proof in events:
        path=keypath(ep,slot,kind)
        existing=read(path).get("state") if path.exists() else "missing"
        if existing not in RETRY:
            print("NOTICE_ALREADY_RECORDED",ep,kind,existing)
            continue
        if preview or config is None:
            print("PREVIEW_ONLY" if preview else "MAIL_CONFIGURATION_REQUIRED",ep,kind,slot.isoformat())
            continue
        status=""
        if kind=="missed":
            # Mail the known reason, but a read failure does not suppress the alert.
            try:
                api=api or DispatchApi(os.environ.get("MBL_MAKE_API_TOKEN","").strip())
                rows=[x["data"] for x in api.records(QUEUE) if x.get("data",{}).get("episode")==ep]
                if len(rows)==1:
                    status=rows[0].get("status","")
            except Exception:
                print("QUEUE_REASON_UNAVAILABLE",ep)
        msg=compose(ep,slot,kind,proof,status,config,now)
        LEDGER.mkdir(exist_ok=True)
        record={"episode":ep,"slot":slot.isoformat(),"kind":kind,
                "attempted_at":now.isoformat(),"state":"sending"}
        persist(path,record)
        record["state"]=deliver(config,msg)
        persist(path,record)
        print("NOTICE_RESULT",ep,kind,record["state"])

def test():
    policy={"anchor":{"episode":"EP10","previous_episode":"EP09","scheduled_slot":"2026-12-04T02:00:00+08:00"}}
    rotation={"fixed_examples":[{"episode":f"EP{n:02d}"} for n in (10,11,12)]}
    def receipt(ep,y,m,d,h):
        t=datetime(y,m,d,h,tzinfo=TZ).isoformat()
        return {"episode":ep,"publication_state":"complete","verified_at":t,
                "platforms":{s:{"id":"x","url":"https://example.com/x","status":"public_verified","verified_at":t,
                                "verification_method":"test"} for s in SITES}}
    receipts={"EP09":receipt("EP09",2026,12,2,3),"EP10":receipt("EP10",2026,12,4,8)}
    assert not candidates(policy,rotation,receipts.get,FIRST_SLOT+timedelta(minutes=59))
    events=candidates(policy,rotation,receipts.get,FIRST_SLOT+GRACE)
    assert [(x[0],x[2]) for x in events]==[("EP11","missed")]
    receipts["EP11"]=receipt("EP11",2026,12,7,5)
    events=candidates(policy,rotation,receipts.get,FIRST_SLOT+timedelta(hours=4))
    assert [(x[0],x[2]) for x in events]==[("EP11","recovered")]
    assert candidates(policy,rotation,receipts.get,datetime(2026,12,9,3,tzinfo=TZ))[-1][:3:2]==("EP12","missed")
    receipts["EP11"]=receipt("EP11",2026,12,7,2)
    assert candidates(policy,rotation,receipts.get,FIRST_SLOT+GRACE)[0][2]=="published"
    cfg=("smtp.example.com","from@example.com","test-secret","to@example.com")
    msg=compose(*events[0],"",cfg,FIRST_SLOT+GRACE)
    assert "補發完成" in msg["Subject"] and msg.get_content().count("https://example.com/x")==4
    assert "test-secret" not in msg.as_string()
    assert all(x not in RETRY for x in ("sending","needs_reconciliation","accepted"))
    print("NOTICE_SELF_TEST_PASS")

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--self-test",action="store_true")
    ap.add_argument("--preview",action="store_true")
    args=ap.parse_args()
    if args.self_test: test()
    else: main(args.preview)
