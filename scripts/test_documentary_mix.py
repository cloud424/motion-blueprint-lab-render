"""Regression for variable real footage and honest still disclosure."""
from copy import deepcopy
from documentary_mix import LABEL, release_source_count, motion_pass
from publication_copy import build, REPO

def fixtures(n):
    scenes=[]; ledger=[]; samples=[]; ids=[]
    for i in range(1,13):
        if i>9:
            s=dict(scene=i,kind="animation",mechanism=f"m{i}")
        elif i<=n:
            s=dict(scene=i,kind="real",source_id=f"real{i}")
            ids.append(s["source_id"])
            ledger.append(dict(id=s["source_id"],scene=i,duration_used_seconds=14.4583333333,
                 creator="Documentary original creator",url=f"https://example.org/source/{i}",
                 license="https://creativecommons.org/licenses/by/4.0/",modification="reframed"))
        else:
            s=dict(scene=i,kind="ai_still",asset_sha256=f"{i:064x}",gap_evidence_sha256="d"*64,
                   label=LABEL,label_pixel_review="passed",originality_review="passed",count_as_real_motion=False)
        scenes.append(s)
        samples.append(dict(scene=i,kind=s["kind"],motion_signal_pass=s["kind"]!="ai_still",
                            identity=s.get("asset_sha256",s.get("source_id",s.get("mechanism")))))
    data=dict(source_sha256="a"*64,real_source_ids=ids,duration_seconds=173.5,
              rights_evidence=dict(source_ledger=ledger),
              publication_copy=dict(title="EP11 | Test",sourceUrl=f"https://github.com/{REPO}/blob/main/episodes/EP11_R3_Release_QA.json"))
    if n<9:
        data["documentary_composition"]=dict(candidate_sha256="a"*64,scenes=scenes,actual_real_fraction=n/12)
    proof=dict(scene_count=12,scene_pass_count=n+3,samples=samples,motion_signal_gate="pass")
    return data, proof

for n in (0,4,6,8,9):
    q,p=fixtures(n)
    assert release_source_count(q)==n
    assert motion_pass(p,q.get("documentary_composition"))
    assert ("AI-generated reenactments" in build("EP11",q)[1])==(n<9)

q,p=fixtures(6)
for field,value in (("label_pixel_review","pending"),("asset_sha256","unknown"),("gap_evidence_sha256","unknown"),("count_as_real_motion",True)):
    broken=deepcopy(q);broken["documentary_composition"]["scenes"][7][field]=value
    try:release_source_count(broken)
    except ValueError:pass
    else:raise AssertionError(field)
p["samples"][7]["motion_signal_pass"]=True
assert not motion_pass(p,q["documentary_composition"])
q["rights_evidence"]["source_ledger"].pop()
try:release_source_count(q)
except ValueError:pass
else:raise AssertionError("missing credit passed")
print("DOCUMENTARY_MIX_TEST_PASS: multiple valid ratios; missing rights, pixels, provenance and fabricated motion rejected")
