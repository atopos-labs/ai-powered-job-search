import tempfile
import unittest
from pathlib import Path

from backend.repositories.job_repository import JobRepository
from backend.schemas import ManualJobLinkImportRequest, ManualJobMetadataRefreshRequest
from backend.services.manual_job_import import ManualJobImportError, ManualJobImportService
from pipeline.scripts import job_pipeline


class ManualJobImportTransactionTests(unittest.TestCase):
    def test_link_import_commits_registry_batch_and_saved_stage_together(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = JobRepository(root, job_pipeline)
            service = ManualJobImportService(repository, job_pipeline, lambda _job: (None, None, None, "NO_FETCHER"))
            request = ManualJobLinkImportRequest(
                country_code="UK",
                apply_url="https://jobs.example.com/postings/backend-engineer-731",
                company="Example Systems",
                title="Backend Engineer",
                description="Build and operate backend services.",
                location="London",
                original_apply_url="https://jobs.example.com/postings/backend-engineer-731?ref=mail",
            )

            result = service.import_link(request)
            registry = job_pipeline.read_json(repository.registry_path)
            checkpoints = job_pipeline.read_json(repository.checkpoints_path)
            batch_files = list(repository.jobs_dir.glob("uk_jobs_*_manual*.json"))

            self.assertEqual(result["application_status"], "shortlisted")
            self.assertEqual(len(registry["records"]), 1)
            self.assertEqual(checkpoints["applications"][result["job_id"]]["status"], "SHORTLISTED")
            self.assertTrue(checkpoints["applications"][result["job_id"]]["saved_at"])
            self.assertEqual(registry["records"][next(iter(registry["records"]))]["saved_at"], checkpoints["applications"][result["job_id"]]["saved_at"])
            self.assertEqual(len(batch_files), 1)
            self.assertEqual(job_pipeline.read_json(batch_files[0])[0]["job_id"], result["job_id"])
            self.assertEqual(
                next(iter(job_pipeline.read_json(repository.registry_path)["records"].values()))["source"]["original_url"],
                request.original_apply_url,
            )

            duplicate = service.import_link(request)
            self.assertTrue(duplicate["duplicate"])
            self.assertEqual(duplicate["job_id"], result["job_id"])
            self.assertEqual(len(job_pipeline.read_json(repository.registry_path)["records"]), 1)
            self.assertEqual(len(list(repository.jobs_dir.glob("uk_jobs_*_manual*.json"))), 1)

    def test_same_ats_requisition_across_markets_opens_existing_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = JobRepository(root, job_pipeline)
            service = ManualJobImportService(repository, job_pipeline, lambda _job: (None, None, None, "NO_FETCHER"))
            original = ManualJobLinkImportRequest(
                country_code="UK", apply_url="https://jobs.smartrecruiters.com/oneclick-ui/company/Wise/publication/req-1",
                company="Wise", title="Engineer", description="Build systems.", location="London",
            )
            saved = service.import_link(original)
            other_market = ManualJobLinkImportRequest(
                country_code="CA", apply_url=original.apply_url, company="Wise", title="Engineer",
                description="Build systems.", location="Toronto",
            )
            duplicate = service.import_link(other_market)
            self.assertTrue(duplicate["duplicate"])
            self.assertEqual(duplicate["job_id"], saved["job_id"])
            self.assertEqual(duplicate["country_code"], "UK")
            self.assertEqual(len(job_pipeline.read_json(repository.registry_path)["records"]), 1)

    def test_explicit_metadata_refresh_preserves_application_stage_and_notes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = JobRepository(root, job_pipeline)
            service = ManualJobImportService(repository, job_pipeline, lambda _job: (None, None, None, "NO_FETCHER"))
            saved = service.import_link(ManualJobLinkImportRequest(
                country_code="UK", apply_url="https://jobs.example.com/role/req-7", company="Example",
                title="Original title", description="Old description.", already_applied=True,
            ))
            checkpoints = job_pipeline.read_json(repository.checkpoints_path)
            application = checkpoints["applications"][saved["job_id"]]
            application["notes"] = [{"text": "Keep my note"}]
            job_pipeline.write_json(repository.checkpoints_path, checkpoints)
            refreshed = service.refresh_existing_metadata(saved["job_id"], ManualJobMetadataRefreshRequest(
                company="Example Inc", title="Updated title", description="Current description.",
                location="London", original_apply_url="https://jobs.example.com/role/req-7?ref=mail",
                final_url="https://jobs.example.com/role/req-7", metadata_source="test_fixture",
            ))
            stored = job_pipeline.read_json(repository.registry_path)["records"]
            record = next(item for item in stored.values() if item["job_id"] == saved["job_id"])
            persisted_application = job_pipeline.read_json(repository.checkpoints_path)["applications"][saved["job_id"]]
            self.assertEqual(refreshed["job"]["title"], "Updated title")
            self.assertEqual(record["description_text"], "Current description.")
            self.assertEqual(persisted_application["status"], "SUBMITTED")
            self.assertEqual(persisted_application["notes"], [{"text": "Keep my note"}])
            self.assertEqual(len(persisted_application["status_history"]), 1)
            self.assertEqual(record["source"]["metadata_refreshes"][-1]["updated_fields"], ["company", "title", "location", "description"])

    def test_link_import_returns_identity_market_and_applied_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = JobRepository(root, job_pipeline)
            service = ManualJobImportService(repository, job_pipeline, lambda _job: (None, None, None, "NO_FETCHER"))
            request = ManualJobLinkImportRequest(
                country_code="DE",
                apply_url="https://jobs.example.com/postings/platform-engineer-912",
                company="Example Systems",
                title="Platform Engineer",
                description="Build reliable platform services.",
                already_applied=True,
            )

            result = service.import_link(request)

            self.assertTrue(result["job_id"])
            self.assertEqual(result["country_code"], "DE")
            self.assertEqual(result["application_status"], "applied")


if __name__ == "__main__":
    unittest.main()
