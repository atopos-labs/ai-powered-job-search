import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import backend.main as app_main
from backend.repositories.job_repository import JobRepository
from backend.services.imported_role_verification import ImportedRoleVerificationError, ImportedRoleVerificationService
from backend.services.manual_job_import import ManualJobImportService
from backend.schemas import ManualJobLinkImportRequest
from pipeline.scripts import job_pipeline


class ImportedRoleVerificationTests(unittest.TestCase):
    def _services(self, root: Path):
        repository = JobRepository(root, job_pipeline)
        importer = ManualJobImportService(repository, job_pipeline, lambda _job: (None, None, None, "NO_FETCHER"))
        metadata = {
            "title": "Senior Software Engineer", "description": "The role offers UK visa sponsorship.",
            "company": "Wise Limited", "company_inferred": False, "requisition_id": "123",
            "final_url": "https://jobs.smartrecruiters.com/oneclick-ui/company/Wise/publication/123",
            "metadata_source": "smartrecruiters_api", "error": None,
        }

        def fetcher(_record):
            return metadata

        def audit_builder(record, current_metadata):
            updated = dict(record)
            updated.update({
                "company": current_metadata["company"], "title": current_metadata["title"],
                "description_text": current_metadata["description"], "link_quality": "EXACT_REQUISITION",
                "posting_status": "OPEN", "application_eligible": True,
                "audit": {"checked_at": "2026-10-09T10:00:00+05:30", "result": "OPEN"},
                "source": {**record.get("source", {}), "verification": {"source": "fixture"}},
                "decision_history": [*record.get("decision_history", []), {"at": "2026-10-09T10:00:00+05:30", "application_eligible": True}],
            })
            return {"record": updated}

        service = ImportedRoleVerificationService(repository, job_pipeline, fetcher, audit_builder)
        return repository, importer, service

    def test_preview_does_not_write_and_save_updates_snapshots_not_application_history(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository, importer, service = self._services(root)
            saved = importer.import_link(ManualJobLinkImportRequest(
                country_code="UK",
                apply_url="https://jobs.smartrecruiters.com/oneclick-ui/company/Wise/publication/123",
                company="Wise", title="Imported title", description="Manual description.",
            ))
            checkpoints = job_pipeline.read_json(repository.checkpoints_path)
            app = checkpoints["applications"][saved["job_id"]]
            app["notes"] = [{"text": "Keep this note"}]
            job_pipeline.write_json(repository.checkpoints_path, checkpoints)
            registry_before = job_pipeline.read_json(repository.registry_path)
            batches = list(repository.jobs_dir.glob("uk_jobs_*_manual*.json"))
            batch_before = job_pipeline.read_json(batches[0])

            preview = service.preview(saved["job_id"])

            self.assertEqual(preview["outcome"], "ELIGIBLE")
            self.assertEqual(job_pipeline.read_json(repository.registry_path), registry_before)
            self.assertEqual(job_pipeline.read_json(batches[0]), batch_before)

            result = service.save(saved["job_id"], preview["preview_token"])
            persisted = job_pipeline.read_json(repository.registry_path)["records"]
            record = next(item for item in persisted.values() if item["job_id"] == saved["job_id"])
            updated_batch = next(item for item in job_pipeline.read_json(batches[0]) if item["job_id"] == saved["job_id"])
            application = job_pipeline.read_json(repository.checkpoints_path)["applications"][saved["job_id"]]
            self.assertTrue(result["application_eligible"])
            self.assertTrue(record["application_eligible"])
            self.assertEqual(updated_batch["title"], "Senior Software Engineer")
            self.assertEqual(application["status"], "SHORTLISTED")
            self.assertEqual(application["notes"], [{"text": "Keep this note"}])

            with self.assertRaises(ImportedRoleVerificationError):
                service.save(saved["job_id"], preview["preview_token"])

    def test_preview_requires_supported_exact_uk_posting(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository, importer, service = self._services(root)
            saved = importer.import_link(ManualJobLinkImportRequest(
                country_code="CA", apply_url="https://jobs.example.com/job/123",
                company="Example", title="Engineer", description="Build software.",
            ))
            with self.assertRaises(ImportedRoleVerificationError) as raised:
                service.preview(saved["job_id"])
            self.assertEqual(raised.exception.status_code, 422)

    def test_preview_rejects_closed_posting_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository, importer, service = self._services(root)
            saved = importer.import_link(ManualJobLinkImportRequest(
                country_code="UK", apply_url="https://jobs.smartrecruiters.com/oneclick-ui/company/Wise/publication/123",
                company="Wise", title="Engineer", description="Manual description.",
            ))
            service.metadata_fetcher = lambda _record: {"error": "HTTP_404"}
            with self.assertRaises(ImportedRoleVerificationError) as raised:
                service.preview(saved["job_id"])
            self.assertIn("CLOSED", raised.exception.detail)
            record = next(item for item in job_pipeline.read_json(repository.registry_path)["records"].values() if item["job_id"] == saved["job_id"])
            self.assertFalse(record["application_eligible"])
            self.assertEqual(record["posting_status"], "UNVERIFIED")

    def test_policy_builder_does_not_promote_employer_capability_without_role_sponsorship(self):
        base = {
            "company": "Wise Limited", "title": "Senior Engineer", "exact_apply_url": "https://jobs.smartrecruiters.com/oneclick-ui/company/Wise/publication/123",
            "posting_status": "OPEN", "application_eligible": True, "hard_disqualifiers": [],
            "eligibility": {"overall": "PASS", "reasons": []},
            "sponsorship": {"status": "EMPLOYER_CAPABLE", "visa_sponsorship": {"status": "UNKNOWN"}, "unresolved_questions": [], "evidence": []},
            "fit": {"score": 90}, "decision_history": [{"application_eligible": True, "reasons": []}], "source": {},
        }
        metadata = {"company": "Wise Limited", "company_inferred": False, "title": "Senior Engineer", "description": "Build software.", "metadata_source": "fixture"}
        with (
            patch("candidate_config.load_candidate_profile", return_value={}),
            patch.object(app_main, "read_json", return_value={"application_thresholds": {"minimum_fit_score": 70}}),
            patch.object(app_main, "load_uk_sponsors", return_value=({"wise"}, "https://example.gov/sponsors")),
            patch.object(app_main, "audit_record", return_value=(base, "OPEN")),
        ):
            result = app_main._build_imported_role_audit({"company": "Wise", "source": {}}, metadata)["record"]
        self.assertFalse(result["application_eligible"])
        self.assertIn("ROLE_SPONSORSHIP_NOT_CONFIRMED", result["hard_disqualifiers"])

    def test_policy_builder_allows_promotion_only_with_exact_role_and_employer_evidence(self):
        base = {
            "company": "Wise Limited", "title": "Senior Engineer", "exact_apply_url": "https://jobs.smartrecruiters.com/oneclick-ui/company/Wise/publication/123",
            "posting_status": "OPEN", "application_eligible": True, "hard_disqualifiers": [],
            "eligibility": {"overall": "PASS", "reasons": []},
            "sponsorship": {"status": "ROLE_CONFIRMED", "visa_sponsorship": {"status": "CONFIRMED"}, "unresolved_questions": [], "evidence": []},
            "fit": {"score": 90}, "decision_history": [{"application_eligible": True, "reasons": []}], "source": {},
        }
        metadata = {"company": "Wise Limited", "company_inferred": False, "title": "Senior Engineer", "description": "Build software.", "metadata_source": "fixture"}
        with (
            patch("candidate_config.load_candidate_profile", return_value={}),
            patch.object(app_main, "read_json", return_value={"application_thresholds": {"minimum_fit_score": 70}}),
            patch.object(app_main, "load_uk_sponsors", return_value=({"wise"}, "https://example.gov/sponsors")),
            patch.object(app_main, "audit_record", return_value=(base, "OPEN")),
        ):
            result = app_main._build_imported_role_audit({"company": "Wise", "source": {}}, metadata)["record"]
        self.assertTrue(result["application_eligible"])
        self.assertEqual(result["legal_employer_name"], "Wise Limited")


if __name__ == "__main__":
    unittest.main()
