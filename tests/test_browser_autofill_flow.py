"""Saved candidate answers retain job, country and global lookup scopes."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "pipeline" / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "pipeline" / "scripts"))

from candidate_config import (
    normalize_screening_label,
    resolve_answer_from_memory,
    save_answer,
)


class AnswersMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="answers-memory-test-"))
        self.config_dir = self.temp_dir / "pipeline" / "config"
        self.config_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_normalize_screening_label(self):
        self.assertEqual(normalize_screening_label("Will you require visa sponsorship? *"), "will you require visa sponsorship")
        self.assertEqual(normalize_screening_label("   First Name:   "), "first name")
        self.assertEqual(normalize_screening_label("What's your current notice period (days)?"), "what s your current notice period days")

    def test_answers_memory_scoping_hierarchy(self):
        # 1. Global scope
        save_answer("Preferred work arrangement", "Remote", scope="global", config_dir=self.config_dir)
        # 2. Country scope
        save_answer("Preferred work arrangement", "Hybrid", scope="country:UK", config_dir=self.config_dir)
        # 3. Job scope
        save_answer("Preferred work arrangement", "On-site", scope="job:UK-123", config_dir=self.config_dir)

        # Resolving for exact job UK-123 gets job-scoped value
        ans_job = resolve_answer_from_memory("Preferred work arrangement", country="UK", job_id="UK-123", config_dir=self.config_dir)
        self.assertIsNotNone(ans_job)
        self.assertEqual(ans_job[0], "On-site")
        self.assertEqual(ans_job[1], "job:UK-123")

        # Resolving for another UK job falls back to country-scoped value
        ans_country = resolve_answer_from_memory("Preferred work arrangement", country="UK", job_id="UK-999", config_dir=self.config_dir)
        self.assertIsNotNone(ans_country)
        self.assertEqual(ans_country[0], "Hybrid")
        self.assertEqual(ans_country[1], "country:UK")

        # Resolving for a Canadian job falls back to global
        ans_global = resolve_answer_from_memory("Preferred work arrangement", country="CA", job_id="CA-001", config_dir=self.config_dir)
        self.assertIsNotNone(ans_global)
        self.assertEqual(ans_global[0], "Remote")
        self.assertEqual(ans_global[1], "global")


if __name__ == "__main__":
    unittest.main()
