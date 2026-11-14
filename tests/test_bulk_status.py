import unittest
from unittest.mock import patch

from backend import main
from backend.schemas import BulkUpdateStatusRequest
from test_support import JobFactory, PipelineTestCase


make_job = JobFactory()


class TestBulkStatus(PipelineTestCase):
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
        }
        self.seed_state(self.jobs, {})

    def test_bulk_save_updates_selected_jobs_and_returns_previous_states(self):
        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository), \
             patch.object(main, "_refresh_application_funnel_report", return_value=None):
            req = BulkUpdateStatusRequest(
                job_ids=["role-1", "role-2"],
                application_status="SHORTLISTED",
                notes="Bulk saved from review",
                country="UK",
            )
            res = main.bulk_update_job_status(req)

        self.assertEqual(res["status"], "success")
        self.assertEqual(res["updated_count"], 2)
        self.assertEqual(res["target_status"], "shortlisted")
        self.assertIn("role-1", res["previous_states"])
        self.assertIn("role-2", res["previous_states"])

        # Check checkpoints
        checkpoints = self.repository.checkpoints()
        self.assertEqual(checkpoints["applications"]["role-1"]["status"], "SHORTLISTED")
        self.assertEqual(checkpoints["applications"]["role-2"]["status"], "SHORTLISTED")

    def test_bulk_submission_is_strictly_prohibited(self):
        """Acceptance criteria: bulk actions never submit applications."""
        with self.assertRaises(ValueError):
            BulkUpdateStatusRequest(
                job_ids=["role-1", "role-2"],
                application_status="SUBMITTED",
            )
        with self.assertRaises(ValueError):
            BulkUpdateStatusRequest(
                job_ids=["role-1", "role-2"],
                application_status="APPLIED",
            )


if __name__ == "__main__":
    unittest.main()
