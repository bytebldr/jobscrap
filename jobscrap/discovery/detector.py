"""Career Engine Signature Classifier and ATS Fingerprinter."""

import re
from typing import Optional, Tuple

def fingerprint_html(html_content: str, current_url: str = "") -> Tuple[Optional[str], Optional[str]]:
    """
    Inspects HTML markup and network redirect URL to detect underlying career engine and token.
    Returns: (engine_name, identifier) or (None, None)
    """
    text = html_content or ""
    combined = f"{current_url}\n{text}"

    # 1. Greenhouse Detection
    # e.g. boards.greenhouse.io/{token} or grnh.se or gh_src
    gh_match = re.search(r"boards\.greenhouse\.io/(?:embed/job_board\?for=|v1/boards/)?([a-zA-Z0-9_-]+)", combined, re.I)
    if gh_match:
        token = gh_match.group(1).split("/")[0].split("?")[0]
        if token not in ("embed", "v1", "job_board"):
            return "greenhouse", token

    if "greenhouse.io" in combined or "gh_src" in combined:
        token_match = re.search(r"for=([a-zA-Z0-9_-]+)", combined)
        if token_match:
            return "greenhouse", token_match.group(1)

    # 2. Lever Detection
    # e.g. jobs.lever.co/{token}
    lever_match = re.search(r"jobs\.lever\.co/([a-zA-Z0-9_-]+)", combined, re.I)
    if lever_match:
        token = lever_match.group(1).split("/")[0].split("?")[0]
        return "lever", token

    # 3. Ashby Detection
    # e.g. jobs.ashbyhq.com/{token}
    ashby_match = re.search(r"jobs\.ashbyhq\.com/([a-zA-Z0-9_-]+)", combined, re.I)
    if ashby_match:
        token = ashby_match.group(1).split("/")[0].split("?")[0]
        if token not in ("api", "graphql"):
            return "ashby", token

    # 4. SmartRecruiters Detection
    # e.g. jobs.smartrecruiters.com/{token}
    sr_match = re.search(r"jobs\.smartrecruiters\.com/([a-zA-Z0-9_-]+)", combined, re.I)
    if sr_match:
        token = sr_match.group(1).split("/")[0].split("?")[0]
        return "smartrecruiters", token

    # 5. Workday Detection (wd1..wd12, optional site path)
    # e.g. https://{tenant}.wd3.myworkdayjobs.com/en-US/{site}
    wd_match = re.search(
        r"https?://([a-zA-Z0-9_-]+)\.wd(\d+)\.myworkdayjobs\.com(?:/[a-z]{2}-[A-Z]{2})?(?:/([a-zA-Z0-9_-]+))?",
        combined,
        re.I,
    )
    if wd_match:
        tenant = wd_match.group(1)
        wd_num = wd_match.group(2)
        site = wd_match.group(3)
        if site and site.lower() not in ("wday", "cxs"):
            return "workday", f"{tenant}|wd{wd_num}|{site}"
        return "workday", f"{tenant}|wd{wd_num}"

    # 6. Workable
    wk_match = re.search(r"apply\.workable\.com/(?:api/v\d+/accounts/)?([a-zA-Z0-9_-]+)", combined, re.I)
    if wk_match and wk_match.group(1).lower() not in ("api", "j"):
        return "workable", wk_match.group(1)

    # 7. BambooHR
    bamboo_match = re.search(r"https?://([a-zA-Z0-9_-]+)\.bamboohr\.com/careers", combined, re.I)
    if bamboo_match:
        return "bamboohr", bamboo_match.group(1)

    # 8. Rippling
    rippling_match = re.search(r"ats\.rippling\.com/(?:[a-z]{2}-[A-Z]{2}/)?([a-zA-Z0-9_-]+)", combined, re.I)
    if rippling_match and rippling_match.group(1).lower() not in ("api", "jobs"):
        return "rippling", rippling_match.group(1)

    # 9. Dover
    dover_match = re.search(r"app\.dover\.com/(?:apply|careers-page|jobs)/([a-zA-Z0-9_-]+)", combined, re.I)
    if dover_match:
        return "dover", dover_match.group(1)

    # 10. Darwinbox
    db_match = re.search(r"https?://([a-zA-Z0-9_-]+)\.darwinbox\.(?:in|com)", combined, re.I)
    if db_match:
        return "darwinbox", db_match.group(1)

    # 11. Zoho Recruit
    zoho_match = re.search(r"https?://([a-zA-Z0-9_-]+)\.zohorecruit\.(?:in|com)", combined, re.I)
    if zoho_match:
        return "zohorecruit", zoho_match.group(1)

    # 12. Generic schema.org/JobPosting JSON-LD fallback
    if "application/ld+json" in combined.lower() and "jobposting" in combined.lower():
        return "custom", None

    return None, None
