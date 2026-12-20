"""Workday Career Experience (CX) Direct Career Engine with Pagination."""

import logging
import re
from typing import Any, Dict, List, Optional
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine

logger = logging.getLogger("jobscrap.engines.workday")

PAGE_SIZE = 20
MAX_PAGES = 100


class WorkdayEngine(BaseCareerEngine):
    name = "workday"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, base_url: str, site_name: str) -> JobListing:
        path = item.get("externalPath") or ""
        job_id = re.sub(r"[^a-zA-Z0-9_-]", "", path.split("/")[-1]) if path else "job"
        title = str(item.get("title") or "Untitled Opening").strip()
        location = str(item.get("locationsText") or "India").strip() or "India"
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

    def _advance(self, data: Dict[str, Any], offset: int, postings: List[Dict[str, Any]], expected_total: Optional[int]):
        """Return (next_offset, updated_expected_total, should_stop).

        Workday's CX endpoint reliably reports `total` on the first page but often
        returns 0/omits it on subsequent pages, so only trust the first-page total
        and otherwise paginate until a short/empty page.
        """
        if expected_total is None:
            raw_total = data.get("total")
            try:
                parsed_total = int(raw_total) if raw_total else 0
            except (TypeError, ValueError):
                parsed_total = 0
            if parsed_total > 0:
                expected_total = parsed_total
        offset += len(postings)
        if len(postings) < PAGE_SIZE:
            return offset, expected_total, True
        if expected_total is not None and offset >= expected_total:
            return offset, expected_total, True
        return offset, expected_total, False

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        endpoint, base, site = self._get_endpoint(company)
        all_jobs: List[JobListing] = []
        offset = 0
        expected_total = None
        headers = {"Content-Type": "application/json"}

        for _ in range(MAX_PAGES):
            payload = {"appliedFacets": {}, "limit": PAGE_SIZE, "offset": offset, "searchText": ""}
            resp = self.session.post_sync(endpoint, headers=headers, json=payload)
            data = resp.json() or {}
            postings = data.get("jobPostings") or []
            if not postings:
                break
            all_jobs.extend(self._parse_job(p, company, base, site) for p in postings)
            offset, expected_total, stop = self._advance(data, offset, postings, expected_total)
            if stop:
                break

        return all_jobs

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        endpoint, base, site = self._get_endpoint(company)
        all_jobs: List[JobListing] = []
        offset = 0
        expected_total = None
        headers = {"Content-Type": "application/json"}

        for _ in range(MAX_PAGES):
            payload = {"appliedFacets": {}, "limit": PAGE_SIZE, "offset": offset, "searchText": ""}
            resp = await self.session.post_async(endpoint, headers=headers, json=payload)
            data = resp.json() or {}
            postings = data.get("jobPostings") or []
            if not postings:
                break
            all_jobs.extend(self._parse_job(p, company, base, site) for p in postings)
            offset, expected_total, stop = self._advance(data, offset, postings, expected_total)
            if stop:
                break

        return all_jobs
