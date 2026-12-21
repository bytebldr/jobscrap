"""Oracle Recruiting Cloud (CX) Public REST API Direct Career Engine."""

import hashlib
from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing, coerce_department
from jobscrap.engines.base import BaseCareerEngine


class OracleCloudEngine(BaseCareerEngine):
    name = "oraclecloud"

    def _host(self, company: CompanyProfile) -> str:
        ident = (company.ats_identifier or "").strip()
        if ident.startswith("http"):
            ident = ident.split("://", 1)[-1]
        ident = ident.lstrip("2F").split("/", 1)[0]
        return ident

    def _api_url(self, company: CompanyProfile) -> str:
        if company.api_endpoint and company.api_endpoint.startswith("http"):
            return company.api_endpoint
        host = self._host(company)
        return (
            f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
            "?onlyData=true&expand=requisitionList.secondaryLocations"
            "&finder=findReqs;siteNumber=CX_1,limit=25,offset=0"
        )

    def _parse_items(self, data: Any, company: CompanyProfile) -> List[JobListing]:
        host = self._host(company)
        items = data.get("items") if isinstance(data, dict) else []
        reqs: List[Dict[str, Any]] = []
        for entry in items or []:
            if isinstance(entry, dict) and isinstance(entry.get("requisitionList"), list):
                reqs.extend(r for r in entry["requisitionList"] if isinstance(r, dict))
        jobs: List[JobListing] = []
        for r in reqs:
            title = str(r.get("Title") or "Untitled Opening").strip()
            raw_id = str(r.get("Id") or "").strip()
            job_id = raw_id or hashlib.blake2b(title.encode(), digest_size=6).hexdigest()
            location = str(r.get("PrimaryLocation") or "").strip()
            wp = str(r.get("WorkplaceType") or "").lower()
            is_remote = "remote" in wp or "remote" in location.lower() or "remote" in title.lower()
            if not location:
                location = "Remote" if is_remote else "Global"
            jobs.append(
                JobListing(
                    id=f"orc_{company.id}_{job_id}",
                    source="oraclecloud",
                    source_type="ats",
                    company=company.name,
                    title=title,
                    location=location,
                    url=f"https://{host}/hcmUI/CandidateExperience/en/sites/CX_1/job/{job_id}",
                    description=str(r.get("ShortDescriptionStr") or "")[:3000],
                    is_remote=is_remote,
                    job_type="internship" if "intern" in title.lower() else ("contract" if "contract" in title.lower() else "fulltime"),
                    department=coerce_department(r.get("JobFamily") or r.get("BusinessUnit")),
                    posted_date=str(r.get("PostedDate") or "") or None,
                    raw_metadata={"oracle_id": job_id},
                )
            )
        return jobs

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        resp = self.session.get_sync(self._api_url(company))
        return self._parse_items(resp.json() or {}, company)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        resp = await self.session.get_async(self._api_url(company))
        return self._parse_items(resp.json() or {}, company)
