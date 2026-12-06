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
        self.assertTrue(is_supported("custom"))
        self.assertTrue(is_supported("bamboohr"))
        self.assertTrue(is_supported("workable"))
        self.assertFalse(is_supported("unknown_ats"))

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

    def test_24h_exp_0_1_support_banglore_matching(self):
        from datetime import datetime, timedelta, timezone
        from jobscrap.core.models import split_query_terms

        now = datetime.now(timezone.utc)
        recent_iso = (now - timedelta(hours=3)).isoformat()
        stale_iso = (now - timedelta(hours=48)).isoformat()

        recent_support = JobListing(
            id="gh_sup_1",
            source="greenhouse",
            source_type="ats",
            company="TestCo",
            title="Technical Support Engineer",
            location="Bengaluru, India",
            url="https://boards.greenhouse.io/testco/10",
            description="Great opportunity for 0-1 years experience in IT troubleshooting.",
            posted_date=recent_iso,
        )
        stale_support = JobListing(
            id="gh_sup_2",
            source="greenhouse",
            source_type="ats",
            company="TestCo",
            title="IT Support Specialist",
            location="Bangalore, Karnataka",
            url="https://boards.greenhouse.io/testco/11",
            description="Entry level 0-1 years role.",
            posted_date=stale_iso,
        )
        senior_support = JobListing(
            id="gh_sup_3",
            source="greenhouse",
            source_type="ats",
            company="TestCo",
            title="Senior Technical Support Engineer",
            location="Bengaluru, India",
            url="https://boards.greenhouse.io/testco/12",
            description="5+ years experience required.",
            posted_date=recent_iso,
        )

        self.assertEqual(recent_support.experience_level, "fresher")
        self.assertEqual(senior_support.experience_level, "senior")

        flt = JobFilter(
            keywords=split_query_terms("tech support enginer/it support"),
            locations=split_query_terms("banglore"),
            experience_level="0-1",
            posted_within_hours=24,
        )
        self.assertTrue(flt.matches_job(recent_support))
        self.assertFalse(flt.matches_job(stale_support))
        self.assertFalse(flt.matches_job(senior_support))

        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "support_test.db")
            store.sync_company_jobs("testco", [recent_support, stale_support, senior_support])
            rows = store.query_jobs(flt)
            self.assertEqual([r["id"] for r in rows], ["gh_sup_1"])

        client = TestClient(app)
        res = client.get(
            "/search",
            params={
                "query": "tech support enginer/it support",
                "location": "banglore",
                "experience_level": "0-1",
                "posted_within_hours": 24,
            },
        )
        self.assertEqual(res.status_code, 200)

    def test_jobfinder_ui_presets_work_mode_salary_and_max_companies(self):
        from jobscrap.core.models import split_query_terms

        hybrid_pune = JobListing(
            id="gh_jf_1",
            source="greenhouse",
            source_type="ats",
            company="TestCo",
            title="IT Support Engineer",
            location="Pune, India",
            url="https://boards.greenhouse.io/testco/20",
            description="Hybrid role in Pune. 0-1 years experience. Compensation 8 LPA.",
            min_salary_inr=800000,
            max_salary_inr=800000,
        )
        onsite_blr = JobListing(
            id="gh_jf_2",
            source="greenhouse",
            source_type="ats",
            company="TestCo",
            title="Technical Support Specialist",
            location="Bengaluru, India",
            url="https://boards.greenhouse.io/testco/21",
            description="Onsite role. 0-1 years experience. Compensation 14 LPA.",
            min_salary_inr=1400000,
            max_salary_inr=1400000,
        )

        # JobFinder preset: "Technical Support / IT Support Specialist" + "Pune, Maharashtra"
        flt_pune = JobFilter(
            keywords=split_query_terms("Technical Support / IT Support Specialist"),
            locations=split_query_terms("Pune, Maharashtra"),
            work_mode="hybrid",
            experience_level="fresher",
            min_salary_inr=600000,
            job_type="all",
        )
        self.assertTrue(flt_pune.matches_job(hybrid_pune))
        self.assertFalse(flt_pune.matches_job(onsite_blr))

        # Test Store with ats_type, work_mode, salary_desc sorting, and 'all' sentinel
        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "jf_test.db")
            store.sync_company_jobs("testco", [hybrid_pune, onsite_blr])

            rows = store.query_jobs(
                JobFilter(
                    keywords=split_query_terms("Technical Support / IT Support Specialist"),
                    ats_type="greenhouse",
                    experience_level="fresher",
                    job_type="all",
                    work_mode="all",
                ),
                sort_by="salary_desc",
            )
            self.assertEqual([r["id"] for r in rows], ["gh_jf_2", "gh_jf_1"])

        # Test max_companies cap + location prioritization
        scraper = JobScraper()
        targets = scraper._select_target_companies(
            JobFilter(locations=["Bengaluru, Karnataka"], max_companies=10)
        )
        self.assertLessEqual(len(targets), 10)

        # Test API accepts all jobfinder params including max_companies, work_mode, min_salary_lpa, sort_by
        client = TestClient(app)
        res = client.get(
            "/search",
            params={
                "query": "Technical Support / IT Support Specialist",
                "location": "Bengaluru, Karnataka",
                "ats_type": "greenhouse",
                "work_mode": "all",
                "job_type": "all",
                "experience_level": "all",
                "min_salary_lpa": 5,
                "max_companies": 20,
                "sort_by": "salary_desc",
                "live": False,
            },
        )
        self.assertEqual(res.status_code, 200)


if __name__ == "__main__":
    unittest.main()
