"""Rippling ATS Public Board Direct Career Engine."""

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


class RipplingEngine(BaseCareerEngine):
    name = "rippling"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile) -> JobListing:
        title = str(item.get("name") or item.get("title") or "Untitled Opening").strip()
        raw_id = str(item.get("uuid") or item.get("id") or "").strip()
        job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()

        loc_obj = item.get("workLocation") or item.get("location") or {}
        if isinstance(loc_obj, dict):
            location = str(loc_obj.get("label") or loc_obj.get("city") or "").strip()
        else:
            location = str(loc_obj or "").strip()

        is_remote = "remote" in location.lower() or "remote" in title.lower()
        if not location:
            location = "Remote" if is_remote else "India"

        return JobListing(
            id=f"rippling_{company.id}_{job_id}",
            source="rippling",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("url") or f"https://ats.rippling.com/{company.ats_identifier or company.id}/jobs/{job_id}"),
            description=_clean_html(item.get("descriptionHtml") or item.get("description")),
            is_remote=is_remote,
            job_type="internship" if "intern" in title.lower() else "fulltime",
            department=coerce_department(item.get("department")),
            posted_date=str(item.get("createdAt") or "") or None,
            raw_metadata={"rippling_id": job_id},
        )

    def _extract_items(self, data: Any) -> List[Dict[str, Any]]:
        if not data:
            return []
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            items = data.get("items") or data.get("jobs") or []
            return items if isinstance(items, list) else []
        return []

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = self.session.get_sync(f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs")
        return [self._parse_job(j, company) for j in self._extract_items(resp.json())]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = await self.session.get_async(f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs")
        return [self._parse_job(j, company) for j in self._extract_items(resp.json())]
