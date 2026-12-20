"""SmartRecruiters Public Postings Direct Career Engine with Pagination."""

from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine

MAX_PAGES = 20
PAGE_SIZE = 100


class SmartRecruitersEngine(BaseCareerEngine):
    name = "smartrecruiters"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile) -> JobListing:
        title = str(item.get("name") or "Untitled Opening").strip()
        job_id = str(item.get("id") or "").strip() or "job"

        loc_data = item.get("location") or {}
        if not isinstance(loc_data, dict):
            loc_data = {}
        city = str(loc_data.get("city") or "").strip()
        country = str(loc_data.get("country") or "India").strip() or "India"
        location = f"{city}, {country}".strip(", ") if city else country
        is_remote = bool(loc_data.get("remote")) or "remote" in location.lower() or "remote" in title.lower()

        token = company.ats_identifier or company.id
        url = f"https://jobs.smartrecruiters.com/{token}/{job_id}"

        dept_data = item.get("department")
        dept = dept_data.get("label") if isinstance(dept_data, dict) else (str(dept_data) if dept_data else None)
        emp_data = item.get("typeOfEmployment")
        emp_type = emp_data.get("label", "Full-time") if isinstance(emp_data, dict) else str(emp_data or "Full-time")

        return JobListing(
            id=f"sr_{company.id}_{job_id}",
            source="smartrecruiters",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=url,
            is_remote=is_remote,
            job_type="internship" if "intern" in emp_type.lower() else "fulltime",
            department=dept,
            posted_date=str(item.get("releasedDate") or "") or None,
            raw_metadata={"smartrecruiters_id": job_id},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        token = company.ats_identifier or company.id
        all_jobs: List[JobListing] = []
        offset = 0

        for _ in range(MAX_PAGES):
            url = f"https://api.smartrecruiters.com/v1/companies/{token}/postings?limit={PAGE_SIZE}&offset={offset}"
            resp = self.session.get_sync(url)
            data = resp.json()
            postings = data.get("content", [])
            if not postings:
                break
            all_jobs.extend(self._parse_job(p, company) for p in postings)
            total_found = int(data.get("totalFound") or len(postings))
            offset += len(postings)
            if offset >= total_found or len(postings) < PAGE_SIZE:
                break

        return all_jobs

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        token = company.ats_identifier or company.id
        all_jobs: List[JobListing] = []
        offset = 0

        for _ in range(MAX_PAGES):
            url = f"https://api.smartrecruiters.com/v1/companies/{token}/postings?limit={PAGE_SIZE}&offset={offset}"
            resp = await self.session.get_async(url)
            data = resp.json()
            postings = data.get("content", [])
            if not postings:
                break
            all_jobs.extend(self._parse_job(p, company) for p in postings)
            total_found = int(data.get("totalFound") or len(postings))
            offset += len(postings)
            if offset >= total_found or len(postings) < PAGE_SIZE:
                break

        return all_jobs
