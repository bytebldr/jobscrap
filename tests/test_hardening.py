"""Security, enrichment, dedup, freshness, and backoff tests."""

import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import api
from jobscrap import JobFilter, JobListing, JobStore
from jobscrap.core.models import CompanyProfile, SalaryRange
from jobscrap.diagnostics import build_source_health
from jobscrap.pipeline.dedup import strip_tracking_params
from jobscrap.pipeline.enrichment import extract_country, extract_yoe
from jobscrap.pipeline.salary import parse_salary


class TestHardeningAndAccuracy(unittest.TestCase):
    def test_job_store_reads_database_path_from_current_environment(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "configured.db"
            with patch.dict(os.environ, {"JOBSCRAP_DB_PATH": str(db_path)}):
                store = JobStore()
            self.assertEqual(store.db_path, db_path)

    def test_api_key_protects_watches_and_redacts_webhooks(self):
        client = TestClient(api.app)
        with patch.dict(os.environ, {"JOBSCRAP_API_KEY": "super-secret", "JOBSCRAP_EXPOSE_WEBHOOKS": "false"}):
            self.assertEqual(client.get("/watches").status_code, 401)
            self.assertEqual(client.post("/watches", json={"webhook_url": "https://example.com/hook"}).status_code, 401)
            self.assertEqual(client.delete("/watches/fakeid").status_code, 401)
            self.assertEqual(client.get("/companies/razorpay/jobs").status_code, 401)

            headers = {"X-API-Key": "super-secret"}
            created = client.post(
                "/watches",
                json={"webhook_url": "https://discord.com/api/webhooks/123456/secretTOKEN99", "filter": {"keywords": ["Python"]}},
                headers=headers,
            )
            self.assertEqual(created.status_code, 200)
            body = created.json()
            self.assertNotIn("secretTOKEN99", body["webhook_url"])
            self.assertTrue(body["webhook_url"].endswith("EN99"))

            listed = client.get("/watches", headers=headers)
            self.assertEqual(listed.status_code, 200)
            for w in listed.json()["watches"]:
                self.assertNotIn("secretTOKEN99", w["webhook_url"])

            self.assertEqual(client.delete(f"/watches/{body['id']}", headers=headers).status_code, 200)

    def test_security_headers_and_rate_limit(self):
        client = TestClient(api.app)
        r = client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(r.headers.get("Referrer-Policy"), "no-referrer")
        self.assertEqual(r.json()["job_data_policy"], "latest_scan_snapshot")

        source_health = client.get("/sources/health")
        self.assertEqual(source_health.status_code, 200)
        self.assertGreater(source_health.json()["catalog_companies"], 0)
        self.assertIn("greenhouse", source_health.json()["engines"])

        with api._RATE_LOCK:
            api._RATE_BUCKETS.clear()
        with patch.dict(os.environ, {"JOBSCRAP_RATE_LIMIT_PER_MIN": "2"}):
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/health").status_code, 429)
        with api._RATE_LOCK:
            api._RATE_BUCKETS.clear()

    def test_strip_tracking_params_keeps_job_id(self):
        raw = "https://boards.greenhouse.io/acme/jobs/123?gh_jid=123&utm_source=linkedin&gh_src=abc&ref=x"
        cleaned = strip_tracking_params(raw)
        self.assertIn("gh_jid=123", cleaned)
        self.assertNotIn("utm_source", cleaned)
        self.assertNotIn("gh_src", cleaned)
        self.assertNotIn("ref=", cleaned)

    def test_yoe_and_global_salary_parsing(self):
        self.assertEqual(extract_yoe("Support Engineer", "Freshers welcome, 0-1 yr exp"), (0, 1))
        self.assertEqual(extract_yoe("Analyst", "Up to 3 years of experience"), (0, 3))
        usd = parse_salary("$120k - $150k per year")
        self.assertEqual(usd.currency, "USD")
        self.assertIsNone(usd.min_inr)
        self.assertEqual((usd.min_amount, usd.max_amount, usd.period), (120000, 150000, "annual"))
        salary_job = JobListing(
            id="gh_salary_1", source="greenhouse", source_type="ats", company="Co",
            title="Engineer", location="Remote", url="https://example.com/salary", salary=usd,
        )
        self.assertEqual(salary_job.to_dict()["salary_details"]["currency"], "USD")
        monthly = parse_salary("CAD 6,000 per month")
        self.assertEqual((monthly.min_amount, monthly.currency, monthly.period), (6000, "CAD", "monthly"))
        inr_monthly = parse_salary("₹45,000 / month")
        self.assertEqual(inr_monthly.display(), "₹540,000")
        self.assertEqual(extract_country("Berlin, Germany"), "Germany")
        self.assertEqual(extract_country("Paris, France"), "France")
        ny_job = JobListing(
            id="gh_nyc_1", source="greenhouse", source_type="ats", company="Co",
            title="Engineer", location="New York City", url="https://example.com/nyc",
        )
        self.assertTrue(JobFilter(locations=["NYC"]).matches_job(ny_job))
        lpa = parse_salary("10-15L CTC")
        self.assertEqual((lpa.min_inr, lpa.max_inr, lpa.currency), (1000000, 1500000, "INR"))

    def test_include_undated_and_dead_board_backoff(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "t.db")
            recent = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
            j_dated = JobListing(
                id="gh_d1", source="greenhouse", source_type="ats", company="Co",
                title="Support Engineer", location="Bengaluru", url="https://x.com/d1", posted_date=recent,
            )
            j_undated = JobListing(
                id="ash_u1", source="ashby", source_type="ats", company="Co",
                title="Support Engineer", location="Bengaluru", url="https://x.com/u1", posted_date=None,
            )
            store.sync_company_jobs("co", [j_dated, j_undated])
            flt = JobFilter(posted_within_days=7)
            self.assertEqual(len(store.query_jobs(flt, include_undated=True)), 2)
            self.assertEqual([r["id"] for r in store.query_jobs(flt, include_undated=False)], ["gh_d1"])

            # Dead-board exponential backoff exceeds 24h after repeated failures
            for _ in range(10):
                store.update_sync_state("dead_co", failed=True, error="HTTP 404")
            self.assertTrue(store.should_skip_sync("dead_co"))

    def test_replace_latest_scan_preserves_first_seen_at_and_get_company_jobs_is_incremental(self):
        from jobscrap import JobScraper
        from jobscrap.core.models import CompanyProfile

        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "keep.db")
            existing_job = JobListing(
                id="gh_keep_1", source="greenhouse", source_type="ats", company="ExistingCo",
                title="Backend Engineer", location="Bengaluru", url="https://x.com/k1",
            )
            store.sync_company_jobs("existing", [existing_job])
            with store._connect() as conn:
                conn.execute("UPDATE jobs SET first_seen_at = '2026-01-01T00:00:00+00:00' WHERE id = 'gh_keep_1'")

            # replace_latest_scan preserves first_seen_at for still-present jobs
            store.replace_latest_scan({"existing": [existing_job]})
            self.assertEqual(store.get_job("gh_keep_1")["first_seen_at"], "2026-01-01T00:00:00+00:00")

            # get_company_jobs must not wipe other companies' jobs
            other_job = JobListing(
                id="gh_other_1", source="greenhouse", source_type="ats", company="OtherCo",
                title="SRE", location="Remote", url="https://x.com/o1",
            )
            other_prof = CompanyProfile(
                id="other", name="OtherCo", domain="other.com",
                careers_url="https://boards.greenhouse.io/other",
                ats_type="greenhouse", ats_identifier="other",
            )
            sc = JobScraper(store=store)

            class FakeEngine:
                def fetch_jobs(self, comp):
                    return [other_job]

            with patch.object(sc.resolver, "resolve", return_value=other_prof), \
                 patch("jobscrap.scraper.get_engine", return_value=FakeEngine()):
                sc.get_company_jobs("other", persist=True)

            self.assertIsNotNone(store.get_job("gh_keep_1"))
            self.assertIsNotNone(store.get_job("gh_other_1"))

    def test_store_persists_full_scraped_payload_and_hashes_field_changes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "full_payload.db")
            job = JobListing(
                id="gh_full_1",
                source="greenhouse",
                source_type="ats",
                company="Payload Co",
                title="Backend Engineer",
                location="Remote",
                url="https://example.com/jobs/1",
                description="old description",
                salary=SalaryRange(
                    currency="USD",
                    raw_text="$100k-$120k",
                    min_amount=100000,
                    max_amount=120000,
                ),
                raw_metadata={"greenhouse_id": "1", "department": {"name": "Engineering"}},
            )
            store.sync_company_jobs("payload-co", [job])

            first = store.get_job(job.id)
            self.assertEqual(first["salary_currency"], "USD")
            self.assertEqual(first["salary_raw_text"], "$100k-$120k")
            self.assertEqual((first["salary_min_amount"], first["salary_max_amount"]), (100000, 120000))
            self.assertEqual(first["raw_metadata"]["department"]["name"], "Engineering")
            queried = store.query_jobs(JobFilter(companies=["Payload Co"]))
            self.assertEqual(queried[0]["raw_metadata"]["greenhouse_id"], "1")

            job.description = "new description"
            job.url = "https://example.com/jobs/updated"
            job.salary = SalaryRange(
                currency="EUR",
                raw_text="EUR 20k-25k",
                min_amount=20000,
                max_amount=25000,
            )
            job.raw_metadata = {"greenhouse_id": "1", "updated": True}
            store.sync_company_jobs("payload-co", [job])

            updated = store.get_job(job.id)
            self.assertEqual(updated["description"], "new description")
            self.assertEqual(updated["url"], "https://example.com/jobs/updated")
            self.assertEqual(updated["salary_currency"], "EUR")
            self.assertEqual(updated["salary_raw_text"], "EUR 20k-25k")
            self.assertEqual((updated["salary_min_amount"], updated["salary_max_amount"]), (20000, 25000))
            self.assertTrue(updated["raw_metadata"]["updated"])

    def test_existing_database_migrates_without_losing_jobs(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "existing.db"
            conn = sqlite3.connect(db_path)
            try:
                conn.execute(
                    """
                    CREATE TABLE jobs (
                        id TEXT PRIMARY KEY, source TEXT NOT NULL, source_type TEXT NOT NULL,
                        company TEXT NOT NULL, company_id TEXT, title TEXT NOT NULL, location TEXT,
                        url TEXT NOT NULL, description TEXT, is_remote INTEGER, work_mode TEXT,
                        job_type TEXT, experience_level TEXT, department TEXT, posted_date TEXT,
                        first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, scraped_at TEXT NOT NULL,
                        status TEXT, dedup_group_id TEXT, min_salary_inr INTEGER, max_salary_inr INTEGER,
                        skills TEXT, min_yoe INTEGER, max_yoe INTEGER, visa_sponsored INTEGER,
                        country TEXT, summary TEXT
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO jobs (
                        id, source, source_type, company, title, location, url,
                        first_seen_at, last_seen_at, scraped_at, status
                    ) VALUES ('old_job', 'greenhouse', 'ats', 'Old Co', 'Engineer',
                              'Remote', 'https://example.com/old', '2026-01-01',
                              '2026-01-01', '2026-01-01', 'live')
                    """
                )
                conn.commit()
            finally:
                conn.close()

            store = JobStore(db_path=db_path)
            existing = store.get_job("old_job")
            self.assertEqual(existing["company"], "Old Co")
            self.assertEqual(existing["salary_currency"], None)
            self.assertEqual(existing["salary_raw_text"], None)
            self.assertEqual(existing["raw_metadata"], {})

    def test_source_health_reports_measured_snapshot_quality(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "health.db")
            profile = CompanyProfile(
                id="sample-co",
                name="Sample Co",
                domain="example.com",
                careers_url="https://example.com/careers",
                ats_type="greenhouse",
            )
            job = JobListing(
                id="gh_health_1",
                source="greenhouse",
                source_type="ats",
                company="Sample Co",
                title="Python Engineer",
                location="Remote",
                url="https://example.com/jobs/1",
                description="Build Python services.",
                posted_date="2026-12-20",
            )
            store.replace_latest_scan({profile.id: [job]})
            store.update_sync_state(profile.id, duration_ms=120, jobs_count=1)

            class Catalog:
                def all(self):
                    return [profile]

            health = build_source_health(Catalog(), store)
            engine = health["engines"]["greenhouse"]
            self.assertEqual(engine["companies"], 1)
            self.assertEqual(engine["checked_companies"], 1)
            self.assertEqual(engine["status"], "healthy")
            self.assertEqual(engine["snapshot_jobs"], 1)
            self.assertEqual(engine["description_coverage"], 1.0)
            self.assertEqual(engine["average_duration_ms"], 120)
            self.assertEqual(health["latest_scan"]["status"], "committed")


if __name__ == "__main__":
    unittest.main()
