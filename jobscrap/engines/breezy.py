"""Breezy HR Public JSON Feed Direct Career Engine."""

import hashlib
from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine


class BreezyEngine(BaseCareerEngine):
    name = "breezy"

    def _api_url(self, company: CompanyProfile) -> str:
        slug = (company.ats_identifier or company.id).strip()
        return company.api_endpoint or f"https://{slug}.breezy.hr/json"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile) -> JobListing:
        slug = (company.ats_identifier or company.id).strip()
        title = str(item.get("name") or item.get("title") or "Untitled Opening").strip()
        raw_id = str(item.get("id") or item.get("friendly_id") or "").strip()
        job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()
        loc = item.get("location") or {}
        location = str(loc.get("name") if isinstance(loc, dict) else loc or "").strip()
        is_remote = bool(loc.get("is_remote") if isinstance(loc, dict) else False) or "remote" in location.lower() or "remote" in title.lower()
        if not location:
            location = "Remote" if is_remote else "Global"
        emp = item.get("type") or {}
        emp_name = str(emp.get("name") if isinstance(emp, dict) else emp or "").lower()
        job_type = "internship" if "intern" in emp_name or "intern" in title.lower() else ("contract" if "contract" in emp_name else "fulltime")
        return JobListing(
            id=f"breezy_{company.id}_{job_id}",
            source="breezy",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("url") or f"https://{slug}.breezy.hr/p/{item.get('friendly_id') or job_id}"),
            is_remote=is_remote,
            job_type=job_type,
            department=coerce_department(item.get("department")),
            posted_date=str(item.get("published_date") or item.get("creation_date") or "") or None,
            raw_metadata={"breezy_id": job_id},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        resp = self.session.get_sync(self._api_url(company))
        data = resp.json() or []
        return [self._parse_job(j, company) for j in (data if isinstance(data, list) else []) if isinstance(j, dict)]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        resp = await self.session.get_async(self._api_url(company))
        data = resp.json() or []
        return [self._parse_job(j, company) for j in (data if isinstance(data, list) else []) if isinstance(j, dict)]
