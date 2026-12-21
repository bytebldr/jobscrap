"""Recruitee Public Offers JSON API Direct Career Engine."""

import hashlib
import html
import re
from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine


def _clean_html(raw: Any) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(str(raw or "")))).strip()[:3000]


class RecruiteeEngine(BaseCareerEngine):
    name = "recruitee"

    def _api_url(self, company: CompanyProfile) -> str:
        slug = (company.ats_identifier or company.id).strip()
        return company.api_endpoint or f"https://{slug}.recruitee.com/api/offers/"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile) -> JobListing:
        slug = (company.ats_identifier or company.id).strip()
        title = str(item.get("title") or "Untitled Opening").strip()
        raw_id = str(item.get("id") or item.get("slug") or "").strip()
        job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()
        parts = [item.get("city"), item.get("state_name"), item.get("country")]
        location = ", ".join(str(p).strip() for p in parts if p) or str(item.get("location") or "").strip()
        is_remote = bool(item.get("remote")) or "remote" in location.lower() or "remote" in title.lower()
        if not location:
            location = "Remote" if is_remote else "Global"
        emp = str(item.get("employment_type_code") or "").lower()
        job_type = "internship" if "intern" in emp or "intern" in title.lower() else ("contract" if "contract" in emp or "freelance" in emp else "fulltime")
        return JobListing(
            id=f"recruitee_{company.id}_{job_id}",
            source="recruitee",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("careers_url") or f"https://{slug}.recruitee.com/o/{item.get('slug') or job_id}"),
            description=_clean_html(item.get("description") or item.get("requirements")),
            is_remote=is_remote,
            job_type=job_type,
            department=coerce_department(item.get("department")),
            posted_date=str(item.get("published_at") or item.get("created_at") or "") or None,
            raw_metadata={"recruitee_id": job_id},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        resp = self.session.get_sync(self._api_url(company))
        data = resp.json() or {}
        offers = data.get("offers") if isinstance(data, dict) else []
        return [self._parse_job(o, company) for o in (offers or []) if isinstance(o, dict)]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        resp = await self.session.get_async(self._api_url(company))
        data = resp.json() or {}
        offers = data.get("offers") if isinstance(data, dict) else []
        return [self._parse_job(o, company) for o in (offers or []) if isinstance(o, dict)]
