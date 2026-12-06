"""Natural Language to Structured JobFilter Translator."""

import json
import os
import re
from typing import List, Optional

from jobscrap.core.models import JobFilter
from jobscrap.core.taxonomy import CANONICAL_INDUSTRIES
from jobscrap.pipeline.enrichment import _SKILL_PATTERNS

_NL_LOCATIONS = (
    "bengaluru", "bangalore", "banglore", "hyderabad", "pune", "mumbai", "chennai",
    "delhi", "new delhi", "ncr", "gurugram", "gurgaon", "noida", "kolkata",
    "ahmedabad", "kochi", "india", "united states", "usa", "uk", "london", "singapore",
)

_STOP_WORDS = {
    "a", "an", "the", "in", "at", "for", "of", "on", "to", "with", "and", "or",
    "roles", "role", "jobs", "job", "openings", "opening", "positions", "position",
    "paying", "salary", "above", "over", "more", "than", "under", "below", "last",
    "past", "within", "years", "year", "yrs", "yr", "yoe", "exp", "experience",
    "lpa", "lakhs", "lakh", "find", "me", "show", "looking", "want", "need",
}


def parse_nl_query(text: str, use_llm: bool = False) -> JobFilter:
    """Translate a plain-English job query into a structured JobFilter."""
    raw = (text or "").strip()
    if not raw:
        return JobFilter()
    lower = raw.lower()

    # 1. Work mode
    work_modes: List[str] = []
    if re.search(r"\b(?:remote|wfh|work from home)\b", lower):
        work_modes.append("remote")
    if re.search(r"\bhybrid\b", lower):
        work_modes.append("hybrid")
    if re.search(r"\b(?:onsite|on-site|in-office)\b", lower):
        work_modes.append("onsite")
    work_mode = ",".join(work_modes) if work_modes else None

    # 2. Job type
    job_type: Optional[str] = None
    if re.search(r"\b(?:intern|internship)\b", lower):
        job_type = "internship"
    elif re.search(r"\b(?:contract|freelance)\b", lower):
        job_type = "contract"
    elif re.search(r"\bfull[\s-]?time\b", lower):
        job_type = "fulltime"

    # 3. Experience / YoE
    min_yoe: Optional[int] = None
    max_yoe: Optional[int] = None
    exp_level: Optional[str] = None
    yoe_range = re.search(r"\b(\d{1,2})\s*(?:-|–|to)\s*(\d{1,2})\s*(?:yoe|yrs?|years?)\b", lower)
    if yoe_range:
        min_yoe, max_yoe = int(yoe_range.group(1)), int(yoe_range.group(2))
        if max_yoe <= 1:
            exp_level = "fresher"
    elif re.search(r"\b(?:fresher|entry[\s-]?level|graduate|0\s*yoe)\b", lower):
        min_yoe, max_yoe, exp_level = 0, 1, "fresher"
    elif re.search(r"\b(?:senior|sr\.?)\b", lower):
        exp_level = "senior"
    elif re.search(r"\b(?:lead|staff|principal)\b", lower):
        exp_level = "lead"

    # 4. Salary (>15 LPA / 15+ LPA / 15 lpa)
    min_salary_inr: Optional[int] = None
    sal_m = re.search(r"(?:>|>=|above|over|min\.?|paying)?\s*(\d+(?:\.\d+)?)\s*\+?\s*(?:lpa|lakhs?)", lower)
    if sal_m:
        min_salary_inr = int(float(sal_m.group(1)) * 100000)

    # 5. Freshness (last 24h / 7 days — avoid matching '3d artist')
    posted_within_hours: Optional[int] = None
    posted_within_days: Optional[int] = None
    hr_m = re.search(r"\b(\d+)\s*(?:h|hr|hrs|hours?)\b", lower)
    day_m = re.search(r"(?:\b(?:last|past|within)\s+)?(\d+)\s*(?:days?)\b|\b(?:last|past|within)\s+(\d+)\s*d\b", lower)
    if hr_m:
        posted_within_hours = int(hr_m.group(1))
    elif day_m:
        posted_within_days = int(day_m.group(1) or day_m.group(2))

    # 6. Visa sponsorship
    visa_sponsored: Optional[bool] = None
    if re.search(r"\bvisa\s+sponsor(?:ed|ship)?\b", lower):
        visa_sponsored = True

    # 7. Locations
    locations = [loc for loc in _NL_LOCATIONS if re.search(rf"\b{re.escape(loc)}\b", lower)]

    # 8. Industry (avoid hijacking 'ai engineer' / 'ml engineer' as industry filter)
    industry: Optional[str] = None
    for bucket in CANONICAL_INDUSTRIES:
        if bucket.lower() in lower:
            industry = bucket
            break
    if not industry:
        for kw in ("fintech", "saas", "healthtech", "edtech", "cybersecurity", "ecommerce", "e-commerce"):
            if re.search(rf"\b{re.escape(kw)}\b", lower):
                industry = kw
                break
        if not industry:
            for kw in ("ai", "ml"):
                if re.search(rf"\bin\s+{kw}\b", lower):
                    industry = kw
                    break

    # 9. Skills
    skills = [label for label, pat in _SKILL_PATTERNS if re.search(pat, lower)]

    # 10. Remaining core role keywords
    stripped = lower
    for pat in (
        r"(?:>|>=|above|over|min\.?|paying)?\s*\d+(?:\.\d+)?\s*\+?\s*(?:lpa|lakhs?)",
        r"\b\d{1,2}\s*(?:-|–|to)\s*\d{1,2}\s*(?:yoe|yrs?|years?)\b",
        r"\b\d+\s*(?:h|hr|hrs|hours?|d|days?)\b",
        r"\b(?:remote|wfh|work from home|hybrid|onsite|on-site|full[\s-]?time|intern|internship|contract|fresher|entry[\s-]?level)\b",
    ):
        stripped = re.sub(pat, " ", stripped)
    for loc in locations:
        stripped = re.sub(rf"\b{re.escape(loc)}\b", " ", stripped)
    if industry:
        stripped = re.sub(rf"\b{re.escape(industry.lower())}\b", " ", stripped)
    for sk in skills:
        stripped = re.sub(rf"(?<!\w){re.escape(sk.lower())}(?!\w)", " ", stripped)

    role_tokens = [
        tok for tok in re.findall(r"[a-z0-9+#.-]+", stripped)
        if tok not in _STOP_WORDS and len(tok) >= 2
    ]
    core_query = " ".join(role_tokens) if role_tokens else None

    flt = JobFilter(
        keywords=[core_query] if core_query else None,
        skills=skills or None,
        locations=locations or None,
        industry=industry,
        work_mode=work_mode,
        job_type=job_type,
        experience_level=exp_level,
        min_yoe=min_yoe,
        max_yoe=max_yoe,
        visa_sponsored=visa_sponsored,
        min_salary_inr=min_salary_inr,
        posted_within_hours=posted_within_hours,
        posted_within_days=posted_within_days,
    )

    if use_llm and os.getenv("GEMINI_API_KEY"):
        _enhance_nl_with_gemini(raw, flt)

    return flt


def _enhance_nl_with_gemini(raw: str, flt: JobFilter) -> None:
    try:
        from google import genai
        client = genai.Client()
        prompt = (
            f"Extract JSON filter fields (keywords list, locations list, industry, work_mode, "
            f"job_type, experience_level, min_yoe int, max_yoe int, min_salary_inr int) from: {raw}"
        )
        resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", (resp.text or "").strip()))
        if not flt.keywords and data.get("keywords"):
            flt.keywords = data["keywords"]
        if not flt.locations and data.get("locations"):
            flt.locations = data["locations"]
        if not flt.industry and data.get("industry"):
            flt.industry = data["industry"]
        if not flt.work_mode and data.get("work_mode"):
            flt.work_mode = data["work_mode"]
        if not flt.job_type and data.get("job_type"):
            flt.job_type = data["job_type"]
        if not flt.experience_level and data.get("experience_level"):
            flt.experience_level = data["experience_level"]
        if flt.min_yoe is None and isinstance(data.get("min_yoe"), int):
            flt.min_yoe = data["min_yoe"]
        if flt.max_yoe is None and isinstance(data.get("max_yoe"), int):
            flt.max_yoe = data["max_yoe"]
        if flt.min_salary_inr is None and isinstance(data.get("min_salary_inr"), int):
            flt.min_salary_inr = data["min_salary_inr"]
    except Exception:
        pass
