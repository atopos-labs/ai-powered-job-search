import unittest
from unittest.mock import patch

import backend.main
from audit_job_urls import general_job_metadata


class GenericJobMetadataTests(unittest.TestCase):
    @patch("job_pipeline.link_quality_jev", return_value="EXACT_REQUISITION")
    @patch("job_pipeline.page_status_jev", return_value="OPEN")
    @patch("audit_job_urls.fetch_url")
    def test_jobposting_jsonld_wins_and_excludes_navigation_and_scripts(self, fetch_url, _page_status, _link_quality):
        page = b'''<!doctype html><html><head><title>Fallback title</title>
        <script type="application/ld+json">{"@context":"https://schema.org","@graph":[
          {"@type":"JobPosting","title":"Senior API Engineer","description":"<p>Design payment APIs.</p>",
           "identifier":{"value":"REQ-42"},"hiringOrganization":{"@type":"Organization","name":"Acme Payments"},
           "jobLocation":{"address":{"addressLocality":"London","addressRegion":"England","addressCountry":"GB"}}}
        ]}</script><script>secret navigation script</script></head>
        <body><nav>Cookie policy and navigation</nav><main><h1>Other page heading</h1><p>Extra role detail.</p></main></body></html>'''
        fetch_url.return_value = (page, "https://acme.example/jobs/42", None)
        result = general_job_metadata("https://acme.example/jobs/42")
        self.assertEqual(result["metadata_source"], "jobposting_jsonld")
        self.assertEqual(result["title"], "Senior API Engineer")
        self.assertEqual(result["company"], "Acme Payments")
        self.assertFalse(result["company_inferred"])
        self.assertEqual(result["location"], "London, England, GB")
        self.assertEqual(result["requisition_id"], "REQ-42")
        self.assertIn("Design payment APIs", result["description"])
        self.assertNotIn("Cookie policy", result["description"])
        self.assertNotIn("secret navigation script", result["description"])

    @patch("job_pipeline.link_quality_jev", return_value="GENERIC_CAREER_PAGE")
    @patch("job_pipeline.page_status_jev", return_value="OPEN")
    @patch("audit_job_urls.fetch_url", return_value=(b"<html><title>Careers</title><main>Roles</main></html>", "https://acme.example/careers", None))
    def test_generic_careers_page_is_rejected(self, _fetch_url, _page_status, _link_quality):
        result = general_job_metadata("https://acme.example/careers")
        self.assertEqual(result["error"], "GENERIC_REDIRECT")
        self.assertIsNone(result["title"])
        self.assertIsNone(result["description"])

    @patch("job_pipeline.link_quality_jev", return_value="EXACT_REQUISITION")
    @patch("job_pipeline.page_status_jev", return_value="OPEN")
    @patch("audit_job_urls.fetch_url", return_value=(b"<html><head><meta property='og:title' content='Platform Developer'><meta name='description' content='Build cloud infrastructure.'></head><body><nav>Menu</nav><main><p>On call rotation.</p></main></body></html>", "https://acme.example/jobs/43", None))
    def test_page_metadata_and_main_text_are_fallbacks(self, _fetch_url, _page_status, _link_quality):
        result = general_job_metadata("https://acme.example/jobs/43")
        self.assertEqual(result["title"], "Platform Developer")
        self.assertEqual(result["description"], "Build cloud infrastructure.")
        self.assertNotIn("Menu", result["description"])
        self.assertEqual(result["metadata_source"], "page_metadata_and_main")


if __name__ == "__main__":
    unittest.main()
