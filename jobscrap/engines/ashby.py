"""AshbyHQ GraphQL Direct Career Engine."""

from typing import Any, Dict, List
from jobscrap.core.models import CompanyProfile, JobListing
from jobscrap.engines.base import BaseCareerEngine

ASHBY_GRAPHQL_URL = "https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobBoardWithTeams"

ASHBY_QUERY = (
    "query ApiJobBoardWithTeams($organizationHostedJobsPageName: String!) {"
    "  jobBoard: jobBoardWithTeams(organizationHostedJobsPageName: $organizationHostedJobsPageName) {"
    "    teams {"
    "      id"
    "      name"
    "    }"
    "    jobPostings {"
    "      id"
    "      title"
    "      locationName"
    "      teamId"
    "    }"
    "  }"
    "}"
)


class AshbyEngine(BaseCareerEngine):
    name = "ashby"

    def _parse_job(
        self,
        item: Dict[str, Any],
        company: CompanyProfile,
        org_name: str,
        team_map: Dict[str, str],
    ) -> JobListing:
        job_id = str(item.get("id"))
        title = str(item.get("title") or "Untitled Opening").strip()
        location = str(item.get("locationName") or "India").strip() or "India"
        is_remote = "remote" in location.lower() or "remote" in title.lower()

        team_id = item.get("teamId")
        dept_name = team_map.get(team_id) if team_id else None
        url = f"https://jobs.ashbyhq.com/{org_name}/{job_id}"

        title_l = title.lower()
        job_type = "internship" if "intern" in title_l else ("contract" if "contract" in title_l else "fulltime")

        return JobListing(
            id=f"ashby_{company.id}_{job_id}",
            source="ashby",
            source_type="ats",
            company=company.name,
            title=title,
            location=location,
            url=url,
            is_remote=is_remote,
            job_type=job_type,
            department=dept_name,
            raw_metadata={"ashby_id": job_id, "team_id": team_id},
        )

    def _parse_response(self, data: Dict[str, Any], company: CompanyProfile, org_name: str) -> List[JobListing]:
        job_board = (data.get("data") or {}).get("jobBoard") or {}
        teams = job_board.get("teams") or []
        team_map = {t["id"]: t["name"] for t in teams if isinstance(t, dict) and t.get("id") and t.get("name")}
        postings = job_board.get("jobPostings") or []
        return [self._parse_job(p, company, org_name, team_map) for p in postings]

    def fetch_jobs(self, company: CompanyProfile) -> List[JobListing]:
        org_name = company.ats_identifier or company.id
        body = {
            "operationName": "ApiJobBoardWithTeams",
            "variables": {"organizationHostedJobsPageName": org_name},
            "query": ASHBY_QUERY,
        }
        resp = self.session.post_sync(
            ASHBY_GRAPHQL_URL,
            headers={"Content-Type": "application/json"},
            json=body,
        )
        return self._parse_response(resp.json(), company, org_name)

    async def fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]:
        org_name = company.ats_identifier or company.id
        body = {
            "operationName": "ApiJobBoardWithTeams",
            "variables": {"organizationHostedJobsPageName": org_name},
            "query": ASHBY_QUERY,
        }
        resp = await self.session.post_async(
            ASHBY_GRAPHQL_URL,
            headers={"Content-Type": "application/json"},
            json=body,
        )
        return self._parse_response(resp.json(), company, org_name)
