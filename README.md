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
        v                           v                           v
+---------------+           +---------------+           +---------------+
|SmartRecruiters|           |  Workday CX   |           |   Workable    |
| Paginated v1  |           |  wd1 - wd12   |           |  Cursor v3    |
+---------------+           +---------------+           +---------------+
        |                           |                           |
        v                           v                           v
+---------------+           +---------------+           +---------------+
| BambooHR /    |           |  Darwinbox /  |           | Custom /      |
| Rippling/Dover|           | Zoho Recruit  |           | JSON-LD Auto  |
+---------------+           +---------------+           +---------------+
        |                           |                           |
        +---------------------------+---------------------------+
                                    |
                                    v
+------------------------------------------------------------------------+
|  HttpSession (TLS Impersonation, Rate Limit, 304/ETag, SSRF Defense)   |
|  + Streaming Async Sync (asyncio.as_completed) & Payload-Hash Dedup    |
+------------------------------------------------------------------------+
                                    |
                                    v
+------------------------------------------------------------------------+
|  38,997+ Split & Tiered Employers (`ats_companies.json` + `custom_     |
|  portals.json` + `companies.db` FTS5)  -->  `jobs.db` (SQLite FTS5)    |
+------------------------------------------------------------------------+
                                    |
        +---------------------------+---------------------------+
        v                           v                           v
+---------------+           +---------------+           +---------------+
| Filter Engine |           | Enrichment &  |           | Delivery & AI |
| 11 Categories |           | Intelligence  |           | Integration   |
| 39 Sub-Roles  |           | Skills / YoE  |           | FastAPI REST  |
| title_only    |           | Salary / Visa |           | RSS & /watches|
| Boolean + NL  |           | Ghost-Risk    |           | MCP Server &  |
| Location/Tier |           | /match Resume |           | SKILL.md      |
+---------------+           +---------------+           +---------------+
```

---

## Core Capabilities

1. **Direct-to-Company Ingestion (12 Engines)**: Queries native JSON, GraphQL, and `schema.org/JobPosting` JSON-LD endpoints across Greenhouse, Ashby HQ, Lever, SmartRecruiters, Workday CX (`wd1`–`wd12`), Workable, BambooHR, Rippling, Dover, Darwinbox, Zoho Recruit, and custom career portals.
2. **Split & Tiered Employer Directory (`38,997+` Companies)**: Organized into `ats_companies.json` and `custom_portals.json` (synced with SQLite FTS5 `companies.db`) across **Tier 1** (global MNCs/unicorns), **Tier 2** (high-volume/growth/GCCs & Workday CX), and **Tier 3** (startups/regional), plus `portal_type` (`ats` / `custom`) filtering. Reproducible via `python scripts/import_open_ats.py`.
3. **Sub-10ms FTS5 BM25 + Smart / Boolean Search**: Supports Boolean expressions (`backend (python OR go) -intern`), natural-language prompts (`smart=true` / `POST /search/nl`), synonym expansion (`k8s` ↔ `kubernetes`), location aliases (`banglore` → `Bengaluru`), `include_remote=true`, and FTS5 `snippet()` highlights.
4. **Incremental Sync, `304` Caching & Lazy Enrichment**: Uses `company_sync_state` (`ETag`, `Last-Modified`, `payload_hash`, failure backoff), extracts `skills`, `min_yoe`/`max_yoe`, `visa_sponsored`, `country`, `work_mode`, and `summary`, and lazily backfills full descriptions via `GET /jobs/{job_id}/details` or `enrich=true`.
5. **Ghost-Job Scoring, Resume Matching & Alerts**: Computes `hiring_likelihood_score` (`0–100`) and `ghost_risk` (`low`/`medium`/`high`), scores resumes via `POST /match`, and supports instant RSS feeds (`format=rss`) + saved-search webhook alerts (`POST /watches`).
6. **MCP Server**: Built-in stdio JSON-RPC 2.0 server (`python -m jobscrap.mcp_server`) for AI assistants.

---

## AI Coding Agent Integration

Point any AI coding agent (Antigravity, Claude Code, Cursor, Codex, Copilot) at this repository and ask it to wire JobScrap into your app. Agents should read:

- [`AGENTS.md`](AGENTS.md) — quick repo map and entrypoint.
- [`skills/jobscrap/SKILL.md`](skills/jobscrap/SKILL.md) — complete integration guide covering drop-in installation, every REST endpoint, all `JobFilter` options, **11 hierarchical role categories / 39 sub-role presets**, `title_only` matching, resume matching, RSS feeds, and webhook alerts.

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

### Self-Hosted Full Backend (One-Command Local Install)

JobScrap runs completely on your own machine or server — no cloud hosting required. Clone and run the installer for your OS:

**Windows (PowerShell):**
```powershell
git clone https://github.com/bytebldr/jobscrap.git
cd jobscrap
.\install.ps1
.\.venv\Scripts\jobscrap.exe serve --host 127.0.0.1 --port 8000
```

**macOS / Linux:**
```bash
git clone https://github.com/bytebldr/jobscrap.git
cd jobscrap
bash install.sh
./.venv/bin/jobscrap serve --host 127.0.0.1 --port 8000
```

Use `--sync-tier 1` on first run to populate `jobs.db` before serving, or `--db ./custom_jobs.db` to point at another SQLite path.

### Install into Another Python Application

Install the full backend (library + REST API + CLI) directly from GitHub:

```bash
pip install "jobscrap[api] @ git+https://github.com/bytebldr/jobscrap.git"
jobscrap serve --host 127.0.0.1 --port 8000
```

Or library-only:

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
| `role_category` | `str` | Job | Comma-separated parent category slug(s) (e.g. `'technical_support_it_ops'`) |
| `role_preset` | `str` | Job | Comma-separated sub-role slug(s), shorthand aliases, or display labels |
| `title_only` | `bool` | Job | Match query/keywords strictly against job `title` (avoids description noise; defaults `true` for `role_category`/`role_preset` in REST API) |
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

### Built-In Role Categories (11 Categories, 39 Sub-Roles)

Defined in [`jobscrap/core/roles.py`](jobscrap/core/roles.py) and served dynamically by `GET /filters` (`role_categories`, `role_presets`, and `filter_options`):

| Category Slug | Label | Sub-Roles |
|---|---|---|
| `technical_support_it_ops` | Technical Support & IT Operations | 4 (`tech_support_specialist`, `application_support_l1_l2_l3`, `desktop_network_support`, `cloud_support_it_ops`) |
| `software_engineering_web` | Software Engineering & Web Development | 4 (`software_fullstack`, `frontend_react_angular`, `backend_node_java_python`, `cpp_csharp_golang_php`) |
| `cloud_devops_infra` | Cloud, DevOps & Systems Infrastructure | 4 (`devops_sre_cloud`, `system_network_admin`, `database_admin_dba`, `embedded_firmware`) |
| `mobile_engineering` | Mobile App Engineering | 2 (`android_ios`, `flutter_react_native`) |
| `ai_data_analytics` | AI, Data & Analytics | 3 (`data_science_ml_ai`, `data_engineer_big_data`, `data_analyst_bi`) |
| `cybersecurity_qa` | Cybersecurity & Software QA Testing | 3 (`cybersecurity_soc`, `qa_automation_sdet`, `manual_tester_pentester`) |
| `customer_support_bpo` | Customer Support, BPO & Telecalling | 4 (`customer_support_exec`, `international_bpo`, `call_center_telecalling`, `escalation_client_support`) |
| `sales_business_dev` | Sales, Business Development & Commercial | 3 (`bde_bdm`, `inside_sales_ae`, `sales_ops_field`) |
| `marketing_seo_content` | Marketing, Digital Ads, SEO & Content | 4 (`digital_performance_marketing`, `seo_content_strategist`, `social_media_brand`, `technical_writer_copywriter`) |
| `product_design_pm` | Product Management, UI/UX & Design | 4 (`product_manager_ba`, `project_manager_scrum`, `ui_ux_product_designer`, `graphic_visual_ux_research`) |
| `hr_operations_finance` | HR, Operations & Finance | 4 (`hr_generalist_recruiter`, `talent_acquisition_hrbp`, `operations_csm`, `finance_accounts_analyst`) |

`GET /filters` also exposes standard `filter_options` for UI dropdowns: `date_ranges` (`24h`, `3d`, `7d`, `14d`, `30d`), `experience_levels` (`fresher` 0–1 yrs, `mid`, `senior`, `lead`), `work_modes` (`remote`, `hybrid`, `onsite`), `job_types` (`fulltime`, `contract`, `internship`), and `company_tiers` (`1`, `2`, `3`).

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
| `GET` | `/filters` | Live filter facets + `role_categories` (11 categories / 39 sub-roles), `role_presets`, and `filter_options` (`date_ranges`, `experience_levels`, `work_modes`, `job_types`, `company_tiers`) |
| `GET` | `/geo` | Header + cached IP geolocation helper for auto-location defaults |
| `GET` | `/companies` | FTS5 BM25 search across cataloged employers |
| `GET` | `/companies/{target}/jobs` | Live job extraction for a specific company (persisted to `jobs.db`) |
| `GET` | `/search` | Instant FTS5/smart/Boolean search (`role_category`, `role_preset`, `title_only`, `q`, `format=rss`, `include_snippets`, `enrich`, `include_remote`, `max_age_days`, `offset`) or `live=true` |
| `POST` | `/search/nl` | Natural-language prompt to structured `JobFilter` search |
| `GET` | `/jobs/{job_id}/details` | Lazily fetch & cache full description + enriched fields on demand |
| `POST` | `/match` | Score and rank live jobs against `resume_text` / `skills` / `yoe` |
| `GET` | `/pulse` | Company hiring velocity (recently opened vs closed roles) |
| `POST`/`GET`/`DELETE` | `/watches` | Saved-search webhook alerts evaluated automatically on syncs |
| `POST` | `/sync` | Single-flight background incremental sync across matching companies |
| `GET` | `/export` / `/export/jobs` | Export cataloged companies or live synced jobs as `json` or `csv` |

Example requests:

```bash
# Filter by role category / sub-role (title-only by default, returns 400 on unknown slugs)
curl "http://localhost:8000/search?role_category=technical_support_it_ops&location=banglore&include_remote=true&work_mode=remote,hybrid&job_type=fulltime,contract&experience_level=0-1&tier=1,2&posted_within_days=30&limit=10"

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
| `JOBSCRAP_API_KEY` | `None` | Optional `X-API-Key` protection for `POST /sync`, `/watches` writes, and `live=true` (`/search`, `/search/nl`) |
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
