#!/usr/bin/env python3
"""Unit tests for on-demand deduplicated country view (newest wins + deltas)."""
import json
import tempfile
import unittest
from pathlib import Path

import job_pipeline as jp


def _rec(key, job_id, run, status="OPEN", score=70, spons="EMPLOYER_CAPABLE", elig=True):
    return {
        "schema_version": "2.0.0", "job_id": job_id, "canonical_key": key,
        "company": "Acme", "title": "Senior Backend Engineer", "job_family": "SOFTWARE_ENGINEERING",
        "country_code": "REMOTE", "exact_apply_url": f"https://example.test/{job_id}",
        "link_quality": "EXACT_REQUISITION", "posting_status": status,
        "last_checked_at": f"{run}T12:00:00+00:00",
        "audit": {"checked_at": f"{run}T12:00:00+00:00", "result": status, "source": "Fixture", "final_url": f"https://example.test/{job_id}", "detail": "ok"},
        "eligibility": {"overall": "PASS", "role_family": "PASS", "seniority": "PASS", "live_requisition": "PASS", "visa_sponsorship": "PASS", "work_authorization": "PASS", "clearance_or_nationality": "PASS", "candidate_location": "PASS", "reasons": [], "evidence": [], "unresolved_questions": []},
        "sponsorship": {"status": spons}, "fit": {"score": score},
        "application_eligible": elig, "decision_history": [],
    }


class DedupedViewTests(unittest.TestCase):
    def test_newest_wins_and_new_label(self):
        with tempfile.TemporaryDirectory() as d:
            jd = Path(d)
            jp.write_json(jd / "remote_jobs_2026-09-19.json", [_rec("K|a|1", "r1", "2026-09-19", score=60)])
            jp.write_json(jd / "remote_jobs_2026-09-20.json", [_rec("K|a|1", "r1b", "2026-09-20", score=62), _rec("K|a|2", "r2", "2026-09-20", score=61)])
            v = jp.build_deduped_view("remote", jd)
            self.assertEqual(2, len(v["records"]))
            self.assertEqual("r1b", v["records"]["K|a|1"]["record"]["job_id"])
            self.assertEqual("CARRIED", v["records"]["K|a|1"]["delta"])
            self.assertEqual("NEW", v["records"]["K|a|2"]["delta"])

    def test_closed_and_dropped_labels(self):
        with tempfile.TemporaryDirectory() as d:
            jd = Path(d)
            jp.write_json(jd / "uk_jobs_2026-09-19.json", [_rec("K|b|1", "u1", "2026-09-19"), _rec("K|b|2", "u2", "2026-09-19")])
            jp.write_json(jd / "uk_jobs_2026-09-20.json", [_rec("K|b|1", "u1b", "2026-09-20", status="CLOSED", elig=False)])
            v = jp.build_deduped_view("uk", jd)
            self.assertEqual("CLOSED", v["records"]["K|b|1"]["delta"])
            self.assertEqual("DROPPED_FROM_LATEST", v["records"]["K|b|2"]["delta"])

    def test_rescored_on_fit_jump(self):
        with tempfile.TemporaryDirectory() as d:
            jd = Path(d)
            jp.write_json(jd / "de_jobs_2026-09-19.json", [_rec("K|c|1", "d1", "2026-09-19", score=60)])
            jp.write_json(jd / "de_jobs_2026-09-20.json", [_rec("K|c|1", "d1b", "2026-09-20", score=74)])
            v = jp.build_deduped_view("de", jd)
            self.assertEqual("RESCORED", v["records"]["K|c|1"]["delta"])


if __name__ == "__main__":
    unittest.main()
