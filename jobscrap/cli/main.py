"""JobScrap Modern Command-Line Interface."""

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from jobscrap import CompanyCatalog, CompanyResolver, JobFilter, JobScraper
from jobscrap.core.models import split_query_terms


def _build_filter(args) -> JobFilter:
    q_raw = getattr(args, "query", None)
    is_bool = bool(q_raw and any(op in q_raw for op in (" OR ", " AND ", " NOT ", '"', "(", " -")))
    keywords = None if is_bool else split_query_terms(q_raw)
    exclude = split_query_terms(getattr(args, "exclude", None))
    locations = split_query_terms(getattr(args, "location", None))
    companies = [c.strip() for c in args.company.split(",") if c.strip()] if getattr(args, "company", None) else None
    exclude_companies = [c.strip() for c in args.exclude_company.split(",") if c.strip()] if getattr(args, "exclude_company", None) else None

    return JobFilter(
        companies=companies,
        exclude_companies=exclude_companies,
        industry=getattr(args, "industry", None),
        tier=getattr(args, "tier", None),
        ats_type=getattr(args, "ats", None),
        raw_query=q_raw if is_bool else None,
        keywords=keywords,
        exclude_keywords=exclude,
        skills=split_query_terms(getattr(args, "skills", None)),
        locations=locations,
        country=getattr(args, "country", None),
        is_remote=True if getattr(args, "remote", False) else None,
        work_mode=getattr(args, "work_mode", None),
        job_type=getattr(args, "job_type", None),
        experience_level=getattr(args, "experience_level", None),
        min_yoe=getattr(args, "min_yoe", None),
        max_yoe=getattr(args, "max_yoe", None),
        min_salary_inr=int(args.min_salary_lpa * 100000) if getattr(args, "min_salary_lpa", None) is not None else None,
        posted_within_hours=getattr(args, "hours", None),
        only_new=getattr(args, "only_new", False),
    )


def _add_filter_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--query", "-q", help="Comma-separated role keywords (e.g. 'Backend,Python')")
    parser.add_argument("--exclude", "-x", help="Comma-separated title keywords to exclude (e.g. 'Intern,Manager')")
    parser.add_argument("--location", "-l", help="Comma-separated locations (e.g. 'Bengaluru,Remote')")
    parser.add_argument("--company", "-c", help="Comma-separated company names/domains to scope sync")
    parser.add_argument("--industry", help="Filter companies by industry substring (e.g. 'FinTech')")
    parser.add_argument("--tier", type=str, help="Filter companies by tier: '1', '2', '3', or comma-separated '1,2'")
    parser.add_argument("--ats", help="Filter companies by ATS engine (greenhouse, lever, ashby, smartrecruiters, workday)")
    parser.add_argument("--remote", action="store_true", help="Only remote openings")
    parser.add_argument("--work-mode", choices=["remote", "hybrid", "onsite"], help="Filter by work mode")
    parser.add_argument("--job-type", choices=["fulltime", "internship", "contract"], help="Filter by job type")
    parser.add_argument("--exp", "--experience-level", dest="experience_level", help="Experience level (e.g. '0-1', 'fresher', 'mid', 'senior', 'lead')")
    parser.add_argument("--min-salary-lpa", type=float, help="Minimum annual salary in LPA")
    parser.add_argument("--skills", help="Comma-separated required skills (e.g. 'Python,FastAPI')")
    parser.add_argument("--country", help="Filter by country (e.g. 'India')")
    parser.add_argument("--exclude-company", help="Comma-separated companies to exclude")
    parser.add_argument("--min-yoe", type=int, help="Minimum years of experience")
    parser.add_argument("--max-yoe", type=int, help="Maximum years of experience")
    parser.add_argument("--hours", type=int, help="Only jobs posted within last N hours (e.g. 24)")
    parser.add_argument("--limit", "-n", type=int, default=25, help="Maximum results to return")
    parser.add_argument("--json", action="store_true", help="Output raw JSON")


def _configure_console_streams() -> None:
    """Avoid UnicodeEncodeError for emoji/rupee output on legacy Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main():
    _configure_console_streams()
    parser = argparse.ArgumentParser(
        prog="jobscrap",
        description="JobScrap v0.5 — Autonomous Direct Company Career & ATS Job Scraper",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # Command: company
    cmd_company = subparsers.add_parser("company", help="Fetch all active jobs directly from a company career portal")
    cmd_company.add_argument("name", help="Company name, domain, or token (e.g. 'Razorpay', 'Swiggy', 'zepto.com')")
    cmd_company.add_argument("--json", action="store_true", help="Output raw JSON array")

    # Command: search
    cmd_search = subparsers.add_parser("search", help="Search job openings across company career portals")
    cmd_search.add_argument("query", help="Job role / keyword (e.g. 'Software Engineer', 'Backend', 'Data')")
    cmd_search.add_argument("--exclude", "-x", help="Comma-separated title keywords to exclude")
    cmd_search.add_argument("--location", "-l", help="Filter by location (e.g. 'Bengaluru', 'Remote')")
    cmd_search.add_argument("--company", "-c", help="Comma-separated company names/domains")
    cmd_search.add_argument("--industry", help="Filter companies by industry")
    cmd_search.add_argument("--tier", type=str, help="Filter companies by tier: '1', '2', '3', or comma-separated '1,2'")
    cmd_search.add_argument("--ats", help="Filter companies by ATS engine")
    cmd_search.add_argument("--remote", action="store_true", help="Only remote openings")
    cmd_search.add_argument("--work-mode", choices=["remote", "hybrid", "onsite"], help="Filter by work mode")
    cmd_search.add_argument("--job-type", choices=["fulltime", "internship", "contract"], help="Filter by job type")
    cmd_search.add_argument("--exp", "--experience-level", dest="experience_level", help="Experience level (e.g. '0-1', 'fresher', 'mid', 'senior', 'lead')")
    cmd_search.add_argument("--min-salary-lpa", type=float, help="Minimum annual salary in LPA")
    cmd_search.add_argument("--hours", type=int, help="Only jobs posted within last N hours (e.g. 24)")
    cmd_search.add_argument("--limit", "-n", type=int, default=25, help="Maximum results to return")
    cmd_search.add_argument("--json", action="store_true", help="Output raw JSON array")

    # Command: sync
    cmd_sync = subparsers.add_parser("sync", help="Scan companies and update the latest job snapshot")
    _add_filter_args(cmd_sync)
    cmd_sync.add_argument("--only-new", action="store_true", help="Show only newly discovered jobs since previous sync")
    cmd_sync.add_argument("--concurrency", type=int, default=16, help="Parallel fetch concurrency")
    cmd_sync.add_argument("--watch", type=float, default=0, help="Auto-repeat sync every N minutes (0 = run once)")
    cmd_sync.add_argument("--daemon", action="store_true", help="Run staggered Tier 1->2->3 background sync scheduler")
    cmd_sync.add_argument("--interval-hours", type=float, default=6.0, help="Daemon sync interval in hours (default: 6)")

    # Command: catalog
    cmd_catalog = subparsers.add_parser("catalog", help="List pre-indexed companies in the catalog")
    cmd_catalog.add_argument("--query", "-q", help="Filter companies by name or tag")
    cmd_catalog.add_argument("--stats", "-s", action="store_true", help="Display ATS engine statistics and breakdown")
    cmd_catalog.add_argument("--limit", "-n", type=int, default=50, help="Maximum companies to display")

    # Command: resolve
    cmd_resolve = subparsers.add_parser("resolve", help="Auto-fingerprint and resolve an unlisted company career portal")
    cmd_resolve.add_argument("domain", help="Company website or domain (e.g. 'cred.club', 'postman.com')")

    # Command: serve (self-hosted full backend)
    cmd_serve = subparsers.add_parser("serve", help="Start the self-hosted JobScrap REST API backend locally")
    cmd_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    cmd_serve.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    cmd_serve.add_argument("--reload", action="store_true", help="Enable auto-reload for development")
    cmd_serve.add_argument("--db", help="Custom SQLite path for jobs.db (sets JOBSCRAP_DB_PATH)")
    cmd_serve.add_argument("--sync-tier", type=int, choices=[1, 2, 3], help="Run an initial sync for this tier before serving")
    cmd_serve.add_argument("--no-auto-sync", action="store_true", help="Disable built-in background Tier 1 auto-sync")
    cmd_serve.add_argument("--auto-sync-interval-hours", type=float, default=6.0, help="Background auto-sync interval in hours (default: 6)")

    # Command: sources
    cmd_sources = subparsers.add_parser("sources", help="Report measured ATS source health and snapshot completeness")
    cmd_sources.add_argument("--json", action="store_true", help="Output raw JSON")

    # Command: demo
    cmd_demo = subparsers.add_parser("demo", help="Run the API locally with temporary offline sample jobs")
    cmd_demo.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    cmd_demo.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")

    # Command: doctor (diagnostics & security check)
    subparsers.add_parser("doctor", help="Check installation health, catalog sync, DB completeness, and security settings")

    # Command: backfill (lazy description enrichment for existing jobs)
    cmd_backfill = subparsers.add_parser("backfill", help="Backfill missing job descriptions for stored live jobs")
    cmd_backfill.add_argument("--limit", "-n", type=int, default=200, help="Maximum missing-description jobs to backfill")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(0)

    if args.command == "doctor":
        from jobscrap.storage.store import JobStore

        print("JobScrap Doctor Report")
        print("=" * 48)
        print(f"Python:   {sys.version.split()[0]}")
        for pkg in ("curl_cffi", "pydantic", "fastapi", "uvicorn"):
            try:
                __import__(pkg)
                print(f"Dep {pkg:10s}: OK")
            except ImportError:
                print(f"Dep {pkg:10s}: MISSING")
        cat = CompanyCatalog()
        st = JobStore()
        stats = st.stats()
        print(f"Catalog:  {len(cat):,} companies")
        print(f"Jobs DB:  {stats['live_jobs']:,} live / {stats['total_jobs']:,} total ({stats['closed_jobs']:,} closed)")
        with st._connect() as conn:
            live = max(stats["live_jobs"], 1)
            for label, cond in (
                ("Missing posted_date", "posted_date IS NULL OR posted_date = ''"),
                ("Missing description", "description IS NULL OR description = ''"),
                ("Missing YoE", "min_yoe IS NULL AND max_yoe IS NULL"),
                ("Missing salary", "min_salary_inr IS NULL AND max_salary_inr IS NULL"),
            ):
                cnt = conn.execute(f"SELECT COUNT(*) AS c FROM jobs WHERE status='live' AND ({cond})").fetchone()["c"]
                print(f"  {label:20s}: {cnt:,} ({cnt * 100 / live:.1f}%)")
        if not os.getenv("JOBSCRAP_API_KEY"):
            print("Security WARNING: JOBSCRAP_API_KEY is unset (fine for 127.0.0.1, required for public hosting).")
        else:
            print("Security API Key: configured")
        cors = os.getenv("JOBSCRAP_CORS_ORIGINS", "*")
        if cors.strip() == "*":
            print("Security WARNING: JOBSCRAP_CORS_ORIGINS is '*' (restrict to your frontend URL in production).")
        return

    if args.command == "sources":
        from jobscrap.diagnostics import build_source_health
        from jobscrap.storage.store import JobStore

        report = build_source_health(CompanyCatalog(), JobStore())
        if args.json:
            print(json.dumps(report, indent=2))
            return
        print("JobScrap Source Health")
        print("=" * 72)
        print(f"Catalog companies: {report['catalog_companies']:,}")
        scan = report.get("latest_scan")
        print(f"Latest scan: {scan['status'] if scan else 'not run'}")
        print(f"{'ENGINE':18s} {'HEALTH':14s} {'CHECKED':>9s} {'FAILED':>8s} {'JOBS':>8s} {'AVG MS':>8s}")
        for engine, data in report["engines"].items():
            avg_ms = data["average_duration_ms"]
            print(
                f"{engine:18s} {data['status']:14s} "
                f"{data['checked_companies']:>4d}/{data['companies']:<4d} "
                f"{data['companies_with_failures']:>8d} {data['snapshot_jobs']:>8d} "
                f"{avg_ms if avg_ms is not None else '-':>8}"
            )
        return

    if args.command == "demo":
        try:
            import uvicorn
        except ImportError:
            print('FastAPI/Uvicorn not installed. Run: pip install "jobscrap[api]"', file=sys.stderr)
            sys.exit(1)
        from jobscrap.demo import demo_jobs
        from jobscrap.storage.store import JobStore

        with tempfile.TemporaryDirectory(prefix="jobscrap-demo-") as tmpdir:
            db_path = Path(tmpdir) / "demo.db"
            JobStore(db_path=db_path).replace_latest_scan(demo_jobs())
            os.environ["JOBSCRAP_DB_PATH"] = str(db_path)
            print(f"Starting offline demo at http://{args.host}:{args.port}")
            print("Try /docs, /sources/health, or /search?query=Python")
            uvicorn.run("api:app", host=args.host, port=args.port)
        return

    if args.command == "backfill":
        import asyncio
        from jobscrap.storage.store import JobStore

        st = JobStore()
        sc = JobScraper(store=st)
        with st._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM jobs WHERE status='live' AND (description IS NULL OR description = '') LIMIT ?",
                (args.limit,),
            ).fetchall()
        ids = [r["id"] for r in rows]
        if not ids:
            print("No live jobs missing descriptions.")
            return
        print(f"Backfilling descriptions for {len(ids)} jobs...")
        updated = asyncio.run(sc.backfill_descriptions_async(ids))
        print(f"Done. Backfilled {updated} job(s).")
        return

    if args.command == "serve":
        import threading

        if args.db:
            os.environ["JOBSCRAP_DB_PATH"] = args.db
        if args.host == "0.0.0.0" and not os.getenv("JOBSCRAP_API_KEY"):
            print(
                "WARNING: Binding to 0.0.0.0 without JOBSCRAP_API_KEY exposes write/live endpoints!",
                file=sys.stderr,
            )
        if args.sync_tier:
            print(f"Running initial Tier {args.sync_tier} sync before starting API...")
            res = JobScraper().sync_jobs(job_filter=JobFilter(tier=args.sync_tier), persist=True)
            print(f"Synced {res.companies_scanned} companies (new={len(res.new_jobs)}, failed={res.companies_failed}).")
        try:
            import uvicorn
        except ImportError:
            print(
                "FastAPI/Uvicorn not installed. Run: pip install \"jobscrap[api]\" (or pip install fastapi uvicorn)",
                file=sys.stderr,
            )
            sys.exit(1)
        if not args.no_auto_sync:
            interval_h = max(0.25, args.auto_sync_interval_hours)
            def _bg_auto_sync():
                try:
                    JobScraper().run_daemon_sync(
                        job_filter=JobFilter(tier=1),
                        interval_hours=interval_h,
                        concurrency=8,
                    )
                except Exception as exc:
                    print(f"[auto-sync] stopped: {exc}", file=sys.stderr)
            t = threading.Thread(target=_bg_auto_sync, name="jobscrap-auto-sync", daemon=True)
            t.start()
            print(f"Auto-sync enabled: Tier 1 background refresh every {interval_h}h (disable with --no-auto-sync).")
        print(f"Starting JobScrap backend at http://{args.host}:{args.port} (docs: /docs)")
        uvicorn.run("api:app", host=args.host, port=args.port, reload=args.reload)
        return

    scraper = JobScraper()

    if args.command == "company":
        try:
            jobs = scraper.get_company_jobs(args.name)
            if args.json:
                print(json.dumps([j.to_dict() for j in jobs], indent=2))
            else:
                print(f"\n🎯 Found {len(jobs)} active primary jobs for '{args.name.upper()}':\n" + "=" * 65)
                for i, j in enumerate(jobs[:20], 1):
                    print(f"[{i:02d}] {j.title}")
                    print(f"     📍 Location: {j.location} | 🏢 Dept: {j.department or 'General'}")
                    print(f"     🔗 Direct Apply: {j.url}\n")
                if len(jobs) > 20:
                    print(f"... and {len(jobs) - 20} more jobs.")
        except Exception as e:
            print(f"❌ Error fetching company jobs: {e}", file=sys.stderr)
            sys.exit(1)

    elif args.command == "search":
        try:
            flt = _build_filter(args)
            jobs = scraper.search_companies(job_filter=flt, limit=args.limit)
            if args.json:
                print(json.dumps([j.to_dict() for j in jobs], indent=2))
            else:
                print(f"\n🔍 Found {len(jobs)} live jobs across company career portals for '{args.query}':\n" + "=" * 70)
                for i, j in enumerate(jobs, 1):
                    print(f"[{i:02d}] {j.title} at {j.company}")
                    print(f"     📍 Location: {j.location}")
                    print(f"     🔗 Direct Apply: {j.url}\n")
        except Exception as e:
            print(f"❌ Error during company search: {e}", file=sys.stderr)
            sys.exit(1)

    elif args.command == "sync":
        flt = _build_filter(args)
        if getattr(args, "daemon", False):
            scraper.run_daemon_sync(
                job_filter=flt,
                interval_hours=getattr(args, "interval_hours", 6.0),
                concurrency=args.concurrency,
            )
            return
        while True:
            try:
                res = scraper.sync_jobs(
                    job_filter=flt,
                    concurrency=args.concurrency,
                    persist=True,
                    limit=args.limit,
                )
                shown = res.new_jobs if args.only_new else res.all_matched_jobs
                if args.json:
                    print(json.dumps(res.to_dict(), indent=2))
                else:
                    print(
                        f"\n🔄 Synced {res.companies_scanned} companies "
                        f"(fetched={res.total_fetched}, matched={res.total_matched}, "
                        f"new={len(res.new_jobs)}, closed={res.closed_count}, failed={res.companies_failed}):\n"
                        + "=" * 70
                    )
                    for i, j in enumerate(shown, 1):
                        tag = "🆕 " if j in res.new_jobs else ""
                        print(f"[{i:02d}] {tag}{j.title} at {j.company}")
                        print(f"     📍 Location: {j.location} | 🏢 Dept: {j.department or 'General'}")
                        print(f"     🔗 Direct Apply: {j.url}\n")
            except Exception as e:
                print(f"❌ Error during sync: {e}", file=sys.stderr)
                if args.watch <= 0:
                    sys.exit(1)

            if args.watch <= 0:
                break
            print(f"⏳ Next auto-sync in {args.watch} minute(s)... (Ctrl+C to stop)")
            try:
                time.sleep(args.watch * 60.0)
            except KeyboardInterrupt:
                print("\n🛑 Auto-sync stopped.")
                break

    elif args.command == "catalog":
        catalog = CompanyCatalog()
        if getattr(args, "stats", False):
            companies = catalog.all()
            by_ats = {}
            for c in companies:
                by_ats[c.ats_type] = by_ats.get(c.ats_type, 0) + 1
            print(f"\n📊 Company Directory Statistics ({len(companies)} total employers):")
            print("=" * 60)
            for ats, count in sorted(by_ats.items(), key=lambda x: -x[1]):
                pct = (count / len(companies)) * 100
                print(f"• {ats.capitalize():18s}: {count:5d} ({pct:5.1f}%)")
        else:
            companies = catalog.search_fts(query=args.query, limit=args.limit) if args.query else catalog.all()
            limit = getattr(args, "limit", 50)
            print(f"\n📚 Pre-Indexed Companies ({len(companies)} matching):\n" + "=" * 65)
            for c in companies[:limit]:
                print(f"• {c.name:22s} | {c.industry:30s} | ATS: {c.ats_type:15s}")
            if len(companies) > limit:
                print(f"... and {len(companies) - limit} more companies (use --limit to see more).")

    elif args.command == "resolve":
        resolver = CompanyResolver()
        try:
            profile = resolver.resolve(args.domain)
            print(f"\n✅ Resolved '{args.domain}':")
            print(f"• Name:       {profile.name}")
            print(f"• Domain:     {profile.domain}")
            print(f"• ATS Engine: {profile.ats_type}")
            print(f"• Token:      {profile.ats_identifier}")
            print(f"• Career URL: {profile.careers_url}")
        except Exception as e:
            print(f"❌ Could not resolve: {e}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
