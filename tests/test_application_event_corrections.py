import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import main
from backend.repositories.job_repository import JobRepository
from backend.schemas import CorrectApplicationEventRequest
from backend.services.application_status import compute_funnel_metrics


class ApplicationEventCorrectionTests(unittest.TestCase):
    def test_correction_supersedes_false_submission_but_preserves_real_submission(self):
        with tempfile.TemporaryDirectory() as directory:
            pipeline_root = Path(directory) / "pipeline"
            repository = JobRepository(pipeline_root, main.pipeline_api)
            false_job = {
                "job_id": "uk-false", "canonical_key": "uk|false", "company": "False Co",
                "title": "Engineer", "country_code": "UK", "application_status": "APPLIED",
                "applied_at": "2026-09-01T12:00:00+00:00",
            }
            real_job = {
                "job_id": "uk-real", "canonical_key": "uk|real", "company": "Real Co",
                "title": "Engineer", "country_code": "UK", "application_status": "REJECTED",
            }
            registry = {
                "version": "2", "records": {
                    false_job["canonical_key"]: dict(false_job),
                    real_job["canonical_key"]: dict(real_job),
                },
            }
            main.write_json(repository.registry_path, registry)
            batch_path = repository.jobs_dir / "uk_jobs_2099-01-02_run1.json"
            main.write_json(batch_path, [dict(false_job), dict(real_job)])
            main.write_json(repository.checkpoints_path, {
                "applications": {
                    "uk-false": {
                        "job_id": "uk-false", "status": "SHORTLISTED",
                        "applied_at": false_job["applied_at"],
                        "status_history": [{"event_id": "false-submit", "status": "SUBMITTED", "at": false_job["applied_at"]}],
                    },
                    "uk-real": {
                        "job_id": "uk-real", "status": "REJECTED",
                        "status_history": [
                            {"event_id": "real-submit", "status": "SUBMITTED", "at": "2026-08-01T12:00:00+00:00"},
                            {"event_id": "real-rejected", "status": "REJECTED", "at": "2026-08-12T12:00:00+00:00"},
                        ],
                    },
                },
            })

            with patch.object(main, "PIPELINE_ROOT", pipeline_root), \
                 patch.object(main, "job_repository", repository), \
                 patch.object(main, "_refresh_application_funnel_report", return_value=None):
                response = main.correct_application_event(
                    "uk-false",
                    CorrectApplicationEventRequest(
                        event_id="false-submit", corrected_status="SHORTLISTED",
                        reason="The employer form was not submitted.",
                    ),
                )

            stored = repository.checkpoints()["applications"]
            false_history = stored["uk-false"]["status_history"]
            self.assertEqual(stored["uk-false"]["status"], "SHORTLISTED")
            self.assertEqual(false_history[0]["status"], "SUBMITTED")
            self.assertTrue(false_history[0]["superseded_by"])
            self.assertEqual(false_history[0]["correction_reason"], "The employer form was not submitted.")
            self.assertFalse(stored["uk-false"].get("applied_at"))
            self.assertEqual(response["funnel_metrics"]["submitted"], 1)
            self.assertEqual(compute_funnel_metrics(stored)["submitted"], 1)
            self.assertEqual(
                main.read_json(repository.registry_path)["records"][false_job["canonical_key"]]["application_status"],
                "SHORTLISTED",
            )
            self.assertEqual(main.read_json(batch_path)[0]["application_status"], "SHORTLISTED")


if __name__ == "__main__":
    unittest.main()
