"""Comprehensive tests for Phases 1, 2, and 3 of the JobScrap Upgrade Roadmap."""

import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from api import app
from jobscrap import CompanyProfile, JobFilter, JobListing, JobScraper, JobStore
from jobscrap.catalog.registry import CompanyCatalog
from jobscrap.core.query import parse_query
from jobscrap.core.taxonomy import normalize_industry
from jobscrap.discovery.detector import fingerprint_html
from jobscrap.engines import get_engine, is_supported
from jobscrap.engines.jsonld import JsonLdEngine
from jobscrap.mcp_server import handle_mcp_request
from jobscrap.pipeline.nl_search import parse_nl_query


class TestRoadmapPhases(unittest.TestCase):
    def test_phase1_boolean_query_parser_and_synonyms(self):
        pq = parse_query('backend (python OR k8s) -intern')
        self.assertTrue(pq.matches("senior backend engineer python kubernetes", title_l="senior backend engineer"))
        self.assertFalse(pq.matches("backend python intern", title_l="backend python intern"))
        self.assertFalse(pq.matches("frontend react developer", title_l="frontend react developer"))
        fts = pq.to_fts5()
        self.assertIsNotNone(fts)
        self.assertIn("kuber", fts)

    def test_phase1_industry_taxonomy_and_facets(self):
        self.assertEqual(normalize_industry("FinTech & WealthTech"), "FinTech")
        self.assertEqual(normalize_industry("Generative AI & LLM Infrastructure"), "AI & ML")
        self.assertEqual(normalize_industry("Cement & Ready-Mixed Concrete Manufacturing"), "Manufacturing & Industrial")

        client = TestClient(app)
        res = client.get("/filters")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("canonical_industries", data)
        self.assertIn("catalog_industries", data)
        self.assertIn("ats_engines", data)

    def test_phase1_jsonld_custom_engine(self):
        html_doc = """
        <html><head>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@type": "JobPosting",
          "title": "Backend Python Engineer",
          "description": "Build FastAPI services with PostgreSQL and Docker. 1-3 years experience. 18 LPA.",
          "datePosted": "2026-12-05T10:00:00Z",
          "employmentType": "FULL_TIME",
          "jobLocation": {"@type": "Place", "address": {"@type": "PostalAddress", "addressLocality": "Bengaluru", "addressCountry": "India"}},
          "url": "https://example.com/jobs/1"
        }
        </script>
        </head></html>
        """
        comp = CompanyProfile(id="ex", name="ExampleCo", domain="example.com", careers_url="https://example.com/careers", ats_type="custom")
        jobs = JsonLdEngine().parse_html(html_doc, comp)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].title, "Backend Python Engineer")
        self.assertIn("Python", jobs[0].skills)
        self.assertIn("FastAPI", jobs[0].skills)
        self.assertEqual(jobs[0].country, "India")
        self.assertEqual(jobs[0].min_yoe, 1)
        self.assertEqual(jobs[0].max_yoe, 3)

    def test_phase1_and_3_fts5_enrichment_and_expanded_filters(self):
        from datetime import datetime, timedelta, timezone

        recent_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        j1 = JobListing(
            id="gh_e1",
            source="greenhouse",
            source_type="ats",
            company="FinCo",
            title="Backend Python Engineer",
            location="Bengaluru, India",
            url="https://boards.greenhouse.io/finco/1",
            description="Work with Python, FastAPI, Kubernetes, and PostgreSQL. 1-3 years experience. Visa sponsorship available. 20 LPA.",
            department="Engineering",
            min_salary_inr=2000000,
            max_salary_inr=2000000,
            posted_date=recent_ts,
        )
        j2 = JobListing(
            id="lv_e2",
            source="lever",
            source_type="ats",
            company="BlockCo",
            title="Backend Intern",
            location="Remote",
            url="https://jobs.lever.co/blockco/2",
            description="No visa sponsorship. Python.",
            is_remote=True,
            job_type="internship",
            posted_date=recent_ts,
        )
        self.assertTrue(j1.visa_sponsored)
        self.assertFalse(j2.visa_sponsored)
        self.assertEqual(j1.country, "India")
        self.assertTrue(len(j1.summary) > 10)

        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "fts_test.db")
            store.sync_company_jobs("finco", [j1])
            store.sync_company_jobs("blockco", [j2])

            rows = store.query_jobs(
                JobFilter(
                    raw_query="backend (python OR go) -intern",
                    skills=["FastAPI"],
                    exclude_companies=["BlockCo"],
                    ats_type="greenhouse,lever",
                    work_mode="onsite,remote",
                    min_yoe=1,
                    max_yoe=4,
                    visa_sponsored=True,
                    country="India",
                    posted_within_days=7,
                ),
                sort_by="relevance",
            )
            self.assertEqual([r["id"] for r in rows], ["gh_e1"])

    def test_phase2_new_ats_engines_and_detector(self):
        for eng in ("workable", "bamboohr", "rippling", "dover", "darwinbox", "zohorecruit", "custom"):
            self.assertTrue(is_supported(eng))
            self.assertIsNotNone(get_engine(eng))

        self.assertEqual(
            fingerprint_html("", "https://acme.wd5.myworkdayjobs.com/en-US/Acme_Careers"),
            ("workday", "acme|wd5|Acme_Careers"),
        )
        self.assertEqual(fingerprint_html("", "https://apply.workable.com/acme-corp/"), ("workable", "acme-corp"))
        self.assertEqual(fingerprint_html("", "https://acme.bamboohr.com/careers"), ("bamboohr", "acme"))
        self.assertEqual(fingerprint_html("", "https://ats.rippling.com/acme/jobs"), ("rippling", "acme"))
        self.assertEqual(fingerprint_html("", "https://app.dover.com/careers-page/acme"), ("dover", "acme"))
        self.assertEqual(fingerprint_html("", "https://acme.darwinbox.in/ms/candidate/careers"), ("darwinbox", "acme"))
        self.assertEqual(fingerprint_html("", "https://acme.zohorecruit.in/jobs/Careers"), ("zohorecruit", "acme"))
        self.assertEqual(
            fingerprint_html('<script type="application/ld+json">{"@type":"JobPosting"}</script>', "https://acme.com/jobs"),
            ("custom", None),
        )

        # Verify Workable/BambooHR/Rippling/Dover/Darwinbox/Zoho parsers
        comp = CompanyProfile(id="acme", name="Acme", domain="acme.com", careers_url="https://acme.com")
        wk = get_engine("workable")._parse_job({"shortcode": "ABC1", "title": "Support Engineer", "remote": True}, comp, "acme")
        self.assertEqual(wk.source, "workable")
        bh = get_engine("bamboohr")._parse_job({"id": "12", "jobOpeningName": "IT Analyst", "isRemote": False}, comp, "acme")
        self.assertEqual(bh.source, "bamboohr")
        rp = get_engine("rippling")._parse_job({"uuid": "r1", "name": "SRE"}, comp)
        self.assertEqual(rp.source, "rippling")
        dv = get_engine("dover")._parse_job({"id": "d1", "title": "Full Stack Engineer", "is_remote": True}, comp)
        self.assertEqual(dv.source, "dover")
        dbx = get_engine("darwinbox")._parse_job({"id": "x1", "title": "HR Ops", "location": "Mumbai"}, comp, "acme")
        self.assertEqual(dbx.source, "darwinbox")
        zh = get_engine("zohorecruit")._parse_job({"id": "z1", "Posting_Title": "QA Engineer", "City": "Chennai"}, comp, "acme")
        self.assertEqual(zh.source, "zohorecruit")

    def test_phase3_nl_search_and_mcp_server(self):
        flt = parse_nl_query("remote backend python roles in fintech 0-2 yoe paying >15 LPA")
        self.assertEqual(flt.work_mode, "remote")
        self.assertEqual(flt.industry, "FinTech")
        self.assertEqual(flt.min_yoe, 0)
        self.assertEqual(flt.max_yoe, 2)
        self.assertEqual(flt.min_salary_inr, 1500000)
        self.assertIn("Python", flt.skills or [])

        client = TestClient(app)
        res = client.post("/search/nl", json={"prompt": "remote backend python roles in fintech 0-2 yoe paying >15 LPA"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["parsed_filter"]["min_salary_inr"], 1500000)

        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(db_path=Path(tmpdir) / "mcp_test.db")
            catalog = CompanyCatalog()
            scraper = JobScraper(catalog=catalog, store=store)

            init_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, scraper, store, catalog)
            self.assertEqual(init_resp["result"]["serverInfo"]["name"], "jobscrap-mcp")

            tools_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, scraper, store, catalog)
            self.assertEqual(len(tools_resp["result"]["tools"]), 4)

            facets_resp = handle_mcp_request(
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_filter_facets", "arguments": {}}},
                scraper, store, catalog,
            )
            payload = json.loads(facets_resp["result"]["content"][0]["text"])
            self.assertIn("canonical_industries", payload)

    def test_egm_audit_remediation_fixes(self):
        from jobscrap.core.taxonomy import industry_matches
        from jobscrap.pipeline.enrichment import extract_country, extract_visa_sponsorship

        # 1. Word-boundary query & recursive-descent Boolean AST
        self.assertFalse(parse_query("ai").matches("available positions"))
        self.assertTrue(parse_query("(python AND go)").matches("backend python go"))
        self.assertFalse(parse_query("(python AND go)").matches("backend python"))
        self.assertTrue(parse_query("python OR (go AND rust)").matches("systems go rust"))
        self.assertFalse(parse_query("NOT (intern OR junior)").matches("junior developer", title_l="junior developer"))

        # 2. Taxonomy boundaries
        self.assertNotEqual(normalize_industry("Airlines & Aviation"), "AI & ML")
        self.assertNotEqual(normalize_industry("Events Management"), "Mobility & EV")
        self.assertFalse(industry_matches("ai", "E-Commerce & Retail"))

        # 3. Enrichment edge cases
        self.assertFalse(extract_visa_sponsorship("Visa sponsorship is not available for this role."))
        self.assertEqual(extract_country("San Francisco, U.S."), "United States")
        mid_job = JobListing(
            id="j_mid", source="greenhouse", source_type="ats", company="TestCo",
            title="Software Engineer", location="Bengaluru", url="https://x.com/1",
            description="2-5 years of experience in backend systems. Not a remote role.",
        )
        self.assertEqual(mid_job.experience_level, "mid")
        self.assertTrue(JobFilter(work_mode="onsite").matches_job(mid_job))
        self.assertFalse(JobFilter(work_mode="remote").matches_job(mid_job))

        # 4. JobFilter.companies & non-str department coercion
        self.assertFalse(JobFilter(companies=["OtherCo"]).matches_job(mid_job))
        wk_job = get_engine("workable")._parse_job(
            {"shortcode": "W1", "title": "SRE", "department": ["Platform", "Infra"], "remote": True},
            CompanyProfile(id="acme", name="Acme", domain="acme.com", careers_url="https://acme.com"),
            "acme",
        )
        self.assertEqual(wk_job.department, "Platform, Infra")
        zh_job = get_engine("zohorecruit")._parse_job(
            {"id": "Z1", "Posting_Title": "QA", "Remote_Job": "false", "Department_Name": {"name": "Quality"}},
            CompanyProfile(id="acme", name="Acme", domain="acme.com", careers_url="https://acme.com"),
            "acme",
        )
        self.assertFalse(zh_job.is_remote)
        self.assertEqual(zh_job.department, "Quality")

        # 5. NL search '3d artist' & 'ai engineer'
        nl_3d = parse_nl_query("3d artist in mumbai")
        self.assertIsNone(nl_3d.posted_within_days)
        nl_ai = parse_nl_query("ai engineer in bengaluru")
        self.assertIsNone(nl_ai.industry)

        # 6. Store SWR, payload_hash short-circuit, hiring_velocity, and API /pulse + /export/jobs
        with tempfile.TemporaryDirectory() as tmpdir:
            st = JobStore(db_path=Path(tmpdir) / "swr.db")
            new1, c1 = st.sync_company_jobs("testco", [mid_job])
            self.assertEqual(len(new1), 1)
            new2, c2 = st.sync_company_jobs("testco", [mid_job])
            self.assertEqual((len(new2), c2), (0, 0))
            self.assertTrue(st.should_skip_sync("testco", freshness_ttl_seconds=3600))
            vel = st.hiring_velocity(days=7, limit=5)
            self.assertEqual(vel[0]["company"], "TestCo")

        client = TestClient(app)
        self.assertEqual(client.get("/pulse").status_code, 200)
        self.assertEqual(client.get("/export/jobs?format=csv&limit=5").status_code, 200)
        self.assertEqual(client.get("/search?industry=FinTech&tier=1&limit=5").status_code, 200)

    def test_split_catalog_tiers_portal_type_geo_and_include_remote(self):
        cat = CompanyCatalog()
        self.assertGreaterEqual(len(cat), 3200)
        self.assertGreater(len(cat.ats_companies(tier=1)), 0)
        self.assertGreater(len(cat.ats_companies(tier=3)), 0)
        self.assertGreater(len(cat.custom_companies()), 100)

        # Verify portal_type and multi-tier filtering on JobFilter & JobStore
        ats_job = JobListing(
            id="gh_pt1", source="greenhouse", source_type="ats", company="TestCo",
            title="Backend Engineer", location="Remote", url="https://x.com/1", is_remote=True,
        )
        custom_job = JobListing(
            id="cu_pt2", source="custom", source_type="ats", company="TestCo",
            title="Support Engineer", location="Mumbai, India", url="https://x.com/2", is_remote=False,
        )
        self.assertTrue(JobFilter(portal_type="ats").matches_job(ats_job))
        self.assertFalse(JobFilter(portal_type="ats").matches_job(custom_job))
        self.assertTrue(JobFilter(portal_type="custom").matches_job(custom_job))
        self.assertTrue(JobFilter(locations=["Bengaluru"], include_remote=True).matches_job(ats_job))
        self.assertFalse(JobFilter(locations=["Bengaluru"], include_remote=False).matches_job(ats_job))
        self.assertEqual(JobFilter(tier="1,2").parsed_tiers(), [1, 2])

        with tempfile.TemporaryDirectory() as tmpdir:
            st = JobStore(db_path=Path(tmpdir) / "geo.db")
            st.sync_company_jobs("testco", [ats_job, custom_job])
            rows = st.query_jobs(JobFilter(locations=["Bengaluru"], include_remote=True, portal_type="ats"))
            self.assertEqual([r["id"] for r in rows], ["gh_pt1"])

        client = TestClient(app)
        geo_res = client.get("/geo", headers={"cf-ipcountry": "IN", "cf-ipcity": "Bengaluru"})
        self.assertEqual(geo_res.status_code, 200)
        self.assertEqual(geo_res.json()["city"], "Bengaluru")
        self.assertEqual(geo_res.json()["country"], "India")

        # Verify FTS5 companies.db includes newly added global companies & updated tiers
        fts_nv = cat.search_fts("nvidia", tier=1)
        self.assertTrue(any(c.id == "nvidia" for c in fts_nv))

        # Verify live/cached IP-geo fallback on GET /geo
        geo_live = client.get("/geo")
        self.assertEqual(geo_live.status_code, 200)
        self.assertIn(geo_live.json()["source"], ("ip_lookup", "fallback"))

        stats = client.get("/stats").json()
        self.assertIn("ats_companies_count", stats)
        self.assertIn("custom_portals_count", stats)
        self.assertIn("3", stats["tiers"])

        flt_res = client.get("/search", params={"portal_type": "ats", "tier": "1,2", "location": "Bengaluru", "include_remote": True, "limit": 5})
        self.assertEqual(flt_res.status_code, 200)

    def test_core_engine_search_and_unique_features(self):
        from jobscrap.pipeline.enrichment import score_job_match

        j = JobListing(
            id="gh_u1", source="greenhouse", source_type="ats", company="TestCo",
            title="Senior Python Backend Engineer", location="Remote", url="https://x.com/u1",
            description="Build FastAPI microservices with Kubernetes and PostgreSQL. 3-5 years experience.",
            is_remote=True,
        )
        self.assertEqual(j.work_mode, "remote")
        m = score_job_match(j, candidate_skills=["Python", "FastAPI"], candidate_yoe=4, candidate_location="Remote")
        self.assertGreaterEqual(m["match_score"], 60)
        self.assertIn("Python", m["matched_skills"])

        with tempfile.TemporaryDirectory() as tmpdir:
            st = JobStore(db_path=Path(tmpdir) / "unique.db")
            st.sync_company_jobs("testco", [j])
            rows = st.query_jobs(JobFilter(keywords=["Python"], work_mode="remote", max_age_days=7), include_snippets=True)
            self.assertEqual(len(rows), 1)
            self.assertIn("hiring_likelihood_score", rows[0])
            self.assertEqual(rows[0]["ghost_risk"], "low")
            self.assertIn("snippet", rows[0])

            w = st.add_watch("Py Watch", {"keywords": ["Python"]}, "https://example.com/hook")
            self.assertEqual(len(st.list_watches()), 1)
            self.assertTrue(st.delete_watch(w["id"]))

        client = TestClient(app)
        self.assertEqual(client.get("/search?q=remote+python+engineer&offset=0&limit=5").status_code, 200)
        rss = client.get("/search?query=engineer&format=rss&limit=3")
        self.assertEqual(rss.status_code, 200)
        self.assertIn("<rss version=\"2.0\">", rss.text)

        match_res = client.post("/match", json={"resume_text": "Python FastAPI Kubernetes 3 years experience", "limit": 5})
        self.assertEqual(match_res.status_code, 200)
        self.assertIn("Python", match_res.json()["extracted_skills"])

        w_res = client.post("/watches", json={"name": "Test Watch", "webhook_url": "https://example.com/hook", "filter": {"keywords": ["Python"]}})
        self.assertEqual(w_res.status_code, 200)
        wid = w_res.json()["id"]
        self.assertEqual(client.get("/watches").status_code, 200)
        self.assertEqual(client.delete(f"/watches/{wid}").status_code, 200)

    def test_conditional_etag_304_and_watch_dispatch(self):
        from unittest.mock import MagicMock, patch
        from jobscrap.core.exceptions import NotModifiedError
        from jobscrap.core.session import CONDITIONAL_CTX

        with tempfile.TemporaryDirectory() as tmpdir:
            st = JobStore(db_path=Path(tmpdir) / "cond.db")
            sc = JobScraper(store=st)
            st.add_watch("Py Watch", {"keywords": ["Python"]}, "https://example.com/hook")

            j_py = JobListing(
                id="gh_w1", source="greenhouse", source_type="ats", company="Sarvam AI",
                title="Python Engineer", location="Bengaluru", url="https://x.com/w1",
            )

            class FakeEngine:
                async def fetch_jobs_async(self, comp):
                    ctx = CONDITIONAL_CTX.get()
                    if ctx and ctx.get("etag") == '"v1"':
                        raise NotModifiedError("304")
                    if ctx is not None:
                        ctx["resp_etag"] = '"v1"'
                    return [j_py]

            with patch("jobscrap.scraper.get_engine", return_value=FakeEngine()), \
                 patch("jobscrap.scraper.send_webhook_alert") as mock_hook:
                res1 = sc.sync_jobs(job_filter=JobFilter(companies=["Sarvam AI"]), persist=True)
                self.assertEqual(len(res1.new_jobs), 1)
                mock_hook.assert_called_once()
                comp_id = sc.catalog.get("Sarvam AI").id
                self.assertEqual(st.get_sync_state(comp_id)["etag"], '"v1"')

                # Second sync sees stored etag '"v1"' and short-circuits on 304 NotModifiedError
                res2 = sc.sync_jobs(job_filter=JobFilter(companies=["Sarvam AI"]), persist=True)
                self.assertEqual(len(res2.new_jobs), 0)
                self.assertEqual(res2.companies_failed, 0)


if __name__ == "__main__":
    unittest.main()
