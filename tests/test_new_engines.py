"""Unit tests for the 12 newly added ATS engines (24 total)."""

import unittest
from jobscrap.core.models import CompanyProfile
from jobscrap.engines import ENGINES, get_engine, is_supported


def _co(ats: str, ident: str = "acme", url: str = "") -> CompanyProfile:
    return CompanyProfile(
        id=f"test-{ats}",
        name="Acme Corp",
        domain="acme.com",
        careers_url=url or f"https://acme.com/{ats}",
        ats_type=ats,
        ats_identifier=ident,
    )


class TestNewAtsEngines(unittest.TestCase):
    def test_all_12_engines_registered(self):
        expected = [
            "personio", "recruitee", "breezy", "teamtailor",
            "paylocity", "paycom", "ukg", "dayforce",
            "icims", "oraclecloud", "taleo", "successfactors",
        ]
        for name in expected:
            self.assertTrue(is_supported(name), name)
            eng = get_engine(name)
            self.assertEqual(eng.name, name)
        self.assertGreaterEqual(len(ENGINES), 24)

    def test_personio_xml(self):
        xml = """<workzag-jobs><position>
            <id>123</id><name>Backend Engineer</name><office>Berlin</office>
            <department>Engineering</department><employmentType>permanent</employmentType>
            <createdAt>2026-12-01</createdAt>
            <jobDescriptions><jobDescription><value>&lt;p&gt;Python role&lt;/p&gt;</value></jobDescription></jobDescriptions>
        </position></workzag-jobs>"""
        jobs = get_engine("personio").parse_xml(xml, _co("personio"))
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source, "personio")
        self.assertEqual(jobs[0].title, "Backend Engineer")
        self.assertEqual(jobs[0].location, "Berlin")
        self.assertIn("Python role", jobs[0].description)

    def test_recruitee_parse(self):
        item = {
            "id": 99, "slug": "qa-eng", "title": "QA Engineer",
            "city": "Amsterdam", "country": "NL", "remote": True,
            "department": "Quality", "careers_url": "https://acme.recruitee.com/o/qa-eng",
            "published_at": "2026-12-10T00:00:00Z",
        }
        job = get_engine("recruitee")._parse_job(item, _co("recruitee"))
        self.assertEqual(job.source, "recruitee")
        self.assertTrue(job.is_remote)
        self.assertEqual(job.department, "Quality")

    def test_breezy_parse(self):
        item = {
            "id": "b1", "friendly_id": "sre", "name": "SRE",
            "location": {"name": "Remote - US", "is_remote": True},
            "type": {"name": "Full-Time"}, "department": "Infra",
        }
        job = get_engine("breezy")._parse_job(item, _co("breezy"))
        self.assertEqual(job.source, "breezy")
        self.assertTrue(job.is_remote)

    def test_teamtailor_rss(self):
        rss = """<rss xmlns:tt="https://teamtailor.com/locations"><channel><item>
            <title>Product Designer</title><link>https://acme.teamtailor.com/jobs/77</link>
            <guid>https://acme.teamtailor.com/jobs/77</guid>
            <pubDate>Mon, 01 Dec 2026 00:00:00 GMT</pubDate>
            <tt:department>Design</tt:department>
            <tt:location><tt:city>Stockholm</tt:city></tt:location>
        </item></channel></rss>"""
        jobs = get_engine("teamtailor").parse_rss(rss, _co("teamtailor"))
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source, "teamtailor")
        self.assertEqual(jobs[0].location, "Stockholm")
        self.assertEqual(jobs[0].department, "Design")

    def test_ukg_parse(self):
        co = _co("ukg", ident="recruiting.ultipro.com:ACME1:board-uuid")
        item = {
            "Id": "u1", "Title": "IT Support Specialist",
            "Locations": [{"Address": {"City": "Austin", "State": {"Code": "TX"}, "Country": {"Code": "US"}}}],
            "JobCategoryName": "IT", "PostedDate": "2026-12-05T00:00:00Z",
        }
        job = get_engine("ukg")._parse_job(item, co, "recruiting.ultipro.com", "ACME1", "board-uuid")
        self.assertEqual(job.source, "ukg")
        self.assertEqual(job.location, "Austin, TX, US")

    def test_oraclecloud_parse(self):
        co = _co("oraclecloud", ident="2Feexs.fa.us2.oraclecloud.com")
        payload = {"items": [{"requisitionList": [{
            "Id": "42", "Title": "Cloud Architect", "PrimaryLocation": "Bengaluru, India",
            "WorkplaceType": "REMOTE", "JobFamily": "Cloud", "PostedDate": "2026-12-08",
        }]}]}
        jobs = get_engine("oraclecloud")._parse_items(payload, co)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source, "oraclecloud")
        self.assertTrue(jobs[0].is_remote)
        self.assertIn("eexs.fa.us2.oraclecloud.com", jobs[0].url)

    def test_html_jsonld_and_fallbacks(self):
        jsonld_html = '''<html><head><script type="application/ld+json">
        {"@type":"JobPosting","title":"Security Analyst","identifier":"s1",
         "url":"/job/s1","datePosted":"2026-12-12","employmentType":"FULL_TIME",
         "jobLocation":{"address":{"addressLocality":"London","addressCountry":"GB"}}}
        </script></head></html>'''
        for name in ("paylocity", "paycom", "dayforce", "icims", "taleo", "successfactors"):
            jobs = get_engine(name).parse_html(jsonld_html, _co(name))
            self.assertEqual(len(jobs), 1, name)
            self.assertEqual(jobs[0].source, name, name)
            self.assertEqual(jobs[0].title, "Security Analyst", name)

        # Verify Paylocity pageData fallback
        pl_html = '<script>window.pageData = {"Jobs":[{"JobId":"7","JobTitle":"Data Analyst","JobLocation":{"City":"Chicago","State":"IL"}}]};</script>'
        pl_jobs = get_engine("paylocity").parse_html(pl_html, _co("paylocity"))
        self.assertEqual(len(pl_jobs), 1)
        self.assertEqual(pl_jobs[0].location, "Chicago, IL")

        # Verify iCIMS link fallback
        ic_html = '<a href="/jobs/555/support-engineer/job">Support Engineer</a>'
        ic_jobs = get_engine("icims").parse_html(ic_html, _co("icims"))
        self.assertEqual(len(ic_jobs), 1)
        self.assertEqual(ic_jobs[0].title, "Support Engineer")

        # Verify SuccessFactors link fallback
        sf_html = '<a class="jobTitle-link" href="/job/Berlin-Java-Dev/999/">Java Dev</a>'
        sf_jobs = get_engine("successfactors").parse_html(sf_html, _co("successfactors"))
        self.assertEqual(len(sf_jobs), 1)
        self.assertEqual(sf_jobs[0].title, "Java Dev")


if __name__ == "__main__":
    unittest.main()
