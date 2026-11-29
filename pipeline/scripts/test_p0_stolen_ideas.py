#!/usr/bin/env python3
"""P0 regression tests: config split, resume similarity, crowd-table parser."""

from __future__ import annotations

from test_support.scenarios import engineering_candidate

import json
import sys
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import candidate_config as cc
import resume_similarity as rs
from job_pipeline import read_json
from parse_crowd_table import parse_markdown_table


ROOT = SCRIPT_DIR.parent
SAMPLE_MD = """| Company | Role | Location | Application Link | Date Posted |
|---|---|---|---|---|
| Acme | Senior Backend Engineer | London, UK | https://boards-api.greenhouse.io/v1/boards/acme/jobs/123 | 2026-09-20 |
| Blog | Staff Engineer | Remote | https://example.com/careers | 2026-09-21 |
"""


class P0Tests(unittest.TestCase):
    def setUp(self):
        import tempfile
        global ROOT
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        ROOT = Path(temporary.name)
        (ROOT / "config").mkdir()
        (ROOT / "config/candidate_profile.json").write_text(json.dumps(engineering_candidate()), encoding="utf-8")

    def test_work_preferences_mirror_profile(self) -> None:
        profile = cc.load_candidate_profile(ROOT / "config")
        prefs = cc.load_work_preferences(ROOT / "config", profile)
        self.assertEqual(
            prefs["target_levels"], profile["candidate"]["employment"]["target_levels"])
        self.assertEqual(
            prefs["priority_domains"],
            profile["candidate"]["search_preferences"]["priority_domains"])
        self.assertEqual(
            prefs["locations"]["notice_period_days"],
            profile["candidate"]["employment"]["notice_period_days"])

    def test_secrets_overlay_does_not_mutate_file(self) -> None:
        before = (ROOT / "config/candidate_profile.json").read_bytes()
        _profile = cc.load_candidate_profile(ROOT / "config")
        after = (ROOT / "config/candidate_profile.json").read_bytes()
        self.assertEqual(before, after)

    def test_work_modes_load_from_split_preferences_without_contact_secrets(self) -> None:
        config = ROOT / "config"
        modes = {"reject_hybrid_or_in_person_relocation_roles": True, "hybrid_max_days": 1}
        (config / "work_preferences.json").write_text(json.dumps({"work_modes": modes}), encoding="utf-8")
        profile = cc.load_candidate_profile(config)
        self.assertEqual(modes, profile["candidate"]["work_modes"])
        self.assertNotIn("work_modes", read_json(config / "candidate_profile.json")["candidate"])

    def test_resume_similarity_is_display_only(self) -> None:
        profile = cc.load_candidate_profile(ROOT / "config")
        good = rs.resume_similarity(
            "Senior Backend Engineer",
            "Java Kafka AWS distributed systems microservices high availability",
            profile)
        bad = rs.resume_similarity("Pastry Chef", "Baking croissants french pastry", profile)
        self.assertGreaterEqual(good["score"], 0.0)
        self.assertLessEqual(good["score"], 100.0)
        self.assertGreater(good["score"], bad["score"])
        self.assertTrue(any("kafka" in t or "distributed systems" in t
                            for t in good["overlap_terms"]))

    def test_crowd_table_parser_holds_generic_pages(self) -> None:
        res = parse_markdown_table(SAMPLE_MD, source_name="test")
        self.assertEqual(1, len(res["leads"]))
        self.assertEqual(1, len(res["held"]))
        lead = res["leads"][0]
        self.assertTrue(lead["needs_stage2_resolution"])
        self.assertEqual("", lead["description_text"])
        self.assertIn("not_exact_requisition", res["held"][0]["reasons"][0])

    def test_crowd_table_json_roundtrip(self) -> None:
        res = parse_markdown_table(SAMPLE_MD, source_name="test")
        payload = json.dumps(res["leads"])
        self.assertIn("exact_apply_url", payload)


if __name__ == "__main__":
    unittest.main(verbosity=2)
