#!/usr/bin/env python3
"""Integration tests for Remote track in backend and data storage."""

import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from backend.main import app

class RemoteIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_countries_endpoint_includes_remote(self):
        resp = self.client.get("/api/countries")
        self.assertEqual(200, resp.status_code)
        data = resp.json()
        countries = data.get("countries", [])
        remote = next((c for c in countries if c.get("code") == "REMOTE"), None)
        self.assertIsNotNone(remote, "REMOTE country code must be present in /api/countries")
        self.assertEqual("Global Remote", remote.get("name"))
        self.assertEqual("🌐", remote.get("flag"))
        self.assertGreaterEqual(remote.get("total_jobs", 0), 0)

    def test_jobs_endpoint_returns_remote_jobs(self):
        resp = self.client.get("/api/jobs?country=REMOTE&status=ALL")
        self.assertEqual(200, resp.status_code)
        data = resp.json()
        jobs = data.get("jobs", [])
        for job in jobs:
            self.assertIn("exact_apply_url", job)
            self.assertIn("geo_eligibility", job)
            self.assertIn("engagement", job)
            if job["application_eligible"]:
                self.assertEqual("OPEN", job["posting_status"])
                self.assertEqual("EXACT_REQUISITION", job["link_quality"])
                self.assertIn(job["geo_eligibility"]["status"], {"INDIA_CONFIRMED", "GLOBAL_CONFIRMED", "GLOBAL_POLICY_CONFIRMED", "APAC_ELIGIBLE"})


if __name__ == "__main__":
    unittest.main()
