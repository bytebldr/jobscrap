# Contributing to JobScrap

Thank you for your interest in contributing to **JobScrap**. This guide explains how to fork the repository, set up a local development environment, add new ATS engines or companies, and submit clean pull requests.

---

## 1. Fork and Local Setup

1. Fork the repository on GitHub and clone your fork:

```bash
git clone https://github.com/<your-username>/jobscrap.git
cd jobscrap
```

2. Create a virtual environment and install the package in editable mode:

```bash
python -m venv .venv
# Linux / macOS
source .venv/bin/activate
# Windows (PowerShell)
.venv\Scripts\Activate.ps1

pip install -e ".[api]"
```

3. Verify your setup by running the test suite:

```bash
python -m unittest discover tests
```

---

## 2. Project Structure

```
jobscrap/
  core/
    config.py       # JobScrapConfig dataclass (timeouts, retries, proxy, rate limits)
    exceptions.py   # Typed exceptions (NetworkError, RateLimitError, etc.)
    models.py       # CompanyProfile, JobListing, JobFilter, SyncResult, SalaryRange
    session.py      # Pooled HttpSession with TLS impersonation & SSRF protection
  engines/
    base.py         # BaseCareerEngine abstract interface
    greenhouse.py   # Greenhouse Board JSON engine
    lever.py        # Lever Postings v0 engine
    ashby.py        # Ashby GraphQL engine
    smartrecruiters.py  # SmartRecruiters paginated v1 engine
    workday.py      # Workday CX paginated REST engine
  discovery/
    detector.py     # HTML/URL ATS signature classifier
    resolver.py     # Autonomous domain-to-ATS resolver
  catalog/
    registry.py     # CompanyCatalog + SQLite FTS5 BM25 search
    data/           # Modular sector JSON registries
  storage/
    store.py        # JobStore SQLite WAL incremental sync & query engine
  pipeline/
    dedup.py        # Jaccard similarity job deduplication
    salary.py       # Salary band parser
  cli/
    main.py         # `jobscrap` CLI entrypoint
  scraper.py        # High-level JobScraper facade
api.py              # Optional FastAPI server
tests/              # Unit, scale, and integration tests
```

---

## 3. Common Contribution Workflows

### Adding a New ATS Engine

1. Create a new module in `jobscrap/engines/<engine_name>.py` subclassing `BaseCareerEngine`.
2. Implement both `fetch_jobs(self, company: CompanyProfile) -> List[JobListing]` and `fetch_jobs_async(self, company: CompanyProfile) -> List[JobListing]`.
3. Route all HTTP calls through `self.session` (`get_sync`/`get_async`/`post_sync`/`post_async`) so SSRF checks, retries, rate limiting, and proxy configuration apply automatically.
4. Register the engine in `jobscrap/engines/__init__.py` (`ENGINES` dict) and `JobScrapConfig.enabled_engines` in `jobscrap/core/config.py`.
5. Add ATS HTML/URL detection patterns in `jobscrap/discovery/detector.py`.
6. Add unit tests covering parsing and pagination under `tests/`.

### Adding Companies to the Directory

1. Add verified entries conforming to `CompanyProfile` into the appropriate sector JSON under `jobscrap/catalog/data/`.
2. Recompile and deduplicate the master catalog and FTS5 index:

```bash
python scripts/compile_catalog.py
```

3. Run the catalog integrity and scale audit:

```bash
python -m unittest tests/test_catalog_scale.py
```

---

## 4. Engineering Standards & Pull Request Checklist

Before opening a pull request, ensure:

- **No Secrets**: Never commit API keys, proxy credentials, tokens, or sensitive test fixtures.
- **Security**: All outbound HTTP requests must use `HttpSession` (SSRF-guarded); all SQLite queries must use parameterized `?` or `:key` bindings.
- **Minimal, Focused Diffs**: Keep changes scoped to the issue or feature; avoid unrelated formatting churn.
- **Tests Pass**: `python -m unittest discover tests` passes with zero failures or skipped assertions.
- **Clear Commit Messages**: Use conventional prefixes (`feat:`, `fix:`, `refactor:`, `docs:`, `test:`).
