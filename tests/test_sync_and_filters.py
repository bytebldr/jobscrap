"""Unit and integration tests for JobFilter, JobStore incremental sync, SSRF guard, and REST API."""

from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from api import app
import jobscrap
from jobscrap import CompanyProfile, JobFilter, JobListing, JobScraper, JobStore
from jobscrap.core.session import is_safe_url
from jobscrap.engines import is_supported


class TestSyncAndFilters(unittest.TestCase):
    def test_engine_support_check(self):
        self.assertTrue(is_supported("greenhouse"))
        self.assertTrue(is_supported("ashby"))
        self.assertTrue(is_supported("workday"))
        self.assertFalse(is_supported("custom"))
        self.assertFalse(is_supported("bamboohr"))

    def test_ssrf_guard(self):
        self.assertFalse(is_safe_url("http://localhost:8000/test"))
        self.assertFalse(is_safe_url("http://127.0.0.1/admin"))
        self.assertFalse(is_safe_url("http://169.254.169.254/latest/meta-data/"))
        self.assertFalse(is_safe_url("http://10.0.0.1/internal"))
        self.assertFalse(is_safe_url("file:///etc/passwd"))
        self.assertTrue(is_safe_url("https://boards-api.greenhouse.io/v1/boards/stripe/jobs"))

    def test_job_filter_matching(self):
        comp = CompanyProfile(
            id="razorpay",
            name="Razorpay",
            domain="razorpay.com",
            careers_url="https://razorpay.com/jobs",
            industry="FinTech & WealthTech",
            tier=1,
            ats_type="greenhouse",
            tags=["fintech", "payments"],
        )
        flt = JobFilter(
            industry="FinTech",
            tier=1,
            ats_type="greenhouse",
            keywords=["Backend", "Python"],
            exclude_keywords=["Intern", "Manager"],
            locations=["Bengaluru"],
            is_remote=False,
            job_type="fulltime",
            min_salary_inr=1500000,
        )
        self.assertTrue(flt.matches_company(comp))
        self.assertFalse(JobFilter(ats_type="lever").matches_company(comp))

        good_job = JobListing(
            id="j1",
            source="greenhouse",
            source_type="ats",
            company="Razorpay",
            title="Senior Backend Engineer",
            location="Bengaluru, India",
            url="https://boards.greenhouse.io/razorpay/1",
            is_remote=False,
            job_type="fulltime",
            min_salary_inr=2000000,
            posted_date="2026-11-25",
        )
        excluded_job = JobListing(
            id="j2",
            source="greenhouse",
            source_type="ats",
            company="Razorpay",
            title="Backend Engineering Manager",
            location="Bengaluru, India",
            url="https://boards.greenhouse.io/razorpay/2",
            is_remote=False,
            job_type="fulltime",
            min_salary_inr=3000000,
        )
        self.assertTrue(flt.matches_job(good_job))
        self.assertFalse(flt.matches_job(excluded_job))

    def test_job_store_incremental_sync_and_query(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test_jobs.db"
            store = JobStore(db_path=db_path)

            j1 = JobListing(
                id="gh_test_1",
                source="greenhouse",
                source_type="ats",
                company="TestCo",
                title="Python Backend Engineer",
                location="Bengaluru",
                url="https://boards.greenhouse.io/testco/1",
                is_remote=True,
            )
            j2 = JobListing(
                id="gh_test_2",
                source="greenhouse",
                source_type="ats",
                company="TestCo",
                title="Frontend Intern",
                location="Mumbai",
                url="https://boards.greenhouse.io/testco/2",
                job_type="internship",
            )

            # Sync 1: both jobs are new
            new1, closed1 = store.sync_company_jobs("testco", [j1, j2])
            self.assertEqual(len(new1), 2)
            self.assertEqual(closed1, 0)

            # Sync 2: j2 removed, j3 added -> 1 new, 1 closed
            j3 = JobListing(
                id="gh_test_3",
                source="greenhouse",
                source_type="ats",
                company="TestCo",
                title="Platform Engineer",
                location="Remote",
                url="https://boards.greenhouse.io/testco/3",
                is_remote=True,
            )
            new2, closed2 = store.sync_company_jobs("testco", [j1, j3])
            self.assertEqual([j.id for j in new2], ["gh_test_3"])
            self.assertEqual(closed2, 1)

            # Query with filter
            rows = store.query_jobs(JobFilter(keywords=["Engineer"], is_remote=True))
            self.assertEqual(len(rows), 2)

    def test_api_endpoints_fixed(self):
        client = TestClient(app)
        res_health = client.get("/health")
        self.assertEqual(res_health.status_code, 200)
        self.assertEqual(res_health.json()["status"], "ok")

        # Previously crashed with TypeError: limit unexpected keyword argument
        res_comp = client.get("/companies?query=fintech&limit=5")
        self.assertEqual(res_comp.status_code, 200)
        self.assertLessEqual(res_comp.json()["count"], 5)

        # Instant synced_db mode
        res_search = client.get("/search?query=engineer&limit=5")
        self.assertEqual(res_search.status_code, 200)
        self.assertEqual(res_search.json()["mode"], "synced_db")

    def test_live_scoped_sync_with_ashby_team_mapping(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "live_sync.db")
            scraper = JobScraper(store=store)
            flt = JobFilter(companies=["Sarvam AI"], keywords=["Engineer"])

            res1 = scraper.sync_jobs(job_filter=flt, persist=True)
            self.assertEqual(res1.companies_scanned, 1)
            self.assertGreater(len(res1.new_jobs), 0)
            # Ashby teamId should now be resolved to a readable team name, not a UUID
            depts = [j.department for j in res1.all_matched_jobs if j.department]
            self.assertTrue(len(depts) > 0)
            self.assertFalse(all("-" in d and len(d) == 36 for d in depts))

            # Second immediate sync should report 0 new jobs
            res2 = scraper.sync_jobs(job_filter=flt, persist=True)
            self.assertEqual(len(res2.new_jobs), 0)

    def test_simplified_top_level_helpers(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "simple.db")
            jobs = jobscrap.find_jobs(query="Engineer", company="Sarvam AI", exclude="Manager", limit=5)
            self.assertGreater(len(jobs), 0)
            self.assertTrue(all("manager" not in j.title.lower() for j in jobs))

            new1 = jobscrap.sync_new_jobs(query="Engineer", company="Sarvam AI", db_path=db_path, limit=5)
            self.assertGreater(len(new1), 0)
            new2 = jobscrap.sync_new_jobs(query="Engineer", company="Sarvam AI", db_path=db_path, limit=5)
            self.assertEqual(len(new2), 0)

    def test_job_store_purges_legacy_aggregator_rows(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "legacy.db"
            store = JobStore(db_path=db_path)
            with store._connect() as conn:
                conn.execute(
                    """INSERT INTO jobs (id, source, source_type, company, title, location, url, first_seen_at, last_seen_at, scraped_at, status)
                       VALUES ('legacy_1', 'naukri', 'ats', 'OldCo', 'Dev', 'Bengaluru', 'https://www.naukri.com/job-1', '2026-01-01', '2026-01-01', '2026-01-01', 'live')"""
                )
                conn.execute(
                    """INSERT INTO jobs (id, source, source_type, company, title, location, url, first_seen_at, last_seen_at, scraped_at, status)
                       VALUES ('legacy_2', 'shine', 'ats', 'OldCo', 'Dev', 'Mumbai', 'https://www.shine.com/job-2', '2026-01-01', '2026-01-01', '2026-01-01', 'live')"""
                )

            # Re-initializing store purges legacy aggregator rows automatically
            clean_store = JobStore(db_path=db_path)
            self.assertEqual(clean_store.query_jobs(), [])


if __name__ == "__main__":
    unittest.main()
