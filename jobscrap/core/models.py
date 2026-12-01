"""Canonical Data Models for JobScrap v0.5."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional
import uuid

@dataclass
class SalaryRange:
    min_inr: Optional[int] = None
    max_inr: Optional[int] = None
    currency: str = "INR"
    raw_text: Optional[str] = None

    def display(self) -> str:
        if self.min_inr and self.max_inr:
            if self.min_inr == self.max_inr:
                return f"₹{self.min_inr:,}"
            return f"₹{self.min_inr:,} - ₹{self.max_inr:,}"
        elif self.min_inr:
            return f"₹{self.min_inr:,}+"
        return self.raw_text or "Competitive / Not Disclosed"

@dataclass
class CompanyProfile:
    id: str
    name: str
    domain: str
    careers_url: str
    industry: str = "Technology"
    hq_location: str = "India"
    tier: int = 1
    ats_type: str = "custom"
    ats_identifier: Optional[str] = None
    api_endpoint: Optional[str] = None
    is_verified: bool = True
    tags: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

@dataclass
class JobListing:
    id: str                                # Deterministic ID or unique hash
    source: str                            # e.g. 'greenhouse', 'lever', 'ashby', 'smartrecruiters', 'workday'
    source_type: str                       # 'ats' (direct primary career engine)
    company: str                           # Company display name
    title: str                             # Normalized job title
    location: str                          # Job location (e.g., 'Bengaluru, India', 'Remote')
    url: str                               # Direct application URL (official site)
    description: str = ""                  # Full text or clean excerpt
    is_remote: bool = False                # Remote flag
    job_type: str = "fulltime"             # 'fulltime', 'internship', 'contract'
    experience_level: str = "mid"          # 'fresher', 'mid', 'senior', 'lead'
    salary: Optional[SalaryRange] = None   # Structured salary
    min_salary_inr: Optional[int] = None   # Flat minimum INR for fast queries
    max_salary_inr: Optional[int] = None   # Flat maximum INR for fast queries
    department: Optional[str] = None       # Department / team name
    posted_date: Optional[str] = None      # ISO 8601 string
    scraped_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    status: str = "live"                   # 'live' | 'dead' | 'unchecked'
    dedup_group_id: Optional[str] = None   # Cross-portal deduplication ID
    raw_metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.id:
            self.id = str(uuid.uuid4())
        if self.salary and not self.min_salary_inr:
            self.min_salary_inr = self.salary.min_inr
        if self.salary and not self.max_salary_inr:
            self.max_salary_inr = self.salary.max_inr

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        if self.salary:
            d["salary"] = self.salary.display()
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), default=str)


@dataclass
class JobFilter:
    """Unified filter specification for company pre-selection and job matching."""

    # Company-level pre-filters (applied before making HTTP requests)
    companies: Optional[List[str]] = None
    industry: Optional[str] = None
    tier: Optional[int] = None
    ats_type: Optional[str] = None
    company_tags: Optional[List[str]] = None

    # Job-level post-filters
    keywords: Optional[List[str]] = None
    exclude_keywords: Optional[List[str]] = None
    locations: Optional[List[str]] = None
    is_remote: Optional[bool] = None
    job_type: Optional[str] = None           # 'fulltime', 'internship', 'contract'
    experience_level: Optional[str] = None   # 'fresher', 'mid', 'senior', 'lead'
    min_salary_inr: Optional[int] = None
    posted_after: Optional[str] = None       # ISO date string 'YYYY-MM-DD'
    only_new: bool = False                   # Only return jobs unseen in previous syncs

    def matches_company(self, company: CompanyProfile) -> bool:
        if self.industry and self.industry.lower() not in company.industry.lower():
            return False
        if self.tier is not None and company.tier != self.tier:
            return False
        if self.ats_type and company.ats_type.lower() != self.ats_type.lower():
            return False
        if self.company_tags:
            comp_tags = {t.lower() for t in company.tags}
            if not any(t.lower() in comp_tags for t in self.company_tags):
                return False
        return True

    def matches_job(self, job: JobListing) -> bool:
        title_l = job.title.lower()
        dept_l = (job.department or "").lower()
        desc_l = (job.description or "").lower()
        searchable = f"{title_l} {dept_l}"

        if self.keywords:
            if not any(kw.strip().lower() in searchable or kw.strip().lower() in desc_l for kw in self.keywords if kw.strip()):
                return False

        if self.exclude_keywords:
            if any(ex.strip().lower() in title_l for ex in self.exclude_keywords if ex.strip()):
                return False

        if self.locations:
            loc_l = job.location.lower()
            if not any(loc.strip().lower() in loc_l for loc in self.locations if loc.strip()):
                return False

        if self.is_remote is not None and job.is_remote != self.is_remote:
            return False

        if self.job_type and job.job_type.lower() != self.job_type.lower():
            return False

        if self.experience_level and job.experience_level.lower() != self.experience_level.lower():
            return False

        if self.min_salary_inr is not None:
            salary_val = job.max_salary_inr or job.min_salary_inr
            if salary_val is None or salary_val < self.min_salary_inr:
                return False

        if self.posted_after and job.posted_date:
            if job.posted_date[:10] < self.posted_after[:10]:
                return False

        return True


@dataclass
class SyncResult:
    """Summary of an incremental multi-company job sync run."""

    companies_scanned: int
    companies_failed: int
    total_fetched: int
    total_matched: int
    new_jobs: List[JobListing]
    all_matched_jobs: List[JobListing]
    closed_count: int = 0
    errors: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "companies_scanned": self.companies_scanned,
            "companies_failed": self.companies_failed,
            "total_fetched": self.total_fetched,
            "total_matched": self.total_matched,
            "new_jobs_count": len(self.new_jobs),
            "closed_count": self.closed_count,
            "new_jobs": [j.to_dict() for j in self.new_jobs],
            "errors": self.errors,
        }
