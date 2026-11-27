import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline" / "scripts"))

import cli_job_analysis as analysis
import job_pipeline


FIRST = {
    "company": "Aster Labs",
    "title": "Backend Engineer",
    "description_text": "Maintain storage reconciliation services. Contact hiring@example.test.",
    "private_note": "Do not expose this note",
}
SECOND = {
    "company": "Aster Labs",
    "title": "Software Engineer, Storage",
    "description_text": "Own storage reconciliation pipelines across regions.",
}


class CliRepostMatchingTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(analysis, "_cache_path", return_value=Path(temporary) / "cache.sqlite3"))
        self.enterContext(patch.object(analysis.shutil, "which", side_effect=lambda executable: executable))

    def test_incomplete_verdicts_are_rejected_and_a_grounded_pair_is_cached(self):
        def fake_run(provider, cli, model, prompt, timeout_seconds):
            self.assertEqual(provider, "codex")
            self.assertNotIn("hiring@example.test", prompt)
            self.assertNotIn("Do not expose this note", prompt)
            postings = json.loads(prompt.splitlines()[-1])
            quote = [posting["description_text"].split(".")[0] for posting in postings]
            return json.dumps({"results": [{
                "choice": "SAME_ROLE", "first_quote": quote[0],
                "second_quote": quote[0] if run.call_count == 1 else quote[1],
            }]})

        with patch.object(analysis, "_run_confined", side_effect=fake_run) as run:
            self.assertIsNone(analysis.compare_repost_pair(FIRST, SECOND, provider="codex"))
            self.assertEqual(analysis.compare_repost_pair(FIRST, SECOND, provider="codex"), "SAME_ROLE")
            self.assertEqual(analysis.compare_repost_pair(SECOND, FIRST, provider="codex"), "SAME_ROLE")
            self.assertEqual(run.call_count, 2)
            updated = {**SECOND, "description_text": SECOND["description_text"] + " Own access controls."}
            self.assertEqual(analysis.compare_repost_pair(FIRST, updated, provider="codex"), "SAME_ROLE")
            self.assertEqual(run.call_count, 3)

    def test_off_and_cross_employer_pairs_make_no_provider_calls(self):
        entries = {
            "one": {"record": FIRST},
            "two": {"record": {**SECOND, "company": "Another Employer"}},
        }
        separate = {"one": ["one"], "two": ["two"]}
        with patch.object(analysis, "compare_repost_pair") as compare:
            self.assertEqual(job_pipeline.cluster_repost_keys(entries, repost_provider="gemini"), separate)
            entries["two"]["record"] = SECOND
            self.assertEqual(job_pipeline.cluster_repost_keys(entries, repost_provider="off"), separate)
            compare.assert_not_called()

    def test_provider_outage_stops_comparisons_without_merging_jobs(self):
        entries = {
            "one": {"record": FIRST, "last_seen": "2026-01-03"},
            "two": {"record": SECOND, "last_seen": "2026-01-02"},
            "three": {"record": {**SECOND, "title": "Storage Developer"}, "last_seen": "2026-01-01"},
        }
        with (
            patch.object(analysis, "compare_repost_pair", return_value=None) as compare,
            patch.object(analysis, "analysis_failure", return_value="authentication_failed"),
        ):
            result = job_pipeline.cluster_repost_keys(
                entries, repost_provider="gemini", repost_executable="gemini.cmd", repost_model="gemini-model",
            )
            self.assertEqual(result, {key: [key] for key in entries})
            compare.assert_called_once()
            self.assertEqual(compare.call_args.kwargs["provider"], "gemini")
            self.assertEqual(compare.call_args.kwargs["executable"], "gemini.cmd")
            self.assertEqual(compare.call_args.kwargs["model"], "gemini-model")

    def test_view_warns_about_partial_matching_and_keeps_proven_matches(self):
        jobs = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for key, record, date in (
            ("a", FIRST, "2026-01-03"),
            ("b", SECOND, "2026-01-02"),
            ("c", SECOND, "2026-01-01"),
        ):
            job_pipeline.write_json(jobs / f"uk_jobs_{date}.json", [
                {**record, "canonical_key": key, "job_id": key, "posting_status": "OPEN"},
            ])
        with (
            patch.object(analysis, "compare_repost_pair", return_value="SAME_ROLE") as compare,
            patch.object(analysis, "analysis_failure", return_value=None),
        ):
            partial = job_pipeline.build_deduped_view(
                "uk", jobs, fuzzy=True, repost_provider="codex", max_fuzzy_calls=1,
            )
            self.assertEqual(partial["records"]["a"]["merged_keys"], ["a", "b"])
            self.assertEqual(set(partial["records"]), {"a", "c"})
            self.assertIn("comparison limit", partial["repost_warning"])
            exact = job_pipeline.build_deduped_view("uk", jobs, repost_provider="codex")
            self.assertEqual(set(exact["records"]), {"a", "b", "c"})
            self.assertNotIn("repost_warning", exact)
            compare.assert_called_once()

        with patch.dict(job_pipeline.os.environ, {"TYPESAFE_API_KEY": ""}):
            missing_key = job_pipeline.build_deduped_view("uk", jobs, fuzzy=True, repost_provider="jev")
            self.assertEqual(set(missing_key["records"]), {"a", "b", "c"})
            self.assertIn("Typesafe API key", missing_key["repost_warning"])


if __name__ == "__main__":
    unittest.main()
