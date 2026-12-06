"""Dover Public Careers API Direct Career Engine."""

import hashlib
import html
import re
from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine


def _clean_html(raw: Any) -> str:
    if not raw:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(str(raw)))).strip()[:3000]


class DoverEngine(BaseCareerEngine):
    name = "dover"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile) -> JobListing:
        title = str(item.get("title") or "Untitled Opening").strip()
        raw_id = str(item.get("id") or "").strip()
        job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()

        locs = item.get("locations") or []
        if isinstance(locs, list) and locs:
            first = locs[0]
            location = str(first.get("name") or first.get("location") or "").strip() if isinstance(first, dict) else str(first).strip()
        else:
            location = str(item.get("location") or "").strip()

        is_remote = bool(item.get("is_remote")) or "remote" in location.lower() or "remote" in title.lower()
        if not location:
            location = "Remote" if is_remote else "India"

        return JobListing(
            id=f"dover_{company.id}_{job_id}",
            source="dover",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("apply_url") or f"https://app.dover.com/apply/{company.ats_identifier or company.id}/{job_id}"),
            description=_clean_html(item.get("description") or item.get("description_html")),
            is_remote=is_remote,
            job_type="internship" if "intern" in title.lower() else "fulltime",
            department=coerce_department(item.get("department")),
            raw_metadata={"dover_id": job_id},
        )

    def _extract_items(self, data: Any) -> List[Dict[str, Any]]:
        if not data:
            return []
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            items = data.get("results") or data.get("jobs") or []
            return items if isinstance(items, list) else []
        return []

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = self.session.get_sync(f"https://app.dover.com/api/v1/careers-page/{slug}/jobs")
        return [self._parse_job(j, company) for j in self._extract_items(resp.json())]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = await self.session.get_async(f"https://app.dover.com/api/v1/careers-page/{slug}/jobs")
        return [self._parse_job(j, company) for j in self._extract_items(resp.json())]
