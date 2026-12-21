---
name: jobscrap
description: Integrate, configure, and query JobScrap — an autonomous direct-to-company ATS job scraper with 74,466+ tiered employers across 24 engines, SQLite FTS5 search, role presets, Boolean/NL queries, resume matching, RSS feeds, and webhook watches. Use when the user pastes the JobScrap repository link or asks to add job scraping, job search filters, or direct career-portal listings to their app.
---

# JobScrap Integration Skill

Use this skill whenever integrating **JobScrap** into a user's backend or frontend application. JobScrap fetches active jobs directly from official employer ATS APIs (Greenhouse, Ashby, Lever, SmartRecruiters, Workday CX, Workable, BambooHR, Rippling, Dover, Darwinbox, Zoho Recruit, and `schema.org/JobPosting` custom portals) — no third-party job boards, no expired redirects.

## 1. Choose the Integration Mode

Pick the simplest option that fits the user's stack:

1. **Copy into an existing Python backend (zero extra server)**:
   - Copy the `jobscrap/` directory (and optionally `api.py` and `utils.py`) into the user's backend.
   - Install dependencies: `pip install curl_cffi fastapi uvicorn pydantic` (or `pip install -e .` from the repo root).
   - Import directly: `from jobscrap import JobScraper, JobFilter, JobStore, CompanyCatalog`.
2. **Install via pip (recommended for Python repos)**:
   ```bash
   pip install "git+https://github.com/bytebldr/jobscrap.git"
   ```
3. **Run as a standalone self-hosted backend (best for Next.js / React / Node / mobile apps)**:
   - One-command setup: `bash install.sh` (macOS/Linux) or `.\install.ps1` (Windows PowerShell). This creates `.venv`, installs `.[api]`, copies `.env.example` → `.env`, and verifies the catalog.
   - Start the full backend: `jobscrap serve --host 127.0.0.1 --port 8000` (add `--sync-tier 1` on first run to populate `jobs.db`, or `--db ./path/to/jobs.db`).
   - Or install via pip directly: `pip install "jobscrap[api] @ git+https://github.com/bytebldr/jobscrap.git"` then run `jobscrap serve`.
   - Set `JOBSCRAP_API_KEY` in production to protect write/live endpoints (`POST /sync`, `POST /watches`, `DELETE /watches/{id}`, `GET /search?live=true`, `POST /search/nl` with `live=true`). Send it as the `X-API-Key` header.
   - Set `JOBSCRAP_CORS_ORIGINS` (comma-separated origins) to match the frontend URL.
4. **Use as an MCP server (for AI assistants)**:
   ```bash
   python -m jobscrap.mcp_server
   ```

## 2. Core Data Flow (Important!)

- **Synced DB search (default, `<10ms`)**: Queries `jobs.db` via SQLite FTS5 BM25. Always use this for UI search/filter requests.
- **Live probe (`live=true`, slower)**: Fetches directly from employer ATS APIs (capped by `max_companies`). Use it to populate `jobs.db`, run scheduled background syncs, or refresh a specific company.
- **First-time setup**: Populate `jobs.db` once with a tier sweep before expecting results in the UI:
  ```bash
  curl -X POST http://localhost:8000/sync \
    -H "Content-Type: application/json" \
    -H "X-API-Key: $JOBSCRAP_API_KEY" \
    -d '{"tier": 1}'
  ```
  Or in Python:
  ```python
  from jobscrap import JobScraper, JobFilter
  scraper = JobScraper()
  res = scraper.sync_jobs(job_filter=JobFilter(tier=1), persist=True)
  print(res.companies_scanned, res.total_matched, res.snapshot_status)
  ```
- **Retention**: The database contains only the latest successfully completed job scan, not job history. Successful scans replace all prior job rows atomically. Partial, targetless, suspiciously empty, or failed-to-persist scans preserve the previous snapshot. Company catalog, watches, and minimal sync/cache metadata are retained. Background periodic Tier 1 scans are enabled by default in `jobscrap serve` (disable with `--no-auto-sync`).
- **Try it offline**: `jobscrap demo` starts the API with temporary sample data. `jobscrap sources` or `GET /sources/health` reports measured source health and snapshot completeness; it does not guarantee every ATS is currently available.

## 3. REST API Endpoints

| Method | Path | Purpose | Auth |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Health check, version, catalog size, DB job counts | Public |
| `GET` | `/sources/health` | Measured ATS health and latest snapshot completeness | Public |
| `GET` | `/stats` | Catalog breakdown by ATS engine, industry, and tier | Public |
| `GET` | `/filters` | **Live UI facets**: `role_categories` (11 categories + 39 sub-roles), `role_presets`, `filter_options` (`date_ranges`, `experience_levels`, `work_modes`, `job_types`, `company_tiers`), `canonical_industries`, `catalog_ats_engines`, `catalog_tiers`, `portal_types`, top `locations` | Public |
| `GET` | `/geo` | Detect user location (CDN/proxy headers or cached IP lookup) | Public |
| `GET` | `/companies` | Search catalog (`query`, `industry`, `tier`, `ats_type`, `portal_type`, `limit`) | Public |
| `GET` | `/companies/{target}/jobs` | Live jobs for one company name, domain, or direct ATS URL | Public |
| `GET` | `/search` | Main filtered job search (JSON or `format=rss`) | Public (DB) / `X-API-Key` (`live=true`) |
| `POST` | `/search/nl` | Plain-English prompt → structured `JobFilter` search | Public (DB) / `X-API-Key` (`live=true`) |
| `GET` | `/jobs/{job_id}/details` | Lazily backfill full job description if missing | Public |
| `POST` | `/match` | Score & rank live jobs against `resume_text`, `skills`, `yoe`, `location` | Public |
| `GET` | `/pulse` | Recent hiring activity summary | Public |
| `GET` | `/export/jobs` | Export filtered jobs as CSV or JSON | Public |
| `POST` | `/sync` | Trigger background ATS sync (single-flight locked) | `X-API-Key` |
| `GET` / `POST` / `DELETE` | `/watches` | Saved-search webhook alerts (Discord/Slack compatible) | `X-API-Key` on write/delete |

## 4. All Search Filters (`GET /search` & `JobFilter`)

Always drive frontend dropdowns from `GET /filters` instead of hardcoding options.

### Role, Query & Keyword Filters
| API Query Param | Python `JobFilter` Field | Notes |
| :--- | :--- | :--- |
| `role_category` | `role_category` | Comma-separated parent category slugs ("Select All" for a category). Auto-sets `title_only=true`. Categories: `technical_support_it_ops`, `software_engineering_web`, `cloud_devops_infra`, `mobile_engineering`, `ai_data_analytics`, `cybersecurity_qa`, `customer_support_bpo`, `sales_business_dev`, `marketing_seo_content`, `product_design_pm`, `hr_operations_finance`. |
| `role_preset` | `role_preset` | Comma-separated sub-role slugs, shorthand aliases, or exact display labels (fetch the full tree from `GET /filters` → `role_categories`). Auto-sets `title_only=true` unless overridden. |
| `title_only` | `title_only` | Boolean. When `true`, matches query/keywords strictly against the job `title` column (avoids matching unrelated roles that mention the term in the description). |
| `query` / `q` | `raw_query` or `keywords` | Supports Boolean syntax (`("python" OR "go") AND backend -intern`), comma/slash OR (`tech support, it support`), or natural language when `smart=true`. |
| `exclude` | `exclude_keywords` | Comma-separated title words to exclude (e.g. `intern,manager,principal`). |
| `skills` | `skills` | Comma-separated required skills (e.g. `Python,FastAPI,PostgreSQL`). |
| `department` | `department` | Comma-separated department/function filter (e.g. `Engineering,Support`). |

### Location, Company & Portal Filters
| API Query Param | Python `JobFilter` Field | Notes |
| :--- | :--- | :--- |
| `location` | `locations` | Handles Indian city aliases and typos automatically (e.g. `banglore` → `Bengaluru`/`Bangalore`, `gurgaon` → `Gurugram`, `bombay` → `Mumbai`). |
| `include_remote` | `include_remote` | Boolean. When `true` with `location`, returns local **OR** Remote roles. |
| `country` | `country` | Country substring filter (e.g. `India`, `United States`). |
| `remote` | `is_remote` | Strict boolean remote flag. |
| `work_mode` | `work_mode` | Comma-separated: `remote`, `hybrid`, `onsite` (UI sentinel `all` is ignored). |
| `company` | `companies` | Comma-separated company names/IDs. |
| `exclude_companies` | `exclude_companies` | Comma-separated company blocklist. |
| `industry` | `industry` | Canonical industry bucket (from `GET /filters`) or substring. |
| `tier` | `tier` | `1` (637 global MNCs/unicorns), `2` (1,392 growth/GCCs), `3` (1,788 startups/regional), or multi-tier `1,2`. |
| `ats_type` | `ats_type` | Comma-separated engine(s): `greenhouse`, `ashby`, `lever`, `smartrecruiters`, `workday`, `workable`, `bamboohr`, `rippling`, `dover`, `darwinbox`, `zohorecruit`, `custom`. |
| `portal_type` | `portal_type` | `ats` (structured ATS APIs) or `custom` (`schema.org/JobPosting` career pages). |

### Experience, Salary, Freshness & Output Controls
| API Query Param | Python `JobFilter` Field | Notes |
| :--- | :--- | :--- |
| `job_type` | `job_type` | Comma-separated: `fulltime`, `internship`, `contract`. |
| `experience_level` | `experience_level` | Comma-separated: `fresher` (accepts `0-1`, `entry`, `junior`), `mid`, `senior`, `lead`. |
| `min_yoe` / `max_yoe` | `min_yoe` / `max_yoe` | Numeric years-of-experience bounds (jobs with unknown YoE remain included). |
| `visa_sponsored` | `visa_sponsored` | Boolean filter. |
| `min_salary_inr` | `min_salary_inr` | Minimum annual salary in INR. |
| `min_salary_lpa` | — (API converts to INR) | Minimum annual salary in LPA (e.g. `12` → `1200000` INR). |
| `posted_after` | `posted_after` | ISO timestamp or relative shorthand (`24h`, `7d`). |
| `posted_within_hours` | `posted_within_hours` | Only jobs posted within the last N hours. |
| `posted_within_days` | `posted_within_days` | Only jobs posted within the last N days. |
| `max_age_days` | `max_age_days` | Hide stale/ghost postings older than N days. |
| `sort_by` | — (`store.query_jobs` param) | `relevance`, `recent`, or `salary_desc`. Live mode sorts by `posted_date` descending by default. |
| `collapse_duplicates` | — | Boolean. Deduplicates identical postings across mirrors. |
| `include_snippets` | — | Boolean. Adds FTS5 `snippet` HTML highlights when searching. |
| `enrich` | — | Boolean. Lazily fetches missing full descriptions for top 5 results. |
| `format` | — | `json` (default) or `rss`. |
| `live` | — | Boolean (`false` default). Requires `X-API-Key` when `true`. |
| `max_companies` | `max_companies` | Caps companies probed in live mode (`1–500`). |
| `limit` / `offset` | — | Pagination (`limit`: `1–100`). |

## 5. Ready-to-Use Examples

### Python SDK (clean title-only preset search)
```python
from jobscrap import JobFilter, JobStore

store = JobStore()
jobs = store.query_jobs(
    JobFilter(
        role_preset="tech_support",
        title_only=True,
        locations=["banglore"],
        include_remote=True,
        experience_level="0-1",
        posted_within_hours=24,
    ),
    sort_by="recent",
    limit=25,
)
```

### REST API
```bash
# Tech support roles in Bengaluru (or Remote), entry-level, last 7 days
curl "http://localhost:8000/search?role_preset=tech_support&location=banglore&include_remote=true&experience_level=0-1&posted_within_days=7&limit=25"

# Custom Boolean title-only search excluding senior/manager roles
curl "http://localhost:8000/search?query=(%22python%22+OR+%22go%22)+AND+backend+-intern+-manager&title_only=true&work_mode=remote,hybrid&min_salary_lpa=15"

# Natural-language search
curl -X POST http://localhost:8000/search/nl \
  -H "Content-Type: application/json" \
  -d '{"prompt": "remote backend python roles in fintech 0-2 yoe paying >15 LPA", "live": false, "limit": 20}'
```

## 6. Checklist When Modifying a User's Application

1. Inspect the user's existing job-search backend routes and frontend filter state before editing.
2. Fetch `GET /filters` on app load (or cache it) to populate dropdowns (`role_presets`, `industries`, `ats_engines`, `tiers`, `work_modes`, `experience_levels`, `job_types`).
3. Map UI filter controls to `GET /search` query parameters (treat `"all"` / empty values as omitted, and pass `role_preset` or `title_only=true` for cleaner role matching).
4. Render each job using `title`, `company`, `location`, `work_mode`, `experience_level`, `min_yoe`/`max_yoe`, `posted_date`, `hiring_likelihood_score`, `ghost_risk`, `source`, and direct `url` (`target="_blank" rel="noopener noreferrer"`).
5. Never expose `JOBSCRAP_API_KEY` in frontend code; call protected endpoints (`/sync`, `/watches`, `live=true`) only from the user's server backend.
6. Verify with a real call to `GET /health`, `GET /filters`, and one `GET /search` query matching the user's target role and location.
