import json
import unittest
from unittest.mock import patch

import backend.main  # Establishes the supported pipeline import path before CLI modules load.
from audit_job_urls import fetch_details, fetch_job_metadata


ASHBY_JOB_ID = "12345678-1234-1234-1234-123456789012"
ASHBY_POSTING_URL = f"https://jobs.ashbyhq.com/acme/{ASHBY_JOB_ID}"


def ashby_posting_html(job_id: str) -> bytes:
    schema = {
        "@type": "JobPosting",
        "identifier": {"value": job_id},
        "title": "Staff Engineer",
        "description": "<p>Build distributed systems.</p>",
        "hiringOrganization": {"name": "Acme Systems"},
        "jobLocation": {"address": {
            "addressLocality": "Amsterdam", "addressRegion": "Netherlands", "addressCountry": "Netherlands",
        }},
    }
    return f'<script type="application/ld+json">{json.dumps(schema)}</script>'.encode()


class ManualJobMetadataTests(unittest.TestCase):
    @patch("audit_job_urls.fetch_json")
    def test_smartrecruiters_oneclick_extracts_company_location_and_requisition(self, fetch_json):
        fetch_json.return_value = ({
            "id": "ea054cb2-518d-4ae0-a080-74f0927e2cc1",
            "refNumber": "WISE-PE-421",
            "name": "Senior Product Engineer",
            "company": {"name": "Wise", "identifier": "Wise"},
            "location": {"city": "London", "region": "England", "country": "gb"},
            "jobAd": {"sections": {"jobDescription": {"text": "Build payment products."}}},
        }, None, None)
        result = fetch_job_metadata({
            "exact_apply_url": "https://jobs.smartrecruiters.com/oneclick-ui/company/Wise/publication/ea054cb2-518d-4ae0-a080-74f0927e2cc1?sid=tracking",
        })
        self.assertEqual(result["company"], "Wise")
        self.assertFalse(result["company_inferred"])
        self.assertEqual(result["title"], "Senior Product Engineer")
        self.assertEqual(result["location"], "London, England, GB")
        self.assertEqual(result["requisition_id"], "WISE-PE-421")
        self.assertIn("Build payment products", result["description"])
        self.assertIn("/companies/Wise/postings/ea054cb2-518d-4ae0-a080-74f0927e2cc1", fetch_json.call_args.args[0])

    @patch("audit_job_urls.fetch_json")
    def test_greenhouse_returns_location_and_keeps_slug_company_inferred(self, fetch_json):
        fetch_json.return_value = ({
            "id": 12345, "title": "Senior Engineer", "content": "Build systems.",
            "location": {"name": "London, United Kingdom"},
        }, None, None)
        result = fetch_job_metadata({"exact_apply_url": "https://boards.greenhouse.io/acme/jobs/12345"})
        self.assertEqual(result["company"], "Acme")
        self.assertTrue(result["company_inferred"])
        self.assertEqual(result["location"], "London, United Kingdom")
        self.assertEqual(result["requisition_id"], "12345")

    @patch("audit_job_urls.fetch_json")
    def test_lever_returns_location_and_requisition(self, fetch_json):
        fetch_json.return_value = ({
            "id": "job-uuid-1234567890123456", "text": "Platform Engineer",
            "descriptionPlain": "Operate cloud services.",
            "categories": {"location": "Remote - UK"},
        }, None, None)
        result = fetch_job_metadata({"exact_apply_url": "https://jobs.lever.co/example/job-uuid-1234567890123456"})
        self.assertEqual(result["company"], "Example")
        self.assertEqual(result["location"], "Remote - UK")
        self.assertEqual(result["requisition_id"], "job-uuid-1234567890123456")

    @patch("audit_job_urls.fetch_json")
    def test_ashby_returns_location_and_exact_requisition(self, fetch_json):
        job_id = "12345678-1234-1234-1234-123456789012"
        fetch_json.return_value = ({"jobs": [{
            "id": job_id, "title": "Staff Engineer", "location": "Dublin, Ireland",
            "descriptionPlain": "Build distributed systems.", "jobUrl": "https://jobs.ashbyhq.com/acme/" + job_id,
        }]}, None, None)
        result = fetch_job_metadata({"exact_apply_url": f"https://jobs.ashbyhq.com/acme/{job_id}"})
        self.assertEqual(result["company"], "Acme")
        self.assertEqual(result["location"], "Dublin, Ireland")
        self.assertEqual(result["requisition_id"], job_id)

    @patch("audit_job_urls.fetch_json")
    @patch("audit_job_urls.fetch_url")
    def test_ashby_application_reads_exact_posting_and_keeps_original_link(self, fetch_url, fetch_json):
        fetch_url.return_value = (ashby_posting_html(ASHBY_JOB_ID), ASHBY_POSTING_URL, None)
        application_url = ASHBY_POSTING_URL + "/Application?utm_source=fixture"
        result = fetch_job_metadata({"exact_apply_url": application_url})
        self.assertEqual(result["title"], "Staff Engineer")
        self.assertEqual(result["company"], "Acme Systems")
        self.assertEqual(result["location"], "Amsterdam, Netherlands")
        self.assertEqual(result["requisition_id"], ASHBY_JOB_ID)
        self.assertEqual(result["description"], "Build distributed systems.")
        self.assertEqual(result["final_url"], application_url)
        self.assertIsNone(result["error"])
        self.assertFalse(result["company_inferred"])
        self.assertEqual(fetch_url.call_args.args[0], ASHBY_POSTING_URL)
        fetch_json.assert_not_called()

    @patch("audit_job_urls.fetch_json", return_value=(None, None, "RESPONSE_TOO_LARGE"))
    @patch("audit_job_urls.fetch_url")
    def test_ashby_posting_uses_exact_page_when_the_board_is_oversized(self, fetch_url, fetch_json):
        fetch_url.return_value = (ashby_posting_html(ASHBY_JOB_ID), ASHBY_POSTING_URL, None)
        result = fetch_job_metadata({"exact_apply_url": ASHBY_POSTING_URL})
        self.assertEqual(result["metadata_source"], "jobposting_jsonld")
        self.assertEqual(result["title"], "Staff Engineer")
        self.assertEqual(result["final_url"], ASHBY_POSTING_URL)
        self.assertIsNone(result["error"])
        fetch_json.assert_called_once()
        fetch_url.assert_called_once()

    @patch("audit_job_urls.fetch_json", return_value=(None, None, "RESPONSE_TOO_LARGE"))
    @patch("audit_job_urls.fetch_url")
    def test_saved_ashby_application_uses_exact_page_when_the_board_is_oversized(self, fetch_url, fetch_json):
        fetch_url.return_value = (ashby_posting_html(ASHBY_JOB_ID), ASHBY_POSTING_URL, None)
        application_url = ASHBY_POSTING_URL + "/application?utm_source=fixture"
        result = fetch_details({"exact_apply_url": application_url})
        self.assertEqual(result, ("Staff Engineer", "Build distributed systems.", application_url, None))
        fetch_json.assert_called_once()
        self.assertEqual(fetch_url.call_args.args[0], ASHBY_POSTING_URL)

    @patch("audit_job_urls.fetch_json")
    @patch("audit_job_urls.fetch_url", return_value=(None, None, "HTTP_403"))
    def test_ashby_lookalike_host_uses_generic_reader(self, fetch_url, fetch_json):
        url = f"https://jobs.ashbyhq.com.example.com/acme/{ASHBY_JOB_ID}/application"
        result = fetch_job_metadata({"exact_apply_url": url})
        self.assertEqual(result["error"], "HTTP_403")
        self.assertEqual(fetch_url.call_args.args[0], url)
        fetch_json.assert_not_called()

    @patch("audit_job_urls.fetch_json")
    @patch("audit_job_urls.fetch_url")
    def test_ashby_rejects_structured_details_for_a_different_requisition(self, fetch_url, fetch_json):
        fetch_url.return_value = (
            ashby_posting_html("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"), ASHBY_POSTING_URL, None,
        )
        fetch_json.return_value = ({"jobs": [{
            "id": ASHBY_JOB_ID, "title": "Board title", "descriptionPlain": "Board job description.",
            "jobUrl": ASHBY_POSTING_URL,
        }]}, None, None)
        application_url = ASHBY_POSTING_URL + "/application"
        result = fetch_job_metadata({"exact_apply_url": application_url})
        self.assertEqual(result["title"], "Board title")
        self.assertEqual(result["metadata_source"], "ashby_job_board_api")
        self.assertEqual(result["final_url"], application_url)
        fetch_json.assert_called_once()


if __name__ == "__main__":
    unittest.main()
