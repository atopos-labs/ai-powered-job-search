import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline" / "scripts"))

import cli_job_analysis as analysis


def _events(*events):
    return "\n".join(json.dumps(event) for event in events)


class CliJobAnalysisTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(analysis, "_cache_path", return_value=Path(temporary) / "analysis.sqlite3"))

    def test_codex_and_gemini_protocols_require_success_and_reject_tool_use(self):
        payload = '{"results":[]}'
        answer = {"type": "item.completed", "item": {"type": "agent_message", "text": payload}}
        complete = {"type": "turn.completed"}
        tool = {"type": "item.started", "item": {"type": "command_execution"}}
        self.assertEqual(analysis._response(_events(answer, complete), "codex"), {"results": []})
        self.assertEqual(analysis._response(_events(answer), "codex"), {})
        self.assertEqual(analysis._response(_events(tool, answer, complete), "codex"), {})
        chunks = [{"type": "message", "role": "assistant", "delta": True, "content": part}
                  for part in (payload[:5], payload[5:])]
        self.assertEqual(analysis._response(_events(*chunks, {"type": "result", "status": "success"}), "gemini"),
                         {"results": []})
        self.assertEqual(analysis._response(_events(*chunks, {"type": "result", "status": "error"}), "gemini"), {})
        self.assertEqual(analysis._response(json.dumps({"response": f"```json\n{payload}\n```"}), "gemini"), {"results": []})

    def test_opencode_analysis_requires_a_completed_text_only_turn(self):
        answer = {"type": "text", "part": {"text": '{"results":[]}'}}
        complete = {"type": "step_finish", "part": {"reason": "stop"}}
        tool = {"type": "tool_use", "part": {"tool": "read"}}
        self.assertEqual(analysis._response(_events(answer, complete), "opencode"), {"results": []})
        self.assertEqual(analysis._response(_events(answer), "opencode"), {})
        self.assertEqual(analysis._response(_events(tool, answer, complete), "opencode"), {})

    def test_limits_prompt_data_and_rejects_cross_posting_evidence(self):
        postings = [
            {"title": "Backend Engineer", "description_text": "Build Java APIs. Email hr@example.com.",
             "private_note": "internal-identifier", "apply_url": "https://example.com/job?id=123&token=do-not-send"},
            {"title": "Engineer", "description_text": "Six years required"},
        ]
        profile = {"candidate": {"identity": {"full_name": "Private Name", "current_country": "India"},
                                 "verified_claims": ["private claim"], "search_preferences": {"desired_roles": ["Backend"]},
                                 "technical_stack": {"coding_languages": ["Java"]}}}

        def fake_run(command, env, cwd, prompt, timeout, cancelled):
            self.assertFalse(list(cwd.iterdir()))
            for private in ("Private Name", "hr@example.com", "private claim", "internal-identifier", "do-not-send"):
                self.assertNotIn(private, prompt)
            self.assertIn("coding_languages", prompt)
            self.assertIn("https://example.com/job?id=123", prompt)
            return json.dumps({"results": [{"id": 0, "verdicts": {
                "seniority": {"choice": "SENIOR", "evidence": "Six years required"},
                "fit": {"choice": "STRONG_MATCH", "evidence": "Build Java APIs"},
                "link": {"choice": "EXACT_REQUISITION", "evidence": "/job?id=123"},
            }}]})

        with patch.object(analysis.shutil, "which", return_value="test-codex"), patch.object(analysis, "_run", side_effect=fake_run):
            output = analysis.analyze_postings(postings, provider="codex", profile=profile, want=("seniority", "fit", "link"))
        self.assertEqual(output, [{"fit": (22, "Codex: Build Java APIs"), "link": "EXACT_REQUISITION"}, {}])

    def test_retains_completed_batches_and_discards_duplicate_ids(self):
        verdicts = {"family": {"choice": "SOFTWARE_ENGINEERING", "evidence": "Engineer"}}
        response = json.dumps({"results": [{"id": n, "verdicts": verdicts} for n in (0, 1, 1, True, 100)]})
        postings = [{"title": f"Engineer {index}"} for index in range(7)]
        with patch.object(analysis.shutil, "which", return_value="test-codex"), patch.object(analysis, "_run", side_effect=[response, None]) as run:
            results = analysis.analyze_postings(postings, provider="codex", want=("family",))
        self.assertEqual(run.call_count, 2)
        self.assertEqual(results, [{"family": "SOFTWARE_ENGINEERING"}] + [{}] * 6)

    def test_opencode_bulk_retries_one_slow_batch_and_keeps_order(self):
        postings = [{"title": f"Engineer {index}"} for index in range(8)]
        ticks = []

        def run(_, __, ___, prompt, timeout, cancelled):
            batch = json.loads(prompt.splitlines()[-1])["postings"]
            self.assertEqual(timeout, 150)
            if len(batch) == 6:
                analysis._LAST_FAILURE.set("timeout")
                return None
            verdicts = [{"id": row["id"], "verdicts": {"family": {
                "choice": "SOFTWARE_ENGINEERING", "evidence": row["title"],
            }}} for row in batch]
            return _events({"type": "text", "part": {"text": json.dumps({"results": verdicts})}},
                           {"type": "step_finish", "part": {"reason": "stop"}})

        with patch.object(analysis, "resolve_opencode", return_value="test-opencode"), patch.object(analysis, "_run", side_effect=run) as worker:
            outcome = analysis.analyze_postings(
                postings, provider="opencode", want=("family",), bulk=True, timeout_seconds=150,
                progress=lambda done, total: ticks.append((done, total)),
            )
        self.assertEqual(outcome, [{"family": "SOFTWARE_ENGINEERING"}] * 8)
        self.assertEqual(worker.call_count, 4)
        self.assertEqual(ticks[0], (0, 8))
        self.assertEqual(ticks[-1], (8, 8))
        self.assertEqual(len(ticks), 3)
        self.assertIsNone(analysis.analysis_failure())

    def test_opencode_bulk_preserves_other_verdicts_if_a_worker_raises(self):
        postings = [{"title": f"Engineer {index}"} for index in range(7)]

        def run(batch, *args):
            if len(batch) == 6:
                raise RuntimeError("fixture worker failure")
            return [{"family": "SOFTWARE_ENGINEERING"}], None

        with patch.object(analysis, "resolve_opencode", return_value="test-opencode"), patch.object(analysis, "_analyze_batch", side_effect=run):
            outcome = analysis.analyze_postings(postings, provider="opencode", want=("family",), bulk=True)
        self.assertEqual(outcome, [{}] * 6 + [{"family": "SOFTWARE_ENGINEERING"}])
        self.assertEqual(analysis.analysis_failure(), "cli_failed")

    def test_large_opencode_queue_keeps_batches_at_six_with_the_configured_model(self):
        postings = [{"title": f"Engineer {index}"} for index in range(50)]
        model = "opencode-go/deepseek-v4.1-flash"
        ticks = []

        def run(command, _env, _cwd, prompt, _timeout, _cancelled):
            self.assertEqual(command[command.index("--model") + 1], model)
            batch = json.loads(prompt.splitlines()[-1])["postings"]
            self.assertLessEqual(len(batch), 6)
            verdicts = [{"id": row["id"], "verdicts": {"fit": {
                "choice": "STRONG_MATCH", "evidence": row["title"],
            }}} for row in batch]
            return _events({"type": "text", "part": {"text": json.dumps({"results": verdicts})}},
                           {"type": "step_finish", "part": {"reason": "stop"}})

        expected = [{"fit": (22, f"OpenCode: {posting['title']}")} for posting in postings]
        with patch.object(analysis, "resolve_opencode", return_value="test-opencode"), patch.object(analysis, "_run", side_effect=run) as worker:
            first = analysis.analyze_postings(
                postings, provider="opencode", model=model, want=("fit",), bulk=True,
                progress=lambda done, total: ticks.append((done, total)),
            )
            self.assertEqual(first, expected)
            self.assertEqual(worker.call_count, 9)
            self.assertEqual(ticks[0], (0, len(postings)))
            self.assertEqual(ticks[-1], (len(postings), len(postings)))
            self.assertEqual(ticks, sorted(ticks))
            self.assertEqual(analysis.analyze_postings(
                postings, provider="opencode", model=model, want=("fit",), bulk=True,
            ), expected)
            self.assertEqual(worker.call_count, 9)

    def test_cache_reuses_complete_agreement_without_crossing_provider_model_profile_or_workspace(self):
        postings = [{"title": "Go Engineer"}]
        response = json.dumps({"results": [{"id": 0, "verdicts": {
            "fit": {"choice": "STRONG_MATCH", "evidence": "Go Engineer"},
        }}]})
        profile = {"candidate": {"technical_stack": {"coding_languages": ["Go"]}}}
        other_profile = {"candidate": {"technical_stack": {"coding_languages": ["Java"]}}}
        with patch.object(analysis.shutil, "which", return_value="test-cli"), patch.object(analysis, "_run", return_value=response) as run:
            first = analysis.analyze_postings(postings, provider="codex", model="gpt-codex", profile=profile, want=("fit",))
            self.assertEqual(analysis.analyze_postings(postings, provider="codex", model="gpt-codex", profile=profile, want=("fit",)), first)
            self.assertEqual(run.call_count, 1)
            analysis.analyze_postings(postings, provider="gemini", model="gpt-codex", profile=profile, want=("fit",))
            analysis.analyze_postings(postings, provider="codex", model="another", profile=profile, want=("fit",))
            analysis.analyze_postings(postings, provider="codex", model="gpt-codex", profile=other_profile, want=("fit",))
            with tempfile.TemporaryDirectory() as other_workspace, patch.object(analysis, "_cache_path", return_value=Path(other_workspace) / "analysis.sqlite3"):
                analysis.analyze_postings(postings, provider="codex", model="gpt-codex", profile=profile, want=("fit",))
            self.assertEqual(run.call_count, 5)

    def test_incomplete_results_remain_retryable(self):
        postings = [{"title": "Go Engineer"}]
        response = json.dumps({"results": [{"id": 0, "verdicts": {
            "family": {"choice": "SOFTWARE_ENGINEERING", "evidence": "Go Engineer"},
        }}]})
        with patch.object(analysis.shutil, "which", return_value="test-cli"), patch.object(analysis, "_run", return_value=response) as run:
            for _ in range(2):
                self.assertEqual(analysis.analyze_postings(postings, provider="codex", want=("family", "seniority")),
                                 [{"family": "SOFTWARE_ENGINEERING"}])
            self.assertEqual(run.call_count, 2)

    def test_bulk_opencode_caches_explicit_unknown_seniority_but_retries_omissions(self):
        postings = [{"title": "Engineer"}, {"title": "Developer"}]
        prompts = []

        def run(_command, _env, _cwd, prompt, _timeout, _cancelled):
            data = json.loads(prompt.splitlines()[-1])
            self.assertIn("UNKNOWN", data["questions"]["seniority"])
            prompts.append([posting["title"] for posting in data["postings"]])
            rows = [{"id": row["id"], "verdicts": {"seniority": {"choice": "UNKNOWN"}}}
                    for row in data["postings"] if row["title"] == "Engineer"]
            return _events({"type": "text", "part": {"text": json.dumps({"results": rows})}},
                           {"type": "step_finish", "part": {"reason": "stop"}})

        with patch.object(analysis, "resolve_opencode", return_value="test-opencode"), patch.object(analysis, "_run", side_effect=run):
            for _ in range(2):
                outcome = analysis.analyze_postings(postings, provider="opencode", want=("seniority",), bulk=True)
                self.assertEqual(outcome, [{"seniority": "UNKNOWN"}, {}])
        self.assertEqual(prompts, [["Engineer", "Developer"], ["Developer"]])

    def test_subprocess_enforces_output_and_time_limits(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(analysis, "_MAX_OUTPUT", 32):
            cwd = Path(directory)
            read = [sys.executable, "-c", "import sys; print(sys.stdin.read())"]
            overlong = [sys.executable, "-c", "print('X' * 100)"]
            stalled = [sys.executable, "-c", "import time; time.sleep(20)"]
            unsupported = [sys.executable, "-c", "import sys; sys.exit('UNSUPPORTED_CLIENT with private diagnostic')"]
            self.assertEqual(analysis._run(read, os.environ.copy(), cwd, "fictional", 3).strip(), "fictional")
            self.assertIsNone(analysis._run(overlong, os.environ.copy(), cwd, "", 3))
            self.assertIsNone(analysis._run(stalled, os.environ.copy(), cwd, "", 0.1))
            self.assertEqual(analysis.analysis_failure(), "timeout")
            cancelled = iter((False, True))
            self.assertIsNone(analysis._run(stalled, os.environ.copy(), cwd, "", 5, lambda: next(cancelled)))
            self.assertEqual(analysis.analysis_failure(), "cancelled")
            self.assertIsNone(analysis._run(unsupported, os.environ.copy(), cwd, "", 3))
            self.assertEqual(analysis.analysis_failure(), "unsupported_client")
