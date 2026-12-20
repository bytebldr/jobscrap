"""Dover Public Careers API Direct Career Engine."""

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


class DoverEngine(BaseCareerEngine):
    name = "dover"

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, department: str = "") -> JobListing:
        title = str(item.get("title") or "Untitled Opening").strip()
        raw_id = str(item.get("id") or "").strip()
        job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()

        locs = item.get("locations") or []
        loc_labels: List[str] = []
        remote_location = False
        if isinstance(locs, list):
            for loc in locs:
                if isinstance(loc, dict):
                    opt = loc.get("location_option") if isinstance(loc.get("location_option"), dict) else {}
                    label = str(opt.get("display_name") or loc.get("name") or loc.get("location") or "").strip()
                    if str(loc.get("location_type") or "").upper() == "REMOTE":
                        remote_location = True
                    if label and label not in loc_labels:
                        loc_labels.append(label)
                elif str(loc).strip():
                    loc_labels.append(str(loc).strip())
        location = " | ".join(loc_labels)
        if not location:
            location = str(item.get("location") or "").strip()

        workplace = str(item.get("workplace_type") or "").upper()
        is_remote = (
            bool(item.get("is_remote"))
            or remote_location
            or workplace == "REMOTE"
            or "remote" in location.lower()
            or "remote" in title.lower()
        )
        if not location:
            location = "Remote" if is_remote else "India"

        slug = company.ats_identifier or company.id
        return JobListing(
            id=f"dover_{company.id}_{job_id}",
            source="dover",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=str(item.get("apply_url") or f"https://app.dover.com/jobs/{slug}/{job_id}"),
            description=_clean_html(item.get("description") or item.get("description_html")),
            is_remote=is_remote,
            job_type="internship" if "intern" in title.lower() else ("contract" if "contract" in title.lower() else "fulltime"),
            department=coerce_department(item.get("department") or department),
            posted_date=str(item.get("published_at") or item.get("created_at") or "") or None,
            raw_metadata={"dover_id": job_id, "workplace_type": workplace},
        )

    def _extract_items(self, data: Any) -> List[Dict[str, Any]]:
        if not data:
            return []
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            items = data.get("results") or data.get("jobs") or data.get("data") or []
            return items if isinstance(items, list) else []
        return []

    def _extract_groups(self, data: Any, company: CompanyProfile) -> List[JobListing]:
        """Parse Dover job-groups payload into flat JobListings."""
        if not isinstance(data, list):
            return [self._parse_job(j, company) for j in self._extract_items(data)]
        jobs: List[JobListing] = []
        for group in data:
            if not isinstance(group, dict):
                continue
            dept = str(group.get("name") or "").strip()
            if dept.lower() == "ungrouped":
                dept = ""
            for item in group.get("jobs") or []:
                if not isinstance(item, dict):
                    continue
                if item.get("is_published") is False or item.get("is_sample") is True:
                    continue
                jobs.append(self._parse_job(item, company, dept))
        return jobs

    def _fetch_jobs_sync(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        client_resp = self.session.get_sync(f"https://app.dover.com/api/v1/careers-page-slug/{slug}")
        client_payload = client_resp.json() or {}
        client_id = str(client_payload.get("id") or "").strip() if isinstance(client_payload, dict) else ""
        if not client_id:
            return []
        resp = self.session.get_sync(f"https://app.dover.com/api/v1/job-groups/{client_id}/job-groups")
        return self._extract_groups(resp.json(), company)

    async def _fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        slug = company.ats_identifier or company.id
        client_resp = await self.session.get_async(f"https://app.dover.com/api/v1/careers-page-slug/{slug}")
        client_payload = client_resp.json() or {}
        client_id = str(client_payload.get("id") or "").strip() if isinstance(client_payload, dict) else ""
        if not client_id:
            return []
        resp = await self.session.get_async(f"https://app.dover.com/api/v1/job-groups/{client_id}/job-groups")
        return self._extract_groups(resp.json(), company)

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        return self._fetch_jobs_sync(company)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        return await self._fetch_jobs_async(company)
