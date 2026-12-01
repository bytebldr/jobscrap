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
|   3,197+ Pre-Indexed Employers (SQLite FTS5)  -->  JobStore (jobs.db)  |
|   Filter Engine (JobFilter)  |  Incremental New-Job & Closed Diffing   |
+------------------------------------------------------------------------+
```

---

## Core Capabilities

1. **Direct-to-Company Ingestion**: Queries native JSON and GraphQL APIs across Greenhouse, Ashby HQ, Lever, SmartRecruiters, and Workday CX with sub-second response times.
2. **Incremental Sync & New-Job Detection**: Tracks job state in a local SQLite WAL store (`jobs.db`), automatically identifying newly opened roles (`new_jobs`) and marking removed postings as `closed`.
3. **Structured Filtering (`JobFilter`)**: Pre-filters target companies by `industry`, `tier`, `ats_type`, or `company_tags` before making network calls, and filters openings by `keywords`, `exclude_keywords`, `locations`, `is_remote`, `job_type`, `min_salary_inr`, and `posted_after`.
4. **Master Employer Directory**: Includes 3,197+ verified corporate profiles indexed with SQLite FTS5 BM25 full-text search across startups, enterprises, IT services, banking, healthcare, and global capability centers.
5. **Autonomous Career Resolver**: Fingerprints unlisted company domains to detect their underlying ATS engine and board identifier automatically.
6. **Jaccard Deduplication**: Clusters overlapping postings across departments using token Jaccard similarity (`0.75`).

---

## Supported Career Engines

| Engine | Protocol | Pagination | Latency |
|---|---|---|---|
| **Greenhouse** | Board JSON API | Full board | < 300 ms |
| **Ashby HQ** | GraphQL (`ApiJobBoardWithTeams`) | Full board + team mapping | < 350 ms |
| **Lever** | Postings v0 JSON API | Full board | < 250 ms |
| **SmartRecruiters** | Postings v1 REST API | Offset pagination (up to 500/org) | < 400 ms |
| **Workday CX** | Career Experience REST API | Offset pagination (up to 200/org) | < 600 ms |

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
| `tier` | `int` | Company | Company tier filter (e.g. `1`) |
| `ats_type` | `str` | Company | `greenhouse`, `lever`, `ashby`, `smartrecruiters`, `workday` |
| `company_tags` | `List[str]` | Company | Match any tag in company profile |
| `keywords` | `List[str]` | Job | Match any keyword in title, department, or description |
| `exclude_keywords` | `List[str]` | Job | Exclude jobs whose title contains any of these terms |
| `locations` | `List[str]` | Job | Match any location substring |
| `is_remote` | `bool` | Job | Filter remote vs. on-site postings |
| `job_type` | `str` | Job | `fulltime`, `internship`, or `contract` |
| `experience_level` | `str` | Job | `fresher`, `mid`, `senior`, or `lead` |
| `min_salary_inr` | `int` | Job | Minimum parsed annual salary in INR |
| `posted_after` | `str` | Job | ISO date lower bound (`YYYY-MM-DD`) |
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
| `GET` | `/stats` | Employer breakdown by ATS engine and industry |
| `GET` | `/companies` | FTS5 BM25 search across cataloged employers |
| `GET` | `/companies/{target}/jobs` | Live job extraction for a specific company |
| `GET` | `/search` | Instant filtered search against `jobs.db` (or `live=true`) |
| `POST` | `/sync` | Queue a background incremental sync across matching companies |
| `GET` | `/export` | Export cataloged companies as `json` or `csv` |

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
| `JOBSCRAP_PROXY` | `None` | Optional HTTP/HTTPS proxy URL for `HttpSession` |
| `JobScrapConfig.timeout_seconds` | `15` | Per-request HTTP timeout |
| `JobScrapConfig.max_retries` | `3` | Retry count with exponential backoff |
| `JobScrapConfig.rate_limit_per_second` | `5.0` | Request pacing across pooled async sessions |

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
