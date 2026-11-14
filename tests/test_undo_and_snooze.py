import datetime as dt
import unittest
from unittest.mock import patch
from fastapi import HTTPException

from backend import main
from backend.schemas import BulkUpdateStatusRequest, UpdateApplicationTrackingRequest
from test_support import JobFactory, PipelineTestCase


make_job = JobFactory()


class TestUndoAndSnooze(PipelineTestCase):
    def setUp(self):
        super().setUp()
        main.write_json(self.pipeline_root / "config" / "visa_rules.json", {})

        self.jobs = {
            "UK|comp|role-1": make_job("role-1", "Alpha", "Engineer 1",
                canonical_key="UK|comp|role-1", country_code="UK", location="London, UK",
                source={"manual_import": True}, application_status="NOT_APPLIED",
            ),
            "UK|comp|role-2": make_job("role-2", "Beta", "Engineer 2",
                canonical_key="UK|comp|role-2", country_code="UK", location="London, UK",
                source={"manual_import": True}, application_status="NOT_APPLIED",
            ),
            "UK|comp|role-applied": make_job("role-applied", "Gamma", "Engineer 3",
                canonical_key="UK|comp|role-applied", country_code="UK", location="London, UK",
                source={"manual_import": True}, application_status="APPLIED",
            ),
        }
        main.write_json(self.repository.registry_path, {"version": "2", "records": self.jobs})
        main.write_json(
            self.repository.checkpoints_path,
            {
                "version": "2.1.0",
                "applications": {
                    "role-applied": make_job("role-applied", "Gamma", "Engineer 3",
                        country_code="UK", status="SUBMITTED",
                        status_history=[{"event_id": "e1", "status": "SUBMITTED", "at": "2026-10-01T12:00:00Z"}], notes=[],
                    )
                },
            },
        )

    def test_undo_restores_prior_state_and_preserves_history(self):
        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository), \
             patch.object(main, "_refresh_application_funnel_report", return_value=None):

            # 1. Bulk save
            req = BulkUpdateStatusRequest(
                job_ids=["role-1", "role-2"],
                application_status="SHORTLISTED",
                notes="Bulk saved",
                country="UK",
            )
            res = main.bulk_update_job_status(req)
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["previous_states"]["role-1"], "not_applied")

            # 2. Undo with expected_current_status
            undo_req = BulkUpdateStatusRequest(
                job_ids=["role-1", "role-2"],
                application_status="NOT_APPLIED",
                notes="Restored prior status via Undo.",
                country="UK",
                expected_current_status="SHORTLISTED",
            )
            undo_res = main.bulk_update_job_status(undo_req)
            self.assertEqual(undo_res["status"], "success")

            # Check history is not deleted
            checkpoints = self.repository.checkpoints()
            history_role1 = checkpoints["applications"]["role-1"]["status_history"]
            self.assertGreaterEqual(len(history_role1), 2)
            self.assertEqual(history_role1[-1]["status"], "NOT_APPLIED")
            self.assertIn("Undo", history_role1[-1]["note"])

    def test_conflicting_undo_raises_409(self):
        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository), \
             patch.object(main, "_refresh_application_funnel_report", return_value=None):

            # Initial bulk save
            main.bulk_update_job_status(BulkUpdateStatusRequest(
                job_ids=["role-1"],
                application_status="SHORTLISTED",
                country="UK",
            ))

            # Role moves to ARCHIVED in between
            main.update_job_status("role-1", main.UpdateStatusRequest(
                application_status="ARCHIVED",
            ), country="UK")

            # Trying to undo with expected_current_status="SHORTLISTED" raises 409
            undo_req = BulkUpdateStatusRequest(
                job_ids=["role-1"],
                application_status="NOT_APPLIED",
                expected_current_status="SHORTLISTED",
                country="UK",
            )
            with self.assertRaises(HTTPException) as ctx:
                main.bulk_update_job_status(undo_req)
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("currently in 'archived'", ctx.exception.detail)

    def test_external_submission_protected_from_bulk_alteration(self):
        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository), \
             patch.object(main, "_refresh_application_funnel_report", return_value=None):

            # Attempting to bulk alter a role that is SUBMITTED/APPLIED is skipped
            res = main.bulk_update_job_status(BulkUpdateStatusRequest(
                job_ids=["role-applied"],
                application_status="ARCHIVED",
                country="UK",
            ))
            self.assertEqual(res["updated_count"], 0)
            checkpoints = self.repository.checkpoints()
            self.assertEqual(checkpoints["applications"]["role-applied"]["status"], "SUBMITTED")

    def test_snooze_updates_due_date_and_preserves_application_stage(self):
        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository), \
             patch.object(main, "_refresh_application_funnel_report", return_value=None):

            # Snooze reminder by 5 days
            req = UpdateApplicationTrackingRequest(
                snooze_days=5,
            )
            res = main.update_application_tracking("role-applied", req, country="UK")
            expected_date = (dt.date.today() + dt.timedelta(days=5)).isoformat()
            self.assertEqual(res["next_action_due_at"], expected_date)
            # Application status is preserved as SUBMITTED / applied
            self.assertEqual(res["status"], "SUBMITTED")
            # Notes have snooze entry
            checkpoints = self.repository.checkpoints()
            notes = checkpoints["applications"]["role-applied"]["notes"]
            self.assertTrue(any("snoozed by 5 days" in n.get("text", "") for n in notes))


if __name__ == "__main__":
    unittest.main()
