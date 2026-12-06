"""Darwinbox Public Candidate Career Engine (India Enterprise)."""

from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine


class DarwinboxEngine(BaseCareerEngine):
    name = "darwinbox"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, slug: str) -> JobListing:
        job_id = str(item.get("id") or item.get("job_id") or "")
        title = str(item.get("title") or item.get("job_title") or "Untitled Opening").strip()
        location = str(item.get("location") or item.get("city") or "India")
        is_remote = "remote" in location.lower() or "remote" in title.lower()

        return JobListing(
            id=f"dbox_{company.id}_{job_id}",
            source="darwinbox",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("apply_url") or f"https://{slug}.darwinbox.in/ms/candidate/careers/{job_id}"),
            is_remote=is_remote,
            job_type="internship" if "intern" in title.lower() else "fulltime",
            department=item.get("department") or None,
            posted_date=str(item.get("created_on") or item.get("posted_date") or "") or None,
            raw_metadata={"darwinbox_id": job_id},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = company.api_endpoint or f"https://{slug}.darwinbox.in/ms/candidateapi/job"
        resp = self.session.get_sync(url)
        data = resp.json() or {}
        items = data.get("message", data.get("jobs", [])) if isinstance(data, dict) else data
        if not isinstance(items, list):
            items = []
        return [self._parse_job(j, company, slug) for j in items]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = company.api_endpoint or f"https://{slug}.darwinbox.in/ms/candidateapi/job"
        resp = await self.session.get_async(url)
        data = resp.json() or {}
        items = data.get("message", data.get("jobs", [])) if isinstance(data, dict) else data
        if not isinstance(items, list):
            items = []
        return [self._parse_job(j, company, slug) for j in items]
