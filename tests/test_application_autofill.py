"""Preparation and confirmed-submission guards retained for interactive autofill."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import main
from backend.schemas import UpdateStatusRequest
from backend.services.application_autofill import ApplicationAutofillError, ApplicationAutofillService


class ApplicationAutofillTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pipeline_tempdir = tempfile.TemporaryDirectory(prefix="isolated-autofill-")
        self.addCleanup(self.pipeline_tempdir.cleanup)
        self.checkpoint_status = "SHORTLISTED"
        self.calls = []
        self.job = {
            "job_id": "UK-test-job", "company": "Example Systems", "title": "Senior Backend Engineer",
            "country_code": "UK", "exact_apply_url": "https://jobs.example.test/roles/123",
            "application_status": "SHORTLISTED",
        }
        self.service = ApplicationAutofillService(
            Path(self.pipeline_tempdir.name), None,
            checkpoint_recorder=lambda job: None,
            checkpoint_reader=lambda job_id: {"status": self.checkpoint_status},
        )

    async def test_posting_and_suitability_flags_do_not_block_but_submitted_roles_do(self):
        closed_job = {**self.job, "posting_status": "CLOSED"}
        apply_url, country_code, _warnings = self.service._validate_target(closed_job)
        self.assertEqual(self.job["exact_apply_url"], apply_url)
        self.assertEqual("UK", country_code)

        self.checkpoint_status = "APPLIED"
        with self.assertRaises(ApplicationAutofillError) as already_applied:
            self.service._validate_target(self.job)
        self.assertEqual("already_applied", already_applied.exception.code)
        self.assertEqual([], self.calls)

    async def test_employer_capability_alone_does_not_block_preparation(self):
        job = {**self.job, "sponsorship": {"status": "EMPLOYER_CAPABLE"}}
        apply_url, country_code, warnings = self.service._validate_target(job)
        self.assertEqual(job["exact_apply_url"], apply_url)
        self.assertEqual("UK", country_code)
        self.assertEqual([], warnings)
        self.assertEqual([], self.calls)

    def test_mark_submitted_requires_confirmation_and_preserves_draft_history(self):
        with tempfile.TemporaryDirectory() as td:
            safe_root = Path(td)
            (safe_root / "applications").mkdir(parents=True, exist_ok=True)

            class InMemoryRepository:
                checkpoints_path = safe_root / "applications" / "application_checkpoints.json"

                def __init__(self):
                    self.state = {
                        "applications": {
                            "UK-test-job": {
                                "job_id": "UK-test-job",
                                "status": "DRAFTED",
                                "status_history": [{"status": "DRAFTED", "at": "2026-09-26T00:00:00Z"}],
                                "next_action": "Review answers",
                            }
                        }
                    }

                def checkpoints(self):
                    return self.state

                def save_checkpoints(self, value):
                    self.state = value

            repository = InMemoryRepository()
            with (
                patch.object(main, "job_repository", repository),
                patch.object(main, "PIPELINE_ROOT", safe_root),
                patch.object(main, "get_job", return_value=self.job),
                patch.object(main, "_refresh_application_funnel_report"),
            ):
                with self.assertRaises(Exception) as missing_confirmation:
                    main.update_job_status("UK-test-job", UpdateStatusRequest(application_status="applied"), "UK")
                self.assertEqual(400, missing_confirmation.exception.status_code)

                result = main.update_job_status(
                    "UK-test-job",
                    UpdateStatusRequest(application_status="applied", confirmed_submission=True),
                    "UK",
                )

            application = repository.state["applications"]["UK-test-job"]
            self.assertEqual("applied", result["application_status"])
            self.assertEqual("SUBMITTED", application["status"])
            self.assertEqual(["DRAFTED", "SUBMITTED"], [item["status"] for item in application["status_history"]])
            self.assertEqual(1, repository.state["funnel_metrics"]["submitted"])
            self.assertEqual("Track employer response and update the application stage when it changes.", application["next_action"])


if __name__ == "__main__":
    unittest.main()
