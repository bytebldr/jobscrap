"""iCIMS Public Careers Portal Engine (JSON-LD & iframe HTML listing fallback)."""

import hashlib
import html
import re
from typing import List
import urllib.parse
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine
from jobscrap.engines.jsonld import JsonLdEngine


class IcimsEngine(BaseCareerEngine):
    name = "icims"

    def _url(self, company: CompanyProfile) -> str:
        if company.api_endpoint and company.api_endpoint.startswith("http"):
            return company.api_endpoint
        slug = (company.ats_identifier or company.id).strip()
        host = slug if "." in slug else f"{slug}.icims.com"
        return f"https://{host}/jobs/search?ss=1&in_iframe=1"

    def parse_html(self, html_text: str, company: CompanyProfile) -> List[JobListing]:
        jobs = JsonLdEngine(config=self.config, session=self.session).parse_html(html_text, company)
        if jobs:
            for j in jobs:
                j.source = "icims"
                j.id = f"icims_{company.id}_{j.id.split('_')[-1]}"
            return jobs
        base = self._url(company)
        out: List[JobListing] = []
        seen = set()
        for href, job_id, raw_title in re.findall(
            r'<a[^>]+href=["\']([^"\']*?/jobs/(\d+)/[^"\']*?)["\'][^>]*>(.*?)</a>',
            html_text or "",
            flags=re.I | re.S,
        ):
            if job_id in seen:
                continue
            title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(raw_title))).strip()
            if not title or len(title) < 3:
                continue
            seen.add(job_id)
            out.append(
                JobListing(
                    id=f"icims_{company.id}_{job_id}",
                    source="icims",
                    source_type="ats",
                    company=company.name,
                    title=title,
                    location="Remote" if "remote" in title.lower() else "Global",
                    url=urllib.parse.urljoin(base, href),
                    is_remote="remote" in title.lower(),
                    job_type="internship" if "intern" in title.lower() else ("contract" if "contract" in title.lower() else "fulltime"),
                    raw_metadata={"icims_id": job_id},
                )
            )
        return out

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        resp = self.session.get_sync(self._url(company))
        return self.parse_html(resp.text, company)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        resp = await self.session.get_async(self._url(company))
        return self.parse_html(resp.text, company)
