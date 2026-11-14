import datetime as dt
import unittest
import pytest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from test_support import JobFactory


pytestmark = pytest.mark.usefixtures("frozen_clock")

make_job = JobFactory()


class TodayWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.today = dt.date.today().isoformat()
        self.yesterday = (dt.date.today() - dt.timedelta(days=1)).isoformat()
        self.tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()

    def test_today_workspace_counts_and_reconciliation(self):
        records = {
            "uk-unverified-1": make_job("uk-unverified-1", "Company A", "Backend Engineer",
                country_code="UK", exact_apply_url="https://example.com/apply/1", application_eligible=False,
            ),
            "uk-eligible-drafted": make_job("uk-eligible-drafted", "Company B", "Senior Engineer",
                country_code="UK", exact_apply_url="https://example.com/apply/2", application_eligible=True,
                posting_status="OPEN", fit={"score": 90}, link_quality="EXACT_REQUISITION",
                eligibility={"overall": "PASS"}, sponsorship={"status": "ROLE_CONFIRMED"},
            ),
            "uk-eligible-saved": make_job("uk-eligible-saved", "Company C", "Platform Engineer",
                country_code="UK", exact_apply_url="https://example.com/apply/3", application_eligible=True,
                posting_status="OPEN", fit={"score": 85}, link_quality="EXACT_REQUISITION",
                eligibility={"overall": "PASS"}, sponsorship={"status": "ROLE_CONFIRMED"},
            ),
            "uk-regular-no-action": make_job("uk-regular-no-action", "Company D", "General Engineer",
                country_code="UK", application_eligible=False,
            ),
        }

        checkpoints = {
            "applications": {
                "app-overdue": make_job("app-overdue", "Overdue Corp", "DevOps Engineer",
                    status="APPLIED", next_action="Check recruiter reply", next_action_due_at=self.yesterday,
                ),
                "app-today": make_job("app-today", "Today Corp", "Staff Engineer",
                    status="INTERVIEWING", next_action="Prep technical round", next_action_due_at=self.today,
                ),
                "app-upcoming": make_job("app-upcoming", "Upcoming Corp", "Cloud Architect",
                    status="APPLIED", next_action="Follow-up email", next_action_due_at=self.tomorrow,
                ),
                "uk-eligible-drafted": {
                    "job_id": "uk-eligible-drafted",
                    "status": "DRAFTED",
                },
                "uk-eligible-saved": {
                    "job_id": "uk-eligible-saved",
                    "status": "SHORTLISTED",
                },
            }
        }

        with patch.object(main.job_repository, "registry", return_value={"records": records}):
            with patch.object(main.job_repository, "checkpoints", return_value=checkpoints):
                res = self.client.get("/api/workspace/today")
                self.assertEqual(res.status_code, 200)
                data = res.json()

                # Reconciled counts
                self.assertEqual(data["summary"]["overdue_count"], 1)
                self.assertEqual(data["summary"]["due_today_count"], 1)
                self.assertEqual(data["summary"]["needs_verification_count"], 1)
                self.assertEqual(data["summary"]["resumable_preparation_count"], 1)
                self.assertEqual(data["summary"]["ready_to_prepare_count"], 3)

                # Overdue item is app-overdue
                self.assertEqual(len(data["follow_ups"]["overdue"]), 1)
                self.assertEqual(data["follow_ups"]["overdue"][0]["job_id"], "app-overdue")

                # Today item is app-today
                self.assertEqual(len(data["follow_ups"]["today"]), 1)
                self.assertEqual(data["follow_ups"]["today"][0]["job_id"], "app-today")

                # Needs verification contains uk-unverified-1
                self.assertEqual(len(data["needs_verification"]["items"]), 1)
                self.assertEqual(data["needs_verification"]["items"][0]["job_id"], "uk-unverified-1")

                # A secure exact URL permits preparation even before verification.
                # Drafted roles remain first, and verification stays independent.
                ready_items = data["ready_to_prepare"]["items"]
                self.assertEqual(len(ready_items), 3)
                self.assertEqual({item["job_id"] for item in ready_items}, {
                    "uk-eligible-drafted", "uk-eligible-saved", "uk-unverified-1",
                })
                self.assertEqual(ready_items[0]["job_id"], "uk-eligible-drafted")
                self.assertTrue(ready_items[0]["is_drafting"])

    def test_no_arbitrary_jobs_masquerade_as_urgent(self):
        records = {
            "uk-normal": make_job("uk-normal", "Normal Corp", "Backend Engineer",
                country_code="UK", application_eligible=True,
            )
        }
        # Checkpoint with no due date or future due date
        checkpoints = {
            "applications": {
                "uk-normal": {
                    "job_id": "uk-normal",
                    "status": "SHORTLISTED",
                    "next_action": "Review when free",
                    # No due date
                }
            }
        }
        with patch.object(main.job_repository, "registry", return_value={"records": records}):
            with patch.object(main.job_repository, "checkpoints", return_value=checkpoints):
                res = self.client.get("/api/workspace/today")
                self.assertEqual(res.status_code, 200)
                data = res.json()

                # Must not masquerade as overdue or today
                self.assertEqual(data["summary"]["overdue_count"], 0)
                self.assertEqual(data["summary"]["due_today_count"], 0)
                self.assertEqual(len(data["follow_ups"]["overdue"]), 0)
                self.assertEqual(len(data["follow_ups"]["today"]), 0)

    def test_terminal_roles_excluded_from_today_workspace(self):
        records = {
            "uk-rejected": make_job("uk-rejected", "Rejected Corp", "Engineer",
                country_code="UK", exact_apply_url="https://example.com/apply/rej", application_eligible=False,
            )
        }
        checkpoints = {
            "applications": {
                "uk-rejected": {
                    "job_id": "uk-rejected",
                    "status": "REJECTED",
                    "next_action": "Follow-up",
                    "next_action_due_at": self.yesterday,
                }
            }
        }
        with patch.object(main.job_repository, "registry", return_value={"records": records}):
            with patch.object(main.job_repository, "checkpoints", return_value=checkpoints):
                res = self.client.get("/api/workspace/today")
                self.assertEqual(res.status_code, 200)
                data = res.json()

                # Excluded because terminal
                self.assertEqual(data["summary"]["overdue_count"], 0)
                self.assertEqual(data["summary"]["needs_verification_count"], 0)


if __name__ == "__main__":
    unittest.main()
