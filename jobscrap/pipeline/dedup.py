"""Token-based Jaccard Similarity and Deduplication."""

import re
from typing import Any, Dict, List, Set
import urllib.parse
import uuid
from jobscrap.core.models import JobListing

_TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "gh_src", "lever-source", "ref", "source"}


def strip_tracking_params(url: str) -> str:
    """Remove analytics/tracking query parameters while preserving job IDs like gh_jid."""
    if not url or "?" not in url:
        return url
    try:
        parsed = urllib.parse.urlparse(url)
        pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        kept = [(k, v) for k, v in pairs if k.lower() not in _TRACKING_PARAMS and not k.lower().startswith("utm_")]
        return urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(kept)))
    except Exception:
        return url

def tokenize(text: str) -> Set[str]:
    return set(re.findall(r"\w+", text.lower()))

def jaccard_score(set1: Set[str], set2: Set[str]) -> float:
    if not set1 or not set2:
        return 0.0
    return len(set1 & set2) / len(set1 | set2)

def deduplicate_jobs(jobs: List[JobListing], threshold: float = 0.75) -> List[JobListing]:
    """
    Groups and clusters duplicate job postings using Jaccard token similarity
    bucketed by company for O(N * k) scaling.
    """
    buckets: Dict[str, List[tuple[JobListing, Set[str]]]] = {}

    for job in jobs:
        job.url = strip_tracking_params(job.url)
        tokens = tokenize(f"{job.title} {job.company} {job.location}")
        bucket_key = (job.company or "").strip().lower()
        pool = buckets.setdefault(bucket_key, [])
        matched_group = None
        for cand, cand_tokens in pool:
            if jaccard_score(tokens, cand_tokens) >= threshold:
                matched_group = cand.dedup_group_id or cand.id
                cand.dedup_group_id = matched_group
                break

        job.dedup_group_id = matched_group or str(uuid.uuid4())
        pool.append((job, tokens))

    # Keep unique by dedup_group_id, preferring primary direct ATS sources over custom/third-party portals
    grouped: Dict[str, JobListing] = {}
    for job in jobs:
        gid = job.dedup_group_id or job.id
        if gid not in grouped:
            grouped[gid] = job
        else:
            # If existing is not primary ATS and incoming is primary ATS, prioritize ATS
            if grouped[gid].source_type != "ats" and job.source_type == "ats":
                grouped[gid] = job

    return list(grouped.values())
