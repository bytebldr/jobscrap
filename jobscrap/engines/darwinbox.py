"""Darwinbox Public Candidate Career Engine (India Enterprise)."""

import hashlib
import html
import re
from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine


def _clean_html(raw: Any) -> str:
    if not raw:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(str(raw)))).strip()[:3000]


class DarwinboxEngine(BaseCareerEngine):
    name = "darwinbox"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, slug: str) -> JobListing:
        title = str(item.get("title") or item.get("job_title") or "Untitled Opening").strip()
        raw_id = str(item.get("id") or item.get("job_id") or "").strip()
        job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()

        location = str(item.get("location") or item.get("city") or "").strip()
        is_remote = "remote" in location.lower() or "remote" in title.lower()
        if not location:
            location = "Remote" if is_remote else "India"

        return JobListing(
            id=f"dbox_{company.id}_{job_id}",
            source="darwinbox",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("apply_url") or f"https://{slug}.darwinbox.in/ms/candidate/careers/{job_id}"),
            description=_clean_html(item.get("description") or item.get("job_description")),
            is_remote=is_remote,
            job_type="internship" if "intern" in title.lower() else "fulltime",
            department=coerce_department(item.get("department")),
            posted_date=str(item.get("created_on") or item.get("posted_date") or "") or None,
            raw_metadata={"darwinbox_id": job_id},
        )

    def _extract_items(self, data: Any) -> List[Dict[str, Any]]:
        if not data:
            return []
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            msg = data.get("message")
            if isinstance(msg, list):
                return msg
            if isinstance(msg, dict):
                nested = msg.get("jobs") or msg.get("data") or []
                if isinstance(nested, list):
                    return nested
            jobs = data.get("jobs") or data.get("data") or []
            return jobs if isinstance(jobs, list) else []
        return []

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = company.api_endpoint or f"https://{slug}.darwinbox.in/ms/candidateapi/job"
        resp = self.session.get_sync(url)
        return [self._parse_job(j, company, slug) for j in self._extract_items(resp.json())]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = company.api_endpoint or f"https://{slug}.darwinbox.in/ms/candidateapi/job"
        resp = await self.session.get_async(url)
        return [self._parse_job(j, company, slug) for j in self._extract_items(resp.json())]
