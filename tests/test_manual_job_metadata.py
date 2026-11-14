import unittest
from unittest.mock import patch

import backend.main  # Establishes the supported pipeline import path before CLI modules load.
from audit_job_urls import fetch_job_metadata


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


if __name__ == "__main__":
    unittest.main()
