"""Zoho Recruit Public Career Portal Engine (India Mid-Market & Enterprise)."""

from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine


class ZohoRecruitEngine(BaseCareerEngine):
    name = "zohorecruit"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, slug: str) -> JobListing:
        job_id = str(item.get("id") or "")
        title = str(item.get("Posting_Title") or item.get("Job_Opening_Name") or item.get("title") or "Untitled Opening").strip()
        city = item.get("City") or ""
        country = item.get("Country") or "India"
        location = f"{city}, {country}".strip(", ") if city else str(item.get("location") or country)
        is_remote = bool(item.get("Remote_Job")) or "remote" in location.lower() or "remote" in title.lower()
        emp = str(item.get("Job_Type") or "").lower()
        job_type = "internship" if "intern" in emp or "intern" in title.lower() else ("contract" if "contract" in emp else "fulltime")

        return JobListing(
            id=f"zoho_{company.id}_{job_id}",
            source="zohorecruit",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("Job_Opening_URL") or f"https://{slug}.zohorecruit.in/jobs/Careers/{job_id}"),
            is_remote=is_remote,
            job_type=job_type,
            department=item.get("Department_Name") or None,
            posted_date=str(item.get("Date_Opened") or "") or None,
            raw_metadata={"zoho_id": job_id},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = company.api_endpoint or f"https://{slug}.zohorecruit.in/recruit/v2/public/Job_Openings"
        resp = self.session.get_sync(url)
        data = resp.json() or {}
        items = data.get("data", data.get("jobs", [])) if isinstance(data, dict) else data
        if not isinstance(items, list):
            items = []
        return [self._parse_job(j, company, slug) for j in items]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = company.api_endpoint or f"https://{slug}.zohorecruit.in/recruit/v2/public/Job_Openings"
        resp = await self.session.get_async(url)
        data = resp.json() or {}
        items = data.get("data", data.get("jobs", [])) if isinstance(data, dict) else data
        if not isinstance(items, list):
            items = []
        return [self._parse_job(j, company, slug) for j in items]
