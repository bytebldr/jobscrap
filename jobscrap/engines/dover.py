"""Dover Public Careers API Direct Career Engine."""

from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine


class DoverEngine(BaseCareerEngine):
    name = "dover"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile) -> JobListing:
        job_id = str(item.get("id") or "")
        title = str(item.get("title") or "Untitled Opening").strip()
        locs = item.get("locations") or []
        if isinstance(locs, list) and locs:
            first = locs[0]
            location = str(first.get("name") or first.get("location") or "India") if isinstance(first, dict) else str(first)
        else:
            location = str(item.get("location") or "India")
        is_remote = bool(item.get("is_remote")) or "remote" in location.lower() or "remote" in title.lower()

        return JobListing(
            id=f"dover_{company.id}_{job_id}",
            source="dover",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("apply_url") or f"https://app.dover.com/apply/{company.ats_identifier or company.id}/{job_id}"),
            is_remote=is_remote,
            job_type="internship" if "intern" in title.lower() else "fulltime",
            department=item.get("department") or None,
            raw_metadata={"dover_id": job_id},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = self.session.get_sync(f"https://app.dover.com/api/v1/careers-page/{slug}/jobs")
        data = resp.json()
        items = data if isinstance(data, list) else data.get("results", data.get("jobs", []))
        return [self._parse_job(j, company) for j in items]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = await self.session.get_async(f"https://app.dover.com/api/v1/careers-page/{slug}/jobs")
        data = resp.json()
        items = data if isinstance(data, list) else data.get("results", data.get("jobs", []))
        return [self._parse_job(j, company) for j in items]
