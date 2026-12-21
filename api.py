"""JobScrap Direct-to-Company REST API."""

import asyncio
import csv
import hmac
import io
import ipaddress
import os
import threading
import time
from collections import defaultdict, deque
from dataclasses import fields
from typing import Any, Optional
from urllib.parse import urlparse
from fastapi import BackgroundTasks, Body, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from xml.sax.saxutils import escape as xml_escape

from jobscrap import __version__
from jobscrap.catalog.registry import CompanyCatalog
from jobscrap.core.models import (
    FILTER_OPTIONS,
    ROLE_CATEGORIES,
    ROLE_PRESETS,
    JobFilter,
    normalize_filter_value,
    resolve_role_preset,
    split_query_terms,
)
from jobscrap.core.session import is_safe_url
from jobscrap.core.taxonomy import CANONICAL_INDUSTRIES, normalize_industry
from jobscrap.diagnostics import build_source_health
from jobscrap.pipeline.enrichment import extract_skills, extract_yoe, score_job_match
from jobscrap.pipeline.nl_search import parse_nl_query
from jobscrap.scraper import JobScraper
from jobscrap.storage.store import JobStore

app = FastAPI(
    title="JobScrap Direct Career API",
    description="Autonomous Direct-to-Company Career & Job Aggregator API",
    version=__version__,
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
_GEO_CACHE: dict = {}
_RATE_BUCKETS: dict = defaultdict(deque)
_RATE_LOCK = threading.Lock()


def _mask_webhook_url(url: str) -> str:
    """Redact webhook path/token so secrets are never exposed via GET /watches or logs."""
    try:
        parsed = urlparse(url)
        tail = url[-4:] if len(url) >= 4 else ""
        return f"{parsed.scheme}://{parsed.netloc}/***{tail}"
    except Exception:
        return "***"


@app.middleware("http")
async def _security_and_rate_limit_middleware(request: Request, call_next):
    is_write_or_live = (
        request.method in ("POST", "PUT", "DELETE", "PATCH")
        or request.query_params.get("live", "").lower() == "true"
    )
    default_limit = 30 if is_write_or_live else 120
    limit_per_min = int(os.getenv("JOBSCRAP_RATE_LIMIT_PER_MIN", str(default_limit)) or default_limit)
    if limit_per_min > 0:
        client_ip = request.client.host if request.client else "unknown"
        bucket_key = (client_ip, "w" if is_write_or_live else "r")
        now = time.monotonic()
        with _RATE_LOCK:
            q = _RATE_BUCKETS[bucket_key]
            while q and now - q[0] > 60.0:
                q.popleft()
            if len(q) >= limit_per_min:
                return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded. Try again shortly."})
            q.append(now)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


def _require_api_key(x_api_key: Optional[str]) -> None:
    expected = os.getenv("JOBSCRAP_API_KEY")
    if expected and not hmac.compare_digest(x_api_key or "", expected):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


def _parse_bounded_int(value: Any, field_name: str, default: int, minimum: int, maximum: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise HTTPException(status_code=400, detail=f"'{field_name}' must be an integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"'{field_name}' must be an integer")
    if parsed < minimum or parsed > maximum:
        raise HTTPException(status_code=400, detail=f"'{field_name}' must be between {minimum} and {maximum}")
    return parsed


def _validate_webhook_url(url: str) -> None:
    if not is_safe_url(url):
        raise HTTPException(
            status_code=400,
            detail="'webhook_url' must be a public http(s) URL (no private, local, or metadata hosts)",
        )


def _matching_company_ids(flt: JobFilter) -> Optional[list]:
    if not (flt.industry or flt.parsed_tiers() or flt.exclude_companies or flt.portal_type):
        return None
    all_comps = catalog.all()
    matched = [c.id for c in all_comps if flt.matches_company(c)]
    return None if len(matched) == len(all_comps) else matched


@app.get("/health")
def health():
    return {
        "status": "ok",
        "version": __version__,
        "catalog_size": len(catalog),
        "stored_jobs": store.stats(),
        "latest_scan": store.get_latest_scan(),
        "job_data_policy": "latest_scan_snapshot",
    }


@app.get("/sources/health")
def get_source_health():
    """Return measured ATS coverage, recent health, and latest-snapshot completeness."""
    return build_source_health(catalog, store)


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
    lookup: bool = Query(True, description="Allow cached public IP geolocation fallback when headers are absent"),
):
    """Lightweight geo-location helper from proxy/CDN headers with cached public-IP fallback."""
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

    if city or country:
        return {
            "city": det_city or None,
            "country": det_country or None,
            "suggested_location": det_city or det_country or None,
            "include_remote_recommended": True,
            "source": "override",
        }
    if det_city or det_country:
        return {
            "city": det_city or None,
            "country": det_country or None,
            "suggested_location": det_city or det_country or None,
            "include_remote_recommended": True,
            "source": "headers",
        }

    if lookup:
        fwd = (hdr.get("x-forwarded-for") or "").split(",")[0].strip()
        raw_ip = fwd or (request.client.host if request.client else "")
        is_public = False
        if raw_ip:
            try:
                ip_obj = ipaddress.ip_address(raw_ip)
                is_public = not (ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local)
            except ValueError:
                pass
        cache_key = raw_ip if is_public else "local"
        if cache_key in _GEO_CACHE:
            return _GEO_CACHE[cache_key]

        try:
            from curl_cffi.requests import AsyncSession
            geo_url = f"https://ipwho.is/{raw_ip}" if is_public else "https://ipwho.is/"
            async with AsyncSession() as s:
                resp = await s.get(geo_url, timeout=3)
                data = resp.json() or {}
            if data.get("success", True) and (data.get("city") or data.get("country")):
                result = {
                    "city": data.get("city") or None,
                    "country": data.get("country") or None,
                    "timezone": (data.get("timezone") or {}).get("id") if isinstance(data.get("timezone"), dict) else data.get("timezone"),
                    "suggested_location": data.get("city") or data.get("country") or None,
                    "include_remote_recommended": True,
                    "source": "ip_lookup",
                }
                _GEO_CACHE[cache_key] = result
                return result
        except Exception:
            pass

    return {
        "city": None,
        "country": None,
        "suggested_location": None,
        "include_remote_recommended": True,
        "source": "fallback",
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
async def get_company_jobs(target: str, x_api_key: Optional[str] = Header(None)):
    """Fetch live primary job postings directly from a company's official career portal."""
    _require_api_key(x_api_key)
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
        "role_categories": ROLE_CATEGORIES,
        "role_presets": sorted(ROLE_PRESETS.keys()),
        "filter_options": FILTER_OPTIONS,
        **store_facets,
    }


@app.get("/search")
async def search_jobs(
    query: Optional[str] = Query(None, description="Boolean, natural-language, or comma/slash-separated keywords"),
    q: Optional[str] = Query(None, description="Shorthand alias for query"),
    role_category: Optional[str] = Query(None, description="Role category slug(s), comma-separated (e.g. technical_support_it_ops)"),
    role_preset: Optional[str] = Query(None, description="Sub-role or preset slug(s)/labels, comma-separated (e.g. tech_support_specialist,desktop_network_support)"),
    title_only: Optional[bool] = Query(None, description="Match query/keywords against job title only (defaults true for role_category/role_preset)"),
    smart: bool = Query(True, description="Auto-parse natural language hints in query when no boolean ops are used"),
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
    max_age_days: Optional[int] = Query(None, ge=1, description="Hide ghost/stale jobs older than N days"),
    max_companies: Optional[int] = Query(None, ge=1, le=500, description="Cap number of companies scanned in live mode"),
    sort_by: Optional[str] = Query(None, description="Sort order: relevance, recent, or salary_desc"),
    collapse_duplicates: bool = Query(False, description="Collapse duplicate postings by dedup_group_id"),
    include_snippets: bool = Query(False, description="Include FTS5 match snippets when searching"),
    include_undated: bool = Query(True, description="Include jobs with missing posted_date in freshness queries"),
    enrich: bool = Query(False, description="Lazily backfill missing descriptions for top results"),
    max_age_seconds: Optional[int] = Query(None, ge=60, description="Trigger background SWR refresh if DB is empty"),
    format: str = Query("json", pattern="^(json|rss)$", description="Response format: json or rss"),
    live: bool = Query(False, description="Set true to sweep live ATS endpoints instead of synced DB"),
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    x_api_key: Optional[str] = Header(None),
    background_tasks: BackgroundTasks = None,
):
    """Search for matching jobs in the synced store (instant FTS5) or live across company portals."""
    eff_query = q if (q and not query) else query
    eff_min_salary = min_salary_inr
    if eff_min_salary is None and min_salary_lpa is not None:
        eff_min_salary = int(min_salary_lpa * 100000)

    norm_role_category = normalize_filter_value(role_category)
    norm_role_preset = normalize_filter_value(role_preset)
    if norm_role_category and not resolve_role_preset(norm_role_category):
        raise HTTPException(
            status_code=400,
            detail=f"Unknown 'role_category': '{role_category}'. Call GET /filters for valid values.",
        )
    if norm_role_preset and not resolve_role_preset(norm_role_preset):
        raise HTTPException(
            status_code=400,
            detail=f"Unknown 'role_preset': '{role_preset}'. Call GET /filters for valid values.",
        )

    is_bool = bool(eff_query and any(op in eff_query for op in (" OR ", " AND ", " NOT ", '"', "(", " -")))
    nl_flt = parse_nl_query(eff_query) if (smart and eff_query and not is_bool and "," not in eff_query and "/" not in eff_query) else None
    eff_title_only = bool(title_only) if title_only is not None else bool((norm_role_preset or norm_role_category) and not eff_query)

    flt = JobFilter(
        raw_query=eff_query if is_bool else None,
        role_category=norm_role_category,
        role_preset=norm_role_preset,
        title_only=eff_title_only,
        keywords=None if is_bool else (nl_flt.keywords if nl_flt else split_query_terms(eff_query)),
        exclude_keywords=split_query_terms(exclude),
        skills=split_query_terms(skills) or (nl_flt.skills if nl_flt else None),
        department=split_query_terms(department),
        locations=split_query_terms(location) or (nl_flt.locations if nl_flt else None),
        include_remote=include_remote,
        country=normalize_filter_value(country),
        companies=[c.strip() for c in company.split(",") if c.strip()] if company else None,
        exclude_companies=[c.strip() for c in exclude_companies.split(",") if c.strip()] if exclude_companies else None,
        industry=normalize_filter_value(industry) or (nl_flt.industry if nl_flt else None),
        tier=normalize_filter_value(tier),
        ats_type=normalize_filter_value(ats_type),
        portal_type=normalize_filter_value(portal_type),
        is_remote=remote,
        work_mode=normalize_filter_value(work_mode) or (nl_flt.work_mode if nl_flt else None),
        job_type=normalize_filter_value(job_type) or (nl_flt.job_type if nl_flt else None),
        experience_level=normalize_filter_value(experience_level) or (nl_flt.experience_level if nl_flt else None),
        min_yoe=min_yoe if min_yoe is not None else (nl_flt.min_yoe if nl_flt else None),
        max_yoe=max_yoe if max_yoe is not None else (nl_flt.max_yoe if nl_flt else None),
        visa_sponsored=visa_sponsored if visa_sponsored is not None else (nl_flt.visa_sponsored if nl_flt else None),
        min_salary_inr=eff_min_salary if eff_min_salary is not None else (nl_flt.min_salary_inr if nl_flt else None),
        posted_after=posted_after,
        posted_within_hours=posted_within_hours or (nl_flt.posted_within_hours if nl_flt else None),
        posted_within_days=posted_within_days or (nl_flt.posted_within_days if nl_flt else None),
        max_age_days=max_age_days,
        max_companies=max_companies,
    )

    if live:
        _require_api_key(x_api_key)
        sync_result = await scraper.sync_jobs_async(job_filter=flt, limit=limit, persist=True)
        jobs = sync_result.all_matched_jobs
        if (sort_by or "").lower() == "salary_desc":
            jobs.sort(key=lambda j: (j.max_salary_inr or j.min_salary_inr or 0, j.posted_date or ""), reverse=True)
        else:
            jobs.sort(key=lambda j: j.posted_date or j.scraped_at or "", reverse=True)
        return {
            "query": eff_query,
            "mode": "live",
            "count": len(jobs),
            "snapshot_status": sync_result.snapshot_status,
            "jobs": [j.to_dict() for j in jobs],
        }

    matching_ids = _matching_company_ids(flt)
    rows = await asyncio.to_thread(
        store.query_jobs,
        job_filter=flt,
        status="live",
        limit=limit,
        offset=offset,
        sort_by=sort_by,
        matching_company_ids=matching_ids,
        collapse_duplicates=collapse_duplicates,
        include_snippets=include_snippets,
        include_undated=include_undated,
    )

    if enrich and rows:
        missing_ids = [r["id"] for r in rows[:5] if not (r.get("description") or "").strip()]
        if missing_ids:
            await scraper.backfill_descriptions_async(missing_ids)
            rows = await asyncio.to_thread(
                store.query_jobs,
                job_filter=flt,
                status="live",
                limit=limit,
                offset=offset,
                sort_by=sort_by,
                matching_company_ids=matching_ids,
                collapse_duplicates=collapse_duplicates,
                include_snippets=include_snippets,
            )

    if max_age_seconds is not None and not rows and background_tasks is not None:
        with _SYNC_LOCK:
            global _SYNC_ACTIVE
            if not _SYNC_ACTIVE:
                _SYNC_ACTIVE = True
                background_tasks.add_task(_run_guarded_sync, flt)

    if format == "rss":
        items_xml = "\n".join(
            f"<item><title>{xml_escape(str(r.get('title','')))} - {xml_escape(str(r.get('company','')))}</title>"
            f"<link>{xml_escape(str(r.get('url','')))}</link>"
            f"<guid>{xml_escape(str(r.get('id','')))}</guid>"
            f"<description>{xml_escape(str(r.get('summary') or r.get('location') or ''))}</description></item>"
            for r in rows
        )
        rss = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<rss version="2.0"><channel><title>JobScrap Feed</title>'
            '<description>Direct ATS Job Openings</description>'
            f"{items_xml}</channel></rss>"
        )
        return Response(content=rss, media_type="application/rss+xml")

    return {"query": eff_query, "mode": "synced_db", "count": len(rows), "jobs": rows}


@app.get("/jobs/{job_id}/details")
async def get_job_details(job_id: str):
    """Fetch and cache full job description & enriched fields on demand."""
    row = await asyncio.to_thread(store.get_job, job_id)
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    if not (row.get("description") or "").strip():
        await scraper.backfill_descriptions_async([job_id])
        row = await asyncio.to_thread(store.get_job, job_id)
    return row


@app.post("/match")
async def match_resume_to_jobs(
    payload: dict = Body(..., examples=[{"resume_text": "Backend Python FastAPI Kubernetes 3 years experience Bengaluru", "limit": 20}]),
):
    """Score and rank live jobs against a candidate resume or skill profile."""
    resume_text = str(payload.get("resume_text") or "")
    raw_skills = payload.get("skills")
    if raw_skills is None or raw_skills == "":
        skills = extract_skills("Resume", resume_text) if resume_text else []
    elif isinstance(raw_skills, str):
        skills = split_query_terms(raw_skills) or []
    elif isinstance(raw_skills, list):
        skills = [str(s).strip() for s in raw_skills if str(s).strip()]
    else:
        raise HTTPException(status_code=400, detail="'skills' must be a list of strings")
    yoe = payload.get("yoe")
    if yoe is not None and not isinstance(yoe, bool):
        try:
            yoe = float(yoe)
            if yoe.is_integer():
                yoe = int(yoe)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="'yoe' must be a number")
    elif yoe is None and resume_text:
        yoe, _ = extract_yoe("", resume_text)
    elif isinstance(yoe, bool):
        raise HTTPException(status_code=400, detail="'yoe' must be a number")
    location = payload.get("location")
    limit = _parse_bounded_int(payload.get("limit"), "limit", 20, 1, 100)

    flt = JobFilter(
        locations=split_query_terms(location) if location else None,
        include_remote=True,
        work_mode=normalize_filter_value(payload.get("work_mode")),
    )
    rows = await asyncio.to_thread(store.query_jobs, job_filter=flt, status="live", limit=max(limit * 3, 60))
    scored = []
    for r in rows:
        m = score_job_match(r, candidate_skills=skills, candidate_yoe=yoe, candidate_location=location)
        scored.append({**r, **m})
    scored.sort(key=lambda x: x["match_score"], reverse=True)
    return {
        "extracted_skills": skills,
        "extracted_yoe": yoe,
        "count": len(scored[:limit]),
        "jobs": scored[:limit],
    }


@app.post("/watches")
async def create_watch(
    payload: dict = Body(..., examples=[{"name": "Remote Python", "webhook_url": "https://discord.com/api/webhooks/...", "filter": {"keywords": ["Python"], "work_mode": "remote"}}]),
    x_api_key: Optional[str] = Header(None),
):
    """Register a saved-search webhook alert evaluated on every sync."""
    _require_api_key(x_api_key)
    webhook_url = str(payload.get("webhook_url") or "").strip()
    if not webhook_url:
        raise HTTPException(status_code=400, detail="'webhook_url' is required")
    _validate_webhook_url(webhook_url)
    name = str(payload.get("name") or "Job Watch").strip() or "Job Watch"
    flt_dict = payload.get("filter")
    if flt_dict is None:
        flt_dict = {}
    if not isinstance(flt_dict, dict):
        raise HTTPException(status_code=400, detail="'filter' must be a JSON object")
    valid_fields = {f.name for f in fields(JobFilter)}
    unknown_fields = sorted(set(flt_dict) - valid_fields)
    if unknown_fields:
        raise HTTPException(status_code=400, detail=f"Unknown filter field(s): {', '.join(unknown_fields)}")
    try:
        JobFilter(**flt_dict)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid 'filter': {exc}")
    created = await asyncio.to_thread(store.add_watch, name, flt_dict, webhook_url)
    if os.getenv("JOBSCRAP_EXPOSE_WEBHOOKS", "").lower() != "true":
        created = {**created, "webhook_url": _mask_webhook_url(created["webhook_url"])}
    return created


@app.get("/watches")
async def get_watches(x_api_key: Optional[str] = Header(None)):
    _require_api_key(x_api_key)
    watches = await asyncio.to_thread(store.list_watches)
    if os.getenv("JOBSCRAP_EXPOSE_WEBHOOKS", "").lower() != "true":
        watches = [{**w, "webhook_url": _mask_webhook_url(w.get("webhook_url", ""))} for w in watches]
    return {"watches": watches}


@app.delete("/watches/{watch_id}")
async def remove_watch(watch_id: str, x_api_key: Optional[str] = Header(None)):
    _require_api_key(x_api_key)
    if not await asyncio.to_thread(store.delete_watch, watch_id):
        raise HTTPException(status_code=404, detail="Watch not found")
    return {"deleted": watch_id}


@app.post("/search/nl")
async def search_jobs_natural_language(
    payload: dict = Body(..., examples=[{"prompt": "remote backend python roles in fintech 0-2 yoe paying >15 LPA", "live": False, "limit": 25}]),
    x_api_key: Optional[str] = Header(None),
):
    """Translate a natural-language prompt into a structured JobFilter and execute search."""
    prompt = str(payload.get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="'prompt' is required")
    live = bool(payload.get("live", False))
    limit = _parse_bounded_int(payload.get("limit"), "limit", 25, 1, 100)
    use_llm = bool(payload.get("use_llm", False))

    flt = parse_nl_query(prompt, use_llm=use_llm)
    if live:
        _require_api_key(x_api_key)
        flt.max_companies = _parse_bounded_int(payload.get("max_companies"), "max_companies", 25, 1, 500)
        sync_result = await scraper.sync_jobs_async(job_filter=flt, limit=limit, persist=True)
        jobs = [j.to_dict() for j in sync_result.all_matched_jobs]
        snapshot_status = sync_result.snapshot_status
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
        snapshot_status = store.get_latest_scan()
        snapshot_status = snapshot_status.get("status") if snapshot_status else "no_scan"
        mode = "synced_db"

    return {
        "prompt": prompt,
        "mode": mode,
        "snapshot_status": snapshot_status,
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
    """Summarize the current scan only; previous job history is not retained."""
    companies = await asyncio.to_thread(store.snapshot_companies, limit=limit)
    latest = await asyncio.to_thread(store.get_latest_scan)
    return {
        "mode": "latest_scan_snapshot",
        "days": days,
        "count": len(companies),
        "latest_scan": latest,
        "companies": companies,
        "note": "Historical job openings and closures are not retained.",
    }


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
    """Queue a scan whose successful result replaces the local latest-scan snapshot."""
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
    return {"status": "queued", "message": "Company scan queued; a complete scan replaces the latest snapshot."}


@app.get("/export")
def export_companies(
    format: str = Query("json", pattern="^(json|csv)$"),
    limit: int = Query(10000, ge=1, le=100000),
):
    """Export cataloged companies as JSON or CSV."""
    companies = [c.to_dict() for c in catalog.all()[:limit]]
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
