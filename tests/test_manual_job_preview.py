
from test_support import IsolatedTestCase
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

from backend.repositories.job_repository import JobRepository
from backend.services.manual_job_import import ManualJobImportService
from pipeline.scripts import job_pipeline

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "pipeline" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
import audit_job_urls


class ManualJobPreviewTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        root = self.root
        self.service = ManualJobImportService(JobRepository(root, job_pipeline), job_pipeline, lambda _job: (None, None, None, "NO_FETCHER"))

    def test_complete_extraction_is_distinguished_from_inferred_company(self):
        fetch = Mock(return_value=("Platform Engineer", "Build reliable systems.", "https://jobs.example.com/role/1", None))
        self.service.fetch_job_details = fetch

        preview = self.service.preview_link("UK", "https://jobs.example.com/role/1")

        self.assertEqual(preview["extraction_status"], "complete")
        self.assertEqual(preview["extracted_fields"], ["title", "description"])
        self.assertTrue(preview["extracted"])
        self.assertTrue(preview["company_inferred"])

    def test_company_from_ats_is_not_marked_inferred(self):
        self.service.fetch_job_metadata = Mock(return_value={
            "title": "Platform Engineer", "description": "Build reliable systems.",
            "company": "Wise", "company_inferred": False, "location": "London",
            "final_url": "https://jobs.smartrecruiters.com/Wise/123", "metadata_source": "smartrecruiters_api",
        })

        preview = self.service.preview_link("UK", "https://jobs.smartrecruiters.com/Wise/123")

        self.assertEqual(preview["company"], "Wise")
        self.assertFalse(preview["company_inferred"])
        self.assertFalse(preview["cached"])

    def test_smartrecruiters_oneclick_wise_url_uses_public_posting_api(self):
        payload = {
            "name": "Senior Product Engineer - Partner Experience",
            "company": {"name": "Wise"},
            "location": {"city": "London", "country": "GB"},
            "jobAd": {"sections": {"jobDescription": {"text": "Build payment products."}}},
            "refNumber": "REQ-123",
        }
        with unittest.mock.patch.object(audit_job_urls, "fetch_json", return_value=(payload, None, None)) as fetch:
            metadata = audit_job_urls.fetch_job_metadata({
                "exact_apply_url": "https://jobs.smartrecruiters.com/oneclick-ui/company/Wise/publication/ea054cb2-518d-4ae0-a080-74f0927e2cc1?dcr_ci=Wise&sid=test",
            })

        self.assertEqual(metadata["title"], payload["name"])
        self.assertEqual(metadata["company"], "Wise")
        self.assertEqual(metadata["location"], "London, GB")
        self.assertIn("Build payment products", metadata["description"])
        self.assertFalse(metadata["company_inferred"])
        self.assertIn("/companies/Wise/postings/ea054cb2-518d-4ae0-a080-74f0927e2cc1", fetch.call_args.args[0])

    def test_preview_cache_returns_age_and_avoids_second_fetch(self):
        fetch = Mock(return_value=("Platform Engineer", "Build reliable systems.", "https://jobs.example.com/role/1", None))
        self.service.fetch_job_details = fetch

        first = self.service.preview_link("UK", "https://jobs.example.com/role/1")
        second = self.service.preview_link("UK", "https://jobs.example.com/role/1")

        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertGreaterEqual(second["cache_age_seconds"], 0)
        self.assertEqual(fetch.call_count, 1)

    def test_bulk_preview_reports_each_outcome_and_deduplicates_urls(self):
        self.service.fetch_job_details = Mock(side_effect=[
            ("Platform Engineer", "Build reliable systems.", "https://jobs.example.com/role/1", None),
            (None, None, None, "HTTP_403"),
        ])

        result = self.service.preview_links("UK", [
            "https://jobs.example.com/role/1", "https://blocked.example.com/role/2",
            "https://jobs.example.com/role/1",
        ])

        self.assertEqual(result["requested_count"], 3)
        self.assertEqual(result["previewed_count"], 3)  # Fetch failures are still returned as reviewable outcomes.
        self.assertEqual(result["request_error_count"], 0)
        self.assertEqual(result["needs_manual_count"], 1)
        self.assertEqual(len(result["results"]), 3)
        self.assertTrue(result["results"][1]["ok"])
        self.assertEqual(result["results"][1]["preview"]["extraction_status"], "failed")
        self.assertTrue(result["results"][2]["preview"]["cached"])

    def test_partial_extraction_is_reported_as_partial(self):
        fetch = Mock(return_value=("Platform Engineer", None, "https://jobs.example.com/role/1", None))
        self.service.fetch_job_details = fetch

        preview = self.service.preview_link("UK", "https://jobs.example.com/role/1")

        self.assertEqual(preview["extraction_status"], "partial")
        self.assertEqual(preview["extracted_fields"], ["title"])
        self.assertIn("missing fields", preview["extraction_message"])

    def test_failed_extraction_does_not_count_url_slug_fallback_as_extracted(self):
        fetch = Mock(return_value=(None, None, "https://jobs.example.com/role/platform-engineer-1", "HTTP_403"))
        self.service.fetch_job_details = fetch

        preview = self.service.preview_link("UK", "https://jobs.example.com/role/platform-engineer-1")

        self.assertEqual(preview["title"], "platform engineer 1")
        self.assertEqual(preview["extraction_status"], "failed")
        self.assertFalse(preview["extracted"])
        self.assertEqual(preview["extraction_error"], "HTTP_403")

    def test_ashby_form_segment_is_not_shown_as_the_role_title(self):
        url = "https://jobs.ashbyhq.com/acme/12345678-1234-1234-1234-123456789012/application"
        self.service.fetch_job_metadata = Mock(return_value={
            "company": "Acme", "company_inferred": True, "error": "RESPONSE_TOO_LARGE",
        })
        preview = self.service.preview_link("NL", url)
        self.assertEqual(preview["title"], "")
        self.assertEqual(preview["company"], "Acme")
        self.assertEqual(preview["extraction_status"], "failed")
        self.assertEqual(preview["extraction_error"], "RESPONSE_TOO_LARGE")
        self.assertIn("too much data to read", preview["extraction_message"])
        self.assertIn("verify the role details manually", preview["extraction_message"])


if __name__ == "__main__":
    unittest.main()
