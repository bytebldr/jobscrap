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

# Incremental live sync (tracks new vs closed openings)
res = JobScraper(store=store).sync_jobs(job_filter=JobFilter(tier=1), persist=True)
print(res.companies_scanned, len(res.new_jobs), res.closed_count)
```

## CLI

```bash
jobscrap serve --port 8000                         # Start local REST API
jobscrap company "Razorpay" --json                 # Fetch one company live
jobscrap search "Backend,Python" -l "Bengaluru"    # Live multi-company search
jobscrap sync --tier 1 --only-new --watch 30       # Periodic incremental sync
jobscrap catalog --stats                           # Employer directory breakdown
jobscrap resolve "cred.club"                       # Auto-detect ATS engine
```

## REST API

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/health`, `/stats`, `/geo`, `/pulse` | Status, catalog breakdown, geolocation, hiring velocity |
| `GET` | `/filters` | Live facets, **11 role categories / 39 sub-roles**, and dropdown `filter_options` |
| `GET` | `/companies`, `/companies/{target}/jobs` | FTS5 catalog search & live single-company fetch |
| `GET` | `/search` | FTS5 / Boolean / smart search (`role_category`, `role_preset`, `title_only`, `location`, `include_remote`, `work_mode`, `job_type`, `experience_level`, `tier`, `min_salary_lpa`, `posted_within_days`, `format=rss`, `live=true`) |
| `POST` | `/search/nl`, `/match` | Natural-language search & resume/skill scoring |
| `GET` | `/jobs/{job_id}/details`, `/export/jobs` | Lazy description backfill & JSON/CSV export |
| `POST` | `/sync`, `/watches` | Background sync & webhook alerts (`X-API-Key` when `JOBSCRAP_API_KEY` is set) |

```bash
curl "http://localhost:8000/search?role_category=technical_support_it_ops&location=banglore&include_remote=true&experience_level=0-1&posted_within_days=30&limit=10"
```

## Key Env Vars

Copy [`.env.example`](.env.example) to `.env`: `JOBSCRAP_DB_PATH` (`./jobs.db`), `JOBSCRAP_API_KEY` (protects `/sync`, `/watches` writes, and `live=true`), `JOBSCRAP_CORS_ORIGINS` (`*`), `JOBSCRAP_PROXY_POOL`, `GEMINI_API_KEY`.

## AI Coding Agent Integration

Point any AI coding agent at this repo — it reads [`AGENTS.md`](AGENTS.md) and [`skills/jobscrap/SKILL.md`](skills/jobscrap/SKILL.md) for every endpoint, filter option, role preset, and integration checklist. Built-in MCP server: `python -m jobscrap.mcp_server`.

## Tests & Catalog Refresh

```bash
python -m unittest discover -s tests   # Full test suite (51 tests)
python scripts/import_open_ats.py      # Re-import open ATS boards & rebuild companies.db
```

## Links & License

- Companion UI: [JobFinder](https://github.com/bytebldr/jobfinder)
- Docs: [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [LICENSE](LICENSE) (MIT)
