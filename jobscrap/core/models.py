"""Canonical Data Models for JobScrap v0.5."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import json
import re
from typing import Any, Dict, List, Optional, Union
import uuid

from jobscrap.core.query import ParsedQuery, keyword_stems, parse_query, term_matches_text
from jobscrap.core.roles import FILTER_OPTIONS, ROLE_CATEGORIES, ROLE_PRESETS, resolve_role_preset
from jobscrap.core.taxonomy import industry_matches, normalize_industry

_LOCATION_ALIAS_GROUPS = (
    ("bengaluru", "bangalore", "banglore", "blr"),
    ("mumbai", "bombay"),
    ("gurugram", "gurgaon"),
    ("delhi", "new delhi", "ncr", "delhi ncr"),
    ("chennai", "madras"),
    ("kolkata", "calcutta"),
    ("hyderabad", "hyd"),
    ("new york", "new york city", "nyc"),
    ("san francisco", "san fran", "bay area"),
    ("munich", "muenchen"),
    ("kyiv", "kiev"),
    ("mexico city", "cdmx"),
    ("sao paulo", "sampa"),
    ("tel aviv", "tel-aviv"),
)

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


def coerce_department(value: Any) -> Optional[str]:
    """Safely normalize ATS department values (str, list, dict, or None) into Optional[str]."""
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list):
        parts = [coerce_department(v) for v in value]
        joined = ", ".join(p for p in parts if p)
        return joined or None
    if isinstance(value, dict):
        for k in ("name", "label", "title", "Department_Name"):
            if value.get(k):
                return str(value[k]).strip() or None
        return None
    return str(value).strip() or None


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
        r"\b(intern|internship|trainee|apprentice|fresher|graduate|entry[\s-]level|junior|jr\.?)\b",
        title_l,
    ):
        return "fresher"

    if re.search(r"\b(principal|staff|architect|director|head of|vp|vice president|lead|manager)\b", title_l):
        return "lead"

    if re.search(r"\b(senior|sr\.?|iii|iv)\b", title_l):
        return "senior"

    if re.search(r"\b(l1|tier\s*1)\b", title_l):
        return "fresher"

    if re.search(
        r"\b(0\s*[-–to]+\s*[12]\s*(?:years?|yrs?)|fresher|entry[\s-]level|no prior experience)\b",
        desc_l,
    ):
        return "fresher"

    range_m = re.search(r"\b(\d{1,2})\s*[-–to]+\s*(\d{1,2})\s*(?:years?|yrs?)\b", desc_l)
    if range_m:
        lo = int(range_m.group(1))
        if lo <= 1:
            return "fresher"
        if lo <= 4:
            return "mid"
        return "senior"

    if re.search(r"\b([5-9]|1\d)\+?\s*(?:years?|yrs?)\b", desc_l):
        return "senior"

    return "mid"


def expand_location_aliases(location: str) -> List[str]:
    """Expand common Indian city spelling variants/typos and strip ', State' or '(Remote)' suffixes."""
    loc_l = location.strip().lower()
    if not loc_l or loc_l in ("all", "any"):
        return []
    aliases: List[str] = []
    for group in _LOCATION_ALIAS_GROUPS:
        if any(re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", loc_l) for alias in group):
            aliases = list(group)
            break
    if not aliases:
        aliases = [location.strip()]
        city_part = re.sub(r"\([^)]*\)", "", location).split(",")[0].strip()
        if city_part and city_part.lower() != loc_l:
            aliases.append(city_part)
    if "remote" in loc_l and "remote" not in [a.lower() for a in aliases]:
        aliases.append("remote")
    return aliases


def split_multi_values(raw: Optional[Any]) -> List[str]:
    """Split a comma-separated string or list into normalized non-empty lowercase values, ignoring 'all'."""
    if not raw:
        return []
    items = raw.split(",") if isinstance(raw, str) else raw
    out: List[str] = []
    for item in items:
        val = normalize_filter_value(str(item))
        if val:
            out.append(val)
    return out


def compute_posted_after(
    posted_after: Optional[str] = None,
    posted_within_hours: Optional[int] = None,
    posted_within_days: Optional[int] = None,
) -> Optional[str]:
    """Resolve posted_within_hours, posted_within_days, or relative shorthands ('24h', '7d') into an ISO UTC cutoff."""
    if posted_within_hours is not None:
        return (datetime.now(timezone.utc) - timedelta(hours=posted_within_hours)).isoformat()
    if posted_within_days is not None:
        return (datetime.now(timezone.utc) - timedelta(days=posted_within_days)).isoformat()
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
    min_amount: Optional[float] = None
    max_amount: Optional[float] = None
    period: str = "annual"

    def display(self) -> str:
        if self.currency != "INR" and (self.min_amount is not None or self.max_amount is not None):
            low = f"{self.min_amount:,.0f}" if self.min_amount is not None else None
            high = f"{self.max_amount:,.0f}" if self.max_amount is not None else None
            amount = f"{low} - {high}" if low and high and low != high else (low or high or "")
            return f"{self.currency} {amount}".strip()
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
        d = asdict(self)
        d["canonical_industry"] = normalize_industry(self.industry)
        return d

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
    work_mode: str = ""                    # 'remote', 'hybrid', 'onsite' (auto-inferred if empty)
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
    skills: List[str] = field(default_factory=list)
    min_yoe: Optional[int] = None
    max_yoe: Optional[int] = None
    visa_sponsored: Optional[bool] = None
    country: Optional[str] = None
    summary: str = ""
    raw_metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        from jobscrap.pipeline.enrichment import enrich_job

        if not self.id:
            self.id = str(uuid.uuid4())
        self.department = coerce_department(self.department)
        if not self.work_mode:
            wm_txt = f"{self.title} {self.location}".lower()
            if self.is_remote or "remote" in wm_txt or "wfh" in wm_txt or "work from home" in wm_txt:
                self.work_mode = "remote"
            elif "hybrid" in wm_txt or re.search(r"\bhybrid\b", (self.description or "").lower()):
                self.work_mode = "hybrid"
            else:
                self.work_mode = "onsite"
        enrich_job(self)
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
            d["salary_details"] = asdict(self.salary)
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), default=str)


@dataclass
class JobFilter:
    """Unified filter specification for company pre-selection and job matching."""

    # Company-level pre-filters (applied before making HTTP requests)
    companies: Optional[List[str]] = None
    exclude_companies: Optional[List[str]] = None
    industry: Optional[str] = None
    tier: Optional[Union[int, str, List[int]]] = None
    ats_type: Optional[str] = None
    portal_type: Optional[str] = None        # 'ats' or 'custom'
    company_tags: Optional[List[str]] = None

    # Job-level post-filters
    raw_query: Optional[str] = None          # Boolean query string e.g. 'backend (python OR go) -intern'
    role_category: Optional[str] = None      # Category slug(s) e.g. 'technical_support_it_ops' (comma-separated)
    role_preset: Optional[str] = None        # Sub-role/preset slug(s) or labels (comma-separated)
    title_only: bool = False                 # Match query/keywords against title only (avoids description noise)
    keywords: Optional[List[str]] = None
    exclude_keywords: Optional[List[str]] = None
    skills: Optional[List[str]] = None
    department: Optional[List[str]] = None
    locations: Optional[List[str]] = None
    include_remote: bool = False             # When True with locations, return local OR remote jobs
    country: Optional[str] = None
    is_remote: Optional[bool] = None
    work_mode: Optional[str] = None          # 'remote', 'hybrid', 'onsite' (comma-separated allowed)
    job_type: Optional[str] = None           # 'fulltime', 'internship', 'contract' (comma-separated allowed)
    experience_level: Optional[str] = None   # 'fresher', 'mid', 'senior', 'lead' (comma-separated allowed)
    min_yoe: Optional[int] = None
    max_yoe: Optional[int] = None
    visa_sponsored: Optional[bool] = None
    min_salary_inr: Optional[int] = None
    posted_after: Optional[str] = None       # ISO date/datetime or relative ('24h', '7d')
    posted_within_hours: Optional[int] = None
    posted_within_days: Optional[int] = None
    max_age_days: Optional[int] = None       # Hide postings older than N days (ghost-job filter)
    only_new: bool = False                   # Only return jobs unseen in previous syncs
    max_companies: Optional[int] = None      # Cap live companies scanned per request

    def parsed_query(self) -> Optional[ParsedQuery]:
        if self.raw_query and self.raw_query.strip():
            return parse_query(self.raw_query)
        parts = [p for p in (resolve_role_preset(self.role_preset), resolve_role_preset(self.role_category)) if p]
        if parts:
            return parse_query(parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")")
        return None

    def parsed_tiers(self) -> List[int]:
        if self.tier is None:
            return []
        if isinstance(self.tier, int):
            return [self.tier]
        if isinstance(self.tier, str):
            return [int(t.strip()) for t in self.tier.split(",") if t.strip().isdigit()]
        return [int(t) for t in self.tier]

    def matches_company(self, company: CompanyProfile) -> bool:
        if self.companies:
            comp_name_l = company.name.lower()
            comp_id_l = company.id.lower()
            if not any(
                c.strip().lower() in comp_name_l or c.strip().lower() == comp_id_l
                for c in self.companies if c.strip()
            ):
                return False
        if self.exclude_companies:
            comp_name_l = company.name.lower()
            comp_id_l = company.id.lower()
            if any(ex.strip().lower() in comp_name_l or ex.strip().lower() == comp_id_l for ex in self.exclude_companies if ex.strip()):
                return False
        industries = split_multi_values(self.industry)
        if industries and not any(industry_matches(ind, company.industry) for ind in industries):
            return False
        tiers = self.parsed_tiers()
        if tiers and company.tier not in tiers:
            return False
        pt = normalize_filter_value(self.portal_type)
        if pt == "custom" and company.ats_type.lower() != "custom":
            return False
        if pt == "ats" and company.ats_type.lower() == "custom":
            return False
        ats_list = split_multi_values(self.ats_type)
        if ats_list and company.ats_type.lower() not in ats_list:
            return False
        if self.company_tags:
            comp_tags = {t.lower() for t in company.tags}
            if not any(t.lower() in comp_tags for t in self.company_tags):
                return False
        return True

    def matches_job(self, job: JobListing) -> bool:
        title_l = job.title.lower()
        dept_l = (coerce_department(job.department) or "").lower()
        desc_l = (job.description or "").lower()
        skills_l = " ".join(job.skills or []).lower()
        searchable = f"{title_l} {dept_l}"
        combined = f"{searchable} {skills_l} {desc_l}"

        if self.companies:
            comp_l = job.company.lower()
            if not any(c.strip().lower() in comp_l for c in self.companies if c.strip()):
                return False

        if self.exclude_companies:
            comp_l = job.company.lower()
            if any(ex.strip().lower() in comp_l for ex in self.exclude_companies if ex.strip()):
                return False

        match_target = title_l if self.title_only else combined
        pq = self.parsed_query()
        if pq and not pq.is_empty():
            if not pq.matches(match_target, title_l=title_l):
                return False
        elif self.keywords:
            if not any(term_matches_text(kw, match_target) for kw in self.keywords if kw.strip()):
                return False

        if self.exclude_keywords:
            if any(ex.strip().lower() in title_l for ex in self.exclude_keywords if ex.strip()):
                return False

        if self.skills:
            job_skill_set = {s.lower() for s in (job.skills or [])}
            for req_skill in self.skills:
                rs = req_skill.strip().lower()
                if rs and rs not in job_skill_set and not term_matches_text(rs, combined):
                    return False

        if self.department:
            depts = split_multi_values(self.department)
            if depts and not any(d in dept_l or d in title_l for d in depts):
                return False

        if self.locations:
            loc_l = job.location.lower()
            expanded_locs = [alias.lower() for loc in self.locations if loc.strip() for alias in expand_location_aliases(loc)]
            loc_hit = bool(expanded_locs and any(alias in loc_l for alias in expanded_locs))
            remote_hit = self.include_remote and (job.is_remote or "remote" in loc_l)
            if expanded_locs and not (loc_hit or remote_hit):
                return False

        pt = normalize_filter_value(self.portal_type)
        if pt == "custom" and job.source.lower() not in ("custom", "jsonld"):
            return False
        if pt == "ats" and job.source.lower() in ("custom", "jsonld"):
            return False

        country_val = normalize_filter_value(self.country)
        if country_val:
            job_country = (job.country or "").lower()
            if country_val not in job_country and country_val not in job.location.lower():
                return False

        if self.is_remote is not None and job.is_remote != self.is_remote:
            return False

        wms = split_multi_values(self.work_mode)
        if wms:
            job_wm = normalize_filter_value(getattr(job, "work_mode", None))
            if job_wm not in ("remote", "hybrid", "onsite"):
                combined_wm = f"{title_l} {job.location.lower()}"
                is_rem = job.is_remote or "remote" in combined_wm or "wfh" in combined_wm or "work from home" in combined_wm
                is_hyb = "hybrid" in combined_wm or bool(re.search(r"\bhybrid\b", desc_l))
                job_wm = "remote" if is_rem else ("hybrid" if is_hyb else "onsite")
            if job_wm not in wms:
                return False

        jts = split_multi_values(self.job_type)
        if jts and job.job_type.lower() not in jts:
            return False

        exps = [normalize_experience_level(e) for e in split_multi_values(self.experience_level)]
        exps = [e for e in exps if e]
        if exps and job.experience_level.lower() not in exps:
            return False

        if self.min_yoe is not None and job.max_yoe is not None and job.max_yoe < self.min_yoe:
            return False
        if self.max_yoe is not None and job.min_yoe is not None and job.min_yoe > self.max_yoe:
            return False

        if self.visa_sponsored is not None:
            if job.visa_sponsored != self.visa_sponsored:
                return False

        if self.min_salary_inr is not None:
            salary_val = job.max_salary_inr or job.min_salary_inr
            if salary_val is None or salary_val < self.min_salary_inr:
                return False

        cutoff = compute_posted_after(
            self.posted_after,
            self.posted_within_hours,
            self.posted_within_days or self.max_age_days,
        )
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
    """Summary of a multi-company scan and its latest-snapshot persistence outcome."""

    companies_scanned: int
    companies_failed: int
    total_fetched: int
    total_matched: int
    new_jobs: List[JobListing]
    all_matched_jobs: List[JobListing]
    closed_count: int = 0
    errors: Dict[str, str] = field(default_factory=dict)
    snapshot_status: str = "not_requested"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "companies_scanned": self.companies_scanned,
            "companies_failed": self.companies_failed,
            "total_fetched": self.total_fetched,
            "total_matched": self.total_matched,
            "new_jobs_count": len(self.new_jobs),
            "closed_count": self.closed_count,
            "snapshot_status": self.snapshot_status,
            "new_jobs": [j.to_dict() for j in self.new_jobs],
            "errors": self.errors,
        }
