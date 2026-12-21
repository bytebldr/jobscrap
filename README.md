# JobScrap

**Self-hosted direct-to-company ATS job scraper (`v0.5.0-alpha`, MIT, Python 3.10+).**

Fetches active jobs directly from official employer career portals across **24 ATS engines** and **74,466+ pre-indexed companies** (`ats_companies.json` + `custom_portals.json` + SQLite FTS5 `companies.db`). Every result links directly to the employer's official apply page.

```
24 ATS Engines (Greenhouse, Ashby, Lever, SmartRecruiters, Workday CX, Workable,
BambooHR, Rippling, Dover, Darwinbox, Zoho Recruit, Personio, Recruitee, Breezy,
Teamtailor, Paylocity, Paycom, UKG, Dayforce, iCIMS, Oracle Cloud, Taleo,
SuccessFactors, Custom JSON-LD)
        │
        ▼
HttpSession (TLS impersonation, rate limiting, 304/ETag, SSRF defense)
+ Streaming Async Sync (asyncio.as_completed) & Payload-Hash Dedup
        │
        ▼
74,466+ Tiered Employers  ──►  jobs.db (SQLite FTS5 BM25)
        │
        ▼
11 Role Categories / 39 Sub-Roles  •  title_only  •  Boolean & NL Search
Resume /match  •  Ghost-Risk Score  •  RSS & /watches  •  FastAPI & MCP
```

## Quick Start (Self-Hosted Backend)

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

Add `--sync-tier 1` on first run to populate `jobs.db`, or `--db ./custom_jobs.db` to choose a custom SQLite path.

**Install via pip into another Python project:**
```bash
pip install "jobscrap[api] @ git+https://github.com/bytebldr/jobscrap.git"
jobscrap serve --port 8000
```

## Python Usage

```python
from jobscrap import JobFilter, JobScraper, JobStore

# Instant SQLite FTS5 search with role category & title-only matching
store = JobStore()
jobs = store.query_jobs(
    JobFilter(
        role_category="technical_support_it_ops",
        title_only=True,
        locations=["banglore"],
        include_remote=True,
        experience_level="0-1",
        posted_within_days=7,
    ),
    sort_by="recent",
    limit=25,
)

# Scan a tier and atomically replace the latest job snapshot
res = JobScraper(store=store).sync_jobs(job_filter=JobFilter(tier=1), persist=True)
print(res.companies_scanned, res.total_matched, res.snapshot_status)
```

The SQLite job store retains the complete listing payload, including ATS-specific metadata and native salary currency/text. Schema migrations preserve existing data; a successful scan then replaces the job rows with its latest snapshot.

## CLI

```bash
jobscrap serve --port 8000                         # Start local REST API (Tier 1 auto-sync ON)
jobscrap company "Razorpay" --json                 # Fetch one company live
jobscrap search "Backend,Python" -l "Bengaluru"    # Live multi-company search
jobscrap sync --tier 1,2                           # Replace the latest snapshot (multi-tier OK)
jobscrap backfill --limit 200                      # Backfill missing job descriptions
jobscrap doctor                                    # Check deps, completeness & security env vars
jobscrap catalog --stats                           # Employer directory breakdown
jobscrap resolve "cred.club"                       # Auto-detect ATS engine
jobscrap sources                                   # Measured ATS health and snapshot completeness
jobscrap demo                                      # Offline demo with sample jobs
```

## REST API

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/health`, `/stats`, `/geo`, `/pulse`, `/sources/health` | Status, catalog breakdown, geolocation, latest snapshot, measured source health |
| `GET` | `/filters` | Live facets, **11 role categories / 39 sub-roles**, and dropdown `filter_options` |
| `GET` | `/companies`, `/companies/{target}/jobs` | FTS5 catalog search & live single-company fetch |
| `GET` | `/search` | FTS5 / Boolean / smart search (`role_category`, `role_preset`, `title_only`, `location`, `include_remote`, `work_mode`, `job_type`, `experience_level`, `tier`, `min_salary_lpa`, `posted_within_days`, `format=rss`, `live=true`) |
| `POST` | `/search/nl`, `/match` | Natural-language search & resume/skill scoring |
| `GET` | `/jobs/{job_id}/details`, `/export/jobs` | Lazy description backfill & JSON/CSV export |
| `POST` | `/sync`, `/watches` | Background sync & webhook alerts (`X-API-Key` when `JOBSCRAP_API_KEY` is set) |

### Latest-scan storage

The local database keeps only the **latest successfully completed job scan**; it does not retain historical job snapshots or closed listings. A complete scan replaces the previous job snapshot in one transaction. If a scan has target failures, no targets, a suspicious empty result, or a storage error, the previous snapshot is preserved. Company catalog data, watch configuration, and minimal sync/cache metadata remain stored. Periodic background Tier 1 scans are **enabled by default** in `jobscrap serve` (every 6 hours); disable with `--no-auto-sync`.

### Try without network access

```bash
jobscrap demo
```

The offline demo launches the API with temporary sample data and does not change the configured jobs database. For container deployment, run `docker compose up --build`; the API is bound to localhost by default and stores persistent data in the `jobscrap-data` volume.

```bash
curl "http://localhost:8000/search?role_category=technical_support_it_ops&location=banglore&include_remote=true&experience_level=0-1&posted_within_days=30&limit=10"
```

## Key Env Vars

Copy [`.env.example`](.env.example) to `.env`: `JOBSCRAP_DB_PATH` (`./jobs.db`), `JOBSCRAP_API_KEY` (protects `/sync`, `/watches`, `/companies/{target}/jobs`, and `live=true`), `JOBSCRAP_CORS_ORIGINS` (`*`), `JOBSCRAP_RATE_LIMIT_PER_MIN` (`120` reads / `30` writes), `JOBSCRAP_EXPOSE_WEBHOOKS` (`false`), `JOBSCRAP_PROXY_POOL`, `GEMINI_API_KEY`.

## AI Coding Agent Integration

Point any AI coding agent at this repo — it reads [`AGENTS.md`](AGENTS.md) and [`skills/jobscrap/SKILL.md`](skills/jobscrap/SKILL.md) for every endpoint, filter option, role preset, and integration checklist. Built-in MCP server: `python -m jobscrap.mcp_server`.

## Tests & Catalog Refresh

```bash
python -m unittest discover -s tests   # Full test suite (63 tests)
python scripts/import_open_ats.py      # Re-import open ATS boards & rebuild companies.db
```

## Use with JobFinder (Full Web App)

Pair **JobScrap** with **[JobFinder](https://github.com/bytebldr/jobfinder)** — the official companion job-discovery web application built to run on top of this scraper backend. You can run both locally on your own machine or self-host them together as your own job platform:

1. Start the **JobScrap** backend locally (`jobscrap serve --host 127.0.0.1 --port 8000` or `docker compose up --build`).
2. Clone and connect **[github.com/bytebldr/jobfinder](https://github.com/bytebldr/jobfinder)** to `http://127.0.0.1:8000` to browse, filter, and apply directly to employer career portals with all 11 role categories, 39 sub-roles, tiers, experience, work mode, and freshness filters.

## Links & License

- Web App & UI: [JobFinder](https://github.com/bytebldr/jobfinder)
- Docs: [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [LICENSE](LICENSE) (MIT)
