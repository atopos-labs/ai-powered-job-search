"""Tests for Step 59 / P04 - Measure source health before adding boards."""

from test_support import IsolatedTestCase

import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend import main
from backend.services.source_health import SourceHealthService, extract_source_host


class SourceHealthTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        self.mock_repo = MagicMock()
        self.service = SourceHealthService(self.root, self.mock_repo)

    def test_distinguishes_unreachable_from_closed(self):
        # Setup mock jobs in repo: some open, some closed (normal lifecycle)
        self.mock_repo.registry.return_value = {
            "records": {
                "job-1": {
                    "job_id": "job-1",
                    "title": "Senior Go Engineer",
                    "company": "Monzo",
                    "url": "https://boards.greenhouse.io/monzo/jobs/1",
                    "posting_status": "OPEN",
                    "application_eligible": True,
                    "sponsorship": {"status": "ROLE_CONFIRMED"},
                },
                "job-2": {
                    "job_id": "job-2",
                    "title": "Staff Platform Engineer",
                    "company": "Monzo",
                    "url": "https://boards.greenhouse.io/monzo/jobs/2",
                    "posting_status": "CLOSED",  # Closed is normal lifecycle, NOT unreachable!
                    "application_eligible": True,
                    "sponsorship": {"status": "ROLE_CONFIRMED"},
                },
            }
        }

        # 1. Closed posting event recorded
        self.service.record_fetch_event(
            "https://boards.greenhouse.io/monzo/jobs/2",
            status_code=404,
            is_closed=True,
        )

        report = self.service.get_source_health_report()
        greenhouse = next((s for s in report["sources"] if "greenhouse" in s["source_host"]), None)
        self.assertIsNotNone(greenhouse)
        self.assertEqual(greenhouse["closed_roles"], 1)
        self.assertEqual(greenhouse["unreachable_count"], 0)
        # Closed posting did NOT make greenhouse unreachable
        self.assertEqual(greenhouse["health_status"], "HEALTHY")

        # 2. Record genuine unreachable network errors on another host
        for _ in range(3):
            self.service.record_fetch_event(
                "broken-ats.io",
                status_code=504,
                error="Connection timed out after 30s",
                is_unreachable=True,
            )

        report2 = self.service.get_source_health_report()
        broken = next((s for s in report2["sources"] if s["source_host"] == "broken-ats.io"), None)
        self.assertIsNotNone(broken)
        self.assertEqual(broken["unreachable_count"], 3)
        self.assertEqual(broken["closed_roles"], 0)
        self.assertEqual(broken["health_status"], "UNREACHABLE")

    def test_manual_preview_metrics_are_host_only_and_separate_from_network_health(self):
        self.service.record_fetch_event(
            "jobs.smartrecruiters.com",
            error="HTTP_403",
            details={"operation": "manual_link_preview", "extraction_status": "failed", "metadata_source": None},
        )
        self.service.record_fetch_event(
            "jobs.smartrecruiters.com",
            details={"operation": "manual_link_preview", "extraction_status": "complete", "metadata_source": "smartrecruiters_api"},
        )
        report = self.service.get_source_health_report()
        host = next(source for source in report["sources"] if source["source_host"] == "jobs.smartrecruiters.com")
        self.assertEqual(host["manual_link_previews"], {"complete": 1, "partial": 0, "failed": 1})
        self.assertEqual(host["unreachable_count"], 0)
        persisted = self.service.events_file.read_text(encoding="utf-8")
        self.assertNotIn("/publication/", persisted)
        self.assertNotIn("sid=", persisted)

    def test_connector_normalization_fixtures_and_unique_yield(self):
        fixtures_dir = Path(__file__).resolve().parent / "fixtures" / "source_connectors"

        # 1. Greenhouse fixture: contains 3 jobs, 1 is a duplicate ID
        with open(fixtures_dir / "greenhouse_payload.json", "r", encoding="utf-8") as f:
            gh_data = json.load(f)

        gh_leads = gh_data.get("jobs", [])
        normalized_gh = []
        for lead in gh_leads:
            norm = self.service.normalize_connector_lead({
                "id": lead.get("id"),
                "title": lead.get("title"),
                "company": "Monzo",
                "url": lead.get("absolute_url"),
                "application_eligible": bool(lead.get("metadata")),
                "sponsorship": {"status": "ROLE_CONFIRMED"},
            }, "boards.greenhouse.io")
            normalized_gh.append(norm)

        # Unique count should be 2 despite 3 input entries
        unique_ids = {j["job_id"] for j in normalized_gh}
        self.assertEqual(len(unique_ids), 2)
        self.assertTrue(all(j["posting_status"] == "OPEN" for j in normalized_gh))
        self.assertTrue(all(j["source"]["host"] == "boards.greenhouse.io" for j in normalized_gh))

        # 2. Lever fixture
        with open(fixtures_dir / "lever_payload.json", "r", encoding="utf-8") as f:
            lever_data = json.load(f)

        normalized_lever = []
        for lead in lever_data:
            norm = self.service.normalize_connector_lead({
                "id": lead.get("id"),
                "title": lead.get("text"),
                "company": "Revolut",
                "url": lead.get("hostedUrl"),
                "application_eligible": "sponsor" in lead.get("descriptionPlain", "").lower(),
            }, "jobs.lever.co")
            normalized_lever.append(norm)

        self.assertEqual(len(normalized_lever), 2)
        self.assertEqual(normalized_lever[0]["company"], "Revolut")
        self.assertTrue(normalized_lever[0]["application_eligible"])

        # 3. Microsoft PCSX fixture
        with open(fixtures_dir / "microsoft_pcsx_payload.json", "r", encoding="utf-8") as f:
            ms_data = json.load(f)

        positions = ms_data["data"]["positions"]
        normalized_ms = []
        for pos in positions:
            norm = self.service.normalize_connector_lead({
                "id": pos.get("id"),
                "title": pos.get("name"),
                "company": "Microsoft",
                "url": pos.get("positionUrl"),
                "application_eligible": True,
            }, "careers.microsoft.com")
            normalized_ms.append(norm)

        self.assertEqual(len(normalized_ms), 2)
        self.assertEqual(normalized_ms[0]["company"], "Microsoft")
        self.assertIn("azure storage", normalized_ms[0]["title"].lower())

    def test_source_health_api_endpoints(self):
        with patch.object(main, "source_health_service", self.service):
            # Record an event via API
            res = self.client.post("/api/sources/health/record", json={
                "host_or_url": "https://jobs.lever.co/revolut/1",
                "status_code": 200,
                "is_unreachable": False,
                "is_closed": False,
            })
            self.assertEqual(res.status_code, 200)

            # Get health report
            res = self.client.get("/api/sources/health")
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertIn("summary", data)
            self.assertIn("sources", data)
            lever_src = next((s for s in data["sources"] if "lever" in s["source_host"]), None)
            self.assertIsNotNone(lever_src)
            self.assertEqual(lever_src["health_status"], "HEALTHY")


if __name__ == "__main__":
    unittest.main()
