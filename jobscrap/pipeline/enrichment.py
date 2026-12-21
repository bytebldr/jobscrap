"""Ingestion-Time Job Enrichment: Skills, YoE, Visa Sponsorship, Country, and Summary."""

import json
import logging
import os
import re
from typing import Any, List, Optional, Tuple

logger = logging.getLogger("jobscrap.enrichment")

_SKILL_PATTERNS: List[Tuple[str, str]] = [
    ("Python", r"\bpython\b"),
    ("Java", r"\bjava\b"),
    ("JavaScript", r"\b(?:javascript|js)\b"),
    ("TypeScript", r"\b(?:typescript|ts)\b"),
    ("Go", r"\b(?:golang|go\s+programming|go\s+developer)\b"),
    ("Rust", r"\brust\b"),
    ("C++", r"(?:(?<!\w)c\+\+(?!\w)|\bcpp\b)"),
    ("C#", r"(?:(?<!\w)c#(?!\w)|(?<!\w)\.net\b|\bdotnet\b)"),
    ("SQL", r"\b(?:sql|postgresql|postgres|mysql|sqlite|mssql)\b"),
    ("NoSQL", r"\b(?:mongodb|dynamodb|redis|cassandra|elasticsearch)\b"),
    ("React", r"\b(?:react|reactjs|react\.js|next\.js|nextjs)\b"),
    ("Angular", r"\bangular\b"),
    ("Vue", r"\b(?:vue|vuejs|vue\.js)\b"),
    ("Node.js", r"\b(?:node\.js|nodejs|express\.js|nestjs)\b"),
    ("FastAPI", r"\bfastapi\b"),
    ("Django", r"\bdjango\b"),
    ("Flask", r"\bflask\b"),
    ("Spring Boot", r"\bspring\s*boot\b"),
    ("AWS", r"\b(?:aws|amazon web services|ec2|s3|lambda)\b"),
    ("Azure", r"\b(?:azure|microsoft azure)\b"),
    ("GCP", r"\b(?:gcp|google cloud)\b"),
    ("Docker", r"\bdocker\b"),
    ("Kubernetes", r"\b(?:kubernetes|k8s)\b"),
    ("Terraform", r"\bterraform\b"),
    ("Linux", r"\b(?:linux|ubuntu|rhel|centos)\b"),
    ("Windows Server", r"\b(?:windows server|active directory|intune|azure ad|entra)\b"),
    ("Networking", r"\b(?:tcp/ip|dns|dhcp|vpn|firewall|cisco|ccna|networking)\b"),
    ("ITIL", r"\b(?:itil|itsm|servicenow|jira service)\b"),
    ("Jira", r"\bjira\b"),
    ("Git", r"\b(?:git|github|gitlab)\b"),
    ("CI/CD", r"\b(?:ci/cd|jenkins|github actions|gitlab ci)\b"),
    ("Kafka", r"\bkafka\b"),
    ("Spark", r"\b(?:spark|pyspark|databricks)\b"),
    ("Snowflake", r"\bsnowflake\b"),
    ("PyTorch", r"\bpytorch\b"),
    ("TensorFlow", r"\btensorflow\b"),
    ("LLM / GenAI", r"\b(?:llm|generative ai|genai|langchain|rag|openai|gemini)\b"),
    ("GraphQL", r"\bgraphql\b"),
    ("REST API", r"\b(?:rest\s*api|restful)\b"),
    ("Selenium", r"\b(?:selenium|playwright|cypress|pytest)\b"),
    ("Figma", r"\bfigma\b"),
    ("Tableau", r"\btableau\b"),
    ("Power BI", r"\bpower\s*bi\b"),
    ("Salesforce", r"\bsalesforce\b"),
    ("SAP", r"\bsap\b"),
]

_INDIAN_CITIES = (
    "bengaluru", "bangalore", "banglore", "mumbai", "bombay", "pune", "hyderabad",
    "chennai", "madras", "delhi", "new delhi", "ncr", "gurgaon", "gurugram", "noida",
    "kolkata", "calcutta", "ahmedabad", "kochi", "jaipur", "indore", "chandigarh",
    "coimbatore", "bhubaneswar", "thiruvananthapuram", "surat", "nagpur", "india",
)

_COUNTRY_PATTERNS: List[Tuple[str, Tuple[str, ...]]] = [
    ("India", _INDIAN_CITIES),
    ("United States", ("united states", "usa", "u.s.", "san francisco", "new york", "seattle", "austin", "boston", "chicago", "california")),
    ("United Kingdom", ("united kingdom", "uk", "london", "manchester", "edinburgh")),
    ("Canada", ("canada", "toronto", "vancouver", "montreal")),
    ("Germany", ("germany", "berlin", "munich", "frankfurt")),
    ("Singapore", ("singapore",)),
    ("Australia", ("australia", "sydney", "melbourne")),
    ("UAE", ("uae", "dubai", "abu dhabi")),
    ("France", ("france", "paris", "lyon", "marseille")),
    ("Netherlands", ("netherlands", "amsterdam", "rotterdam", "eindhoven")),
    ("Ireland", ("ireland", "dublin", "cork")),
    ("Japan", ("japan", "tokyo", "osaka", "kyoto")),
    ("China", ("china", "beijing", "shanghai", "shenzhen")),
    ("South Korea", ("south korea", "seoul", "busan")),
    ("Switzerland", ("switzerland", "zurich", "geneva")),
    ("Sweden", ("sweden", "stockholm", "gothenburg")),
    ("Poland", ("poland", "warsaw", "krakow", "wroclaw")),
    ("Brazil", ("brazil", "sao paulo", "rio de janeiro")),
    ("Mexico", ("mexico", "mexico city", "cdmx")),
]


def extract_skills(title: str, description: str = "", department: Optional[str] = None) -> List[str]:
    """Extract normalized skill tags from title, department, and description."""
    text = f"{title or ''} {department or ''} {description or ''}".lower()
    found: List[str] = []
    for label, pattern in _SKILL_PATTERNS:
        if re.search(pattern, text):
            found.append(label)
    return found


def extract_yoe(title: str, description: str = "", job_type: str = "fulltime") -> Tuple[Optional[int], Optional[int]]:
    """Extract (min_yoe, max_yoe) from job text."""
    title_l = (title or "").lower()
    desc_l = (description or "").lower()
    combined = f"{title_l} {desc_l}"

    if job_type == "internship" or re.search(r"\b(intern|internship|fresher|trainee|graduate)\b", title_l):
        return 0, 1

    range_m = re.search(r"\b(\d{1,2})\s*(?:-|–|to)\s*(\d{1,2})\s*\+?\s*(?:years?|yrs?)\b", combined)
    if range_m:
        lo, hi = int(range_m.group(1)), int(range_m.group(2))
        if lo <= hi <= 25:
            return lo, hi

    plus_m = re.search(r"\b(\d{1,2})\s*\+\s*(?:years?|yrs?)\b", combined)
    if plus_m:
        lo = int(plus_m.group(1))
        if lo <= 25:
            return lo, None

    upto_m = re.search(r"\bup\s+to\s+(\d{1,2})\s*(?:years?|yrs?)\b", combined)
    if upto_m:
        hi = int(upto_m.group(1))
        if 0 < hi <= 25:
            return 0, hi

    single_m = re.search(r"\b(?:minimum|at least|min\.?)?\s*(\d{1,2})\s*(?:years?|yrs?)\s+(?:of\s+)?experience\b", combined)
    if single_m:
        lo = int(single_m.group(1))
        if lo <= 25:
            return lo, None

    if re.search(r"\b(fresher|freshers\s+welcome|entry[\s-]level|no prior experience|0\s*[-–to]+\s*1\s*(?:yr|yrs|year|years))\b", desc_l):
        return 0, 1

    return None, None


def extract_visa_sponsorship(description: str = "") -> Optional[bool]:
    """Detect explicit visa sponsorship availability or restriction."""
    desc_l = (description or "").lower()
    if not desc_l:
        return None
    if re.search(
        r"(?:no|not|unable to|cannot|without)\s+(?:provide\s+)?(?:visa\s+)?sponsor|"
        r"do not sponsor|does not sponsor|"
        r"(?:visa\s+)?sponsor(?:ship)?\s+(?:is\s+)?not\s+(?:available|provided|offered|supported)",
        desc_l,
    ):
        return False
    if re.search(r"\b(?:visa sponsorship|h-?1b|relocation and visa|sponsor(?:ship)? available)\b", desc_l):
        return True
    return None


def extract_country(location: str = "") -> Optional[str]:
    """Infer canonical country from location string."""
    loc_l = (location or "").lower()
    if not loc_l:
        return None
    for country, terms in _COUNTRY_PATTERNS:
        if any(re.search(rf"(?<!\w){re.escape(t)}(?!\w)", loc_l) for t in terms):
            return country
    if "remote" in loc_l:
        return "Remote"
    return None


def extract_summary(description: str = "", max_len: int = 240) -> str:
    """Create a concise 1-2 sentence summary from a raw job description."""
    clean = re.sub(r"\s+", " ", (description or "")).strip()
    if not clean:
        return ""
    if len(clean) <= max_len:
        return clean
    cutoff = clean[:max_len].rfind(". ")
    if cutoff > 60:
        return clean[: cutoff + 1]
    return clean[: max_len - 3].rstrip() + "..."


def enrich_job(job: Any, use_llm: bool = False) -> Any:
    """Populate skills, min_yoe, max_yoe, visa_sponsored, country, and summary on a JobListing."""
    if not getattr(job, "skills", None):
        job.skills = extract_skills(job.title, job.description, job.department)

    if getattr(job, "min_yoe", None) is None and getattr(job, "max_yoe", None) is None:
        lo, hi = extract_yoe(job.title, job.description, job.job_type)
        job.min_yoe = lo
        job.max_yoe = hi

    if getattr(job, "visa_sponsored", None) is None:
        job.visa_sponsored = extract_visa_sponsorship(job.description)

    if not getattr(job, "country", None):
        job.country = extract_country(job.location)

    if not getattr(job, "summary", None) and job.description:
        job.summary = extract_summary(job.description)

    if use_llm and os.getenv("GEMINI_API_KEY") and (job.min_yoe is None or not job.skills):
        _enrich_with_gemini_fallback(job)

    return job


def _enrich_with_gemini_fallback(job: Any) -> None:
    """Optional Gemini enrichment fallback when GEMINI_API_KEY is set and regex left gaps."""
    try:
        from google import genai
        client = genai.Client()
        prompt = (
            f"Extract JSON with keys skills (list of strings), min_yoe (int or null), "
            f"max_yoe (int or null), visa_sponsored (bool or null) from:\n"
            f"Title: {job.title}\nLocation: {job.location}\nDescription: {(job.description or '')[:1200]}"
        )
        resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (resp.text or "").strip())
        data = json.loads(raw)
        if not job.skills and isinstance(data.get("skills"), list):
            job.skills = [str(s) for s in data["skills"][:12]]
        if job.min_yoe is None and isinstance(data.get("min_yoe"), int):
            job.min_yoe = data["min_yoe"]
        if job.max_yoe is None and isinstance(data.get("max_yoe"), int):
            job.max_yoe = data["max_yoe"]
        if job.visa_sponsored is None and isinstance(data.get("visa_sponsored"), bool):
            job.visa_sponsored = data["visa_sponsored"]
    except Exception as err:
        logger.debug(f"Gemini enrichment fallback skipped: {err}")


def score_job_match(
    job: Any,
    candidate_skills: List[str],
    candidate_yoe: Optional[int] = None,
    candidate_location: Optional[str] = None,
) -> dict:
    """Compute a 0-100 match score, matched/missing skills, and YoE fit for a job dict or JobListing."""
    get = job.get if isinstance(job, dict) else lambda k, d=None: getattr(job, k, d)
    job_skills = [str(s) for s in (get("skills") or [])]
    if not job_skills:
        job_skills = extract_skills(get("title") or "", get("description") or "", get("department"))

    cand_l = {s.strip().lower(): s.strip() for s in candidate_skills if s.strip()}
    job_l = {s.lower(): s for s in job_skills}

    matched = [job_l[k] for k in job_l if k in cand_l]
    missing = [job_l[k] for k in job_l if k not in cand_l]

    skill_score = 70.0 * (len(matched) / len(job_l)) if job_l else (50.0 if cand_l else 40.0)

    yoe_fit = "match"
    yoe_score = 20.0
    if candidate_yoe is not None:
        min_y, max_y = get("min_yoe"), get("max_yoe")
        if min_y is not None and candidate_yoe < min_y:
            yoe_fit = "underqualified"
            yoe_score = max(0.0, 20.0 - 5.0 * (min_y - candidate_yoe))
        elif max_y is not None and candidate_yoe > max_y + 2:
            yoe_fit = "overqualified"
            yoe_score = 10.0

    loc_score = 10.0
    if candidate_location:
        loc_l = (get("location") or "").lower()
        if candidate_location.lower() not in loc_l and not get("is_remote") and "remote" not in loc_l:
            loc_score = 0.0

    return {
        "match_score": min(100, round(skill_score + yoe_score + loc_score)),
        "matched_skills": matched,
        "missing_skills": missing,
        "yoe_fit": yoe_fit,
    }
