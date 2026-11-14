import datetime as dt
import unittest
import pytest
from unittest.mock import patch

from backend import main
from backend.schemas import (
    ContactEntry,
    InterviewEvent,
    UpdateApplicationTrackingRequest,
)
from test_support import JobFactory, PipelineTestCase


pytestmark = pytest.mark.usefixtures("frozen_clock")

make_job = JobFactory()


class TestFollowUpTracking(PipelineTestCase):
    def setUp(self):
        super().setUp()
        self.seed_state({}, {})

    def test_snooze_reminder_updates_due_date_without_changing_stage(self):
        job_id = "test-job-snooze-1"
        initial_app = make_job(job_id, "Acme Corp", "Senior Backend Engineer",
            country_code="UK", status="APPLIED", next_action="Follow up with recruiter",
            next_action_due_at="2026-10-01",
        )
        checkpoints = {"applications": {job_id: initial_app}}
        main.write_json(self.repository.checkpoints_path, checkpoints)

        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository):
            req = UpdateApplicationTrackingRequest(snooze_days=7)
            res = main.update_application_tracking(job_id, req, country="UK")

        # Stage MUST remain APPLIED
        self.assertEqual(res["status"], "APPLIED")
        expected_due = (dt.date.today() + dt.timedelta(days=7)).isoformat()
        self.assertEqual(res["next_action_due_at"], expected_due)
        self.assertEqual(res["next_action"], "Follow up with recruiter")

        # Check persisted checkpoints
        saved_checkpoints = self.repository.checkpoints()
        persisted = saved_checkpoints["applications"][job_id]
        self.assertEqual(persisted["status"], "APPLIED")
        self.assertEqual(persisted["next_action_due_at"], expected_due)

    def test_independent_reminder_completion_clears_action_without_changing_stage(self):
        job_id = "test-job-complete-1"
        initial_app = make_job(job_id, "Acme Corp", "Staff Platform Engineer",
            country_code="UK", status="INTERVIEWING", next_action="Prep system design questions",
            next_action_due_at=dt.date.today().isoformat(),
        )
        checkpoints = {"applications": {job_id: initial_app}}
        main.write_json(self.repository.checkpoints_path, checkpoints)

        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository):
            req = UpdateApplicationTrackingRequest(next_action=None, next_action_due_at=None, note="Completed system design prep.")
            res = main.update_application_tracking(job_id, req, country="UK")

        # Stage MUST remain INTERVIEWING
        self.assertEqual(res["status"], "INTERVIEWING")
        self.assertIsNone(res["next_action"])
        self.assertIsNone(res["next_action_due_at"])

        persisted = self.repository.checkpoints()["applications"][job_id]
        self.assertEqual(persisted["status"], "INTERVIEWING")
        self.assertIsNone(persisted["next_action"])

    def test_interviews_and_contacts_persist(self):
        job_id = "test-job-interviews-1"
        initial_app = make_job(job_id, "Stripe", "Backend Tech Lead",
            country_code="UK", status="INTERVIEWING",
        )
        checkpoints = {"applications": {job_id: initial_app}}
        main.write_json(self.repository.checkpoints_path, checkpoints)

        interviews = [
            InterviewEvent(round="Recruiter Screen", scheduled_at="2026-10-15T14:00:00", interviewer="Alice", completed=True),
            InterviewEvent(round="Architecture Deep Dive", scheduled_at="2026-10-20T10:00:00", interviewer="Bob", notes="Focus on distributed queues"),
        ]
        contacts = [
            ContactEntry(name="Alice Smith", role="Lead Technical Recruiter", email="alice@example.test"),
            ContactEntry(name="Bob Jones", role="Staff Engineer / Hiring Manager"),
        ]

        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository):
            req = UpdateApplicationTrackingRequest(
                interviews=interviews,
                contacts=contacts,
            )
            res = main.update_application_tracking(job_id, req, country="UK")

            # Verify response
            self.assertEqual(len(res["interviews"]), 2)
            self.assertEqual(res["interviews"][0]["round"], "Recruiter Screen")
            self.assertTrue(res["interviews"][0]["completed"])
            self.assertEqual(len(res["contacts"]), 2)
            self.assertEqual(res["contacts"][0]["name"], "Alice Smith")

            # Verify GET endpoint
            tracking_info = main.get_application_tracking(job_id, country="UK")
            self.assertEqual(len(tracking_info["interviews"]), 2)
            self.assertEqual(len(tracking_info["contacts"]), 2)

    def test_historical_applied_date_persists_and_requires_timezone(self):
        job_id = "test-job-applied-date"
        initial_app = make_job(job_id, "DeepMind", "Research Engineer",
            country_code="UK", status="APPLIED",
        )
        checkpoints = {"applications": {job_id: initial_app}}
        main.write_json(self.repository.checkpoints_path, checkpoints)

        # Naive datetime should fail schema validation
        naive_dt = dt.datetime(2026, 9, 15, 12, 0, 0)
        with self.assertRaises(ValueError):
            UpdateApplicationTrackingRequest(applied_at=naive_dt)

        # Aware datetime with timezone succeeds
        aware_dt = dt.datetime(2026, 9, 15, 12, 0, 0, tzinfo=dt.timezone.utc)
        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository):
            req = UpdateApplicationTrackingRequest(applied_at=aware_dt)
            res = main.update_application_tracking(job_id, req, country="UK")
            self.assertEqual(res["applied_at"], aware_dt.isoformat())

            tracking_info = main.get_application_tracking(job_id, country="UK")
            self.assertEqual(tracking_info["applied_at"], aware_dt.isoformat())

    def test_action_queue_categorization(self):
        today = dt.date.today()
        yesterday = (today - dt.timedelta(days=1)).isoformat()
        tomorrow = (today + dt.timedelta(days=2)).isoformat()
        today_iso = today.isoformat()

        apps = {
            "overdue-1": make_job("overdue-1", "Alpha", "Dev",
                country_code="UK", status="APPLIED", next_action="Call recruiter", next_action_due_at=yesterday,
            ),
            "today-1": make_job("today-1", "Beta", "Dev",
                country_code="UK", status="APPLIED", next_action="Submit code test", next_action_due_at=today_iso,
            ),
            "upcoming-1": make_job("upcoming-1", "Gamma", "Dev",
                country_code="UK", status="INTERVIEWING", next_action="System design", next_action_due_at=tomorrow,
            ),
            "unscheduled-1": make_job("unscheduled-1", "Delta", "Dev",
                country_code="UK", status="SAVED", next_action="Review stack", next_action_due_at=None,
            ),
            # Terminal status should be excluded from action queue
            "terminal-1": make_job("terminal-1", "Epsilon", "Dev",
                country_code="UK", status="REJECTED", next_action="Archived follow-up", next_action_due_at=yesterday,
            ),
        }
        main.write_json(self.repository.checkpoints_path, {"applications": apps})

        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository):
            queue = main.list_application_action_queue()

        self.assertEqual(queue["overdue_count"], 1)
        self.assertEqual(queue["due_today_count"], 1)
        self.assertEqual(queue["upcoming_count"], 1)
        self.assertEqual(len(queue["overdue_items"]), 1)
        self.assertEqual(queue["overdue_items"][0]["job_id"], "overdue-1")
        self.assertEqual(len(queue["due_today_items"]), 1)
        self.assertEqual(queue["due_today_items"][0]["job_id"], "today-1")
        self.assertEqual(len(queue["upcoming_items"]), 1)
        self.assertEqual(queue["upcoming_items"][0]["job_id"], "upcoming-1")
        self.assertEqual(len(queue["unscheduled_items"]), 1)
        self.assertEqual(queue["unscheduled_items"][0]["job_id"], "unscheduled-1")
        self.assertEqual(len(queue["items"]), 4)  # 4 active items, terminal excluded


if __name__ == "__main__":
    unittest.main()
