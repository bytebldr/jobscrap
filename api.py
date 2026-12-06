"""JobScrap Direct-to-Company REST API."""

import csv
import io
from typing import Optional
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from jobscrap.catalog.registry import CompanyCatalog
from jobscrap.core.models import JobFilter, normalize_filter_value, split_query_terms
from jobscrap.scraper import JobScraper
from jobscrap.storage.store import JobStore

app = FastAPI(
    title="JobScrap Direct Career API",
    description="Autonomous Direct-to-Company Career & Job Aggregator API",
    version="0.5.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

catalog = CompanyCatalog()
store = JobStore()
scraper = JobScraper(catalog=catalog, store=store)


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
    for c in companies:
        by_ats[c.ats_type] = by_ats.get(c.ats_type, 0) + 1
        by_industry[c.industry] = by_industry.get(c.industry, 0) + 1
    return {
        "total_companies": len(companies),
        "ats_engines": by_ats,
        "industries": by_industry,
        "jobs": store.stats(),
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


@app.get("/search")
async def search_jobs(
    query: Optional[str] = Query(None, description="Comma/slash-separated role/skill keywords"),
    exclude: Optional[str] = Query(None, description="Comma-separated title keywords to exclude"),
    location: Optional[str] = None,
    company: Optional[str] = None,
    industry: Optional[str] = None,
    ats_type: Optional[str] = None,
    tier: Optional[int] = Query(None, ge=1, le=3),
    remote: Optional[bool] = None,
    work_mode: Optional[str] = Query(None, description="Work mode: remote, hybrid, onsite, all"),
    job_type: Optional[str] = None,
    experience_level: Optional[str] = Query(None, description="Experience level: fresher (0-1), junior, mid, senior, lead, all"),
    min_salary_inr: Optional[int] = Query(None, ge=0),
    min_salary_lpa: Optional[float] = Query(None, ge=0, description="Minimum annual salary in LPA (converted to INR)"),
    posted_after: Optional[str] = Query(None, description="ISO date/datetime or relative like '24h', '7d'"),
    posted_within_hours: Optional[int] = Query(None, ge=1, description="Only jobs posted within last N hours"),
    max_companies: Optional[int] = Query(None, ge=1, le=500, description="Cap number of companies scanned in live mode"),
    sort_by: Optional[str] = Query(None, description="Sort order: recent (default) or salary_desc"),
    live: bool = Query(False, description="Set true to sweep live ATS endpoints instead of synced DB"),
    limit: int = Query(25, ge=1, le=100),
):
    """Search for matching jobs in the synced store (instant) or live across company portals."""
    eff_min_salary = min_salary_inr
    if eff_min_salary is None and min_salary_lpa is not None:
        eff_min_salary = int(min_salary_lpa * 100000)

    flt = JobFilter(
        keywords=split_query_terms(query),
        exclude_keywords=split_query_terms(exclude),
        locations=split_query_terms(location),
        companies=[c.strip() for c in company.split(",") if c.strip()] if company else None,
        industry=normalize_filter_value(industry),
        tier=tier,
        ats_type=normalize_filter_value(ats_type),
        is_remote=remote,
        work_mode=normalize_filter_value(work_mode),
        job_type=normalize_filter_value(job_type),
        experience_level=normalize_filter_value(experience_level),
        min_salary_inr=eff_min_salary,
        posted_after=posted_after,
        posted_within_hours=posted_within_hours,
        max_companies=max_companies,
    )

    if live:
        jobs = await scraper.search_companies_async(job_filter=flt, limit=limit)
        if (sort_by or "").lower() == "salary_desc":
            jobs.sort(key=lambda j: (j.max_salary_inr or j.min_salary_inr or 0, j.posted_date or ""), reverse=True)
        else:
            jobs.sort(key=lambda j: j.posted_date or j.scraped_at or "", reverse=True)
        return {"query": query, "mode": "live", "count": len(jobs), "jobs": [j.to_dict() for j in jobs]}

    rows = store.query_jobs(job_filter=flt, status="live", limit=limit, sort_by=sort_by)
    return {"query": query, "mode": "synced_db", "count": len(rows), "jobs": rows}


@app.post("/sync")
def trigger_sync(
    background_tasks: BackgroundTasks,
    query: Optional[str] = None,
    location: Optional[str] = None,
    industry: Optional[str] = None,
    ats_type: Optional[str] = None,
    tier: Optional[int] = None,
    company: Optional[str] = None,
):
    """Queue an incremental sync across matching companies to discover new openings."""
    flt = JobFilter(
        keywords=[k.strip() for k in query.split(",") if k.strip()] if query else None,
        locations=[l.strip() for l in location.split(",") if l.strip()] if location else None,
        companies=[c.strip() for c in company.split(",") if c.strip()] if company else None,
        industry=industry,
        ats_type=ats_type,
        tier=tier,
    )
    background_tasks.add_task(scraper.sync_jobs, job_filter=flt, persist=True)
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
