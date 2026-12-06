"""Workable Public Board v3 Direct Career Engine with nextPage Pagination."""

import hashlib
import html
import re
from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine

MAX_PAGES = 50


def _clean_html(raw: Any) -> str:
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", html.unescape(str(raw)))
    return re.sub(r"\s+", " ", text).strip()[:3000]


class WorkableEngine(BaseCareerEngine):
    name = "workable"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, slug: str) -> JobListing:
        title = str(item.get("title") or "Untitled Opening").strip()
        raw_code = str(item.get("shortcode") or item.get("id") or "").strip()
        shortcode = raw_code or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()

        loc_obj = item.get("location") or {}
        if isinstance(loc_obj, dict):
            parts = [loc_obj.get("city"), loc_obj.get("region"), loc_obj.get("country")]
            location = ", ".join(str(p).strip() for p in parts if p)
        else:
            location = str(loc_obj or "").strip()

        is_remote = bool(item.get("remote")) or "remote" in location.lower() or "remote" in title.lower()
        if not location:
            location = "Remote" if is_remote else "India"

        url = str(item.get("url") or f"https://apply.workable.com/{slug}/j/{shortcode}/")
        emp = str(item.get("employment_type") or item.get("type") or "").lower()
        job_type = "internship" if "intern" in emp or "intern" in title.lower() else ("contract" if "contract" in emp else "fulltime")

        return JobListing(
            id=f"wk_{company.id}_{shortcode}",
            source="workable",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=url,
            description=_clean_html(item.get("description") or item.get("summary")),
            is_remote=is_remote,
            job_type=job_type,
            department=coerce_department(item.get("department")),
            posted_date=str(item.get("published") or "") or None,
            raw_metadata={"workable_shortcode": shortcode},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = f"https://apply.workable.com/api/v3/accounts/{slug}/jobs"
        all_jobs: List[JobListing] = []
        token = None
        for _ in range(MAX_PAGES):
            body: Dict[str, Any] = {"query": "", "location": [], "department": [], "worktype": [], "remote": []}
            if token:
                body["token"] = token
            resp = self.session.post_sync(url, headers={"Content-Type": "application/json"}, json=body)
            data = resp.json() or {}
            results = data.get("results") or []
            if not isinstance(results, list) or not results:
                break
            all_jobs.extend(self._parse_job(j, company, slug) for j in results)
            token = data.get("nextPage")
            if not token:
                break
        return all_jobs

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = f"https://apply.workable.com/api/v3/accounts/{slug}/jobs"
        all_jobs: List[JobListing] = []
        token = None
        for _ in range(MAX_PAGES):
            body: Dict[str, Any] = {"query": "", "location": [], "department": [], "worktype": [], "remote": []}
            if token:
                body["token"] = token
            resp = await self.session.post_async(url, headers={"Content-Type": "application/json"}, json=body)
            data = resp.json() or {}
            results = data.get("results") or []
            if not isinstance(results, list) or not results:
                break
            all_jobs.extend(self._parse_job(j, company, slug) for j in results)
            token = data.get("nextPage")
            if not token:
                break
        return all_jobs
