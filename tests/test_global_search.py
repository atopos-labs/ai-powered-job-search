import unittest
from unittest.mock import patch

from backend import main
from test_support import JobFactory, PipelineTestCase


make_job = JobFactory()


class TestGlobalSearch(PipelineTestCase):
    def setUp(self):
        super().setUp()
        main.write_json(self.pipeline_root / "config" / "visa_rules.json", {})

        self.jobs = {
            "UK|stripe|backend-1": make_job("uk-backend-1", "Stripe", "Staff Backend Engineer",
                canonical_key="UK|stripe|backend-1", country_code="UK", location="London, UK",
                source={"manual_import": True}, application_eligible=True, posting_status="OPEN", fit={"score": 85},
                application_status="SHORTLISTED",
            ),
            "REMOTE|gitlab|frontend-1": make_job("rem-frontend-1", "GitLab", "Senior Frontend Engineer",
                canonical_key="REMOTE|gitlab|frontend-1", country_code="REMOTE", location="Remote",
                source={"manual_import": True}, application_eligible=True, posting_status="OPEN", fit={"score": 80},
                application_status="NOT_APPLIED",
            ),
            "DE|zalando|sre-1": make_job("de-sre-1", "Zalando", "Lead SRE",
                canonical_key="DE|zalando|sre-1", country_code="DE", location="Berlin, Germany",
                source={"manual_import": True}, application_eligible=True, posting_status="OPEN", fit={"score": 90},
                application_status="APPLIED",
            ),
        }
        self.seed_state(self.jobs, {
                "uk-backend-1": {"status": "SHORTLISTED", "saved_at": "2026-10-01T12:00:00Z"},
                "de-sre-1": {"status": "SUBMITTED", "applied_at": "2026-10-05T10:00:00Z"},
            })

    def test_global_search_finds_by_company_across_markets(self):
        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository):
            res = main.list_jobs(
                country="ALL",
                is_shortlist_view=False,
                status="ALL",
                search="Stripe",
                limit=10,
                offset=0,
            )
            jobs = res.get("jobs", [])
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0]["company"], "Stripe")
            self.assertEqual(jobs[0]["country_code"], "UK")
            self.assertEqual(jobs[0]["application_status"], "shortlisted")

    def test_global_search_finds_by_title_across_markets(self):
        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository):
            res = main.list_jobs(
                country="ALL",
                is_shortlist_view=False,
                status="ALL",
                search="Frontend",
                limit=10,
                offset=0,
            )
            jobs = res.get("jobs", [])
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0]["company"], "GitLab")
            self.assertEqual(jobs[0]["country_code"], "REMOTE")

    def test_global_search_is_strictly_read_only(self):
        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository):
            res = main.list_jobs(
                country="ALL",
                is_shortlist_view=False,
                status="ALL",
                search="Engineer",
                limit=10,
                offset=0,
            )
            self.assertGreaterEqual(res.get("total", 0), 2)
            checkpoints = self.repository.checkpoints()
            self.assertEqual(checkpoints["applications"]["uk-backend-1"]["status"], "SHORTLISTED")


if __name__ == "__main__":
    unittest.main()
