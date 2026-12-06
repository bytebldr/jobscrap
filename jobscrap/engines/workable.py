"""Workable Public Board v3 Direct Career Engine."""

from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine


class WorkableEngine(BaseCareerEngine):
    name = "workable"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, slug: str) -> JobListing:
        shortcode = str(item.get("shortcode") or item.get("id") or "")
        title = str(item.get("title") or "Untitled Opening").strip()
        loc_obj = item.get("location") or {}
        if isinstance(loc_obj, dict):
            parts = [loc_obj.get("city"), loc_obj.get("region"), loc_obj.get("country")]
            location = ", ".join(str(p).strip() for p in parts if p) or "India"
        else:
            location = str(loc_obj or "India")
        is_remote = bool(item.get("remote")) or "remote" in location.lower() or "remote" in title.lower()
        url = str(item.get("url") or f"https://apply.workable.com/{slug}/j/{shortcode}/")
        emp = str(item.get("employment_type") or item.get("type") or "").lower()
        job_type = "internship" if "intern" in emp or "intern" in title.lower() else ("contract" if "contract" in emp else "fulltime")

        return JobListing(
            id=f"wk_{company.id}_{shortcode}",
            source="workable",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=url,
            is_remote=is_remote,
            job_type=job_type,
            department=item.get("department") or None,
            posted_date=str(item.get("published") or "") or None,
            raw_metadata={"workable_shortcode": shortcode},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = f"https://apply.workable.com/api/v3/accounts/{slug}/jobs"
        resp = self.session.post_sync(url, headers={"Content-Type": "application/json"}, json={"query": "", "location": [], "department": [], "worktype": [], "remote": []})
        results = (resp.json() or {}).get("results", [])
        return [self._parse_job(j, company, slug) for j in results]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = f"https://apply.workable.com/api/v3/accounts/{slug}/jobs"
        resp = await self.session.post_async(url, headers={"Content-Type": "application/json"}, json={"query": "", "location": [], "department": [], "worktype": [], "remote": []})
        results = (resp.json() or {}).get("results", [])
        return [self._parse_job(j, company, slug) for j in results]
