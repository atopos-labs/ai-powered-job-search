
from test_support import IsolatedTestCase
import unittest

from backend.repositories.job_repository import JobRepository
from backend.schemas import CapturedJobImportRequest
from backend.services.manual_job_import import ManualJobImportService
from pipeline.scripts import job_pipeline


class CaptureJobTextTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.repository = JobRepository(self.root, job_pipeline)
        self.service = ManualJobImportService(self.repository, job_pipeline, lambda _job: (None, None, None, "NO_FETCHER"))

    def test_preview_returns_field_provenance_and_does_not_retain_raw_input(self):
        raw = "Company: Example Systems\nTitle: Platform Engineer\nLocation: London\nDescription:\nBuild reliable APIs and platform services."
        preview = self.service.preview_captured_text("UK", raw)
        self.assertEqual(preview["company"], "Example Systems")
        self.assertEqual(preview["title"], "Platform Engineer")
        self.assertEqual(preview["location"], "London")
        self.assertEqual(preview["provenance"]["company"]["confidence"], "high")
        self.assertFalse(preview["input_retained"])
        self.assertEqual(self.repository.latest_records("ALL"), [])

    def test_text_only_import_is_saved_and_idempotent_not_applied(self):
        request = CapturedJobImportRequest(country_code="UK", company="Example Systems", title="Platform Engineer", description="Build reliable APIs.", location="London")
        first = self.service.import_captured_text(request)
        second = self.service.import_captured_text(request)
        self.assertFalse(first["duplicate"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(first["application_status"], "shortlisted")
        registry = job_pipeline.read_json(self.repository.registry_path)
        record = next(record for record in registry["records"].values() if record["job_id"] == first["job_id"])
        self.assertEqual(record["source"]["capture_method"], "pasted_text")
        self.assertEqual(record["exact_apply_url"], "")
        self.assertNotIn("Company: Example", str(record))
        applications = job_pipeline.read_json(self.repository.checkpoints_path)["applications"]
        self.assertEqual(applications[first["job_id"]]["status"], "SHORTLISTED")

    def test_capture_with_url_uses_canonical_link_import_and_saved_stage(self):
        request = CapturedJobImportRequest(country_code="UK", apply_url="https://jobs.example.com/role/42", company="Example Systems", title="Platform Engineer", description="Build reliable APIs.")
        result = self.service.import_captured_text(request)
        record = next(record for record in job_pipeline.read_json(self.repository.registry_path)["records"].values() if record["job_id"] == result["job_id"])
        self.assertEqual(result["application_status"], "shortlisted")
        self.assertEqual(record["source"]["capture_method"], "pasted_text")
        self.assertEqual(record["exact_apply_url"], request.apply_url)


if __name__ == "__main__":
    unittest.main()
