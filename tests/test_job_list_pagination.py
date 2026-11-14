"""Pagination contract checks using temporary in-memory job fixtures."""

import csv
import io
import unittest

from fastapi.testclient import TestClient

from backend import main
from test_support import JobFactory


class FixtureRepository:
    def __init__(self, records):
        self.records = records

    def latest_records(self, country="UK", date=None):
        return list(self.records)

    def registry(self):
        return {"records": {record["job_id"]: record for record in self.records}}

    def checkpoints(self):
        return {"applications": {record["job_id"]: {"status": "SHORTLISTED"} for record in self.records}}


class JobListPaginationTests(unittest.TestCase):
    def setUp(self):
        make_job = JobFactory()
        self.records = [make_job(
            f"fixture-{index:03d}", title=f"Engineer {index}", country_code="UK", track="UK",
            source={"manual_import": True}, fit={"score": 0},
        ) for index in range(237)]
        self.original_repository = main.job_repository
        main.job_repository = FixtureRepository(self.records)

    def tearDown(self):
        main.job_repository = self.original_repository

    def test_every_fixture_is_reachable_across_server_pages(self):
        client = TestClient(main.app)
        collected = []
        total = None
        for offset in range(0, 237, 20):
            response = client.get(f"/api/jobs?is_shortlist_view=true&country=ALL&status=ALL&limit=20&offset={offset}")
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            total = payload["total"]
            collected.extend(job["job_id"] for job in payload["jobs"])
        self.assertEqual(total, 237)
        self.assertEqual(len(collected), 237)
        self.assertEqual(len(set(collected)), 237)

    def test_export_has_same_full_scope_and_invalid_pagination_is_rejected(self):
        client = TestClient(main.app)
        response = client.get("/api/jobs/export?is_shortlist_view=true&country=ALL&status=ALL&limit=5000")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(list(csv.DictReader(io.StringIO(response.text)))), 237)
        self.assertEqual(client.get("/api/jobs?limit=0").status_code, 422)
        self.assertEqual(client.get("/api/jobs?offset=-1").status_code, 422)

    def test_direct_calls_match_http_defaults_and_disposition_filters(self):
        client = TestClient(main.app)
        # These defaults must be Python values as well as HTTP query metadata:
        # CSV export and saved-search diffs invoke list_jobs directly.
        for disposition in ("ACTIVE", "ALL"):
            with self.subTest(disposition=disposition):
                direct = main.list_jobs(country="ALL", status="ALL", role_disposition=disposition)
                response = client.get("/api/jobs", params={
                    "country": "ALL", "status": "ALL", "role_disposition": disposition,
                })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(direct, response.json())
                self.assertEqual(direct["total"], 237)
        default = main.list_jobs(country="ALL", status="ALL")
        self.assertEqual(default, main.list_jobs(country="ALL", status="ALL", role_disposition="ACTIVE"))
        self.assertEqual(main.list_jobs(country="ALL", status="ALL", role_disposition="INVALID")["total"], 0)
        for query in ("role_disposition=bad", "sort_by=bad", "date_type=bad", "date_from=2026-10-01"):
            with self.subTest(query=query):
                self.assertEqual(client.get(f"/api/jobs?{query}").status_code, 422)

    def test_list_uses_summary_and_detail_route_retains_full_content(self):
        record = self.records[0]
        record.update({
            "description_text": "Detailed role description " * 100,
            "decision_history": [{"reason": "history"}],
            "sponsorship": {"status": "UNKNOWN", "evidence": [{"excerpt": "private evidence"}], "unresolved_questions": ["visa"]},
        })
        payload = main.list_jobs(country="ALL", status="ALL", is_shortlist_view=True, limit=20, offset=0)
        summary = payload["jobs"][0]
        self.assertNotIn("description_text", summary)
        self.assertNotIn("decision_history", summary)
        self.assertNotIn("evidence", summary["sponsorship"])
        self.assertNotIn("unresolved_questions", summary["sponsorship"])

        detail = main.get_job(record["job_id"], country="UK")
        self.assertEqual(detail["description_text"], record["description_text"])
        self.assertEqual(detail["sponsorship"]["evidence"][0]["excerpt"], "private evidence")


if __name__ == "__main__":
    unittest.main()
