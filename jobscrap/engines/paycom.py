"""Paycom Online Public Careers Engine."""

from typing import List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine
from jobscrap.engines.jsonld import JsonLdEngine


class PaycomEngine(BaseCareerEngine):
    name = "paycom"

    def _url(self, company: CompanyProfile) -> str:
        slug = (company.ats_identifier or company.id).strip()
        return company.api_endpoint or company.careers_url or f"https://www.paycomonline.net/v4/ats/web.php/jobs?clientkey={slug}"

    def parse_html(self, html_text: str, company: CompanyProfile) -> List[JobListing]:
        jobs = JsonLdEngine(config=self.config, session=self.session).parse_html(html_text, company)
        for j in jobs:
            j.source = "paycom"
            j.id = f"paycom_{company.id}_{j.id.split('_')[-1]}"
        return jobs

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        resp = self.session.get_sync(self._url(company))
        return self.parse_html(resp.text, company)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        resp = await self.session.get_async(self._url(company))
        return self.parse_html(resp.text, company)
