"""BambooHR Public Careers JSON Direct Career Engine."""

from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine


class BambooHREngine(BaseCareerEngine):
    name = "bamboohr"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, slug: str) -> JobListing:
        job_id = str(item.get("id") or "")
        title = str(item.get("jobOpeningName") or "Untitled Opening").strip()
        loc = item.get("location") or {}
        if isinstance(loc, dict):
            parts = [loc.get("city"), loc.get("state"), loc.get("country")]
            location = ", ".join(str(p).strip() for p in parts if p) or "India"
        else:
            location = str(loc or "India")
        is_remote = bool(item.get("isRemote")) or "remote" in location.lower() or "remote" in title.lower()
        emp = str(item.get("employmentStatusLabel") or "").lower()
        job_type = "internship" if "intern" in emp or "intern" in title.lower() else ("contract" if "contract" in emp else "fulltime")

        return JobListing(
            id=f"bamboo_{company.id}_{job_id}",
            source="bamboohr",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=f"https://{slug}.bamboohr.com/careers/{job_id}",
            is_remote=is_remote,
            job_type=job_type,
            department=item.get("departmentLabel") or None,
            raw_metadata={"bamboohr_id": job_id},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = self.session.get_sync(f"https://{slug}.bamboohr.com/careers/list")
        items = (resp.json() or {}).get("result", [])
        return [self._parse_job(j, company, slug) for j in items]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = await self.session.get_async(f"https://{slug}.bamboohr.com/careers/list")
        items = (resp.json() or {}).get("result", [])
        return [self._parse_job(j, company, slug) for j in items]
