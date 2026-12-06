"""Generic schema.org/JobPosting JSON-LD Career Engine for 'custom' company pages."""

import hashlib
import html
import json
import re
from typing import Any, Dict, List
import urllib.parse
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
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


def _extract_name(val: Any) -> str:
    if isinstance(val, dict):
        return str(val.get("name") or val.get("codeValue") or "").strip()
    return str(val or "").strip()


def _format_location(job_loc: Any) -> str:
    if isinstance(job_loc, list) and job_loc:
        job_loc = job_loc[0]
    if isinstance(job_loc, dict):
        addr = job_loc.get("address")
        if isinstance(addr, dict):
            parts = [
                _extract_name(addr.get("addressLocality")),
                _extract_name(addr.get("addressRegion")),
                _extract_name(addr.get("addressCountry")),
            ]
            text = ", ".join(p for p in parts if p)
            if text:
                return text
        if job_loc.get("name"):
            return str(job_loc["name"]).strip()
    elif isinstance(job_loc, str) and job_loc.strip():
        return job_loc.strip()
    return ""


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
            cleaned = raw.strip()
            for candidate in (cleaned, html.unescape(cleaned)):
                try:
                    data = json.loads(candidate)
                    postings.extend(_extract_job_postings(data))
                    break
                except Exception:
                    continue

        jobs: List[JobListing] = []
        for item in postings:
            title = html.unescape(str(item.get("title") or "Untitled Opening")).strip()
            raw_url = str(item.get("url") or "").strip()
            url = urllib.parse.urljoin(company.careers_url, raw_url) if raw_url else company.careers_url

            ident = item.get("identifier")
            ident_val = ident.get("value") if isinstance(ident, dict) else ident
            raw_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(ident_val or ""))[:32]
            job_id = raw_id or hashlib.blake2b(f"{url}|{title}".encode(), digest_size=8).hexdigest()

            location = _format_location(item.get("jobLocation"))
            is_remote = (
                str(item.get("jobLocationType", "")).upper() == "TELECOMMUTE"
                or "remote" in location.lower()
                or "remote" in title.lower()
            )
            if not location:
                location = "Remote" if is_remote else "India"

            raw_desc = str(item.get("description") or "")
            clean_desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(raw_desc))).strip()

            emp = str(item.get("employmentType") or "").lower()
            job_type = "internship" if "intern" in emp or "intern" in title.lower() else ("contract" if "contract" in emp else "fulltime")

            salary = parse_salary(clean_desc) if clean_desc else None
            if salary and not salary.min_inr and not salary.max_inr:
                salary = None

            dept = coerce_department(item.get("occupationalCategory"))

            jobs.append(
                JobListing(
                    id=f"jsonld_{company.id}_{job_id}",
                    source="custom",
                    source_type="ats",
                    company=company.name,
                    title=title,
                    location=location,
                    url=url,
                    description=clean_desc[:3000],
                    is_remote=is_remote,
                    job_type=job_type,
                    salary=salary,
                    department=dept,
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
