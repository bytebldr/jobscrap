"""BambooHR Public Careers JSON Direct Career Engine."""

import hashlib
from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine


class BambooHREngine(BaseCareerEngine):
    name = "bamboohr"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, slug: str) -> JobListing:
        title = str(item.get("jobOpeningName") or "Untitled Opening").strip()
        raw_id = str(item.get("id") or "").strip()
        job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()

        loc = item.get("location") or {}
        if isinstance(loc, dict):
            parts = [loc.get("city"), loc.get("state"), loc.get("country")]
            location = ", ".join(str(p).strip() for p in parts if p)
        else:
            location = str(loc or "").strip()

        is_remote = bool(item.get("isRemote")) or "remote" in location.lower() or "remote" in title.lower()
        if not location:
            location = "Remote" if is_remote else "India"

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
            department=coerce_department(item.get("departmentLabel")),
            raw_metadata={"bamboohr_id": job_id},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = self.session.get_sync(f"https://{slug}.bamboohr.com/careers/list")
        data = resp.json() or {}
        items = data.get("result") or []
        if not isinstance(items, list):
            items = []
        return [self._parse_job(j, company, slug) for j in items]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        resp = await self.session.get_async(f"https://{slug}.bamboohr.com/careers/list")
        data = resp.json() or {}
        items = data.get("result") or []
        if not isinstance(items, list):
            items = []
        return [self._parse_job(j, company, slug) for j in items]
