#!/usr/bin/env python3
"""Unit tests for backend CSV export endpoints (/api/jobs/export and /api/deduped/export)."""
import csv
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

# Add workspace root to sys.path to import backend.main
WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from backend import main as backend_main
from backend.main import RunSkillRequest, app


class BackendExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_role_audit_flag_defaults_off_and_accepts_opt_in(self):
        self.assertFalse(RunSkillRequest().audit_rejections)
        self.assertTrue(RunSkillRequest(audit_rejections=True).audit_rejections)

    def test_country_job_view_hides_foreign_and_unknown_locations(self):
        records = [
            {"job_id": "uk-1", "country_code": "UK", "company": "Acme", "title": "Engineer",
             "location": "London, United Kingdom", "fit": {"score": 70}, "application_eligible": True},
            {"job_id": "us-1", "country_code": "UK", "company": "Acme", "title": "Engineer",
             "location": "New York, NY", "fit": {"score": 70}, "application_eligible": True},
            {"job_id": "unknown-1", "country_code": "UK", "company": "Acme", "title": "Engineer",
             "location": None, "fit": {"score": 70}, "application_eligible": True},
        ]
        with mock.patch.object(backend_main.job_repository, "latest_records", return_value=records), \
             mock.patch.object(backend_main.job_repository, "checkpoints", return_value={"applications": {}}):
            result = backend_main.list_jobs(country="UK", status="ALL")

        self.assertEqual(1, result["total"])
        self.assertEqual(["uk-1"], [job["job_id"] for job in result["jobs"]])

    def test_jobs_export_csv_headers_and_status(self):
        resp = self.client.get("/api/jobs/export?country=UK")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp.headers.get("content-type", ""))
        self.assertIn("attachment; filename=jobs_uk_export.csv", resp.headers.get("content-disposition", ""))

        reader = csv.reader(io.StringIO(resp.text))
        header = next(reader)
        expected_header = [
            "job_id", "title", "company", "location", "country", "level",
            "fit_score", "salary", "sponsorship", "posting_status",
            "application_status", "hire_type", "apply_url"
        ]
        self.assertEqual(header, expected_header)

    def test_jobs_export_shortlist_view(self):
        resp = self.client.get("/api/jobs/export?is_shortlist_view=true")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp.headers.get("content-type", ""))
        self.assertIn("jobs_all_export.csv", resp.headers.get("content-disposition", ""))

        reader = csv.reader(io.StringIO(resp.text))
        header = next(reader)
        self.assertEqual(header[0], "job_id")

    def test_deduped_export_csv(self):
        resp = self.client.get("/api/deduped/export?country=REMOTE")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp.headers.get("content-type", ""))
        self.assertIn("attachment; filename=deduped_remote_export.csv", resp.headers.get("content-disposition", ""))

        reader = csv.reader(io.StringIO(resp.text))
        header = next(reader)
        expected_header = [
            "job_id", "title", "company", "location", "country", "level",
            "fit_score", "salary", "sponsorship", "posting_status",
            "delta", "application_status", "hire_type", "apply_url"
        ]
        self.assertEqual(header, expected_header)


if __name__ == "__main__":
    unittest.main()
