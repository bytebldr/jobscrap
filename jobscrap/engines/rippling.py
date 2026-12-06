"""Rippling ATS Public Board Direct Career Engine."""

from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine


class RipplingEngine(BaseCareerEngine):
    name = "rippling"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile) -> JobListing:
        job_id = str(item.get("uuid") or item.get("id") or "")
        title = str(item.get("name") or item.get("title") or "Untitled Opening").strip()
        loc_obj = item.get("workLocation") or item.get("location") or {}
        if isinstance(loc_obj, dict):
            location = str(loc_obj.get("label") or loc_obj.get("city") or "India")
        else:
            location = str(loc_obj or "India")
        is_remote = "remote" in location.lower() or "remote" in title.lower()
        dept = (item.get("department") or {}).get("label") if isinstance(item.get("department"), dict) else item.get("department")

        return JobListing(
            id=f"rippling_{company.id}_{job_id}",
            source="rippling",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("url") or f"https://ats.rippling.com/{company.ats_identifier or company.id}/jobs/{job_id}"),
            is_remote=is_remote,
            job_type="internship" if "intern" in title.lower() else "fulltime",
            department=dept,
            posted_date=str(item.get("createdAt") or "") or None,
            raw_metadata={"rippling_id": job_id},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = self.session.get_sync(f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs")
        data = resp.json()
        items = data if isinstance(data, list) else data.get("items", data.get("jobs", []))
        return [self._parse_job(j, company) for j in items]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = await self.session.get_async(f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs")
        data = resp.json()
        items = data if isinstance(data, list) else data.get("items", data.get("jobs", []))
        return [self._parse_job(j, company) for j in items]
