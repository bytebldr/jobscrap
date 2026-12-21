#!/usr/bin/env python3
"""Import verified, supported ATS company boards from open public datasets.

Sources (all public, CC0/open):
  - storesignalhq/ats-job-boards (boards.csv): greenhouse, ashby, workable,
    smartrecruiters, lever, bamboohr, rippling (includes company_name & open_jobs)
  - Riley-Dorrington/job-board-aggregator (workday_companies.json):
    exact tenant|wdN|site Workday CX endpoints
  - elliottdehn/open-jobs (slugs.json): live-verified slugs for greenhouse,
    ashby, lever, smartrecruiters, workable, bamboohr (excludes 'gone' slugs)

Preserves all existing curated entries in jobscrap/catalog/companies.json and
custom_portals.json, enforces unique IDs/domains, updates ats_companies.json +
companies.json, and rebuilds the SQLite FTS5 index (companies.db).
"""

import csv
import io
import json
import logging
import re
import sqlite3
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("import_open_ats")

REPO_ROOT = Path(__file__).resolve().parent.parent
CATALOG_DIR = REPO_ROOT / "jobscrap" / "catalog"
COMPANIES_JSON = CATALOG_DIR / "companies.json"
ATS_COMPANIES_JSON = CATALOG_DIR / "ats_companies.json"
CUSTOM_PORTALS_JSON = CATALOG_DIR / "custom_portals.json"
COMPANIES_DB = CATALOG_DIR / "companies.db"

SUPPORTED_ATS = {
    "greenhouse",
    "lever",
    "ashby",
    "smartrecruiters",
    "workday",
    "workable",
    "bamboohr",
    "rippling",
    "dover",
    "darwinbox",
    "zohorecruit",
    "personio",
    "recruitee",
    "breezy",
    "teamtailor",
    "paylocity",
    "paycom",
    "ukg",
    "dayforce",
    "icims",
    "oraclecloud",
    "taleo",
    "successfactors",
}

URLS = {
    "boards_csv": "https://raw.githubusercontent.com/storesignalhq/ats-job-boards/main/boards.csv",
    "open_jobs_slugs": "https://raw.githubusercontent.com/elliottdehn/open-jobs/main/slugs.json",
    "riley_workday": "https://raw.githubusercontent.com/Riley-Dorrington/job-board-aggregator/main/data/workday_companies.json",
}


def _fetch_text(url: str, timeout: int = 45) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "jobscrap-catalog-importer/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _slug_to_name(slug: str) -> str:
    cleaned = re.sub(r"[-_]+", " ", slug).strip()
    if not cleaned:
        return slug
    # Keep short acronyms uppercase only if already uppercase
    words = []
    for w in cleaned.split():
        if w.isupper() and len(w) <= 4:
            words.append(w)
        else:
            words.append(w.capitalize())
    return " ".join(words)


def _clean_id(raw: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", raw.strip().lower()).strip("-_") or "company"


def _build_urls(ats: str, slug: str) -> Tuple[str, Optional[str]]:
    if ats == "greenhouse":
        return (
            f"https://boards.greenhouse.io/{slug}",
            f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
        )
    if ats == "lever":
        return (
            f"https://jobs.lever.co/{slug}",
            f"https://api.lever.co/v0/postings/{slug}?mode=json",
        )
    if ats == "ashby":
        return (
            f"https://jobs.ashbyhq.com/{slug}",
            "https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobBoardWithTeams",
        )
    if ats == "smartrecruiters":
        return (
            f"https://jobs.smartrecruiters.com/{slug}",
            f"https://api.smartrecruiters.com/v1/companies/{slug}/postings",
        )
    if ats == "workable":
        return (
            f"https://apply.workable.com/{slug}",
            f"https://apply.workable.com/api/v3/accounts/{slug}/jobs",
        )
    if ats == "bamboohr":
        return (
            f"https://{slug}.bamboohr.com/careers",
            f"https://{slug}.bamboohr.com/careers/list",
        )
    if ats == "rippling":
        return (
            f"https://ats.rippling.com/{slug}/jobs",
            f"https://ats.rippling.com/api/v1/board/{slug}/jobs",
        )
    if ats == "personio":
        return f"https://{slug}.jobs.personio.de", f"https://{slug}.jobs.personio.de/xml"
    if ats == "recruitee":
        return f"https://{slug}.recruitee.com", f"https://{slug}.recruitee.com/api/offers/"
    if ats == "breezy":
        return f"https://{slug}.breezy.hr", f"https://{slug}.breezy.hr/json"
    if ats == "teamtailor":
        host = slug if "." in slug else f"{slug}.teamtailor.com"
        return f"https://{host}", f"https://{host}/jobs.rss"
    if ats == "paylocity":
        u = f"https://recruiting.paylocity.com/recruiting/jobs/All/{slug}"
        return u, u
    if ats == "paycom":
        u = f"https://www.paycomonline.net/v4/ats/web.php/jobs?clientkey={slug}"
        return u, u
    if ats == "ukg":
        parts = slug.split(":")
        if len(parts) == 3:
            host, code, bid = parts
            return (
                f"https://{host}/{code}/JobBoard/{bid}",
                f"https://{host}/{code}/JobBoard/{bid}/JobBoardView/LoadSearchResults",
            )
        return f"https://recruiting.ultipro.com/{slug}", None
    if ats == "dayforce":
        u = f"https://jobs.dayforcehcm.com/en-US/{slug}/CANDIDATEPORTAL"
        return u, u
    if ats == "icims":
        host = slug if "." in slug else f"{slug}.icims.com"
        return f"https://{host}/jobs/search", f"https://{host}/jobs/search?ss=1&in_iframe=1"
    if ats == "oraclecloud":
        host = slug.lstrip("2F").split("/", 1)[0]
        return (
            f"https://{host}/hcmUI/CandidateExperience/en/sites/CX_1/requisitions",
            f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations&finder=findReqs;siteNumber=CX_1,limit=25,offset=0",
        )
    if ats == "taleo":
        host = slug if "." in slug else f"{slug}.taleo.net"
        u = f"https://{host}/careersection/ex/jobsearch.ftl"
        return u, u
    if ats == "successfactors":
        host = slug if "." in slug else f"careers.{slug}.com"
        u = f"https://{host}/search/"
        return u, u
    if ats == "workday":
        parts = slug.split("|")
        if len(parts) == 3:
            tenant, wd, site = parts
            base = f"https://{tenant}.{wd}.myworkdayjobs.com"
            return f"{base}/{site}", f"{base}/wday/cxs/{tenant}/{site}/jobs"
        return f"https://{slug}.myworkdayjobs.com", None
    return f"https://{slug}.com/careers", None


def _rebuild_fts_db(companies: List[Dict[str, Any]], db_path: Path) -> None:
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE companies (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                domain TEXT,
                careers_url TEXT,
                industry TEXT,
                hq_location TEXT,
                tier INTEGER,
                ats_type TEXT,
                ats_identifier TEXT,
                api_endpoint TEXT,
                is_verified INTEGER,
                tags TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE VIRTUAL TABLE companies_fts USING fts5(
                id, name, domain, industry, hq_location, ats_type, tags,
                content='companies', content_rowid='rowid'
            )
            """
        )
        rows = [
            (
                c["id"],
                c["name"],
                c.get("domain", ""),
                c.get("industry", "Technology"),
                c.get("hq_location", "Global"),
                c.get("ats_type", "custom"),
                c.get("ats_identifier") or "",
                c.get("api_endpoint") or "",
                1 if c.get("is_verified", True) else 0,
                json.dumps(c.get("tags", []), ensure_ascii=False),
            )
            for c in companies
        ]
        # Include tier explicitly
        conn.execute("DROP TABLE companies")
        conn.execute(
            """
            CREATE TABLE companies (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                domain TEXT,
                careers_url TEXT,
                industry TEXT,
                hq_location TEXT,
                tier INTEGER,
                ats_type TEXT,
                ats_identifier TEXT,
                api_endpoint TEXT,
                is_verified INTEGER,
                tags TEXT
            )
            """
        )
        full_rows = [
            (
                c["id"],
                c["name"],
                c.get("domain", ""),
                c.get("careers_url", ""),
                c.get("industry", "Technology"),
                c.get("hq_location", "Global"),
                int(c.get("tier", 3)),
                c.get("ats_type", "custom"),
                c.get("ats_identifier") or "",
                c.get("api_endpoint") or "",
                1 if c.get("is_verified", True) else 0,
                json.dumps(c.get("tags", []), ensure_ascii=False),
            )
            for c in companies
        ]
        conn.executemany(
            "INSERT INTO companies VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            full_rows,
        )
        conn.execute("INSERT INTO companies_fts(companies_fts) VALUES('rebuild')")
        conn.commit()
    finally:
        conn.close()


def _make_unique_id(base: str, used_ids: Set[str]) -> str:
    cid = _clean_id(base)
    if cid not in used_ids:
        return cid
    i = 2
    while f"{cid}-{i}" in used_ids:
        i += 1
    return f"{cid}-{i}"


def _make_domain(slug: str, ats: str, used_domains: Set[str]) -> str:
    if ats == "workday" and "|" in slug:
        tenant = slug.split("|", 1)[0]
        cand = f"{_clean_id(tenant)}.myworkdayjobs.com"
    elif ats == "bamboohr":
        cand = f"{_clean_id(slug)}.bamboohr.com"
    elif ats == "greenhouse":
        cand = f"{_clean_id(slug)}.boards.greenhouse.io"
    elif ats == "lever":
        cand = f"{_clean_id(slug)}.jobs.lever.co"
    elif ats == "ashby":
        cand = f"{_clean_id(slug)}.jobs.ashbyhq.com"
    elif ats == "smartrecruiters":
        cand = f"{_clean_id(slug)}.jobs.smartrecruiters.com"
    elif ats == "workable":
        cand = f"{_clean_id(slug)}.apply.workable.com"
    elif ats == "rippling":
        cand = f"{_clean_id(slug)}.ats.rippling.com"
    elif ats == "personio":
        cand = f"{_clean_id(slug)}.jobs.personio.de"
    elif ats == "recruitee":
        cand = f"{_clean_id(slug)}.recruitee.com"
    elif ats == "breezy":
        cand = f"{_clean_id(slug)}.breezy.hr"
    elif ats == "teamtailor":
        cand = _clean_id(slug.split(".")[0]) + ".teamtailor.com"
    elif ats == "paylocity":
        cand = f"{_clean_id(slug)[:32]}.recruiting.paylocity.com"
    elif ats == "paycom":
        cand = f"{_clean_id(slug)[:32]}.paycomonline.net"
    elif ats == "ukg":
        code = slug.split(":")[1] if ":" in slug else slug
        cand = f"{_clean_id(code)[:32]}.ultipro.com"
    elif ats == "dayforce":
        cand = f"{_clean_id(slug)[:32]}.dayforcehcm.com"
    elif ats == "icims":
        cand = f"{_clean_id(slug.split('.')[0])}.icims.com"
    elif ats == "oraclecloud":
        host = slug.lstrip("2F").split("/", 1)[0]
        cand = f"{_clean_id(host.split('.')[0])}.oraclecloud.com"
    elif ats == "taleo":
        cand = f"{_clean_id(slug.split('.')[0])}.taleo.net"
    elif ats == "successfactors":
        cand = f"{_clean_id(slug.split('.')[0])}.successfactors.com"
    else:
        cand = f"{_clean_id(slug)}.{ats}.com"
    if cand not in used_domains:
        return cand
    i = 2
    root, rest = cand.split(".", 1)
    while f"{root}-{i}.{rest}" in used_domains:
        i += 1
    return f"{root}-{i}.{rest}"


def run_import() -> Dict[str, Any]:
    existing: List[Dict[str, Any]] = json.loads(COMPANIES_JSON.read_text(encoding="utf-8"))
    used_ids: Set[str] = set()
    used_domains: Set[str] = set()
    seen_ats_slug: Set[Tuple[str, str]] = set()
    catalog: List[Dict[str, Any]] = []

    for item in existing:
        cid = str(item["id"]).strip().lower()
        dom = str(item.get("domain") or "").strip().lower()
        ats = str(item.get("ats_type") or "custom").strip().lower()
        ident = str(item.get("ats_identifier") or "").strip().lower()
        used_ids.add(cid)
        if dom:
            used_domains.add(dom)
        if ats in SUPPORTED_ATS and ident:
            seen_ats_slug.add((ats, ident))
        catalog.append(item)

    initial_count = len(catalog)
    added_by_source: Dict[str, int] = {"boards_csv": 0, "riley_workday": 0, "open_jobs_slugs": 0}
    added_by_ats: Dict[str, int] = {}

    def try_add(
        ats: str,
        slug: str,
        name: str,
        source_tag: str,
        tier: int = 3,
        open_jobs: int = 0,
    ) -> bool:
        slug_clean = slug.strip()
        if not slug_clean or ats not in SUPPORTED_ATS:
            return False
        # Skip numeric-only garbage slugs
        if re.fullmatch(r"\d+", slug_clean):
            return False
        key = (ats, slug_clean.lower())
        if key in seen_ats_slug:
            return False
        careers_url, api_endpoint = _build_urls(ats, slug_clean)
        parsed = urlparse(careers_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return False
        cid = _make_unique_id(f"{slug_clean.split('|')[0]}-{ats}", used_ids)
        dom = _make_domain(slug_clean, ats, used_domains)
        display_name = (name or "").strip() or _slug_to_name(slug_clean.split("|")[0])
        tags = sorted({ats, source_tag, "open-ats"})
        if open_jobs >= 50:
            tags.append("high-volume")
        entry = {
            "id": cid,
            "name": display_name,
            "domain": dom,
            "careers_url": careers_url,
            "industry": "Technology",
            "hq_location": "Global",
            "tier": tier,
            "ats_type": ats,
            "ats_identifier": slug_clean,
            "api_endpoint": api_endpoint,
            "is_verified": True,
            "tags": tags,
        }
        used_ids.add(cid)
        used_domains.add(dom)
        seen_ats_slug.add(key)
        catalog.append(entry)
        added_by_source[source_tag] += 1
        added_by_ats[ats] = added_by_ats.get(ats, 0) + 1
        return True

    # 1. storesignalhq/ats-job-boards (rich names + open_jobs counts)
    logger.info("Fetching storesignalhq/ats-job-boards/boards.csv ...")
    csv_text = _fetch_text(URLS["boards_csv"])
    for row in csv.DictReader(io.StringIO(csv_text)):
        ats = (row.get("ats") or "").strip().lower()
        slug = (row.get("slug") or "").strip()
        name = (row.get("company_name") or "").strip()
        try:
            open_jobs = int(row.get("open_jobs") or 0)
        except ValueError:
            open_jobs = 0
        tier = 2 if open_jobs >= 50 else 3
        try_add(ats, slug, name, "boards_csv", tier=tier, open_jobs=open_jobs)
    logger.info(f"  +{added_by_source['boards_csv']} from boards.csv")

    # 2. Riley-Dorrington Workday (exact tenant|wdN|site format)
    logger.info("Fetching Riley-Dorrington/workday_companies.json ...")
    wd_list = json.loads(_fetch_text(URLS["riley_workday"]))
    for raw in wd_list:
        if not isinstance(raw, str) or raw.count("|") != 2:
            continue
        tenant, wd, site = (p.strip() for p in raw.split("|"))
        if not tenant or not wd.startswith("wd") or not site:
            continue
        try_add("workday", f"{tenant}|{wd}|{site}", _slug_to_name(tenant), "riley_workday", tier=2)
    logger.info(f"  +{added_by_source['riley_workday']} from riley_workday")

    # 3. elliottdehn/open-jobs (live-verified slugs, skip 'gone')
    logger.info("Fetching elliottdehn/open-jobs/slugs.json ...")
    oj = json.loads(_fetch_text(URLS["open_jobs_slugs"]))
    ats_map = oj.get("ats") or {}
    for ats, slugs in ats_map.items():
        ats_l = ats.strip().lower()
        if ats_l not in SUPPORTED_ATS or ats_l == "workday":
            # Skip bare workday hosts without site name (riley_workday already has exact site names)
            continue
        if not isinstance(slugs, list):
            continue
        for slug in slugs:
            if isinstance(slug, str):
                try_add(ats_l, slug, _slug_to_name(slug), "open_jobs_slugs", tier=3)
    logger.info(f"  +{added_by_source['open_jobs_slugs']} from open_jobs_slugs")

    # Split into ats_companies.json and custom_portals.json
    ats_only = [c for c in catalog if str(c.get("ats_type") or "").lower() != "custom"]
    custom_only = [c for c in catalog if str(c.get("ats_type") or "").lower() == "custom"]

    COMPANIES_JSON.write_text(json.dumps(catalog, indent=2, ensure_ascii=False), encoding="utf-8")
    ATS_COMPANIES_JSON.write_text(json.dumps(ats_only, indent=2, ensure_ascii=False), encoding="utf-8")
    CUSTOM_PORTALS_JSON.write_text(json.dumps(custom_only, indent=2, ensure_ascii=False), encoding="utf-8")

    logger.info(f"Rebuilding SQLite FTS5 index at {COMPANIES_DB} ...")
    _rebuild_fts_db(catalog, COMPANIES_DB)

    summary = {
        "before": initial_count,
        "after": len(catalog),
        "added_total": len(catalog) - initial_count,
        "ats_count": len(ats_only),
        "custom_count": len(custom_only),
        "added_by_source": added_by_source,
        "added_by_ats": dict(sorted(added_by_ats.items(), key=lambda x: -x[1])),
    }
    logger.info(f"DONE: {json.dumps(summary, indent=2)}")
    return summary


if __name__ == "__main__":
    run_import()
