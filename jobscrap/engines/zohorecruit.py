"""Zoho Recruit Public Career Portal Engine (India & Global)."""

import hashlib
import html
import re
from typing import Any, Dict, List
import urllib.parse
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine


def _clean_html(raw: Any) -> str:
    if not raw:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(str(raw)))).strip()[:3000]


class ZohoRecruitEngine(BaseCareerEngine):
    name = "zohorecruit"

    def _base_domain(self, company: CompanyProfile) -> str:
        host = urllib.parse.urlparse(company.careers_url or "").netloc.lower()
        if "zohorecruit.com" in host:
            return "zohorecruit.com"
        if "zohorecruit.eu" in host:
            return "zohorecruit.eu"
        return "zohorecruit.in"

    def _page_name(self, company: CompanyProfile) -> str:
        """Derive Zoho Recruit careers page name (e.g. 'Careers') from the portal URL."""
        parsed = urllib.parse.urlparse(company.careers_url or "")
        parts = [p for p in parsed.path.split("/") if p]
        for i, part in enumerate(parts[:-1]):
            if part.lower() == "jobs":
                return parts[i + 1]
        if parts and parts[0].lower() != "recruit":
            return parts[-1]
        return "Careers"

    def _jobs_url(self, company: CompanyProfile) -> str:
        slug = company.ats_identifier or company.id
        z_domain = self._base_domain(company)
        base = company.api_endpoint or f"https://{slug}.{z_domain}/recruit/v2/public/Job_Openings"
        parsed = urllib.parse.urlparse(base)
        query = urllib.parse.parse_qs(parsed.query)
        if "pagename" not in query:
            query["pagename"] = [self._page_name(company)]
        query_str = urllib.parse.urlencode({k: v[0] for k, v in query.items()})
        return urllib.parse.urlunparse(parsed._replace(query=query_str))

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, slug: str) -> JobListing:
        title = str(item.get("Posting_Title") or item.get("Job_Opening_Name") or item.get("title") or "Untitled Opening").strip()
        raw_id = str(item.get("id") or "").strip()
        job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()

        city = str(item.get("City") or "").strip()
        country = str(item.get("Country") or "").strip()
        location = f"{city}, {country}".strip(", ") if city else str(item.get("location") or country).strip()

        remote_raw = item.get("Remote_Job")
        is_remote = (
            remote_raw is True
            or str(remote_raw).strip().lower() in ("true", "1", "yes")
            or "remote" in location.lower()
            or "remote" in title.lower()
        )
        if not location:
            location = "Remote" if is_remote else "India"

        emp = str(item.get("Job_Type") or "").lower()
        job_type = "internship" if "intern" in emp or "intern" in title.lower() else ("contract" if "contract" in emp else "fulltime")
        z_domain = self._base_domain(company)

        return JobListing(
            id=f"zoho_{company.id}_{job_id}",
            source="zohorecruit",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("$url") or item.get("Job_Opening_URL") or f"https://{slug}.{z_domain}/jobs/Careers/{job_id}"),
            description=_clean_html(item.get("Job_Description") or item.get("description")),
            is_remote=is_remote,
            job_type=job_type,
            department=coerce_department(item.get("Department_Name")),
            posted_date=str(item.get("Date_Opened") or "") or None,
            raw_metadata={"zoho_id": job_id},
        )

    def _extract_items(self, data: Any) -> List[Dict[str, Any]]:
        if not data:
            return []
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            items = data.get("data") or data.get("jobs") or []
            return items if isinstance(items, list) else []
        return []

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = self._jobs_url(company)
        resp = self.session.get_sync(url)
        return [self._parse_job(j, company, slug) for j in self._extract_items(resp.json())]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        url = self._jobs_url(company)
        resp = await self.session.get_async(url)
        return [self._parse_job(j, company, slug) for j in self._extract_items(resp.json())]
