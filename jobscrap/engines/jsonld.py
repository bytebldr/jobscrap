"""Generic schema.org/JobPosting JSON-LD Career Engine for 'custom' company pages."""

import html
import json
import re
from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine
from jobscrap.pipeline.salary import parse_salary


def _extract_job_postings(obj: Any) -> List[Dict[str, Any]]:
    """Recursively collect schema.org JobPosting dicts from JSON-LD payloads."""
    found: List[Dict[str, Any]] = []
    if isinstance(obj, list):
        for item in obj:
            found.extend(_extract_job_postings(item))
    elif isinstance(obj, dict):
        typ = obj.get("@type")
        types = [t.lower() for t in typ] if isinstance(typ, list) else ([str(typ).lower()] if typ else [])
        if "jobposting" in types:
            found.append(obj)
        if "@graph" in obj:
            found.extend(_extract_job_postings(obj["@graph"]))
    return found


def _format_location(job_loc: Any) -> str:
    if isinstance(job_loc, list) and job_loc:
        job_loc = job_loc[0]
    if isinstance(job_loc, dict):
        addr = job_loc.get("address")
        if isinstance(addr, dict):
            parts = [addr.get("addressLocality"), addr.get("addressRegion"), addr.get("addressCountry")]
            text = ", ".join(str(p).strip() for p in parts if p)
            if text:
                return text
        if job_loc.get("name"):
            return str(job_loc["name"]).strip()
    elif isinstance(job_loc, str) and job_loc.strip():
        return job_loc.strip()
    return "India"


class JsonLdEngine(BaseCareerEngine):
    name = "custom"

    def parse_html(self, html_text: str, company: CompanyProfile) -> List[JobListing]:
        scripts = re.findall(
            r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
            html_text or "",
            flags=re.I | re.S,
        )
        postings: List[Dict[str, Any]] = []
        for raw in scripts:
            try:
                data = json.loads(html.unescape(raw.strip()))
                postings.extend(_extract_job_postings(data))
            except Exception:
                continue

        jobs: List[JobListing] = []
        for idx, item in enumerate(postings):
            title = str(item.get("title") or "Untitled Opening").strip()
            url = str(item.get("url") or company.careers_url).strip()
            job_id = str((item.get("identifier") or {}).get("value") if isinstance(item.get("identifier"), dict) else item.get("identifier") or idx)
            location = _format_location(item.get("jobLocation"))
            is_remote = str(item.get("jobLocationType", "")).upper() == "TELECOMMUTE" or "remote" in location.lower() or "remote" in title.lower()

            raw_desc = str(item.get("description") or "")
            clean_desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(raw_desc))).strip()

            emp = str(item.get("employmentType") or "").lower()
            job_type = "internship" if "intern" in emp or "intern" in title.lower() else ("contract" if "contract" in emp else "fulltime")

            salary = parse_salary(clean_desc) if clean_desc else None
            if salary and not salary.min_inr and not salary.max_inr:
                salary = None

            jobs.append(
                JobListing(
                    id=f"jsonld_{company.id}_{re.sub(r'[^a-zA-Z0-9_-]', '', job_id)[:32]}",
                    source="custom",
                    source_type="ats",
                    company=company.name,
                    title=title,
                    location="Remote" if is_remote and location == "India" else location,
                    url=url,
                    description=clean_desc[:3000],
                    is_remote=is_remote,
                    job_type=job_type,
                    salary=salary,
                    department=str(item.get("occupationalCategory") or "") or None,
                    posted_date=str(item.get("datePosted") or "") or None,
                    raw_metadata={"schema": "JobPosting"},
                )
            )
        return jobs

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        url = company.api_endpoint or company.careers_url
        resp = self.session.get_sync(url)
        return self.parse_html(resp.text, company)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        url = company.api_endpoint or company.careers_url
        resp = await self.session.get_async(url)
        return self.parse_html(resp.text, company)
