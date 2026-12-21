"""UKG Pro / UltiPro Public Recruiting JSON API Engine."""

import hashlib
from typing import Any, Dict, List, Tuple
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine


class UkgEngine(BaseCareerEngine):
    name = "ukg"

    def _parse_identifier(self, company: CompanyProfile) -> Tuple[str, str, str]:
        ident = (company.ats_identifier or "").strip()
        parts = ident.split(":")
        if len(parts) == 3:
            return parts[0], parts[1], parts[2]
        if len(parts) == 2:
            return "recruiting.ultipro.com", parts[0], parts[1]
        return "recruiting.ultipro.com", ident or company.id, ""

    def _endpoint(self, company: CompanyProfile) -> Tuple[str, str, str, str]:
        host, code, board_id = self._parse_identifier(company)
        url = company.api_endpoint or f"https://{host}/{code}/JobBoard/{board_id}/JobBoardView/LoadSearchResults"
        return url, host, code, board_id

    def _parse_job(self, item: Dict[str, Any], company: CompanyProfile, host: str, code: str, board_id: str) -> JobListing:
        title = str(item.get("Title") or "Untitled Opening").strip()
        raw_id = str(item.get("Id") or item.get("RequisitionNumber") or "").strip()
        job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()
        locs = item.get("Locations") or []
        location = ""
        if isinstance(locs, list) and locs:
            first = locs[0]
            if isinstance(first, dict):
                addr = first.get("Address") or {}
                if isinstance(addr, dict):
                    location = ", ".join(
                        str(p).strip() for p in (addr.get("City"), addr.get("State", {}).get("Code") if isinstance(addr.get("State"), dict) else addr.get("State"), addr.get("Country", {}).get("Code") if isinstance(addr.get("Country"), dict) else addr.get("Country")) if p
                    )
                if not location:
                    location = str(first.get("LocalizedDescription") or "").strip()
        is_remote = "remote" in location.lower() or "remote" in title.lower()
        if not location:
            location = "Remote" if is_remote else "Global"
        return JobListing(
            id=f"ukg_{company.id}_{job_id}",
            source="ukg",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=f"https://{host}/{code}/JobBoard/{board_id}/OpportunityDetail?opportunityId={job_id}",
            description=str(item.get("BriefDescription") or "")[:3000],
            is_remote=is_remote,
            job_type="internship" if "intern" in title.lower() else ("contract" if "contract" in title.lower() else "fulltime"),
            department=coerce_department(item.get("JobCategoryName")),
            posted_date=str(item.get("PostedDate") or "") or None,
            raw_metadata={"ukg_id": job_id},
        )

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        url, host, code, board_id = self._endpoint(company)
        if not board_id:
            return []
        payload = {"opportunitySearch": {"Top": 50, "Skip": 0, "QueryString": "", "OrderBy": [{"Value": "postedDateDesc", "PropertyName": "PostedDate", "Ascending": False}]}}
        resp = self.session.post_sync(url, json=payload)
        data = resp.json() or {}
        items = data.get("opportunities") if isinstance(data, dict) else []
        return [self._parse_job(i, company, host, code, board_id) for i in (items or []) if isinstance(i, dict)]

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        url, host, code, board_id = self._endpoint(company)
        if not board_id:
            return []
        payload = {"opportunitySearch": {"Top": 50, "Skip": 0, "QueryString": "", "OrderBy": [{"Value": "postedDateDesc", "PropertyName": "PostedDate", "Ascending": False}]}}
        resp = await self.session.post_async(url, json=payload)
        data = resp.json() or {}
        items = data.get("opportunities") if isinstance(data, dict) else []
        return [self._parse_job(i, company, host, code, board_id) for i in (items or []) if isinstance(i, dict)]
