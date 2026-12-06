"""Canonical Data Models for JobScrap v0.5."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import json
import re
from typing import Any, Dict, List, Optional
import uuid

_LOCATION_ALIAS_GROUPS = (
    ("bengaluru", "bangalore", "banglore", "blr"),
    ("mumbai", "bombay"),
    ("gurugram", "gurgaon"),
    ("delhi", "new delhi", "ncr", "delhi ncr"),
    ("chennai", "madras"),
    ("kolkata", "calcutta"),
    ("hyderabad", "hyd"),
)

_ROLE_FILLERS = frozenset({"specialist", "executive", "associate", "representative"})

_EXP_ALIASES = {
    "0": "fresher",
    "0-1": "fresher",
    "0-1 year": "fresher",
    "0-1 years": "fresher",
    "0-1 yr": "fresher",
    "0-1 yrs": "fresher",
    "0 to 1": "fresher",
    "1": "fresher",
    "entry": "fresher",
    "entry-level": "fresher",
    "entry level": "fresher",
    "fresher": "fresher",
    "junior": "fresher",
    "jr": "fresher",
    "graduate": "fresher",
    "intern": "fresher",
    "internship": "fresher",
    "1-3": "mid",
    "2-4": "mid",
    "2-5": "mid",
    "mid": "mid",
    "mid-level": "mid",
    "associate": "mid",
    "3-5": "senior",
    "4-7": "senior",
    "5+": "senior",
    "5-8": "senior",
    "senior": "senior",
    "sr": "senior",
    "lead": "lead",
    "staff": "lead",
    "principal": "lead",
    "manager": "lead",
    "director": "lead",
    "8+": "lead",
    "10+": "lead",
}


def split_query_terms(raw: Optional[str]) -> Optional[List[str]]:
    """Split comma/slash/pipe/semicolon/ampersand-delimited query or location terms."""
    if not raw:
        return None
    cleaned = re.sub(r"\([^)]*\)", " ", raw)
    parts = [p.strip() for p in re.split(r"[,/|;&]+", cleaned) if p.strip()]
    return parts or None


def normalize_filter_value(value: Optional[str]) -> Optional[str]:
    """Treat empty strings and 'all' UI sentinels as None."""
    if not value:
        return None
    cleaned = value.strip().lower()
    return None if cleaned in ("", "all", "any") else cleaned


def normalize_experience_level(value: Optional[str]) -> Optional[str]:
    """Normalize user-supplied experience filters (e.g. '0-1', 'entry') to canonical levels."""
    cleaned = normalize_filter_value(value)
    if not cleaned:
        return None
    return _EXP_ALIASES.get(cleaned, cleaned)


def infer_experience_level(title: str, description: str = "", job_type: str = "fulltime") -> str:
    """Infer canonical experience level ('fresher', 'mid', 'senior', 'lead') from job text."""
    title_l = (title or "").lower()
    desc_l = (description or "").lower()

    if job_type == "internship" or re.search(
        r"\b(intern|internship|trainee|apprentice|fresher|graduate|entry[\s-]level|junior|jr\.?|l1|tier\s*1)\b",
        title_l,
    ):
        return "fresher"

    if re.search(r"\b(principal|staff|architect|director|head of|vp|vice president|lead|manager)\b", title_l):
        return "lead"

    if re.search(r"\b(senior|sr\.?|iii|iv)\b", title_l):
        return "senior"

    if re.search(
        r"\b(0\s*[-–to]+\s*[12]\s*(?:years?|yrs?)|fresher|entry[\s-]level|no prior experience)\b",
        desc_l,
    ):
        return "fresher"

    if re.search(r"\b([5-9]|1\d)\+?\s*(?:years?|yrs?)\b", desc_l):
        return "senior"

    return "mid"


def expand_location_aliases(location: str) -> List[str]:
    """Expand common Indian city spelling variants/typos and strip ', State' or '(Remote)' suffixes."""
    loc_l = location.strip().lower()
    if not loc_l or loc_l in ("all", "any"):
        return []
    for group in _LOCATION_ALIAS_GROUPS:
        if any(alias == loc_l or alias in loc_l for alias in group):
            return list(group)
    # Handle UI labels like "Pune, Maharashtra" or "India (Remote)"
    aliases = [location.strip()]
    city_part = re.sub(r"\([^)]*\)", "", location).split(",")[0].strip()
    if city_part and city_part.lower() != loc_l:
        aliases.append(city_part)
    if "remote" in loc_l and "remote" not in [a.lower() for a in aliases]:
        aliases.append("remote")
    return aliases


def keyword_stems(phrase: str) -> List[str]:
    """Extract normalized lowercase stems for multi-word or slightly misspelled role queries."""
    tokens = re.findall(r"[a-z0-9]+", phrase.lower())
    if len(tokens) > 2:
        core = [t for t in tokens if t not in _ROLE_FILLERS]
        if core:
            tokens = core
    # Prefix to 5 chars for longer words so 'enginer' -> 'engin' matches 'engineer'
    return [tok[:5] if len(tok) >= 6 else tok for tok in tokens]


def keyword_matches_text(keyword: str, text_l: str) -> bool:
    """Match keyword as substring, falling back to word-prefix token match for multi-word/typo queries."""
    kw_l = keyword.strip().lower()
    if not kw_l:
        return True
    if kw_l in text_l:
        return True
    stems = keyword_stems(kw_l)
    if not stems:
        return False
    return all(re.search(rf"\b{re.escape(stem)}", text_l) for stem in stems)


def compute_posted_after(
    posted_after: Optional[str] = None,
    posted_within_hours: Optional[int] = None,
) -> Optional[str]:
    """Resolve posted_within_hours or relative shorthands ('24h', '7d') into an ISO UTC cutoff string."""
    if posted_within_hours is not None:
        return (datetime.now(timezone.utc) - timedelta(hours=posted_within_hours)).isoformat()
    if not posted_after:
        return None
    val = posted_after.strip().lower()
    rel_match = re.fullmatch(r"(\d+)\s*(h|hr|hrs|hour|hours|d|day|days)", val)
    if rel_match:
        amount = int(rel_match.group(1))
        unit = rel_match.group(2)
        delta = timedelta(hours=amount) if unit.startswith("h") else timedelta(days=amount)
        return (datetime.now(timezone.utc) - delta).isoformat()
    return posted_after.strip()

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
    experience_level: str = ""             # 'fresher', 'mid', 'senior', 'lead' (auto-inferred if empty)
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
        if not self.experience_level:
            self.experience_level = infer_experience_level(self.title, self.description, self.job_type)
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
    work_mode: Optional[str] = None          # 'remote', 'hybrid', 'onsite'
    job_type: Optional[str] = None           # 'fulltime', 'internship', 'contract'
    experience_level: Optional[str] = None   # 'fresher', 'mid', 'senior', 'lead'
    min_salary_inr: Optional[int] = None
    posted_after: Optional[str] = None       # ISO date/datetime or relative ('24h', '7d')
    posted_within_hours: Optional[int] = None
    only_new: bool = False                   # Only return jobs unseen in previous syncs
    max_companies: Optional[int] = None      # Cap live companies scanned per request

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
            combined = f"{searchable} {desc_l}"
            if not any(keyword_matches_text(kw, combined) for kw in self.keywords if kw.strip()):
                return False

        if self.exclude_keywords:
            if any(ex.strip().lower() in title_l for ex in self.exclude_keywords if ex.strip()):
                return False

        if self.locations:
            loc_l = job.location.lower()
            expanded_locs = [alias.lower() for loc in self.locations if loc.strip() for alias in expand_location_aliases(loc)]
            if expanded_locs and not any(alias in loc_l for alias in expanded_locs):
                return False

        if self.is_remote is not None and job.is_remote != self.is_remote:
            return False

        wm = normalize_filter_value(self.work_mode)
        if wm:
            combined_wm = f"{title_l} {job.location.lower()} {desc_l}"
            is_rem = job.is_remote or "remote" in combined_wm or "wfh" in combined_wm or "work from home" in combined_wm
            is_hyb = "hybrid" in combined_wm
            if wm == "remote" and not is_rem:
                return False
            if wm == "hybrid" and not is_hyb:
                return False
            if wm == "onsite" and (is_rem or is_hyb):
                return False

        jt = normalize_filter_value(self.job_type)
        if jt and job.job_type.lower() != jt:
            return False

        if self.experience_level:
            target_exp = normalize_experience_level(self.experience_level)
            if target_exp and job.experience_level.lower() != target_exp:
                return False

        if self.min_salary_inr is not None:
            salary_val = job.max_salary_inr or job.min_salary_inr
            if salary_val is None or salary_val < self.min_salary_inr:
                return False

        cutoff = compute_posted_after(self.posted_after, self.posted_within_hours)
        if cutoff and job.posted_date:
            if "T" in cutoff and "T" in job.posted_date:
                try:
                    job_dt = datetime.fromisoformat(job.posted_date.replace("Z", "+00:00"))
                    cut_dt = datetime.fromisoformat(cutoff.replace("Z", "+00:00"))
                    if job_dt.tzinfo is None:
                        job_dt = job_dt.replace(tzinfo=timezone.utc)
                    if cut_dt.tzinfo is None:
                        cut_dt = cut_dt.replace(tzinfo=timezone.utc)
                    if job_dt < cut_dt:
                        return False
                except ValueError:
                    if job.posted_date[:10] < cutoff[:10]:
                        return False
            elif job.posted_date[:10] < cutoff[:10]:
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
