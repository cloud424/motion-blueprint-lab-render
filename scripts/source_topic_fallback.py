"""Fail-closed private editorial fallback for the MBL release head.

This planner performs no Git, Make or Drive writes. Its caller must provide
fresh authoritative readbacks, immutable independently verified search
receipts, and the exact verified backup asset bundle.
Publish, replace or archive nothing solely because this planner emits a plan.
"""
from datetime import timedelta
import hashlib
import json
import re
from urllib.parse import urlsplit

SHA = re.compile(r"[a-f0-9]{64}")
SLUG = re.compile(r"[a-z][a-z0-9_]{1,78}")
EP = re.compile(r"EP[0-9]{2,}")
SITES = {"youtube", "facebook", "instagram", "tiktok"}
COMMERCIAL = {
    "https://creativecommons.org/licenses/by/2.0/",
    "https://creativecommons.org/licenses/by/3.0/",
    "https://creativecommons.org/licenses/by/4.0/",
    "https://creativecommons.org/publicdomain/zero/1.0/",
}
SEARCH_FAMILIES = {"wikimedia_commons", "internet_archive", "figshare",
                   "institutional_collection", "authentic_demonstration"}


class Blocked(ValueError):
    pass


def want(condition, reason):
    if not condition:
        raise Blocked(reason)


def sha(doc):
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False).encode()).hexdigest()


def is_hash(value):
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def https(value):
    if not isinstance(value, str):
        return False
    u = urlsplit(value)
    return u.scheme == "https" and bool(u.hostname) and not u.username and not u.password


def verified_search_origins(summary, load_verified_search):
    """Require actual trusted receipt bytes, not just a summary digest-shaped value.

    The caller supplies a reader scoped to verified, immutable provider audit
    receipts. A receipt lists original collection identities (not mirror hosts
    or search interfaces) and authentic provider outcomes. It cannot be
    generated from a proposed editorial summary or a workflow exit code.
    """
    raw = load_verified_search(summary["run_id"], summary["raw_evidence_sha256"])
    if type(raw) is not bytes or not 1 <= len(raw) <= 262144:
        return None
    if hashlib.sha256(raw).hexdigest() != summary["raw_evidence_sha256"]:
        return None

    def no_duplicate_object_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate receipt key")
            result[key] = value
        return result

    try:
        receipt = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicate_object_keys)
    except (ValueError, RecursionError):
        return None
    fields = ("episode", "topic", "candidate_manifest_sha256", "family", "run_id",
              "status", "pending_review", "provider_errors", "role_results")
    if not isinstance(receipt, dict) or receipt.get("schema") != "mbl.provider_search_receipt.v1":
        return None
    if any(k not in receipt for k in fields) or sha({k: receipt[k] for k in fields}) != sha({k: summary[k] for k in fields}):
        return None
    if summary.get("status")=="partial_review_verified_positive":
        refs=receipt.get("independent_review_sha256")
        if (receipt.get("can_supply_negative") is not False or not isinstance(refs,list) or
                not 1<=len(refs)<=24 or not all(is_hash(x) for x in refs) or len(refs)!=len(set(refs))
                or refs!=summary.get("independent_review_sha256")):
            return None
    names = receipt.get("original_collections")
    if not isinstance(names, list) or not 1 <= len(names) <= 24:
        return None
    if not all(isinstance(n, str) and SLUG.fullmatch(n) for n in names) or len(names) != len(set(names)):
        return None
    return frozenset(names)


def source_failures(rounds, ep, topic, exact_manifest_sha, required_roles, load_verified_search):
    """Accept only distinct completed searches, not empty jobs or pending leads."""
    want(is_hash(exact_manifest_sha), "SOURCE_MANIFEST_IDENTITY_MISSING")
    roles = set(required_roles)
    want(len(roles) >= 2 and all(isinstance(k, str) and SLUG.fullmatch(k) for k in roles),
         "MISSING_CORE_PROCESS_COVERAGE_DEFINITION")
    qualifying = []
    verified = set()
    seen_runs = {}
    for r in rounds:
        if not isinstance(r, dict) or r.get("episode") != ep or r.get("topic") != topic:
            continue
        if r.get("candidate_manifest_sha256") != exact_manifest_sha or r.get("family") not in SEARCH_FAMILIES:
            continue
        # A well-authenticated positive from an incomplete search vetoes a
        # replacement of that exact role without being counted as a round.
        # An HTTP 200, permissive license label or unchecked clip cannot do so.
        if r.get("status") == "partial_review_verified_positive":
            if (type(r.get("pending_review")) is not int or r["pending_review"]<0
                    or not isinstance(r.get("provider_errors"),list)
                    or not is_hash(r.get("raw_evidence_sha256"))
                    or type(r.get("run_id")) is not int or r["run_id"]<=0
                    or r.get("can_supply_negative") is not False):
                continue
            outcome=r.get("role_results")
            if (not isinstance(outcome,dict) or set(outcome)!=roles
                    or any(not isinstance(v,dict) for v in outcome.values())
                    or sum(v.get("status")=="review_incomplete" for v in outcome.values())!=r["pending_review"]):
                continue
            partial=set()
            for role,v in outcome.items():
                n=v.get("completed_query_count")
                if type(n) is not int or (v.get("status"),n) not in {("review_incomplete",0)} and not (
                        v.get("status")=="verified_motion_available" and n>0):
                    break
                if v["status"]=="verified_motion_available":
                    partial.add(role)
            else:
                if not partial:
                    continue
                digest=sha(r)
                prior=seen_runs.setdefault(r["run_id"],digest)
                want(prior==digest,"CONFLICTING_SOURCE_SEARCH_RUN_EVIDENCE")
                want(verified_search_origins(r,load_verified_search) is not None,"PARTIAL_POSITIVE_RECEIPT_NOT_VERIFIED")
                verified.update(partial)
            continue
        if r.get("status") not in {"complete_no_commercial_core_footage", "complete_commercial_core_footage_available"} or type(r.get("pending_review")) is not int or r["pending_review"] != 0:
            continue
        if r.get("provider_errors") != [] or not is_hash(r.get("raw_evidence_sha256")):
            continue
        if type(r.get("run_id")) is not int or r["run_id"] <= 0:
            continue
        outcome = r.get("role_results")
        if not isinstance(outcome, dict) or not roles.issubset(outcome):
            continue
        absent, present = set(), set()
        for k in roles:
            v = outcome[k]
            if not isinstance(v, dict) or v.get("status") not in {"none_viable", "verified_motion_available"}:
                break
            if type(v.get("completed_query_count")) is not int or v["completed_query_count"] < 1:
                break
            if v["status"] == "none_viable":
                absent.add(k)
            else:
                present.add(k)
        else:
            # Count results only for the same exact manifest. Any valid positive
            # must win over an earlier negative for that same role.
            signature = sha(r)
            prior = seen_runs.setdefault(r["run_id"], signature)
            want(prior == signature, "CONFLICTING_SOURCE_SEARCH_RUN_EVIDENCE")
            origins = verified_search_origins(r, load_verified_search)
            want(origins is not None, "SOURCE_SEARCH_RECEIPT_NOT_VERIFIED")
            status_matches = (r["status"] == "complete_no_commercial_core_footage" and bool(absent)
                              or r["status"] == "complete_commercial_core_footage_available" and bool(present))
            want(status_matches, "SOURCE_SEARCH_STATUS_CONTRADICTS_ROLE_OUTCOMES")
            verified.update(present)
            if absent and r["status"] == "complete_no_commercial_core_footage":
                qualifying.append((r, absent, origins))
    for i,(a,absent_a,origins_a) in enumerate(qualifying):
        for b,absent_b,origins_b in qualifying[i+1:]:
            missing = (absent_a & absent_b) - verified
            if (a["family"] != b["family"] and origins_a.isdisjoint(origins_b)
                    and a["run_id"] != b["run_id"]
                    and a["raw_evidence_sha256"] != b["raw_evidence_sha256"] and missing):
                return {"rounds":[a["raw_evidence_sha256"], b["raw_evidence_sha256"]],
                        "still_missing_roles":sorted(missing)}
    raise Blocked("TWO_INDEPENDENT_COMPLETED_SEARCHES_REQUIRED")


def backup_exact(b, permitted_topics, unavailable, reject_digests, verify_asset):
    key=b.get("topic")
    want(isinstance(key,str) and SLUG.fullmatch(key) and key in permitted_topics
         and key not in unavailable, "BACKUP_NOT_UNUSED_SAME_LANE")
    roles=b.get("required_roles")
    want(isinstance(roles,list) and len(roles)>=2 and len(roles)==len(set(roles))
         and all(isinstance(r,str) and SLUG.fullmatch(r) for r in roles), "BACKUP_CORE_ROLES_MISSING")
    want(is_hash(b.get("research_evidence_sha256")) and
         isinstance(b.get("science_references"),list) and len(b["science_references"])>=2
         and all(https(u) for u in b["science_references"]), "BACKUP_SCIENCE_EVIDENCE_MISSING")
    clips=b.get("clips")
    want(isinstance(clips,list) and 2<=len(clips)<=30,"BACKUP_REAL_MOTION_NOT_REVIEWED")
    unique, use, references, records = set(), set(), set(), []
    for c in clips:
        h=c.get("sha256")
        want(is_hash(h) and h not in reject_digests and h not in unique and c.get("role") in roles
             and c.get("kind")=="genuine_moving_video" and c.get("rights_review")=="commercial_derivatives_verified"
             and isinstance(c.get("creator"),str) and c["creator"].strip()
             and https(c.get("url")) and c["url"].rstrip("/") not in references
             and c.get("license") in COMMERCIAL and is_hash(c.get("independent_review_sha256"))
             and verify_asset(c) is True, "BACKUP_EXACT_MOTION_OR_RIGHTS_UNPROVEN")
        unique.add(h); use.add(c["role"]); references.add(c["url"].rstrip("/"))
        records.append({k:c[k] for k in ("sha256","role","url","creator","license","independent_review_sha256")})
    want(use==set(roles), "BACKUP_CORE_PROCESS_NOT_COMPLETE")
    return key,records


def plan_replacement(rotation, state, exact_manifest_sha, core_roles, search_rounds,
                     backup, receiving_readback, now, *, verify_asset, load_verified_search=None):
    ep=state.get("episode")
    want(isinstance(ep,str) and EP.fullmatch(ep) and int(ep[2:])>=13
         and state.get("stage")=="source_acquisition" and state.get("approval")=="pending"
         and state.get("four_site_public_verified") is False
         and state.get("topic_lock") in (None,False)
         and state.get("publishing_queue_status")=="not_provisioned_no_real_id"
         and not any(state.get(k) for k in ("make_queue","latest_candidate","dispatch_intent","release_authorization")),
         "OLD_PUBLISH_OR_OWNER_LOCK_DO_NOT_SWITCH")
    rows=rotation["fixed_examples"]
    entries=[r for r in rows if r.get("episode")==ep]
    want(len(entries)==1,"ROTATION_EPISODE_AMBIGUOUS")
    prior=entries[0]; lane=prior["lane"]; topic=prior["topic"]
    want(prior.get("owner_lock") in (None,False) and backup.get("lane")==lane,
         "EDITORIAL_OWNER_LOCK_OR_WRONG_LANE")
    if lane=="traditional_manufacturing":
        permitted={x["topic_key"]:x for x in rotation["traditional_manufacturing_topic_pool"]
                   if not x.get("already_published")}
    else:
        permitted={x["topic_key"]:x for x in rotation.get("modern_engineering_topic_pool",[])
                   if not x.get("already_published")}
    want(isinstance(receiving_readback,dict) and receiving_readback.get("head")==ep
         and receiving_readback.get("episode")==ep and receiving_readback.get("queue_exists") is False
         and receiving_readback.get("master_lock_exists") is False
         and receiving_readback.get("production_running") is False
         and receiving_readback.get("publication_result_uncertain") is False
         and isinstance(receiving_readback.get("site_attempts"),dict)
         and set(receiving_readback["site_attempts"]) == SITES
         and all(value is False for value in receiving_readback["site_attempts"].values())
         and isinstance(receiving_readback.get("completed_topic_keys"),list)
         and isinstance(receiving_readback.get("retired_topic_keys"),list)
         and is_hash(receiving_readback.get("readback_sha256")),
         "PUBLICATION_OR_CONCURRENT_PRODUCTION_NOT_CLEAR")
    want(now.utcoffset() is not None and receiving_readback["checked_at"].utcoffset() is not None
         and timedelta() <= now-receiving_readback["checked_at"] <= timedelta(minutes=5),
         "STALE_SWITCH_SAFETY_READBACK")
    want(callable(load_verified_search), "TRUSTED_SOURCE_SEARCH_READER_REQUIRED")
    failed=source_failures(search_rounds,ep,topic,exact_manifest_sha,core_roles,load_verified_search)
    unavailable={r["topic"] for r in rows}|set(receiving_readback["completed_topic_keys"])|set(receiving_readback["retired_topic_keys"])
    reuse=receiving_readback.get("excluded_media_sha256")
    want(isinstance(reuse,list) and all(is_hash(x) for x in reuse),"OLD_MEDIA_REUSE_READBACK_MISSING")
    key, clips=backup_exact(backup,permitted,unavailable,set(reuse),verify_asset)
    title=permitted[key]["en"]
    ident=sha({"episode":ep,"topic":key,"clips":clips,"evidence":backup["research_evidence_sha256"]})
    slug=f"{key}_{ident[:12]}"
    # Fresh object by construction: don't migrate any release approval, links,
    # narrator payload, cache IDs, render receipts, previous source SHA or queue.
    replacement={"episode":ep,"topic":title,"topic_key":key,"lane":lane,
                 "source_revision_sha256":ident,"source_key":f"motionblueprintlab:{ep}:{slug}",
                 "status":"new_private_source_led_provisioning_required","stage":"source_acquisition",
                 "approval":"pending","four_site_public_verified":False,
                 "publishing_queue_status":"not_provisioned_no_real_id","qa_status":"pending_all_media_checks"}
    return {"status":"SAFE_TO_PROVISION_NEW_PRIVATE_TOPIC","episode":ep,
            "precondition_rotation_sha256":sha(rotation),"precondition_state_sha256":sha(state),
            "no_attempts_readback_sha256":receiving_readback["readback_sha256"],
            "archive":{"episode":ep,"topic":topic,"candidate_manifest_sha256":exact_manifest_sha,
                       "state_sha256":sha(state),"preserve_all_bytes":True},
            "reason":failed,"rotation_entry":{"episode":ep,"lane":lane,"topic":key,
                "state":"replacement_private_provisioning_pending"},
            "new_state":replacement,"reviewed_core_assets":clips,
            "old_queue_reused":False,"publication_allowed":False}

