# AGENTS.md — JobScrap

If you are an AI coding agent pointed at this repository to integrate or customize JobScrap for a user's application, **read [`skills/jobscrap/SKILL.md`](skills/jobscrap/SKILL.md) first**. It documents every endpoint, `JobFilter` field, `role_preset`, `title_only` matching, copy-in setup, and a step-by-step integration checklist.

## Quick Repo Map
- `jobscrap/` — Standalone Python library (copy this folder or `pip install -e .`).
  - `jobscrap/core/models.py` — `JobListing`, `CompanyProfile`, `JobFilter`, `ROLE_PRESETS`, `SyncResult`.
  - `jobscrap/storage/store.py` — SQLite FTS5 store (`jobs.db`), `company_sync_state`, `facets()`, `query_jobs()`.
  - `jobscrap/scraper.py` — `JobScraper` orchestrator (parallel async streaming sync via `asyncio.as_completed`).
  - `jobscrap/engines/` — 12 direct ATS & JSON-LD engines.
  - `jobscrap/catalog/` — Split catalog (`ats_companies.json`, `custom_portals.json`, `companies.db` FTS5).
  - `jobscrap/pipeline/` — Enrichment, deduplication, and SSRF-safe webhook alerts (`webhook.py`).
  - `jobscrap/mcp_server.py` — Stdio MCP server (`python -m jobscrap.mcp_server`).
- `api.py` — Drop-in FastAPI REST server (`uvicorn api:app --port 8000`).
- `tests/` — Run `python -m unittest discover -s tests`.
