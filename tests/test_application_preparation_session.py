"""Tests for Application Preparation Sessions (A06).

Verifies the state machine, metadata-only durable ledger, privacy boundary,
resume attachment confirmation gate, and recovery of interrupted sessions.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
scripts_dir = ROOT / "pipeline" / "scripts"
if str(scripts_dir) not in sys.path:
    sys.path.insert(0, str(scripts_dir))

from fastapi.testclient import TestClient

from pipeline.scripts import job_pipeline as pipeline_api
from backend import main
from backend.services.application_autofill import ApplicationAutofillService
from backend.services.application_preparation_state import (
    ACTIVE_STATES,
    ALLOWED_STATES,
    TERMINAL_STATES,
    ApplicationPreparationStateStore,
)


class ApplicationPreparationSessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.pipeline_root = Path(self.tempdir.name)
        (self.pipeline_root / "applications").mkdir(parents=True, exist_ok=True)
        (self.pipeline_root / "config").mkdir(parents=True, exist_ok=True)
        (self.pipeline_root / "searches" / "audits").mkdir(parents=True, exist_ok=True)
        (self.pipeline_root / "resumes").mkdir(parents=True, exist_ok=True)

        self.resume_file = self.pipeline_root / "resumes" / "Resume.pdf"
        self.resume_file.write_bytes(b"%PDF-1.4 Fake resume content for testing purposes only")

        self.store = ApplicationPreparationStateStore(self.pipeline_root, pipeline_api)

        self.job = {
            "job_id": "uk-sample-job-001",
            "company": "Test Employer Corp",
            "title": "Senior Systems Engineer",
            "country_code": "UK",
            "track": "INTERNATIONAL_RELOCATION",
            "apply_url": "https://careers.example.com/jobs/123/apply",
            "exact_apply_url": "https://careers.example.com/jobs/123/apply",
            "application_eligible": True,
            "posting_status": "OPEN",
            "link_quality": "EXACT_REQUISITION",
            "eligibility": {"overall": "PASS"},
            "sponsorship": {"status": "ROLE_CONFIRMED"},
            "application_status": "SHORTLISTED",
        }

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_session_lifecycle_and_allowed_states(self) -> None:
        session_id = self.store.start(
            job_id="test-job-1",
            company="Acme Corp",
            title="Senior Developer",
            country_code="UK",
            apply_url="https://example.com/jobs/1",
            engine="gemini",
            model="gemini-3.8-flash",
            resume_filename="Resume.pdf",
            resume_sha256="abc123hash",
            resume_attachment_confirmed=True,
        )
        self.assertTrue(session_id)

        # Initial state is STARTING
        sessions = self.store.list_recent()
        self.assertEqual(1, len(sessions))
        s = sessions[0]
        self.assertEqual("STARTING", s["state"])
        self.assertEqual("test-job-1", s["job_id"])
        self.assertEqual("Acme Corp", s["company"])
        self.assertEqual(True, s["resume_attachment_confirmed"])
        self.assertEqual("abc123hash", s["resume_sha256"])

        # Progress through active states
        for state in ("INSPECTING", "READY_FOR_REVIEW", "FILLING", "REVIEW_REQUIRED"):
            updated = self.store.update(session_id, state)
            self.assertIsNotNone(updated)
            self.assertEqual(state, updated["state"])

        # Close session
        closed = self.store.update(session_id, "CLOSED")
        self.assertEqual("CLOSED", closed["state"])

    def test_privacy_boundary_persists_no_answers_prompts_or_resume_bytes(self) -> None:
        session_id = self.store.start(
            job_id="test-job-2",
            company="Confidential Ltd",
            title="Lead Engineer",
            country_code="UK",
            apply_url="https://example.com/apply",
            engine="gemini",
            model="gemini-3.8-flash",
            resume_filename="Resume.pdf",
            resume_sha256="deadbeef",
            resume_attachment_confirmed=False,
        )
        self.store.update(session_id, "REVIEW_REQUIRED")

        # Read the raw ledger file directly from disk
        ledger_path = self.pipeline_root / "applications" / "application_preparation_sessions.json"
        raw_text = ledger_path.read_text(encoding="utf-8")
        raw_json = json.loads(raw_text)

        # Verify allowed keys only
        session_data = raw_json["sessions"][session_id]
        forbidden_keys = {
            "answers", "form_fields", "candidate_answers", "prompts", "prompt",
            "request_prompt", "response_raw", "page_text", "resume_bytes",
            "candidate_profile", "password", "token", "secrets",
        }
        for k in session_data.keys():
            self.assertNotIn(k, forbidden_keys)

        self.assertNotIn("Fake resume content", raw_text)
        self.assertNotIn("password", raw_text.lower())

    def test_recover_interrupted_transitions_active_sessions_on_startup(self) -> None:
        s1 = self.store.start(
            job_id="j1", company="C1", title="T1", country_code="UK",
            apply_url="https://example.com/1", engine="gemini", model="gemini-3.8-flash",
            resume_filename=None, resume_sha256=None, resume_attachment_confirmed=False,
        )
        s2 = self.store.start(
            job_id="j2", company="C2", title="T2", country_code="UK",
            apply_url="https://example.com/2", engine="gemini", model="gemini-3.8-flash",
            resume_filename=None, resume_sha256=None, resume_attachment_confirmed=False,
        )
        self.store.update(s1, "INSPECTING")
        self.store.update(s2, "CLOSED")

        # Simulate backend restart by creating a new store instance
        new_store = ApplicationPreparationStateStore(self.pipeline_root, pipeline_api)
        sessions = {s["session_id"]: s for s in new_store.list_recent()}

        self.assertEqual("INTERRUPTED", sessions[s1]["state"])
        self.assertEqual("BACKEND_RESTARTED", sessions[s1]["safe_error_code"])
        self.assertEqual("CLOSED", sessions[s2]["state"])

    def test_review_receipt_survives_restart_and_late_cli_exit(self):
        session_id = self.store.start(
            job_id="test-review", company="Fixture", title="Engineer", country_code="UK",
            apply_url="https://example.com/job", engine="codex", model="test",
            resume_filename=None, resume_sha256=None, resume_attachment_confirmed=False,
        )
        self.store.update(session_id, "INSPECTING")
        receipt = self.store.review_path(session_id)
        receipt.parent.mkdir()
        counts = {"discovered": 8, "verified": 5, "unresolved": 3}
        report = {"state": "READY_FOR_REVIEW", **counts, "updated_at": "2026-12-06T00:00:00Z"}
        receipt.write_text(json.dumps({**report, "verified": 6}))
        self.assertEqual("INSPECTING", self.store.get(session_id)["state"])
        self.store.recover_interrupted()
        self.assertEqual("INTERRUPTED", self.store.get(session_id)["state"])
        receipt.write_text(json.dumps(report))
        self.store.interrupt_if_unreviewed(session_id)
        self.assertEqual("READY_FOR_REVIEW", self.store.list_recent()[0]["state"])
        self.assertEqual(counts, self.store.get(session_id)["review_counts"])
        self.store.update(session_id, "CLOSED")
        receipt.unlink()
        self.assertEqual(counts, self.store.get(session_id)["review_counts"])

    def test_agent_exit_without_handoff_does_not_mark_session_ready(self):
        session_id = self.store.start(
            job_id="test-exit", company="Fixture", title="Engineer", country_code="UK",
            apply_url="https://example.com/job", engine="codex", model="test",
            resume_filename=None, resume_sha256=None, resume_attachment_confirmed=False,
        )
        self.store.update(session_id, "INSPECTING")
        self.store.interrupt_if_unreviewed(session_id)
        session = self.store.get(session_id)
        self.assertEqual("INTERRUPTED", session["state"])
        self.assertEqual("AGENT_EXITED_BEFORE_REVIEW", session["safe_error_code"])

    def test_file_sha256_computes_accurate_hash(self) -> None:
        computed = ApplicationAutofillService._file_sha256(self.resume_file)
        self.assertIsNotNone(computed)
        self.assertEqual(64, len(computed))

        # Missing file returns None
        self.assertIsNone(ApplicationAutofillService._file_sha256(self.pipeline_root / "missing.pdf"))
        self.assertIsNone(ApplicationAutofillService._file_sha256(None))


    def test_api_endpoints_accept_resume_attachment_and_return_sessions(self) -> None:
        client = TestClient(main.app)

        from backend.repositories.job_repository import JobRepository
        from backend.schemas import ApplicationAutofillV2Response

        async def fake_launch(job, attach_resume_confirmed=False):
            self.assertTrue(attach_resume_confirmed)
            return ApplicationAutofillV2Response(
                job_id=job["job_id"], company=job["company"], title=job["title"],
                apply_url=job["exact_apply_url"], model="test-model", terminal_pid=123,
            )

        with (
            patch.object(main, "get_job", return_value=self.job),
            patch.object(main, "job_repository", JobRepository(self.pipeline_root, pipeline_api)),
            patch.object(main, "update_job_status", return_value={}),
            patch.object(main.application_autofill_service, "preparation_state", self.store),
            patch.object(main.application_autofill_service, "launch_gemini_interactive", side_effect=fake_launch),
        ):
            res = client.get("/api/applications/preparation-sessions")
            self.assertEqual(200, res.status_code)
            self.assertIsInstance(res.json(), list)
            res_v2 = client.post(
                "/api/applications/autofill-v2/start",
                json={"job_id": self.job["job_id"], "attach_resume_confirmed": True},
            )
            self.assertEqual(200, res_v2.status_code)
            self.assertTrue(res_v2.json()["tracker_updated"])
            # The existing GET-only SPA fallback returns 405 for absent POST routes.
            self.assertEqual(405, client.post("/api/applications/autofill-v3/start", json={}).status_code)
            self.assertNotIn("/api/applications/autofill-v3/start", main.app.openapi()["paths"])



if __name__ == "__main__":
    unittest.main()
