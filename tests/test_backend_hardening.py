"""Focused regression tests for local API safety and SSE stream behavior."""

import unittest
import sys
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import main
from backend.services.configuration import ConfigurationError


class BackendHardeningTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def test_removed_features_are_absent_and_do_not_fall_through_to_frontend(self):
        retired = {
            "/api/discovery/freshness-config", "/api/discovery/audit-incremental",
            "/api/watchlist", "/api/watchlist/follow", "/api/watchlist/{company_name}",
            "/api/watchlist/{company_name}/snapshot",
            "/api/jobs/compare",
        }
        self.assertFalse(retired.intersection(main.app.openapi()["paths"]))
        for url in ("/api/discovery/freshness-config", "/api/watchlist", "/api/watchlist/example/snapshot"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {"detail": "Not Found"})
        self.assertIn(self.client.post("/api/jobs/compare", json={"job_ids": ["a", "b"]}).status_code, {404, 405})

    def tearDown(self):
        for run_id in ("test-sse-resume", "test-active-run", "test-stop-completed"):
            main.RUNS.pop(run_id, None)

    def test_configuration_errors_keep_read_and_write_status_split(self):
        for method, url, service_method, expected_status in (
            ("get", "/api/configuration", "load", 500),
            ("get", "/api/configuration/defaults", "defaults", 500),
            ("put", "/api/configuration", "save", 400),
        ):
            with self.subTest(url=url, method=method):
                with patch.object(main.configuration_service, service_method, side_effect=ConfigurationError("Invalid settings")):
                    options = {"json": {}} if method == "put" else {}
                    response = getattr(self.client, method)(url, **options)
                self.assertEqual(expected_status, response.status_code)
                self.assertEqual({"detail": "Invalid settings"}, response.json())

    def test_sse_replay_does_not_duplicate_events_and_can_resume(self):
        queue = main._SequencedEventQueue()
        history = [
            {"type": "log", "text": "cached event"},
            {"type": "done", "text": "finished", "status": "COMPLETED"},
        ]
        for event in history:
            queue.put_nowait(event)
        main.RUNS["test-sse-resume"] = {
            "status": "COMPLETED",
            "lines": history,
            "queue": queue,
        }

        first = self.client.get("/api/skills/stream/test-sse-resume")
        self.assertEqual(200, first.status_code)
        self.assertEqual("text/event-stream", first.headers["content-type"].split(";")[0])
        self.assertEqual(1, first.text.count("cached event"))
        self.assertIn("id: 1", first.text)
        self.assertNotIn("_sse_id", first.text)

        resumed = self.client.get(
            "/api/skills/stream/test-sse-resume",
            headers={"Last-Event-ID": "1"},
        )
        self.assertEqual(200, resumed.status_code)
        self.assertNotIn("cached event", resumed.text)
        self.assertIn("finished", resumed.text)

    def test_run_rejects_overlapping_discovery_before_side_effects(self):
        main.RUNS["test-active-run"] = {"run_id": "test-active-run", "status": "RUNNING"}
        response = self.client.post(
            "/api/skills/run",
            json={"skill": "ai_discovery_agent", "country": "UK", "engine": "direct"},
        )
        self.assertEqual(409, response.status_code)

    def test_stop_on_completed_run_is_idempotent(self):
        main.RUNS["test-stop-completed"] = {
            "run_id": "test-stop-completed",
            "status": "COMPLETED",
            "token_usage": {},
            "lines": [],
        }
        response = self.client.post("/api/skills/stop/test-stop-completed")
        self.assertEqual(200, response.status_code)
        self.assertEqual("COMPLETED", response.json()["status"])
        self.assertEqual([], main.RUNS["test-stop-completed"]["lines"])

    def test_unknown_origin_is_not_granted_cors_access(self):
        response = self.client.get(
            "/api/health",
            headers={"Origin": "https://untrusted.invalid"},
        )
        self.assertEqual(403, response.status_code)
        self.assertNotIn("access-control-allow-origin", response.headers)


if __name__ == "__main__":
    unittest.main()
