"""Unit tests for repository and agent-command strategy boundaries."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.scripts import job_pipeline as pipeline_api
from backend.repositories.job_repository import JobRepository
from backend.schemas import RunSkillRequest
from backend.services.agent_commands import build_agent_command


class JobRepositoryTests(unittest.TestCase):
    def test_latest_records_prefers_eligible_batch_and_can_filter_date(self):
        fixture_root = ROOT / "tests" / "fixtures" / "job_repository"
        repository = JobRepository(fixture_root, pipeline_api)

        self.assertEqual(
            [{"job_id": "fixture-new", "application_eligible": True}],
            repository.latest_records("UK"),
        )
        self.assertEqual(
            [{"job_id": "fixture-old", "application_eligible": False}],
            repository.latest_records("UK", "2026-09-24"),
        )

    def test_checkpoints_have_default_and_persisted_forms(self):
        class RecordingPipelineApi:
            def __init__(self):
                self.writes = []

            def __getattr__(self, name):
                return getattr(pipeline_api, name)

            def write_json(self, path, value):
                self.writes.append((path, value))

        pipeline = RecordingPipelineApi()
        repository = JobRepository(ROOT / "tests" / "fixtures" / "job_repository", pipeline)
        self.assertEqual({}, repository.checkpoints()["applications"])

        persisted = {"version": "2.0.0", "applications": {"job-1": {"status": "APPLIED"}}}
        repository.save_checkpoints(persisted)
        self.assertEqual((repository.checkpoints_path, persisted), pipeline.writes[0])


class AgentCommandStrategyTests(unittest.TestCase):
    def test_codex_strategy(self):
        command = build_agent_command("codex", "codex.exe", "model-x", Path("C:/workspace"), "find roles")
        self.assertEqual(
            ["codex.exe", "exec", "--model", "model-x", "--json", "--dangerously-bypass-approvals-and-sandbox", "find roles"],
            command,
        )

    def test_gemini_and_legacy_direct_strategy(self):
        root = Path("C:/workspace")
        expected = [
            "agy.exe",
            "--model",
            "model-y",
            "--effort",
            "medium",
            "--add-dir",
            str(root),
            "--output-format",
            "stream-json",
            "--print",
            "find roles",
            "--dangerously-skip-permissions",
        ]
        self.assertEqual(expected, build_agent_command("gemini", "agy.exe", "model-y", root, "find roles"))
        self.assertEqual(expected, build_agent_command("direct", "agy.exe", "model-y", root, "find roles"))

    def test_run_request_limits_prompt_size(self):
        with self.assertRaises(ValueError):
            RunSkillRequest(guidance_prompt="x" * 4001)


if __name__ == "__main__":
    unittest.main()
