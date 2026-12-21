"""Personio Public XML Feed Direct Career Engine."""

import hashlib
import html
import re
import xml.etree.ElementTree as ET
from typing import List
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine


def _clean_html(raw: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(raw or ""))).strip()[:3000]


class PersonioEngine(BaseCareerEngine):
    name = "personio"

    def _xml_url(self, company: CompanyProfile) -> str:
        slug = (company.ats_identifier or company.id).strip()
        if company.api_endpoint and company.api_endpoint.startswith("http"):
            return company.api_endpoint
        return f"https://{slug}.jobs.personio.de/xml"

    def parse_xml(self, xml_text: str, company: CompanyProfile) -> List[JobListing]:
        if not xml_text or "<position" not in xml_text:
            return []
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return []
        slug = (company.ats_identifier or company.id).strip()
        jobs: List[JobListing] = []
        for pos in root.findall(".//position"):
            title = (pos.findtext("name") or "Untitled Opening").strip()
            raw_id = (pos.findtext("id") or "").strip()
            job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()
            location = (pos.findtext("office") or "Global").strip()
            dept = coerce_department(pos.findtext("department"))
            emp = (pos.findtext("employmentType") or "").lower()
            job_type = "internship" if "intern" in emp or "intern" in title.lower() else ("contract" if "contract" in emp or "freelance" in emp else "fulltime")
            descs = [d.findtext("value") or "" for d in pos.findall(".//jobDescription")]
            desc = _clean_html(" ".join(descs))
            is_remote = "remote" in location.lower() or "remote" in title.lower()
            jobs.append(
                JobListing(
                    id=f"personio_{company.id}_{job_id}",
                    source="personio",
                    source_type="ats",
                    company=company.name,
                    title=title,
                    location=location,
                    url=f"https://{slug}.jobs.personio.de/job/{job_id}",
                    description=desc,
                    is_remote=is_remote,
                    job_type=job_type,
                    department=dept,
                    posted_date=(pos.findtext("createdAt") or "").strip() or None,
                    raw_metadata={"personio_id": job_id},
                )
            )
        return jobs

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        resp = self.session.get_sync(self._xml_url(company))
        return self.parse_xml(resp.text, company)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        resp = await self.session.get_async(self._xml_url(company))
        return self.parse_xml(resp.text, company)
