"""Oracle Taleo Enterprise Careers Engine."""

from typing import List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine
from jobscrap.engines.jsonld import JsonLdEngine


class TaleoEngine(BaseCareerEngine):
    name = "taleo"

    def _url(self, company: CompanyProfile) -> str:
        if company.api_endpoint and company.api_endpoint.startswith("http"):
            return company.api_endpoint
        slug = (company.ats_identifier or company.id).strip()
        host = slug if "." in slug else f"{slug}.taleo.net"
        return company.careers_url or f"https://{host}/careersection/ex/jobsearch.ftl"

    def parse_html(self, html_text: str, company: CompanyProfile) -> List[JobListing]:
        jobs = JsonLdEngine(config=self.config, session=self.session).parse_html(html_text, company)
        for j in jobs:
            j.source = "taleo"
            j.id = f"taleo_{company.id}_{j.id.split('_')[-1]}"
        return jobs

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        resp = self.session.get_sync(self._url(company))
        return self.parse_html(resp.text, company)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        resp = await self.session.get_async(self._url(company))
        return self.parse_html(resp.text, company)
