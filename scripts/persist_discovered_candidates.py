#!/usr/bin/env python3
"""Append only new reviewed-provider candidate metadata to current main.

Keep existing annotations, exclusions, and frozen drafts; park only redundant metadata leads to leave room for fresh sources.
Never force push. Reconstruct each merge against latest main on conflict.
"""
import argparse, json, re, subprocess, time
from collections import Counter
from pathlib import Path
from urllib.parse import unquote,urlsplit
from source_provider_policy import CC_LICENSES
ROOT=Path("episodes")
ALLOWED={"wikimedia_commons":set(CC_LICENSES),"internet_archive":set(CC_LICENSES),"figshare":set(CC_LICENSES),"pexels":{"https://www.pexels.com/license/"}}

def read(p):return json.loads(p.read_text(encoding="utf-8"))
def write(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
def git(*a,check=True):return subprocess.run(["git",*a],check=check,timeout=90)
def source_url_key(url):
    # Commons file links can differ only by percent escaping, spaces or
    # trailing slash; explicit source exclusions must survive rediscovery.
    try:
        u=urlsplit(str(url))
        return (u.hostname or "").lower(),unquote(u.path).replace(" ","_").rstrip("/")
    except ValueError:
        return "",""

def active_rows(rows):
    return [x for x in rows if not x.get("skip_reason")]

def rotation_pool(rows):
    active=active_rows(rows)
    counts=Counter(x.get("stage") for x in active)
    result=[]
    for x in active:
        stage=x.get("stage","")
        # Leave at least two candidates per process role. Never rotate out
        # authored curation, reviewed footage, or guided media windows.
        if (stage.startswith("discovery_") and counts[stage]>2 and
            x.get("provider_metadata") and not any(x.get(k) for k in
            ("reviewed_proxy_window","source_window","government_rights_evidence","source_group"))):
            result.append(x)
            counts[stage]-=1
    return result

def protected_capacity(rows):
    return len(active_rows(rows))-min(8,len(rotation_pool(rows)))

def merge(current,proposals,used):
    rows=current["source_candidates"]
    ids={str(x["id"]) for x in rows}
    slugs={x["slug"] for x in rows}
    excluded={source_url_key(x.get("url","")) for x in current.get("excluded_research",[]) if x.get("url")}
    additions=[]
    active=len(active_rows(rows))
    rotating=iter(rotation_pool(rows)[:8])
    for x in proposals:
        sid=str(x.get("id",""));slug=x.get("slug","");provider=x.get("source_type")
        if not sid or sid in ids or sid in used or slug in slugs or source_url_key(x.get("url","")) in excluded:continue
        if not re.fullmatch(r"[a-z0-9_]+",slug) or x.get("skip_reason") or x.get("page_verified") is not True:continue
        if provider not in ALLOWED or x.get("license") not in ALLOWED[provider]:continue
        if not x.get("author") or not str(x.get("url","")).startswith("https://"):continue
        if not str(x.get("stage","")).startswith("discovery_"):continue
        if active>=30:
            displaced=next(rotating,None)
            if displaced is None:break
            displaced["skip_reason"]="Discovery rotation: redundant metadata-only lead; retained for review and dedup. Not a license or visual rejection."
            active-=1
        additions.append(x);ids.add(sid);slugs.add(slug);active+=1
    return additions

def main():
    # Capture only additions made in this runner, not the stale base manifest.
    proposals={}
    for p in sorted(ROOT.glob("EP*_Source_Candidates.json")):
        if not re.fullmatch(r"EP[0-9]{2,}_Source_Candidates.json",p.name):continue
        before=subprocess.run(["git","show","HEAD:"+str(p)],capture_output=True,text=True,timeout=30)
        if before.returncode:continue
        prev={str(x["id"]) for x in json.loads(before.stdout)["source_candidates"]}
        d=read(p)
        new=[x for x in d["source_candidates"] if str(x["id"]) not in prev]
        if new:proposals[str(p)]=new
    if not proposals:print("NO_NEW_CANDIDATES");return
    for attempt in range(3):
        # Only discard this runner's generated worktree candidate edits.
        git("restore","--worktree","--",*proposals)
        git("fetch","origin","main")
        git("checkout","--detach","origin/main")
        used=set()
        for p in ROOT.glob("EP*_R3_Release_QA.json"):used.update(str(x) for x in read(p).get("real_source_ids",[]))
        paths=[]
        for path,rows in proposals.items():
            p=Path(path);d=read(p);ep=d["episode"]
            assert re.fullmatch(r"EP[0-9]{2,}",ep) and p.name==ep+"_Source_Candidates.json"
            s=read(ROOT/(ep+"_Recovery_State.json"))
            if s.get("stage")!="source_acquisition" or s.get("approval")!="pending" or (Path("published")/(ep+".json")).exists() or s.get("render_provisioning")=="private_source_led_draft_ready":continue
            new=merge(d,rows,used)
            if new:
                d["source_candidates"]+=new;write(p,d);paths.append(path)
                print(ep,"MERGED_NEW_PROVIDER_CANDIDATES",len(new))
        if not paths:print("DISCOVERY_MERGE_NO_NEW_ELIGIBLE_CANDIDATES");return
        git("add","--",*paths)
        git("commit","-m","Append native licensed-source metadata against current main, no release approval")
        if git("push","origin","HEAD:main",check=False).returncode==0:
            print("SOURCE_DISCOVERY_MERGE_PERSISTED");return
        time.sleep(3*(attempt+1))
    raise SystemExit("Discovery merge not persisted; no force push; scheduled recovery continues")

def selftest():
    def row(s):return {"id":s,"slug":"pexels_"+s,"page_verified":True,"source_type":"pexels","license":"https://www.pexels.com/license/","stage":"discovery_craft","author":"creator","url":"https://www.pexels.com/video/example-"+s+"/"}
    old=row("1");old["skip_reason"]="owner exclusion"
    d={"source_candidates":[old,row("2")]}
    assert [x["id"] for x in merge(d,[row("1"),row("2"),row("3"),row("4")],{"4"})]==["3"]
    assert old["skip_reason"]=="owner exclusion"
    d["excluded_research"]=[{"url":"https://www.pexels.com/video/example-3","reason":"too short"}]
    assert merge(d,[row("3")],set())==[]
    assert source_url_key("https://commons.wikimedia.org/wiki/File:A%20B.ogv")==source_url_key("https://commons.wikimedia.org/wiki/File:A_B.ogv")
    capped=[dict(row(str(i)),provider_metadata={"example":True}) for i in range(30)]
    capped[0]["reviewed_proxy_window"]={"evidence":"retain"}
    d={"source_candidates":capped}
    assert protected_capacity(capped)==22
    assert [x["id"] for x in merge(d,[row("30")],set())]==["30"]
    assert not capped[0].get("skip_reason") and capped[1]["skip_reason"].startswith("Discovery rotation")
    assert not merge(d,[row("1")],set())
    assert protected_capacity([dict(row("1"),provider_metadata={"yes":1})])==1
    print("DISCOVERY_MERGE_SELF_TEST_PASS")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true")
    a=p.parse_args()
    if a.self_test:selftest()
    else:main()
