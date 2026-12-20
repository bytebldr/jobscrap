"""Darwinbox Public Candidate Career Engine (India Enterprise)."""

import hashlib
import html
import re
from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine


def _clean_html(raw: Any) -> str:
    if not raw:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(str(raw)))).strip()[:3000]


PAGE_SIZE = 10
MAX_PAGES = 50


class DarwinboxEngine(BaseCareerEngine):
    name = "darwinbox"

    def _slug_and_domain(self, company: CompanyProfile) -> tuple:
        slug = (company.ats_identifier or company.id or "").strip()
        tld = "com" if (company.careers_url or "").lower().find(".darwinbox.com") >= 0 else "in"
        if company.careers_url:
            host_part = company.careers_url.split("://", 1)[-1].split("/", 1)[0].lower()
            if ".darwinbox.com" in host_part:
                tld = "com"
            elif ".darwinbox.in" in host_part:
                tld = "in"
        if "/" in slug:
            slug, _, portal = slug.partition("/")
            return slug, tld, portal or "main"
        return slug, tld, "main"

    @staticmethod
    def _format_location(item: Dict[str, Any]) -> str:
        for key in ("tool_tip_locations", "officelocation_show_arr_list", "location"):
            val = item.get(key)
            if isinstance(val, list):
                parts = []
                for entry in val:
                    if isinstance(entry, dict):
                        label = entry.get("name") or entry.get("label") or entry.get("city") or entry.get("location")
                    else:
                        label = entry
                    if label and str(label).strip() and str(label).strip() not in parts:
                        parts.append(str(label).strip())
                if parts:
                    return ", ".join(parts)
            elif isinstance(val, str) and val.strip():
                return val.strip()
        city = str(item.get("city") or "").strip()
        if city:
            return city
        return ""

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, slug: str) -> JobListing:
        title = str(
            item.get("designation_display_name")
            or item.get("title")
            or item.get("designation_name")
            or item.get("job_title")
            or "Untitled Opening"
        ).strip()
        raw_id = str(item.get("id") or item.get("job_id") or "").strip()
        job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()

        location = self._format_location(item)
        is_remote = "remote" in location.lower() or "remote" in title.lower()
        if not location:
            location = "Remote" if is_remote else "India"

        _, tld, portal = self._slug_and_domain(company)
        base = f"https://{slug}.darwinbox.{tld}"
        if portal and portal != "main":
            fallback_url = f"{base}/ms/candidatev2/{portal}/careers/jobDetails/{job_id}"
        else:
            fallback_url = f"{base}/ms/candidate/careers/{job_id}"
        emp = str(item.get("employee_type") or item.get("employee_sub_type") or "").lower()
        job_type = "internship" if "intern" in emp or "intern" in title.lower() else ("contract" if "contract" in emp else "fulltime")

        return JobListing(
            id=f"dbox_{company.id}_{job_id}",
            source="darwinbox",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("apply_url") or fallback_url),
            description=_clean_html(item.get("description") or item.get("job_description") or item.get("jd")),
            is_remote=is_remote,
            job_type=job_type,
            department=coerce_department(
                item.get("functional_area_name")
                or item.get("functional_area")
                or item.get("department")
                or item.get("department_name")
            ),
            posted_date=str(item.get("posted_on") or item.get("created_on") or item.get("posted_date") or "") or None,
            raw_metadata={"darwinbox_id": job_id},
        )

    def _extract_items(self, data: Any) -> List[Dict[str, Any]]:
        if not data:
            return []
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            msg = data.get("message")
            if isinstance(msg, list):
                return msg
            if isinstance(msg, dict):
                nested = msg.get("jobs") or msg.get("data") or []
                if isinstance(nested, list):
                    return nested
            jobs = data.get("jobs") or data.get("data") or []
            return jobs if isinstance(jobs, list) else []
        return []

    def _list_url(self, company: CompanyProfile) -> tuple:
        slug, tld, portal = self._slug_and_domain(company)
        base = f"https://{slug}.darwinbox.{tld}"
        careers_url = (company.careers_url or "").rstrip("/")
        if company.api_endpoint:
            endpoint = company.api_endpoint
        elif careers_url.endswith("alljobs"):
            endpoint = careers_url
        else:
            endpoint = f"{base}/ms/candidateapi/job/alljobs"
        return endpoint, base, portal

    def _fetch_jobs_sync(self, company: CompanyProfile) -> List[JobListing]:
        slug, _, portal = self._slug_and_domain(company)
        endpoint, base, portal = self._list_url(company)
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "Origin": base,
            "Referer": f"{base}/ms/candidatev2/{portal}/careers/allJobs",
        }
        all_jobs: List[JobListing] = []
        seen = set()
        for page in range(1, MAX_PAGES + 1):
            payload = {"companyId": portal, "page": page, "sort_option": "new", "limit": PAGE_SIZE}
            resp = self.session.post_sync(endpoint, headers=headers, json=payload, params={"companyId": portal})
            data = resp.json() or {}
            if isinstance(data, dict) and data.get("status") == "error":
                raise ValueError(f"Darwinbox API error: {data.get('message') or data}")
            items = self._extract_items(data)
            if not items:
                break
            for item in items:
                if not isinstance(item, dict):
                    continue
                job = self._parse_job(item, company, slug)
                if job.id in seen:
                    continue
                seen.add(job.id)
                all_jobs.append(job)
            total = data.get("job_counts") if isinstance(data, dict) else None
            try:
                total_int = int(total) if total is not None else None
            except (TypeError, ValueError):
                total_int = None
            if total_int is not None and len(all_jobs) >= total_int:
                break
            if len(items) < PAGE_SIZE:
                break
        return all_jobs

    async def _fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug, _, portal = self._slug_and_domain(company)
        endpoint, base, portal = self._list_url(company)
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "Origin": base,
            "Referer": f"{base}/ms/candidatev2/{portal}/careers/allJobs",
        }
        all_jobs: List[JobListing] = []
        seen = set()
        for page in range(1, MAX_PAGES + 1):
            payload = {"companyId": portal, "page": page, "sort_option": "new", "limit": PAGE_SIZE}
            resp = await self.session.post_async(endpoint, headers=headers, json=payload, params={"companyId": portal})
            data = resp.json() or {}
            if isinstance(data, dict) and data.get("status") == "error":
                raise ValueError(f"Darwinbox API error: {data.get('message') or data}")
            items = self._extract_items(data)
            if not items:
                break
            for item in items:
                if not isinstance(item, dict):
                    continue
                job = self._parse_job(item, company, slug)
                if job.id in seen:
                    continue
                seen.add(job.id)
                all_jobs.append(job)
            total = data.get("job_counts") if isinstance(data, dict) else None
            try:
                total_int = int(total) if total is not None else None
            except (TypeError, ValueError):
                total_int = None
            if total_int is not None and len(all_jobs) >= total_int:
                break
            if len(items) < PAGE_SIZE:
                break
        return all_jobs

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        return self._fetch_jobs_sync(company)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        return await self._fetch_jobs_async(company)
