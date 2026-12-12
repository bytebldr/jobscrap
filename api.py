"""JobScrap Direct-to-Company REST API."""

import asyncio
import csv
import io
import os
import threading
from typing import Optional
from fastapi import BackgroundTasks, Body, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from jobscrap.catalog.registry import CompanyCatalog
from jobscrap.core.models import JobFilter, normalize_filter_value, split_query_terms
from jobscrap.core.taxonomy import CANONICAL_INDUSTRIES, normalize_industry
from jobscrap.pipeline.nl_search import parse_nl_query
from jobscrap.scraper import JobScraper
from jobscrap.storage.store import JobStore

app = FastAPI(
    title="JobScrap Direct Career API",
    description="Autonomous Direct-to-Company Career & Job Aggregator API",
    version="0.5.0",
)

_CORS_ORIGINS = [o.strip() for o in os.getenv("JOBSCRAP_CORS_ORIGINS", "*").split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_credentials=_CORS_ORIGINS != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

catalog = CompanyCatalog()
store = JobStore()
scraper = JobScraper(catalog=catalog, store=store)
_SYNC_LOCK = threading.Lock()
_SYNC_ACTIVE = False


def _require_api_key(x_api_key: Optional[str]) -> None:
    expected = os.getenv("JOBSCRAP_API_KEY")
    if expected and x_api_key != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


def _matching_company_ids(flt: JobFilter) -> Optional[list]:
    if not (flt.industry or flt.parsed_tiers() or flt.exclude_companies or flt.portal_type):
        return None
    return [c.id for c in catalog.all() if flt.matches_company(c)]


@app.get("/health")
def health():
    return {
        "status": "ok",
        "version": "0.5.0",
        "catalog_size": len(catalog),
        "stored_jobs": store.stats(),
    }


@app.get("/stats")
def get_stats():
    companies = catalog.all()
    by_ats = {}
    by_industry = {}
    by_tier = {}
    ats_count = 0
    custom_count = 0
    for c in companies:
        by_ats[c.ats_type] = by_ats.get(c.ats_type, 0) + 1
        by_industry[c.industry] = by_industry.get(c.industry, 0) + 1
        by_tier[str(c.tier)] = by_tier.get(str(c.tier), 0) + 1
        if c.ats_type.lower() == "custom":
            custom_count += 1
        else:
            ats_count += 1
    return {
        "total_companies": len(companies),
        "ats_companies_count": ats_count,
        "custom_portals_count": custom_count,
        "tiers": by_tier,
        "ats_engines": by_ats,
        "industries": by_industry,
        "jobs": store.stats(),
    }


@app.get("/geo")
async def detect_geo_location(
    request: Request,
    city: Optional[str] = Query(None, description="Optional client-provided city override"),
    country: Optional[str] = Query(None, description="Optional client-provided country override"),
):
    """Lightweight geo-location helper from proxy/CDN headers with safe fallback."""
    hdr = request.headers
    det_country = (
        country
        or hdr.get("cf-ipcountry")
        or hdr.get("x-vercel-ip-country")
        or hdr.get("x-country-code")
        or ""
    ).strip()
    det_city = (
        city
        or hdr.get("x-vercel-ip-city")
        or hdr.get("cf-ipcity")
        or hdr.get("x-city")
        or ""
    ).strip()
    country_map = {"IN": "India", "US": "United States", "GB": "United Kingdom", "SG": "Singapore", "DE": "Germany", "CA": "Canada", "AU": "Australia"}
    if det_country.upper() in country_map:
        det_country = country_map[det_country.upper()]

    return {
        "city": det_city or None,
        "country": det_country or None,
        "suggested_location": det_city or det_country or None,
        "include_remote_recommended": True,
        "source": "override" if (city or country) else ("headers" if (det_city or det_country) else "fallback"),
    }


@app.get("/companies")
def search_companies(
    query: Optional[str] = None,
    industry: Optional[str] = None,
    ats_type: Optional[str] = None,
    limit: int = Query(50, ge=1, le=500),
):
    """Search cataloged company profiles with SQLite FTS5 BM25 search."""
    if query:
        results = catalog.search_fts(query=query, limit=limit, industry=industry, ats_type=ats_type)
    else:
        results = catalog.search(industry=industry, ats_type=ats_type)[:limit]

    return {"count": len(results), "companies": [c.to_dict() for c in results]}


@app.get("/companies/{target}/jobs")
async def get_company_jobs(target: str):
    """Fetch live primary job postings directly from a company's official career portal."""
    try:
        jobs = await scraper.get_company_jobs_async(target)
        return {
            "company": target,
            "count": len(jobs),
            "jobs": [j.to_dict() for j in jobs],
        }
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Failed to fetch jobs for '{target}': {str(e)}")


@app.get("/filters")
def get_filter_facets():
    """Return live filter facets from catalog and synced job store."""
    companies = catalog.all()
    by_ats = {}
    by_industry = {}
    by_tier = {}
    for c in companies:
        by_ats[c.ats_type] = by_ats.get(c.ats_type, 0) + 1
        canon = normalize_industry(c.industry)
        by_industry[canon] = by_industry.get(canon, 0) + 1
        by_tier[str(c.tier)] = by_tier.get(str(c.tier), 0) + 1

    store_facets = store.facets()
    ats_cnt = len(catalog.ats_companies())
    custom_cnt = len(catalog.custom_companies())
    return {
        "canonical_industries": CANONICAL_INDUSTRIES,
        "catalog_industries": dict(sorted(by_industry.items(), key=lambda x: x[1], reverse=True)),
        "catalog_ats_engines": by_ats,
        "catalog_tiers": by_tier,
        "portal_types": {"ats": ats_cnt, "custom": custom_cnt},
        **store_facets,
    }


@app.get("/search")
async def search_jobs(
    query: Optional[str] = Query(None, description="Boolean or comma/slash-separated role/skill keywords"),
    exclude: Optional[str] = Query(None, description="Comma-separated title keywords to exclude"),
    skills: Optional[str] = Query(None, description="Comma-separated required skills (e.g. 'Python,FastAPI')"),
    department: Optional[str] = Query(None, description="Comma-separated department/function filter"),
    location: Optional[str] = None,
    include_remote: bool = Query(False, description="When true with location, include Remote jobs alongside local matches"),
    country: Optional[str] = None,
    company: Optional[str] = None,
    exclude_companies: Optional[str] = Query(None, description="Comma-separated company names to exclude"),
    industry: Optional[str] = None,
    ats_type: Optional[str] = None,
    portal_type: Optional[str] = Query(None, description="Filter by 'ats' or 'custom' career portals"),
    tier: Optional[str] = Query(None, description="Tier filter: '1', '2', '3', or comma-separated '1,2'"),
    remote: Optional[bool] = None,
    work_mode: Optional[str] = Query(None, description="Work mode: remote, hybrid, onsite, all"),
    job_type: Optional[str] = None,
    experience_level: Optional[str] = Query(None, description="Experience level: fresher (0-1), junior, mid, senior, lead, all"),
    min_yoe: Optional[int] = Query(None, ge=0),
    max_yoe: Optional[int] = Query(None, ge=0),
    visa_sponsored: Optional[bool] = None,
    min_salary_inr: Optional[int] = Query(None, ge=0),
    min_salary_lpa: Optional[float] = Query(None, ge=0, description="Minimum annual salary in LPA (converted to INR)"),
    posted_after: Optional[str] = Query(None, description="ISO date/datetime or relative like '24h', '7d'"),
    posted_within_hours: Optional[int] = Query(None, ge=1, description="Only jobs posted within last N hours"),
    posted_within_days: Optional[int] = Query(None, ge=1, description="Only jobs posted within last N days"),
    max_companies: Optional[int] = Query(None, ge=1, le=500, description="Cap number of companies scanned in live mode"),
    sort_by: Optional[str] = Query(None, description="Sort order: relevance, recent, or salary_desc"),
    collapse_duplicates: bool = Query(False, description="Collapse duplicate postings by dedup_group_id"),
    live: bool = Query(False, description="Set true to sweep live ATS endpoints instead of synced DB"),
    limit: int = Query(25, ge=1, le=100),
    x_api_key: Optional[str] = Header(None),
):
    """Search for matching jobs in the synced store (instant FTS5) or live across company portals."""
    eff_min_salary = min_salary_inr
    if eff_min_salary is None and min_salary_lpa is not None:
        eff_min_salary = int(min_salary_lpa * 100000)

    is_bool = bool(query and any(op in query for op in (" OR ", " AND ", " NOT ", '"', "(", " -")))
    flt = JobFilter(
        raw_query=query if is_bool else None,
        keywords=None if is_bool else split_query_terms(query),
        exclude_keywords=split_query_terms(exclude),
        skills=split_query_terms(skills),
        department=split_query_terms(department),
        locations=split_query_terms(location),
        include_remote=include_remote,
        country=normalize_filter_value(country),
        companies=[c.strip() for c in company.split(",") if c.strip()] if company else None,
        exclude_companies=[c.strip() for c in exclude_companies.split(",") if c.strip()] if exclude_companies else None,
        industry=normalize_filter_value(industry),
        tier=normalize_filter_value(tier),
        ats_type=normalize_filter_value(ats_type),
        portal_type=normalize_filter_value(portal_type),
        is_remote=remote,
        work_mode=normalize_filter_value(work_mode),
        job_type=normalize_filter_value(job_type),
        experience_level=normalize_filter_value(experience_level),
        min_yoe=min_yoe,
        max_yoe=max_yoe,
        visa_sponsored=visa_sponsored,
        min_salary_inr=eff_min_salary,
        posted_after=posted_after,
        posted_within_hours=posted_within_hours,
        posted_within_days=posted_within_days,
        max_companies=max_companies,
    )

    if live:
        _require_api_key(x_api_key)
        jobs = await scraper.search_companies_async(job_filter=flt, limit=limit)
        if (sort_by or "").lower() == "salary_desc":
            jobs.sort(key=lambda j: (j.max_salary_inr or j.min_salary_inr or 0, j.posted_date or ""), reverse=True)
        else:
            jobs.sort(key=lambda j: j.posted_date or j.scraped_at or "", reverse=True)
        return {"query": query, "mode": "live", "count": len(jobs), "jobs": [j.to_dict() for j in jobs]}

    matching_ids = _matching_company_ids(flt)
    rows = await asyncio.to_thread(
        store.query_jobs,
        job_filter=flt,
        status="live",
        limit=limit,
        sort_by=sort_by,
        matching_company_ids=matching_ids,
        collapse_duplicates=collapse_duplicates,
    )
    return {"query": query, "mode": "synced_db", "count": len(rows), "jobs": rows}


@app.post("/search/nl")
async def search_jobs_natural_language(
    payload: dict = Body(..., examples=[{"prompt": "remote backend python roles in fintech 0-2 yoe paying >15 LPA", "live": False, "limit": 25}]),
):
    """Translate a natural-language prompt into a structured JobFilter and execute search."""
    prompt = str(payload.get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="'prompt' is required")
    live = bool(payload.get("live", False))
    limit = min(max(int(payload.get("limit", 25)), 1), 100)
    use_llm = bool(payload.get("use_llm", False))

    flt = parse_nl_query(prompt, use_llm=use_llm)
    if live:
        flt.max_companies = int(payload.get("max_companies", 25))
        jobs = [j.to_dict() for j in await scraper.search_companies_async(job_filter=flt, limit=limit)]
        mode = "live"
    else:
        matching_ids = _matching_company_ids(flt)
        jobs = await asyncio.to_thread(
            store.query_jobs,
            job_filter=flt,
            status="live",
            limit=limit,
            matching_company_ids=matching_ids,
        )
        mode = "synced_db"

    return {
        "prompt": prompt,
        "mode": mode,
        "parsed_filter": {
            "keywords": flt.keywords,
            "skills": flt.skills,
            "locations": flt.locations,
            "industry": flt.industry,
            "work_mode": flt.work_mode,
            "job_type": flt.job_type,
            "experience_level": flt.experience_level,
            "min_yoe": flt.min_yoe,
            "max_yoe": flt.max_yoe,
            "visa_sponsored": flt.visa_sponsored,
            "min_salary_inr": flt.min_salary_inr,
            "posted_within_hours": flt.posted_within_hours,
            "posted_within_days": flt.posted_within_days,
        },
        "count": len(jobs),
        "jobs": jobs,
    }


@app.get("/pulse")
async def get_hiring_pulse(
    days: int = Query(7, ge=1, le=90),
    limit: int = Query(20, ge=1, le=100),
):
    """Return company hiring velocity (newly opened vs closed roles)."""
    pulse = await asyncio.to_thread(store.hiring_velocity, days=days, limit=limit)
    return {"days": days, "count": len(pulse), "companies": pulse}


@app.get("/export/jobs")
async def export_jobs(
    format: str = Query("json", pattern="^(json|csv)$"),
    limit: int = Query(1000, ge=1, le=10000),
):
    """Export live synced jobs as JSON or CSV snapshot."""
    rows = await asyncio.to_thread(store.query_jobs, status="live", limit=limit)
    if format == "csv":
        output = io.StringIO()
        if rows:
            flat_rows = [{**r, "skills": ",".join(r.get("skills") or [])} for r in rows]
            writer = csv.DictWriter(output, fieldnames=list(flat_rows[0].keys()))
            writer.writeheader()
            writer.writerows(flat_rows)
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=jobs.csv"},
        )
    return JSONResponse(content=rows)


def _run_guarded_sync(flt: JobFilter) -> None:
    global _SYNC_ACTIVE
    try:
        scraper.sync_jobs(job_filter=flt, persist=True)
    finally:
        with _SYNC_LOCK:
            _SYNC_ACTIVE = False


@app.post("/sync")
def trigger_sync(
    background_tasks: BackgroundTasks,
    query: Optional[str] = None,
    location: Optional[str] = None,
    industry: Optional[str] = None,
    ats_type: Optional[str] = None,
    portal_type: Optional[str] = None,
    tier: Optional[str] = None,
    company: Optional[str] = None,
    x_api_key: Optional[str] = Header(None),
):
    """Queue an incremental sync across matching companies with single-flight protection."""
    global _SYNC_ACTIVE
    _require_api_key(x_api_key)
    with _SYNC_LOCK:
        if _SYNC_ACTIVE:
            return {"status": "already_running", "message": "A sync job is already in progress."}
        _SYNC_ACTIVE = True

    flt = JobFilter(
        keywords=[k.strip() for k in query.split(",") if k.strip()] if query else None,
        locations=[l.strip() for l in location.split(",") if l.strip()] if location else None,
        companies=[c.strip() for c in company.split(",") if c.strip()] if company else None,
        industry=industry,
        ats_type=ats_type,
        portal_type=portal_type,
        tier=tier,
    )
    background_tasks.add_task(_run_guarded_sync, flt)
    return {"status": "queued", "message": "Incremental company job sync queued."}


@app.get("/export")
def export_companies(format: str = Query("json", pattern="^(json|csv)$")):
    """Export cataloged companies as JSON or CSV."""
    companies = [c.to_dict() for c in catalog.all()]
    if format == "csv":
        output = io.StringIO()
        if companies:
            writer = csv.DictWriter(output, fieldnames=list(companies[0].keys()))
            writer.writeheader()
            writer.writerows(companies)
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=companies.csv"},
        )
    return JSONResponse(content=companies)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
