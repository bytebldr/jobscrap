"""Regression tests for sync error accounting, daemon filters, work_mode consistency, and API validation."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import app
from jobscrap import CompanyCatalog, JobFilter, JobListing, JobScraper, JobStore, SyncResult
from jobscrap.core.models import CompanyProfile
from jobscrap.core.exceptions import NotModifiedError
from jobscrap.core.session import CONDITIONAL_CTX


class TestSyncRegressions(unittest.TestCase):
    def test_completed_scan_replaces_the_previous_job_snapshot(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "latest.db")
            scraper = JobScraper(catalog=CompanyCatalog(), store=store)
            company = scraper.catalog.get("Sarvam AI")
            old_job = JobListing(
                id="old_snapshot_job", source="greenhouse", source_type="ats",
                company="Previously Scanned Co", title="Old Engineer",
                location="Remote", url="https://example.com/old",
            )
            store.sync_company_jobs("previous-company", [old_job])
            new_job = JobListing(
                id="new_snapshot_job", source="greenhouse", source_type="ats",
                company="Sarvam AI", title="Backend Engineer",
                location="Bengaluru", url="https://example.com/new",
            )

            class FakeEngine:
                async def fetch_jobs_async(self, comp):
                    return [new_job]

            with patch("jobscrap.scraper.get_engine", return_value=FakeEngine()):
                result = scraper.sync_jobs(
                    job_filter=JobFilter(companies=["Sarvam AI"]), persist=True
                )

            self.assertEqual(result.snapshot_status, "committed")
            self.assertIsNone(store.get_job(old_job.id))
            self.assertIsNotNone(store.get_job(new_job.id))
            self.assertEqual(store.stats()["live_jobs"], 1)

    def test_incomplete_or_suspicious_empty_scan_preserves_latest_snapshot(self):
        for outcome, expected_status in (("failure", "preserved_partial"), ("empty", "preserved_empty")):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as tmpdir:
                store = JobStore(db_path=Path(tmpdir) / "preserve.db")
                scraper = JobScraper(catalog=CompanyCatalog(), store=store)
                company = scraper.catalog.get("Sarvam AI")
                existing = JobListing(
                    id="existing_snapshot_job", source="greenhouse", source_type="ats",
                    company="Sarvam AI", title="Existing Engineer",
                    location="Bengaluru", url="https://example.com/existing",
                )
                store.sync_company_jobs(company.id, [existing])

                class FakeEngine:
                    async def fetch_jobs_async(self, comp):
                        if outcome == "failure":
                            raise RuntimeError("ATS unavailable")
                        return []

                with patch("jobscrap.scraper.get_engine", return_value=FakeEngine()):
                    result = scraper.sync_jobs(
                        job_filter=JobFilter(companies=["Sarvam AI"]), persist=True
                    )

                self.assertEqual(result.snapshot_status, expected_status)
                self.assertIsNotNone(store.get_job(existing.id))

    def test_sync_maps_errors_and_not_modified_to_company(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "sync_err.db")
            scraper = JobScraper(catalog=CompanyCatalog(), store=store)
            fake_job = JobListing(
                id="gh_reg_1", source="greenhouse", source_type="ats", company="Sarvam AI",
                title="Backend Engineer", location="Bengaluru", url="https://x.com/reg1",
            )
            sarvam_id = scraper.catalog.get("Sarvam AI").id
            supabase_id = scraper.catalog.get("Supabase").id

            class FakeEngine:
                async def fetch_jobs_async(self, comp):
                    if comp.id == supabase_id:
                        raise RuntimeError("boom")
                    ctx = CONDITIONAL_CTX.get()
                    if ctx and ctx.get("etag") == '"v1"':
                        raise NotModifiedError("304")
                    if ctx is not None:
                        ctx["resp_etag"] = '"v1"'
                    return [fake_job]

            with patch("jobscrap.scraper.get_engine", return_value=FakeEngine()), \
                 patch("jobscrap.scraper.send_webhook_alert"):
                res = scraper.sync_jobs(
                    job_filter=JobFilter(companies=["Sarvam AI", "Supabase"]), persist=True
                )
                self.assertEqual(res.companies_failed, 1)
                self.assertIn(supabase_id, res.errors)
                self.assertEqual(res.errors[supabase_id], "boom")
                self.assertNotIn(sarvam_id, res.errors)
                self.assertEqual(len(res.all_matched_jobs), 1)
                self.assertEqual(res.snapshot_status, "preserved_partial")
                self.assertIsNone(store.get_job(fake_job.id))
                self.assertIsNone(store.get_sync_state(sarvam_id))
                self.assertEqual(store.get_sync_state(supabase_id)["consecutive_failures"], 1)

                res2 = scraper.sync_jobs(
                    job_filter=JobFilter(companies=["Sarvam AI"]), persist=True
                )
                self.assertEqual(res2.companies_failed, 0)
                self.assertEqual(len(res2.new_jobs), 1)
                self.assertEqual(store.get_sync_state(sarvam_id)["etag"], '"v1"')
                res3 = scraper.sync_jobs(
                    job_filter=JobFilter(companies=["Sarvam AI"]), persist=True
                )
                self.assertEqual(res3.companies_failed, 0)
                self.assertEqual(len(res3.new_jobs), 0)
                self.assertEqual(store.get_sync_state(sarvam_id)["consecutive_failures"], 0)

    def test_daemon_preserves_all_filters_and_explicit_string_tier(self):
        scraper = JobScraper()
        captured = []

        def fake_sync(job_filter=None, **kwargs):
            captured.append(job_filter)
            return SyncResult(
                companies_scanned=0, companies_failed=0, total_fetched=0,
                total_matched=0, new_jobs=[], all_matched_jobs=[],
            )

        base = JobFilter(
            companies=["Sarvam AI"],
            exclude_companies=["Supabase"],
            industry="FinTech",
            tier="1",
            ats_type="ashby",
            portal_type="ats",
            company_tags=["ai"],
            raw_query="backend OR platform",
            keywords=["Engineer"],
            exclude_keywords=["Intern"],
            skills=["Python"],
            department=["Engineering"],
            locations=["Bengaluru"],
            include_remote=True,
            country="India",
            is_remote=False,
            work_mode="hybrid",
            job_type="fulltime",
            experience_level="mid",
            min_yoe=1,
            max_yoe=5,
            visa_sponsored=True,
            min_salary_inr=1000000,
            posted_after="7d",
            posted_within_hours=24,
            posted_within_days=7,
            max_age_days=30,
            max_companies=3,
        )
        with patch.object(scraper, "sync_jobs", side_effect=fake_sync):
            scraper.run_daemon_sync(job_filter=base, max_cycles=1)

        self.assertEqual(len(captured), 1)
        tier_flt = captured[0]
        self.assertEqual(tier_flt.tier, 1)
        self.assertTrue(tier_flt.only_new)
        for field in (
            "companies", "exclude_companies", "industry", "ats_type", "portal_type",
            "company_tags", "raw_query", "keywords", "exclude_keywords", "skills",
            "department", "locations", "include_remote", "country", "is_remote",
            "work_mode", "job_type", "experience_level", "min_yoe", "max_yoe",
            "visa_sponsored", "min_salary_inr", "posted_after", "posted_within_hours",
            "posted_within_days", "max_age_days", "max_companies",
        ):
            self.assertEqual(getattr(tier_flt, field), getattr(base, field), field)

    def test_work_mode_filter_uses_job_work_mode_consistently(self):
        job = JobListing(
            id="gh_wm_1", source="greenhouse", source_type="ats", company="TestCo",
            title="Platform Engineer", location="Remote", url="https://x.com/wm1",
            description="Hybrid team with quarterly onsite meetups.",
            work_mode="hybrid",
            is_remote=False,
        )
        self.assertTrue(JobFilter(work_mode="hybrid").matches_job(job))
        self.assertFalse(JobFilter(work_mode="remote").matches_job(job))

        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "wm.db")
            store.sync_company_jobs("testco", [job])
            self.assertEqual(len(store.query_jobs(JobFilter(work_mode="hybrid"))), 1)
            self.assertEqual(len(store.query_jobs(JobFilter(work_mode="remote"))), 0)


class TestEngineRegressions(unittest.TestCase):
    def test_workday_pagination_ignores_zero_total_on_later_pages(self):
        from jobscrap.engines.workday import WorkdayEngine

        eng = WorkdayEngine()
        page1 = {"total": 45, "jobPostings": [{}] * 20}
        off, expected, stop = eng._advance(page1, 0, page1["jobPostings"], None)
        self.assertEqual((off, expected, stop), (20, 45, False))

        page2 = {"total": 0, "jobPostings": [{}] * 20}
        off, expected, stop = eng._advance(page2, off, page2["jobPostings"], expected)
        self.assertEqual((off, expected, stop), (40, 45, False))

        page3 = {"jobPostings": [{}] * 5}
        off, expected, stop = eng._advance(page3, off, page3["jobPostings"], expected)
        self.assertEqual((off, expected, stop), (45, 45, True))

    def test_dover_job_groups_and_zoho_pagename(self):
        from jobscrap.engines.dover import DoverEngine
        from jobscrap.engines.zohorecruit import ZohoRecruitEngine

        comp = CompanyProfile(
            id="dover", name="Dover", domain="dover.com",
            careers_url="https://app.dover.com/jobs/dover", ats_type="dover", ats_identifier="dover",
        )
        groups = [
            {"name": "Eng", "jobs": [
                {
                    "id": "j1", "title": "Software Engineer", "is_published": True, "is_sample": False,
                    "workplace_type": "REMOTE",
                    "locations": [{"location_type": "REMOTE", "location_option": {"display_name": "Canada"}}],
                },
                {"id": "hidden", "title": "Hidden", "is_published": False},
                {"id": "sample", "title": "Sample", "is_published": True, "is_sample": True},
            ]}
        ]
        jobs = DoverEngine()._extract_groups(groups, comp)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].department, "Eng")
        self.assertEqual(jobs[0].location, "Canada")
        self.assertTrue(jobs[0].is_remote)
        self.assertEqual(jobs[0].url, "https://app.dover.com/jobs/dover/j1")

        zc = CompanyProfile(
            id="naqla", name="Naqla", domain="naqla.com",
            careers_url="https://naqla.zohorecruit.com/jobs/Careers",
            ats_type="zohorecruit", ats_identifier="naqla",
        )
        zeng = ZohoRecruitEngine()
        self.assertEqual(zeng._page_name(zc), "Careers")
        self.assertIn("pagename=Careers", zeng._jobs_url(zc))
        zjob = zeng._parse_job(
            {"id": "z1", "Posting_Title": "QA Engineer", "City": "Chennai",
             "$url": "https://naqla.zohorecruit.com/jobs/Careers/z1"},
            zc, "naqla",
        )
        self.assertEqual(zjob.url, "https://naqla.zohorecruit.com/jobs/Careers/z1")

    def test_darwinbox_modern_payload_shapes(self):
        from jobscrap.engines.darwinbox import DarwinboxEngine

        comp = CompanyProfile(
            id="airtel", name="Airtel", domain="airtel.in",
            careers_url="https://airtel.darwinbox.in/ms/candidate/careers",
            ats_type="darwinbox", ats_identifier="airtel",
        )
        eng = DarwinboxEngine()
        items = eng._extract_items({"status": "success", "data": [{"id": "x1"}]})
        self.assertEqual(items, [{"id": "x1"}])
        job = eng._parse_job(
            {"id": "x1", "designation_display_name": "Network Engineer",
             "tool_tip_locations": ["Gurgaon, Haryana, India"],
             "functional_area_name": "Network Ops"},
            comp, "airtel",
        )
        self.assertEqual(job.title, "Network Engineer")
        self.assertEqual(job.department, "Network Ops")
        self.assertEqual(job.location, "Gurgaon, Haryana, India")


class TestResolverAndCatalogRegressions(unittest.TestCase):
    def test_direct_ats_urls_resolve_to_board_company(self):
        from jobscrap import CompanyResolver

        resolver = CompanyResolver()
        cases = {
            "https://jobs.ashbyhq.com/supabase": ("Supabase", "ashby", "supabase"),
            "jobs.ashbyhq.com/supabase": ("Supabase", "ashby", "supabase"),
            "https://boards.greenhouse.io/anthropic": ("Anthropic", "greenhouse", "anthropic"),
            "https://jobs.lever.co/cred": ("CRED", "lever", "cred"),
        }
        for url, (name, ats_type, token) in cases.items():
            profile = resolver.resolve(url)
            self.assertEqual(profile.name, name, url)
            self.assertEqual(profile.ats_type, ats_type, url)
            self.assertEqual(profile.ats_identifier, token, url)

    def test_catalog_ats_metadata_matches_reachable_engine(self):
        from jobscrap import CompanyCatalog

        catalog = CompanyCatalog()
        expected = {
            "anthropic": ("greenhouse", "anthropic"),
            "cars24": ("smartrecruiters", "cars24"),
            "cred": ("lever", "cred"),
            "meesho": ("lever", "meesho"),
            "openai": ("ashby", "openai"),
            "swiggy": ("smartrecruiters", "swiggy"),
        }
        for cid, (ats_type, token) in expected.items():
            profile = catalog.get(cid)
            self.assertIsNotNone(profile, cid)
            self.assertEqual(profile.ats_type, ats_type, cid)
            self.assertEqual(profile.ats_identifier, token, cid)


class TestApiValidationRegressions(unittest.TestCase):
    def test_invalid_inputs_return_400_not_500(self):
        client = TestClient(app)
        self.assertEqual(client.post("/match", json={"resume_text": "python", "limit": "nope"}).status_code, 400)
        self.assertEqual(client.post("/match", json={"resume_text": "python", "limit": 0}).status_code, 400)
        self.assertEqual(client.post("/match", json={"resume_text": "python", "yoe": "abc"}).status_code, 400)
        self.assertEqual(client.post("/match", json={"resume_text": "python", "skills": {"a": 1}}).status_code, 400)

        self.assertEqual(client.post("/search/nl", json={"prompt": "python", "limit": "bad"}).status_code, 400)
        self.assertEqual(client.post("/search/nl", json={"prompt": "python", "limit": 500}).status_code, 400)
        self.assertEqual(
            client.post("/search/nl", json={"prompt": "python", "live": True, "max_companies": "bad"}).status_code,
            400,
        )
        self.assertEqual(
            client.post("/search/nl", json={"prompt": "python", "live": True, "max_companies": 9999}).status_code,
            400,
        )

    def test_watch_validation(self):
        client = TestClient(app)
        self.assertEqual(
            client.post("/watches", json={"webhook_url": "ftp://example.com/hook"}).status_code, 400
        )
        self.assertEqual(
            client.post("/watches", json={"webhook_url": "http://127.0.0.1:8000/hook"}).status_code, 400
        )
        self.assertEqual(
            client.post("/watches", json={"webhook_url": "https://example.com/hook", "filter": ["Python"]}).status_code,
            400,
        )
        self.assertEqual(
            client.post("/watches", json={"webhook_url": "https://example.com/hook", "filter": {"bogus": 1}}).status_code,
            400,
        )
        with patch("api.is_safe_url", return_value=False):
            self.assertEqual(
                client.post("/watches", json={"webhook_url": "https://rebind.example/hook"}).status_code, 400
            )
        with patch("curl_cffi.requests.post") as mock_post, \
             patch("jobscrap.core.session.is_safe_url", return_value=True):
            from jobscrap.pipeline.webhook import send_webhook_alert
            send_webhook_alert({"title": "SRE", "company": "Acme"}, webhook_url="https://example.com/hook")
            self.assertFalse(mock_post.call_args.kwargs.get("allow_redirects", True))
        ok = client.post(
            "/watches",
            json={"webhook_url": "https://example.com/hook", "filter": {"keywords": ["Python"]}},
        )
        self.assertEqual(ok.status_code, 200)
        wid = ok.json()["id"]
        self.assertEqual(client.delete(f"/watches/{wid}").status_code, 200)

    def test_role_preset_and_title_only_filter(self):
        support_job = JobListing(
            id="gh_ts_1", source="greenhouse", source_type="ats", company="SupportCo",
            title="Technical Support Engineer", location="Bengaluru, India", url="https://x.com/ts1",
            description="Help customers debug APIs.",
        )
        noisy_job = JobListing(
            id="gh_ts_2", source="greenhouse", source_type="ats", company="FinanceCo",
            title="Senior Manager, Order to Cash", location="Bengaluru, India", url="https://x.com/ts2",
            description="Coordinates with technical support teams on billing escalations.",
        )
        flt = JobFilter(role_preset="tech_support", title_only=True, locations=["banglore"])
        self.assertTrue(flt.matches_job(support_job))
        self.assertFalse(flt.matches_job(noisy_job))

        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "preset.db")
            store.sync_company_jobs("co1", [support_job, noisy_job])
            rows = store.query_jobs(flt, sort_by="recent")
            self.assertEqual([r["id"] for r in rows], ["gh_ts_1"])

        client = TestClient(app)
        facets = client.get("/filters")
        self.assertEqual(facets.status_code, 200)
        fdata = facets.json()
        self.assertIn("tech_support", fdata.get("role_presets", []))
        self.assertIn("it_support", fdata.get("role_presets", []))
        self.assertEqual(len(fdata.get("role_categories", {})), 11)
        for key in ("date_ranges", "experience_levels", "work_modes", "job_types", "company_tiers"):
            self.assertIn(key, fdata.get("filter_options", {}))

        cat_flt = JobFilter(role_category="technical_support_it_ops", title_only=True)
        self.assertTrue(cat_flt.matches_job(support_job))
        self.assertFalse(cat_flt.matches_job(noisy_job))

        res = client.get("/search?role_preset=tech_support&location=banglore&limit=5")
        self.assertEqual(res.status_code, 200)
        res_cat = client.get(
            "/search?role_category=technical_support_it_ops&location=banglore"
            "&work_mode=remote,hybrid,onsite&job_type=fulltime,contract,internship"
            "&experience_level=0-1&tier=1,2,3&posted_within_days=30&limit=5"
        )
        self.assertEqual(res_cat.status_code, 200)
        self.assertEqual(client.get("/search?role_preset=nonexistent_preset_xyz").status_code, 400)
        self.assertEqual(client.get("/search?role_category=nonexistent_cat_xyz").status_code, 400)
        self.assertEqual(client.get("/search?role_preset=all&role_category=all&limit=2").status_code, 200)

        cp_sales = JobListing(
            id="gh_cp_1", source="greenhouse", source_type="ats", company="Adobe",
            title="Enterprise Sales Account Manager - Creativity & Productivity (C&P)",
            location="Bengaluru, India", url="https://x.com/cp1",
        )
        cpp_dev = JobListing(
            id="gh_cpp_1", source="greenhouse", source_type="ats", company="Acme",
            title="Senior C++ Developer", location="Bengaluru, India", url="https://x.com/cpp1",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "cpp.db")
            store.sync_company_jobs("co1", [cp_sales, cpp_dev])
            rows = store.query_jobs(JobFilter(role_preset="cpp_csharp_golang_php", title_only=True))
            self.assertEqual([r["id"] for r in rows], ["gh_cpp_1"])


if __name__ == "__main__":
    unittest.main()
