"""SAP SuccessFactors Recruiting Careers Engine (JSON-LD & /job/ HTML fallback)."""

import html
import re
from typing import List
import urllib.parse
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine
from jobscrap.engines.jsonld import JsonLdEngine


class SuccessFactorsEngine(BaseCareerEngine):
    name = "successfactors"

    def _url(self, company: CompanyProfile) -> str:
        if company.api_endpoint and company.api_endpoint.startswith("http"):
            return company.api_endpoint
        ident = (company.ats_identifier or company.id).strip()
        host = ident if "." in ident else f"careers.{ident}.com"
        return company.careers_url or f"https://{host}/search/"

    def parse_html(self, html_text: str, company: CompanyProfile) -> List[JobListing]:
        jobs = JsonLdEngine(config=self.config, session=self.session).parse_html(html_text, company)
        if jobs:
            for j in jobs:
                j.source = "successfactors"
                j.id = f"sf_{company.id}_{j.id.split('_')[-1]}"
            return jobs
        base = self._url(company)
        out: List[JobListing] = []
        seen = set()
        for href, raw_title in re.findall(
            r'<a[^>]+class=["\'][^"\']*jobTitle-link[^"\']*["\'][^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
            html_text or "",
            flags=re.I | re.S,
        ):
            title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(raw_title))).strip()
            if not title or href in seen:
                continue
            seen.add(href)
            m = re.search(r"/(\d+)/?$", href.split("?")[0])
            job_id = m.group(1) if m else str(abs(hash(href)) % 10**10)
            out.append(
                JobListing(
                    id=f"sf_{company.id}_{job_id}",
                    source="successfactors",
                    source_type="ats",
                    company=company.name,
                    title=title,
                    location="Remote" if "remote" in title.lower() else "Global",
                    url=urllib.parse.urljoin(base, href),
                    is_remote="remote" in title.lower(),
                    job_type="internship" if "intern" in title.lower() else ("contract" if "contract" in title.lower() else "fulltime"),
                    raw_metadata={"sf_id": job_id},
                )
            )
        return out

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        resp = self.session.get_sync(self._url(company))
        return self.parse_html(resp.text, company)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        resp = await self.session.get_async(self._url(company))
        return self.parse_html(resp.text, company)
