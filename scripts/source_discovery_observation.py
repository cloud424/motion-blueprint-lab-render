"""Translate bounded source-search observations without manufacturing completed-negative evidence.

Index search results and rights leads are not authoritative motion/coverage reviews.
Only a separately authenticated exact media review can yield a positive veto.
The adapter emits no completed-negative receipt and never assumes a collection
identity from a search host, creator display name or any provider field.
"""
import hashlib
import json
import re
from urllib.parse import urlsplit

from source_topic_fallback import COMMERCIAL, EP, SEARCH_FAMILIES, SLUG, is_hash

PROVIDERS = {
    "commons": ("commons.wikimedia.org", "/w/api.php", "wikimedia_commons"),
    "archive": ("archive.org", "/advancedsearch.php", "internet_archive"),
}
PARTIAL = "partial_review_verified_positive"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def need(state, reason):
    if not state:
        raise ValueError(reason)


def _no_duplicates(pairs):
    result = {}
    for k, v in pairs:
        need(k not in result, "DUPLICATE_JSON_KEY")
        result[k] = v
    return result


def interpret_index_probe(raw, manifest, required_roles):
    """Classify the exact first-party readbacks; this report is never a planner receipt."""
    need(type(raw) is bytes and 1 <= len(raw) <= 260000, "SCOUT_BODY_LIMIT")
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicates)
    need(isinstance(obj, dict) and obj.get("schema") == "mbl.provider-scout.v1"
         and obj.get("counts_toward_topic_switch") is False
         and isinstance(obj.get("episode"), str) and EP.fullmatch(obj["episode"])
         and is_hash(manifest) and manifest == obj.get("manifest_sha256"), "SCOUT_SCOPE_NOT_PINNED")
    roles = set(required_roles)
    need(2 <= len(roles) <= 24 and all(isinstance(k,str) and SLUG.fullmatch(k) for k in roles),
         "ROLE_SCOPE_INVALID")
    query_rows = obj.get("results")
    metadata = obj.get("item_metadata_verification")
    need(isinstance(query_rows, list) and 1 <= len(query_rows) <= 48
         and isinstance(metadata, list) and len(metadata) <= 400, "SCOUT_COVERAGE_SHAPE")
    index = {}
    for m in metadata:
        need(isinstance(m, dict) and isinstance(m.get("provider"), str)
             and m["provider"] in PROVIDERS and m.get("role") in roles, "UNBOUND_METADATA_ROW")
        candidate = m.get("page_id") if m["provider"] == "commons" else m.get("identifier")
        need(_valid_candidate(m["provider"], candidate), "BAD_CANDIDATE_ID")
        key = m["provider"], m["role"], candidate
        need(key not in index, "AMBIGUOUS_CANDIDATE_REVIEW")
        index[key] = m
    query_keys, matched, observations = set(), set(), []
    for row in query_rows:
        need(isinstance(row, dict) and row.get("provider") in PROVIDERS
             and row.get("role") in roles and isinstance(row.get("request"), str), "QUERY_SCOPE_INVALID")
        provider, role = row["provider"], row["role"]
        hostname, path, family = PROVIDERS[provider]
        u = urlsplit(row["request"])
        need(u.scheme == "https" and u.netloc == hostname and u.path == path
             and not u.fragment and bool(u.query), "WRONG_PROVIDER_QUERY_ORIGIN")
        qid = sha(row["request"].encode())
        key = provider, role, qid
        need(key not in query_keys, "DUPLICATE_BOUNDED_QUERY")
        query_keys.add(key)
        status = row.get("http")
        result = {"family": family, "role": role, "query_sha256": qid, "http": status,
                  "authentic_media_positive": 0, "completed_negative": False}
        if status != 200 or row.get("outcome") != "metadata_search_only":
            observations.append({**result, "observation": "provider_unavailable_or_unparsed"})
            continue
        sample = row.get("sample")
        returned,total = row.get("returned"),row.get("total")
        need(type(total) is int and type(returned) is int and 0 <= returned <= min(total, 50)
             and isinstance(sample,list) and len(sample) == returned and is_hash(row.get("response_sha256"))
             and row.get("exhaustive_archive_search") is False and row.get("usable_motion_verified") is False
             and row.get("rights_verified") is False, "SEARCH_EVIDENCE_CONTRADICTORY_OR_UNBOUND")
        seen, candidates = set(), []
        for m in sample:
            need(isinstance(m,dict),"INDEX_LANDING_RECORD_INVALID")
            candidate = m.get("id" if provider=="commons" else "identifier")
            need(_valid_candidate(provider,candidate) and candidate not in seen,"INVALID_OR_DUPLICATE_INDEX_ID")
            seen.add(candidate)
            review_key = provider, role, candidate
            reviewed = index.get(review_key)
            if reviewed is not None:
                matched.add(review_key)
            candidates.append({"id": candidate, "assessment": _rights_state(provider, reviewed)})
        observations.append({**result, "response_sha256": row["response_sha256"],
            "observation":"bounded_no_index_hits" if total == 0 else
                          "bounded_hits_metadata_only" if total == returned else "additional_index_hits_uninspected",
            "total_index_hits": total, "returned_index_hits": returned, "candidates": candidates})
    need(matched == set(index), "REVIEW_ROW_NOT_PRESENT_IN_SCOPED_SEARCH")
    return {"schema":"mbl.discovery_observation.v1", "episode":obj["episode"],
        "candidate_manifest_sha256":manifest,"scout_receipt_sha256":sha(raw),
        "observations":observations,"original_collections":[],
        "metadata_can_trigger_retopic":False,"content_or_licensing_review_remaining":True}


def _valid_candidate(provider, value):
    return type(value) is int and value > 0 if provider == "commons" else (
        isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,150}",value) is not None)


def _rights_state(provider, review):
    if review is None or review.get("http") != 200 or not is_hash(review.get("response_sha256")):
        return "item_metadata_unavailable"
    lic = (review.get("license_metadata") or {}).get("LicenseUrl") if provider == "commons" else review.get("declared_license")
    if not isinstance(lic, str) or not lic.startswith("https://"):
        return "commercial_rights_unverified"
    if lic not in COMMERCIAL:
        return "declared_license_not_on_channel_allowlist"
    return "declared_license_only_motion_and_ownership_unverified"


def encode_partial_positive(episode, topic, manifest, family, run_id, roles,
                            review_identifiers, authenticate_review):
    """Create an exact positive-only producer receipt from independently authenticated reviews.

    authenticate_review(review_sha) must resolve an immutable trusted review body,
    not accept input-supplied claims or a repository issue/comment. No receipt
    is produced unless the reviewed asset and exact topic/manifest/role agree.
    Signing, archive metadata and transport remain the trusted runner's job.
    """
    need(isinstance(episode,str) and EP.fullmatch(episode) and isinstance(topic,str) and SLUG.fullmatch(topic)
         and is_hash(manifest) and family in SEARCH_FAMILIES and type(run_id) is int and run_id > 0,
         "PARTIAL_POSITIVE_SCOPE")
    need(isinstance(roles,list) and 2<=len(roles)<=24 and len(roles)==len(set(roles)) and
         all(isinstance(x,str) and SLUG.fullmatch(x) for x in roles),"PARTIAL_REQUIRED_ROLES")
    need(isinstance(review_identifiers,list) and 1<=len(review_identifiers)<=24 and
         len(set(review_identifiers))==len(review_identifiers),"PARTIAL_REVIEW_REPLAY")
    originals, assets = set(), set()
    results = {k:{"status":"review_incomplete","completed_query_count":0} for k in roles}
    for h in review_identifiers:
        need(is_hash(h),"PARTIAL_REVIEW_ID_INVALID")
        raw=authenticate_review(h)
        need(type(raw) is bytes and 1<=len(raw)<=32768 and sha(raw)==h,"PARTIAL_REVIEW_BYTES_NOT_AUTHENTICATED")
        v=json.loads(raw.decode("utf-8"),object_pairs_hook=_no_duplicates)
        need(isinstance(v,dict) and v.get("schema")=="mbl.independent_motion_rights_review.v1"
             and (v.get("episode"),v.get("topic"),v.get("candidate_manifest_sha256"),v.get("family"))==
                 (episode,topic,manifest,family) and v.get("role") in results
             and v.get("commercial_derivatives_verified") is True and v.get("license") in COMMERCIAL
             and v.get("genuine_motion_verified") is True and v.get("ownership_verified") is True
             and is_hash(v.get("asset_sha256")) and v["asset_sha256"] not in assets
             and isinstance(v.get("original_collection"),str) and SLUG.fullmatch(v["original_collection"]),
             "PARTIAL_REVIEW_NOT_EXACT_RIGHTS_MOTION_AND_ORIGIN")
        originals.add(v["original_collection"])
        assets.add(v["asset_sha256"])
        k=v["role"]; n=results[k]["completed_query_count"]
        results[k]={"status":"verified_motion_available","completed_query_count":n+1}
    receipt={"schema":"mbl.provider_search_receipt.v1","episode":episode,"topic":topic,
       "candidate_manifest_sha256":manifest,"family":family,"run_id":run_id,"status":PARTIAL,
       "pending_review":sum(q["status"]=="review_incomplete" for q in results.values()),
       "provider_errors":[],"role_results":results,"original_collections":sorted(originals),
       "independent_review_sha256":sorted(review_identifiers),"can_supply_negative":False}
    raw=json.dumps(receipt,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    return raw, {**receipt, "raw_evidence_sha256":sha(raw)}
