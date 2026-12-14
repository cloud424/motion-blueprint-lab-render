"""Narrow bounded support for exact long archival originals, not general cap changes."""
import math
import re

DEFAULT_CAP=380_000_000
ARCHIVAL_CAP=850_000_000
TOTAL_ARCHIVAL_BUDGET=1_350_000_000
_ALLOWED={"https://creativecommons.org/licenses/by/3.0/","https://creativecommons.org/licenses/by/4.0/",
          "https://creativecommons.org/publicdomain/zero/1.0/"}


def _request_pin(item):
    pin=item.get("reviewed_large_original")
    if pin is None:return None
    if item.get("source_type")!="wikimedia_commons" or item.get("license") not in _ALLOWED:
        raise ValueError("large original is only for a freely licensed Commons file")
    if not isinstance(pin,dict) or set(pin)!={"bytes","sha1","page_id"}:
        raise ValueError("large original limit needs exact Commons identity")
    total,digest,page=pin["bytes"],pin["sha1"],pin["page_id"]
    if type(total) is not int or not DEFAULT_CAP<total<=ARCHIVAL_CAP or not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{40}",digest) or type(page) is not int or page<=0:
        raise ValueError("large original is malformed or over the file budget")
    if not str(item.get("url","")).startswith("https://commons.wikimedia.org/wiki/File:") or not item.get("file_name") or not item.get("author"):
        raise ValueError("large original needs Commons file attribution")
    w=item.get("source_window")
    if not isinstance(w,dict) or not str(w.get("basis","")).strip():
        raise ValueError("pre-reviewed contiguous source interval required before this download")
    start,length=w.get("start_seconds"),w.get("duration_seconds")
    if type(start) not in (int,float) or type(length) not in (int,float) or not math.isfinite(start) or not math.isfinite(length) or not 0<=start<=14400 or not 14.5<=length<=120:
        raise ValueError("large original source interval out of scope")
    return pin


def validate_batch(items):
    active=[item for item in items if item.get("reviewed_large_original") is not None and not item.get("skip_reason")]
    if len(active)>2:raise ValueError("at most two pinned archival originals per acquisition run")
    pins=[_request_pin(x) for x in active]
    if len({x["sha1"] for x in pins})!=len(pins) or sum(x["bytes"] for x in pins)>TOTAL_ARCHIVAL_BUDGET:
        raise ValueError("archival originals exceed aggregate byte budget or repeat")
    return True


def media_cap(item, fresh_commons_meta):
    requested=_request_pin(item)
    if requested is None:return DEFAULT_CAP
    if not isinstance(fresh_commons_meta,dict) or fresh_commons_meta.get("provider")!="wikimedia_commons" or any(
       fresh_commons_meta.get(k)!=v or type(fresh_commons_meta[k]) is not type(v)
       for k,v in requested.items()):
        raise ValueError("live Commons identity does not match pre-reviewed archival file")
    return requested["bytes"]
