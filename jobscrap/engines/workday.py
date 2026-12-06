"""Workday Career Experience (CX) Direct Career Engine with Pagination."""

import logging
import re
from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine

logger = logging.getLogger("jobscrap.engines.workday")

PAGE_SIZE = 20
MAX_PAGES = 10


class WorkdayEngine(BaseCareerEngine):
    name = "workday"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, base_url: str, site_name: str) -> JobListing:
        path = item.get("externalPath") or ""
        job_id = re.sub(r"[^a-zA-Z0-9_-]", "", path.split("/")[-1]) if path else "job"
        title = item.get("title", "Untitled Opening").strip()
        location = item.get("locationsText") or "India"
        is_remote = "remote" in location.lower() or "remote" in title.lower()

        url = f"{base_url}/en-US/{site_name}{path}" if path.startswith("/") else f"{base_url}/{path}"

        title_l = title.lower()
        job_type = "internship" if "intern" in title_l else ("contract" if "contract" in title_l else "fulltime")

        return JobListing(
            id=f"wd_{company.id}_{job_id}",
            source="workday",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=url,
            is_remote=is_remote,
            job_type=job_type,
            raw_metadata={"workday_path": path, "bullet_fields": item.get("bulletFields", [])},
        )

    def _get_endpoint(self, company: CompanyProfile):
        if company.api_endpoint and "/wday/cxs/" in company.api_endpoint:
            endpoint = company.api_endpoint
            parts = endpoint.split("/wday/cxs/")
            base = parts[0]
            rest = parts[1].split("/")
            site = rest[1] if len(rest) > 1 else "Careers"
            return endpoint, base, site
        tenant_raw = company.ats_identifier or company.id
        parts = tenant_raw.split("|")
        tenant = parts[0]
        wd_host = parts[1] if len(parts) > 1 and parts[1].startswith("wd") else "wd3"
        site = parts[2] if len(parts) > 2 else "Careers"
        base = f"https://{tenant}.{wd_host}.myworkdayjobs.com"
        endpoint = f"{base}/wday/cxs/{tenant}/{site}/jobs"
        return endpoint, base, site

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        endpoint, base, site = self._get_endpoint(company)
        all_jobs: List[JobListing] = []
        offset = 0
        headers = {"Content-Type": "application/json"}

        for _ in range(MAX_PAGES):
            payload = {"appliedFacets": {}, "limit": PAGE_SIZE, "offset": offset, "searchText": ""}
            try:
                resp = self.session.post_sync(endpoint, headers=headers, json=payload)
                data = resp.json()
                postings = data.get("jobPostings", [])
                if not postings:
                    break
                all_jobs.extend(self._parse_job(p, company, base, site) for p in postings)
                total = int(data.get("total") or len(postings))
                offset += len(postings)
                if offset >= total or len(postings) < PAGE_SIZE:
                    break
            except Exception as err:
                logger.warning(f"Workday fetch failed for {company.name} at offset={offset}: {err}")
                break

        return all_jobs

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        endpoint, base, site = self._get_endpoint(company)
        all_jobs: List[JobListing] = []
        offset = 0
        headers = {"Content-Type": "application/json"}

        for _ in range(MAX_PAGES):
            payload = {"appliedFacets": {}, "limit": PAGE_SIZE, "offset": offset, "searchText": ""}
            try:
                resp = await self.session.post_async(endpoint, headers=headers, json=payload)
                data = resp.json()
                postings = data.get("jobPostings", [])
                if not postings:
                    break
                all_jobs.extend(self._parse_job(p, company, base, site) for p in postings)
                total = int(data.get("total") or len(postings))
                offset += len(postings)
                if offset >= total or len(postings) < PAGE_SIZE:
                    break
            except Exception as err:
                logger.warning(f"Async Workday fetch failed for {company.name} at offset={offset}: {err}")
                break

        return all_jobs
