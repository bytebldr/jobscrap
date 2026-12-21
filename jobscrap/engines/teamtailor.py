"""Teamtailor Public RSS Feed Direct Career Engine."""

import hashlib
import html
import re
import xml.etree.ElementTree as ET
from typing import List
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine


def _clean_html(raw: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(raw or ""))).strip()[:3000]


class TeamtailorEngine(BaseCareerEngine):
    name = "teamtailor"

    def _rss_url(self, company: CompanyProfile) -> str:
        if company.api_endpoint and company.api_endpoint.startswith("http"):
            return company.api_endpoint
        ident = (company.ats_identifier or company.id).strip()
        host = ident if "." in ident else f"{ident}.teamtailor.com"
        return f"https://{host}/jobs.rss"

    def parse_rss(self, xml_text: str, company: CompanyProfile) -> List[JobListing]:
        if not xml_text or "<item" not in xml_text:
            return []
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return []
        ns = {"tt": "https://teamtailor.com/locations"}
        jobs: List[JobListing] = []
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "Untitled Opening").strip()
            link = (item.findtext("link") or company.careers_url).strip()
            guid = (item.findtext("guid") or "").strip()
            job_id = re.sub(r"[^a-zA-Z0-9_-]", "", guid.split("/")[-1])[:32] or hashlib.blake2b(link.encode(), digest_size=6).hexdigest()
            loc_el = item.find("tt:location", ns)
            location = (loc_el.findtext("tt:city", default="", namespaces=ns) if loc_el is not None else "").strip()
            if loc_el is not None and not location:
                location = (loc_el.findtext("tt:country", default="", namespaces=ns) or "").strip()
            is_remote = "remote" in location.lower() or "remote" in title.lower()
            if not location:
                location = "Remote" if is_remote else "Global"
            dept = coerce_department(item.findtext("tt:department", default="", namespaces=ns))
            desc = _clean_html(item.findtext("description") or "")
            jobs.append(
                JobListing(
                    id=f"tt_{company.id}_{job_id}",
                    source="teamtailor",
                    source_type="ats",
                    company=company.name,
                    title=title,
                    location=location,
                    url=link,
                    description=desc,
                    is_remote=is_remote,
                    job_type="internship" if "intern" in title.lower() else ("contract" if "contract" in title.lower() else "fulltime"),
                    department=dept,
                    posted_date=(item.findtext("pubDate") or "").strip() or None,
                    raw_metadata={"teamtailor_id": job_id},
                )
            )
        return jobs

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        resp = self.session.get_sync(self._rss_url(company))
        return self.parse_rss(resp.text, company)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        resp = await self.session.get_async(self._rss_url(company))
        return self.parse_rss(resp.text, company)
