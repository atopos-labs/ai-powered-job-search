"""Checks for supported status inputs and unknown-job mutation guards."""

import sys
import tempfile
import unittest
import pytest
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import main
from backend.repositories.job_repository import JobRepository
from backend.schemas import UpdateStatusRequest
from backend.services.application_status import application_status_for_ui, matches_application_status_filter


class StatusContractTests(unittest.TestCase):

    def test_terminal_outcomes_are_distinct_and_excluded_from_active_pipeline(self):
        self.assertEqual(application_status_for_ui("ARCHIVED"), "archived")
        self.assertTrue(matches_application_status_filter("REJECTED", "REJECTED"))
        self.assertFalse(matches_application_status_filter("ARCHIVED", "REJECTED"))

    def test_unknown_status_is_rejected_at_request_validation(self):
        with self.assertRaises(ValidationError):
            UpdateStatusRequest(application_status="APPROVED_WITHOUT_EVIDENCE")

    def test_backdated_application_time_requires_timezone(self):
        with self.assertRaises(ValidationError):
            UpdateStatusRequest(
                application_status="applied", applied_at=datetime(2026, 9, 1, 12, 0),
            )
        request = UpdateStatusRequest(
            application_status="applied",
            applied_at=datetime(2026, 9, 1, 12, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(request.applied_at.year, 2026)

    def test_pipeline_date_never_infers_added_or_applied_from_scan_timestamps(self):
        date_value, label = main._pipeline_date(
            {"status": "SHORTLISTED", "updated_at": "2026-10-09T10:00:00Z"},
            "SHORTLISTED",
            {"first_seen": "2026-10-01", "last_checked_at": "2026-10-08T10:00:00Z"},
        )
        self.assertIsNone(date_value)
        self.assertEqual(label, "Shortlisted")
        self.assertEqual(
            main._pipeline_date(
                {"status": "INTERVIEWING", "applied_at": "2026-09-01T12:00:00+00:00"},
                "INTERVIEWING", {},
            ),
            ("2026-09-01T12:00:00+00:00", "Applied"),
        )

    def test_unknown_job_id_cannot_create_application_history(self):
        with tempfile.TemporaryDirectory() as directory:
            class EmptyRepository:
                checkpoints_path = Path(directory) / "missing-checkpoints.json"

                def __init__(self):
                    self.saved = False

                def checkpoints(self):
                    return {"applications": {}}

                def save_checkpoints(self, _value):
                    self.saved = True

            repository = EmptyRepository()
            with patch.object(main, "job_repository", repository), patch.object(
                main, "get_job", side_effect=HTTPException(status_code=404, detail="not found")
            ):
                with self.assertRaises(HTTPException) as error:
                    main.update_job_status("unknown-role", UpdateStatusRequest(application_status="shortlisted"))

            self.assertEqual(404, error.exception.status_code)
            self.assertFalse(repository.saved)
            self.assertFalse(repository.checkpoints_path.exists())

    def test_status_registry_ledger_and_batch_are_journaled_together(self):
        with tempfile.TemporaryDirectory() as directory:
            pipeline_root = Path(directory) / "pipeline"
            repository = JobRepository(pipeline_root, main.pipeline_api)
            job_id = "uk|example|backend-1"
            record = {
                "job_id": job_id, "canonical_key": "uk|example|backend-1",
                "company": "Example", "title": "Backend Engineer", "country_code": "UK",
                "exact_apply_url": "https://jobs.example.com/backend-1",
            }
            repository.registry_path.parent.mkdir(parents=True, exist_ok=True)
            main.write_json(repository.registry_path, {"version": "2", "records": {record["canonical_key"]: dict(record)}})
            batch_path = repository.jobs_dir / "uk_jobs_2099-01-02_run1.json"
            main.write_json(batch_path, [dict(record)])

            with patch.object(main, "PIPELINE_ROOT", pipeline_root), \
                 patch.object(main, "job_repository", repository), \
                 patch.object(main, "get_job", return_value=record), \
                 patch.object(main, "_refresh_application_funnel_report", return_value=None):
                response = main.update_job_status(
                    job_id,
                    UpdateStatusRequest(application_status="SHORTLISTED"),
                    country="UK",
                )

            self.assertEqual(response["status"], "success")
            self.assertEqual(repository.checkpoints()["applications"][job_id]["status"], "SHORTLISTED")
            self.assertIsNotNone(repository.checkpoints()["applications"][job_id]["saved_at"])
            self.assertEqual(main.read_json(repository.registry_path)["records"][record["canonical_key"]]["application_status"], "SHORTLISTED")
            self.assertEqual(main.read_json(batch_path)[0]["application_status"], "SHORTLISTED")
            self.assertEqual(list((pipeline_root / ".internal" / "transactions").glob("*.pending.json")), [])

    def test_confirmed_external_submission_can_be_tracked_after_posting_closes(self):
        with tempfile.TemporaryDirectory() as directory:
            pipeline_root = Path(directory) / "pipeline"
            repository = JobRepository(pipeline_root, main.pipeline_api)
            job_id = "uk-closed-import-1"
            record = {
                "job_id": job_id, "canonical_key": "UK|example|closed-1", "company": "Example",
                "title": "Backend Engineer", "country_code": "UK", "exact_apply_url": "https://jobs.example.com/closed-1",
                "application_eligible": False, "posting_status": "CLOSED", "link_quality": "EXACT_REQUISITION",
                "source": {"manual_import": False},
            }
            repository.registry_path.parent.mkdir(parents=True, exist_ok=True)
            main.write_json(repository.registry_path, {"version": "2", "records": {record["canonical_key"]: dict(record)}})
            batch_path = repository.jobs_dir / "uk_jobs_2099-01-02_run1.json"
            main.write_json(batch_path, [dict(record)])

            with patch.object(main, "PIPELINE_ROOT", pipeline_root), \
                 patch.object(main, "job_repository", repository), \
                 patch.object(main, "get_job", return_value=record), \
                 patch.object(main, "_refresh_application_funnel_report", return_value=None):
                response = main.update_job_status(
                    job_id,
                    UpdateStatusRequest(application_status="applied", confirmed_submission=True),
                    country="UK",
                )

            self.assertEqual(response["status"], "success")
            application = repository.checkpoints()["applications"][job_id]
            self.assertEqual(application["status"], "SUBMITTED")
            self.assertTrue(application["applied_at"])
            self.assertFalse(main.read_json(repository.registry_path)["records"][record["canonical_key"]]["application_eligible"])


@pytest.mark.parametrize("incoming,canonical", [
    ("discovered", "NOT_APPLIED"), ("shortlisted", "SHORTLISTED"),
    ("ready_to_apply", "DRAFTED"), ("applied", "SUBMITTED"),
    ("screen", "INTERVIEWING"), ("interview", "INTERVIEWING"),
    ("offer", "OFFER"), ("rejected", "REJECTED"), ("archived", "ARCHIVED"),
    ("not_interested", "ARCHIVED"), ("pass", "ARCHIVED"), ("withdrawn", "WITHDRAWN"),
])
def test_supported_legacy_aliases_normalize_to_pipeline_stages(incoming, canonical):
    assert canonical == UpdateStatusRequest(application_status=incoming).application_status


@pytest.mark.parametrize("terminal", ["REJECTED", "WITHDRAWN", "ARCHIVED"])
def test_terminal_outcomes_excluded_from_active_pipeline(terminal):
    assert not matches_application_status_filter(terminal, None, shortlist_view=True)
    assert matches_application_status_filter(terminal, "ALL", shortlist_view=True)


if __name__ == "__main__":
    unittest.main()
