# JobScrap

**Autonomous Direct-to-Company Career & ATS Job Extraction Engine**

`v0.5.0-alpha` &middot; Python 3.10+ &middot; MIT License &middot; Active Development

> **Development Status**
> JobScrap is currently in active development (`v0.5.0-alpha`). Public interfaces, CLI flags, and catalog schemas may evolve as new career engines and synchronization features are added.

---

## Overview

**JobScrap** is a standalone Python library, CLI, and REST API for extracting active job openings directly from official corporate career portals.

Instead of scraping third-party job boards that introduce multi-day delays, expired listings, and tracking redirects, JobScrap communicates directly with the Applicant Tracking System (ATS) APIs powering corporate career pages. Every returned job links directly to the employer's official application form.

```
+------------------------------------------------------------------------+
|                        JobScrap v0.5 Architecture                      |
+------------------------------------------------------------------------+
                                    |
        +---------------------------+---------------------------+
        v                           v                           v
+---------------+           +---------------+           +---------------+
|  Greenhouse   |           |   Ashby HQ    |           |     Lever     |
|  Board JSON   |           |    GraphQL    |           |  Postings v0  |
+---------------+           +---------------+           +---------------+
        |                           |                           |
        +---------------------------+---------------------------+
                                    |
        +---------------------------+---------------------------+
        v                           v                           v
+---------------+           +---------------+           +---------------+
|SmartRecruiters|           |  Workday CX   |           | Auto-Resolver |
| Paginated v1  |           | Paginated CX  |           | Domain Probe  |
+---------------+           +---------------+           +---------------+
                                    |
                                    v
+------------------------------------------------------------------------+
|   **3,817+ Pre-Indexed Employers (SQLite FTS5, 3 Tiers)** --> `jobs.db`  |
|   `ats_companies.json` + `custom_portals.json` | Boolean/NL Search | SWR + 304  |
+------------------------------------------------------------------------+
```

---

## Core Capabilities

1. **Direct-to-Company Ingestion (12 Engines)**: Queries native JSON, GraphQL, and `schema.org/JobPosting` JSON-LD endpoints across Greenhouse, Ashby HQ, Lever, SmartRecruiters, Workday CX (`wd1`–`wd12`), Workable, BambooHR, Rippling, Dover, Darwinbox, Zoho Recruit, and custom career portals.
2. **Split & Tiered Employer Directory (`3,817+` Companies)**: Organized into `ats_companies.json` and `custom_portals.json` (synced with SQLite FTS5 `companies.db`) across **Tier 1** (`637` global MNCs/unicorns), **Tier 2** (`1,392` growth/GCCs), and **Tier 3** (`1,788` startups/regional), plus `portal_type` (`ats` / `custom`) filtering.
3. **Sub-10ms FTS5 BM25 + Smart / Boolean Search**: Supports Boolean expressions (`backend (python OR go) -intern`), natural-language prompts (`smart=true` / `POST /search/nl`), synonym expansion (`k8s` ↔ `kubernetes`), location aliases (`banglore` → `Bengaluru`), `include_remote=true`, and FTS5 `snippet()` highlights.
4. **Incremental Sync, `304` Caching & Lazy Enrichment**: Uses `company_sync_state` (`ETag`, `Last-Modified`, `payload_hash`, failure backoff), extracts `skills`, `min_yoe`/`max_yoe`, `visa_sponsored`, `country`, `work_mode`, and `summary`, and lazily backfills full descriptions via `GET /jobs/{job_id}/details` or `enrich=true`.
5. **Ghost-Job Scoring, Resume Matching & Alerts**: Computes `hiring_likelihood_score` (`0–100`) and `ghost_risk` (`low`/`medium`/`high`), scores resumes via `POST /match`, and supports instant RSS feeds (`format=rss`) + saved-search webhook alerts (`POST /watches`).
6. **MCP Server**: Built-in stdio JSON-RPC 2.0 server (`python -m jobscrap.mcp_server`) for AI assistants.

---

## AI Coding Agent Integration

Point any AI coding agent (Antigravity, Claude Code, Cursor, Codex, Copilot) at this repository and ask it to wire JobScrap into your app. Agents should read:

- [`AGENTS.md`](AGENTS.md) — quick repo map and entrypoint.
- [`skills/jobscrap/SKILL.md`](skills/jobscrap/SKILL.md) — complete integration guide covering drop-in installation, every REST endpoint, all `JobFilter` options, built-in `role_presets` (`tech_support`, `it_support`, `backend`, `frontend`, `fullstack`, `devops`, `data`, `ai_ml`, `qa`, `security`, `mobile`, `product`, `design`, `sales`), `title_only` matching, resume matching, RSS feeds, and webhook alerts.

---

## Supported Career Engines

| Engine | Protocol | Pagination |
|---|---|---|
| **Greenhouse** | Board JSON API | Full board |
| **Ashby HQ** | GraphQL (`ApiJobBoardWithTeams`) | Full board + team mapping |
| **Lever** | Postings v0 JSON API | Full board |
| **SmartRecruiters** | Postings v1 REST API | Offset pagination (up to 2,000/org) |
| **Workday CX** | Career Experience REST API (`wd1`–`wd12`) | Offset pagination (up to 2,000/org) |
| **Workable** | Public Board v3 POST API | `nextPage` cursor pagination |
| **BambooHR / Rippling / Dover / Darwinbox / Zoho Recruit** | Public ATS JSON APIs | Board JSON |
| **Custom Portals (`custom` / `jsonld`)** | `schema.org/JobPosting` HTML JSON-LD | Full page |

---

## Installation

Requires Python 3.10 or higher.

### Install into Another Python Application

Install directly from GitHub into your project's virtual environment:

```bash
pip install "git+https://github.com/bytebldr/jobscrap.git"
```

Or add it to your `requirements.txt` / `pyproject.toml`:

```text
jobscrap @ git+https://github.com/bytebldr/jobscrap.git
```

### Local Development Install

```bash
git clone https://github.com/bytebldr/jobscrap.git
cd jobscrap
pip install -e ".[api]"
```

---

## Using JobScrap in Another Application

### 1. One-Liner Quick Functions (Recommended for Scripts & Bots)

The top-level helpers require zero boilerplate and return standard `JobListing` objects (which serialize cleanly via `.to_dict()` or `.to_json()`):

```python
import jobscrap

# 1. Fetch all active jobs from a single company
jobs = jobscrap.fetch_company("Razorpay")
for job in jobs[:5]:
    print(job.title, "|", job.location, "->", job.url)

# 2. Search across matching companies with flat filters
matches = jobscrap.find_jobs(
    query="Backend,Python",
    exclude="Intern,Manager",
    location="Bengaluru,Remote",
    industry="FinTech",
    limit=25,
)

# 3. Auto-sync and return ONLY newly opened jobs since the last run
new_jobs = jobscrap.sync_new_jobs(
    query="Engineer",
    industry="FinTech",
    location="Bengaluru",
    db_path="./my_app_jobs.db",
)
for job in new_jobs:
    print(f"[NEW] {job.company}: {job.title} -> {job.url}")
```

### 2. Embedding in an Async Backend (FastAPI / Asyncio)

Reuse a single `JobScraper` instance inside your application lifecycle and call `find_async()` or `sync_jobs_async()` without blocking the event loop:

```python
from fastapi import FastAPI
from jobscrap import JobScraper, JobStore

app = FastAPI()
scraper = JobScraper(store=JobStore(db_path="./app_jobs.db"))

@app.get("/jobs/live")
async def get_live_jobs(role: str, location: str = "Bengaluru"):
    jobs = await scraper.find_async(
        query=role,
        location=location,
        industry="FinTech",
        limit=20,
    )
    return [j.to_dict() for j in jobs]
```

### 3. Scheduled Notification Bot / Cron Worker

Call `sync_new_jobs()` on a schedule (cron, Celery, or loop) to alert users only when new positions open:

```python
import time
import jobscrap

while True:
    new_openings = jobscrap.sync_new_jobs(
        query="Platform Engineer,SRE",
        exclude="Staff,Director",
        remote=True,
        db_path="./alerts.db",
    )
    for job in new_openings:
        # Send to Slack, Discord, Telegram, email, or database
        print(f"Alert: {job.company} posted '{job.title}' -> {job.url}")

    time.sleep(1800)  # Poll every 30 minutes
```

### 4. Advanced Control (`JobFilter`, `SyncResult`, `CompanyCatalog`)

Use `JobFilter` when you need full control over company pre-filtering, salary thresholds, or closed-job counts:

```python
from jobscrap import CompanyCatalog, JobFilter, JobScraper

scraper = JobScraper()

flt = JobFilter(
    industry="FinTech",
    tier=1,
    ats_type="greenhouse",
    keywords=["Backend", "Go", "Python"],
    exclude_keywords=["Intern", "Manager"],
    locations=["Bengaluru", "Remote"],
    job_type="fulltime",
    min_salary_inr=1800000,
)

result = scraper.sync_jobs(job_filter=flt, concurrency=16, persist=True)
print(
    f"Scanned={result.companies_scanned}, "
    f"Matched={result.total_matched}, "
    f"New={len(result.new_jobs)}, "
    f"Closed={result.closed_count}"
)

# Search pre-indexed employers with SQLite FTS5 BM25
catalog = CompanyCatalog()
for comp in catalog.search_fts("payments", limit=10):
    print(f"{comp.name} ({comp.domain}) -> {comp.ats_type}")
```

---

## `JobFilter` Reference

| Field | Type | Scope | Description |
|---|---|---|---|
| `companies` | `List[str]` | Company | Specific company names, IDs, or domains |
| `industry` | `str` | Company | Case-insensitive substring match on industry |
| `tier` | `int \| str \| List[int]` | Company | Tier filter: `1`, `2`, `3`, or `'1,2'` |
| `ats_type` | `str` | Company | Comma-separated ATS engine(s) |
| `portal_type` | `str` | Company | `'ats'` or `'custom'` career portals |
| `company_tags` | `List[str]` | Company | Match any tag in company profile |
| `raw_query` | `str` | Job | Boolean query e.g. `'backend (python OR go) -intern'` |
| `keywords` | `List[str]` | Job | Match any keyword/synonym in title, department, skills, or description |
| `exclude_keywords` | `List[str]` | Job | Exclude jobs whose title contains any of these terms |
| `skills` | `List[str]` | Job | Required skills (`['Python', 'FastAPI']`) |
| `locations` | `List[str]` | Job | Match any location (with Indian/global city alias expansion) |
| `include_remote` | `bool` | Job | Include `Remote` jobs alongside `locations` matches |
| `is_remote` / `work_mode` | `bool` / `str` | Job | `remote`, `hybrid`, `onsite` (comma-separated allowed) |
| `job_type` | `str` | Job | `fulltime`, `internship`, or `contract` |
| `experience_level` | `str` | Job | `fresher` (`0-1`), `mid`, `senior`, or `lead` |
| `min_yoe` / `max_yoe` | `int` | Job | Numeric years-of-experience bounds |
| `visa_sponsored` | `bool` | Job | Filter explicit visa sponsorship availability |
| `min_salary_inr` | `int` | Job | Minimum parsed annual salary in INR |
| `posted_after` / `posted_within_hours` / `max_age_days` | `str` / `int` | Job | Freshness & ghost-job age filter (`'24h'`, `24`, `30`) |
| `only_new` | `bool` | Sync | Return only jobs unseen in previous syncs |

---

## Command-Line Interface

```bash
# Fetch live jobs from a specific company
jobscrap company "Razorpay"
jobscrap company "Sarvam AI" --json

# Search live roles with filters
jobscrap search "Backend,Python" --exclude "Intern,Manager" --location "Bengaluru" --limit 25

# Incremental sync with filters (tracks new vs. closed jobs in jobs.db)
jobscrap sync --industry "FinTech" --query "Backend,Python" --only-new --limit 25

# Continuous auto-sync every 30 minutes
jobscrap sync --industry "FinTech" --query "Engineer" --only-new --watch 30

# Inspect the employer directory
jobscrap catalog --stats
jobscrap catalog --query "fintech" --limit 20

# Auto-detect the ATS engine for an unlisted domain
jobscrap resolve "cred.club"
```

---

## REST API

Start the FastAPI server:

```bash
uvicorn api:app --host 0.0.0.0 --port 8000
```

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Service status, catalog size, and synced job counts |
| `GET` | `/stats` | Employer breakdown by tier, portal type (`ats` vs `custom`), ATS engine, and industry |
| `GET` | `/filters` | Live filter facets (`canonical_industries`, `tiers`, `portal_types`, `top_skills`, `top_locations`) |
| `GET` | `/geo` | Header + cached IP geolocation helper for auto-location defaults |
| `GET` | `/companies` | FTS5 BM25 search across cataloged employers |
| `GET` | `/companies/{target}/jobs` | Live job extraction for a specific company (persisted to `jobs.db`) |
| `GET` | `/search` | Instant FTS5/smart/Boolean search (`q`, `format=rss`, `include_snippets`, `enrich`, `include_remote`, `max_age_days`, `offset`) or `live=true` |
| `POST` | `/search/nl` | Natural-language prompt to structured `JobFilter` search |
| `GET` | `/jobs/{job_id}/details` | Lazily fetch & cache full description + enriched fields on demand |
| `POST` | `/match` | Score and rank live jobs against `resume_text` / `skills` / `yoe` |
| `GET` | `/pulse` | Company hiring velocity (recently opened vs closed roles) |
| `POST`/`GET`/`DELETE` | `/watches` | Saved-search webhook alerts evaluated automatically on syncs |
| `POST` | `/sync` | Single-flight background incremental sync across matching companies |
| `GET` | `/export` / `/export/jobs` | Export cataloged companies or live synced jobs as `json` or `csv` |

Example requests:

```bash
# Queue an incremental sync for FinTech companies
curl -X POST "http://localhost:8000/sync?industry=FinTech&query=Backend"

# Query synced jobs instantaneously
curl "http://localhost:8000/search?query=Backend&exclude=Intern&location=Bengaluru&limit=10"

# Fetch live jobs directly for one company
curl "http://localhost:8000/companies/razorpay/jobs"
```

---

## Configuration & Environment Variables

| Variable / Option | Default | Description |
|---|---|---|
| `JOBSCRAP_DB_PATH` | `./jobs.db` | SQLite path used by `JobStore` for incremental sync state |
| `JOBSCRAP_API_KEY` | `None` | Optional `X-API-Key` protection for `POST /sync` and `live=true` |
| `JOBSCRAP_CORS_ORIGINS` | `*` | Comma-separated CORS allowed origins |
| `JOBSCRAP_PROXY` / `JOBSCRAP_PROXY_POOL` | `None` | Single proxy or comma-separated proxy pool for `HttpSession` |
| `GEMINI_API_KEY` | `None` | Optional Gemini fallback for `enrichment.py` and `nl_search.py` |
| `JobScrapConfig.timeout_seconds` | `15` | Per-request HTTP timeout |
| `JobScrapConfig.max_retries` | `3` | Retry count with `Retry-After` + jittered exponential backoff |
| `JobScrapConfig.rate_limit_per_second` | `5.0` | Per-host request pacing across pooled async sessions |

---

## Companion Platform & UI

**[JobFinder](https://github.com/bytebldr/jobfinder)** is the official companion job discovery platform and web UI powered by **JobScrap**. It provides a full-featured search interface, company explorer, and direct-apply job feed driven directly by this scraper engine.

- **Repository**: [github.com/bytebldr/jobfinder](https://github.com/bytebldr/jobfinder)
- **Integration**: Uses `jobscrap` as its core direct-to-company ingestion and incremental sync backend.

---

## Verification

Run the full unit and integration test suite:

```bash
python -m unittest discover tests
```

---

## Contributing & Security

- **Contributing**: See [CONTRIBUTING.md](CONTRIBUTING.md) for fork setup, architecture notes, adding ATS engines, and pull request guidelines.
- **Security**: See [SECURITY.md](SECURITY.md) for built-in SSRF/SQLi safeguards and responsible vulnerability reporting.

---

## License

Licensed under the [MIT License](LICENSE).
