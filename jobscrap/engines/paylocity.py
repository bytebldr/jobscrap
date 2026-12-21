"""Paylocity Recruiting Public Careers Engine (JSON-LD & embedded JSON fallback)."""

import hashlib
import json
import re
from typing import List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine
from jobscrap.engines.jsonld import JsonLdEngine


class PaylocityEngine(BaseCareerEngine):
    name = "paylocity"

    def _url(self, company: CompanyProfile) -> str:
        slug = (company.ats_identifier or company.id).strip()
        return company.api_endpoint or company.careers_url or f"https://recruiting.paylocity.com/recruiting/jobs/All/{slug}"

    def parse_html(self, html_text: str, company: CompanyProfile) -> List[JobListing]:
        jl = JsonLdEngine(config=self.config, session=self.session)
        jobs = jl.parse_html(html_text, company)
        if jobs:
            for j in jobs:
                j.source = "paylocity"
                j.id = f"paylocity_{company.id}_{j.id.split('_')[-1]}"
            return jobs
        # Fallback: Paylocity embeds pageData JSON containing Jobs[]
        m = re.search(r"window\.pageData\s*=\s*(\{.*?\});", html_text or "", flags=re.S)
        if not m:
            return []
        try:
            data = json.loads(m.group(1))
        except Exception:
            return []
        out: List[JobListing] = []
        for item in data.get("Jobs") or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("JobTitle") or "Untitled Opening").strip()
            raw_id = str(item.get("JobId") or "").strip() or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()
            loc_obj = item.get("JobLocation") or {}
            if isinstance(loc_obj, dict):
                location = ", ".join(str(p).strip() for p in (loc_obj.get("City"), loc_obj.get("State")) if p)
            else:
                location = str(loc_obj or "").strip()
            is_remote = bool(item.get("IsRemote")) or "remote" in location.lower() or "remote" in title.lower()
            out.append(
                JobListing(
                    id=f"paylocity_{company.id}_{raw_id}",
                    source="paylocity",
                    source_type="ats",
                    company=company.name,
                    title=title,
                    location=location or ("Remote" if is_remote else "United States"),
                    url=f"https://recruiting.paylocity.com/Recruiting/Jobs/Details/{raw_id}",
                    description=str(item.get("Description") or "")[:3000],
                    is_remote=is_remote,
                    job_type="internship" if "intern" in title.lower() else ("contract" if "contract" in title.lower() else "fulltime"),
                    department=str(item.get("Department") or "") or None,
                    posted_date=str(item.get("PublishedDate") or "") or None,
                    raw_metadata={"paylocity_id": raw_id},
                )
            )
        return out

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        resp = self.session.get_sync(self._url(company))
        return self.parse_html(resp.text, company)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        resp = await self.session.get_async(self._url(company))
        return self.parse_html(resp.text, company)
