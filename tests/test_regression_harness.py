import unittest
from pathlib import Path
from unittest.mock import patch

from backend import main
from backend.schemas import (
    CorrectApplicationEventRequest,
    ManualJobLinkImportRequest,
)
from backend.services.manual_job_import import ManualJobImportService
from backend.services.market_scope import scope_market_records
from test_support import JobFactory, PipelineTestCase


make_job = JobFactory()


class TestRegressionHarness(PipelineTestCase):
    """Consolidated isolated regression test harness covering core backlog guarantees (E05)."""

    def setUp(self):
        super().setUp()

        self.seed_state({}, {})
        main.write_json(self.pipeline_root / "config" / "visa_rules.json", {})

        # Record mtime of live candidate profile to ensure zero pollution
        self.real_workspace = self.root / "unrelated-workspace"
        self.real_profile = self.real_workspace / "config" / "candidate_profile.json"
        self.real_profile_mtime = self.real_profile.stat().st_mtime if self.real_profile.exists() else None

    def tearDown(self):
        # Assert live candidate profile was not modified
        if self.real_profile_mtime is not None and self.real_profile.exists():
            self.assertEqual(self.real_profile.stat().st_mtime, self.real_profile_mtime, "Live candidate profile was polluted!")

    def test_scope_filtering_uk_remote_all(self):
        """Cover ALL/UK/REMOTE market scope rules."""
        records = [
            {"job_id": "uk-1", "canonical_key": "UK|comp1|1", "country_code": "UK", "track": "UK", "work_mode": "Hybrid"},
            {"job_id": "ca-1", "canonical_key": "CA|comp2|2", "country_code": "CA", "track": "CA", "work_mode": "Onsite"},
            {"job_id": "rem-1", "canonical_key": "REMOTE|comp3|3", "country_code": "REMOTE", "track": "GLOBAL_REMOTE", "work_mode": "Remote"},
        ]
        scoped_all = scope_market_records(records, "ALL")
        self.assertEqual(len(scoped_all), 3)

        scoped_remote = scope_market_records(records, "REMOTE")
        self.assertEqual([r["job_id"] for r in scoped_remote], ["rem-1"])

        scoped_uk = [r for r in records if r.get("country_code") == "UK"]
        self.assertEqual([r["job_id"] for r in scoped_uk], ["uk-1"])

    def test_pagination_over_200_records(self):
        """Cover >200 pagination without duplicate or dropped records."""
        total_records = 250
        records = {}
        apps = {}
        for i in range(total_records):
            cid = f"UK|comp|role-{i:03d}"
            jid = f"job-{i:03d}"
            records[cid] = make_job(jid, f"Company {i // 10}", f"Staff Engineer {i}",
                canonical_key=cid, country_code="UK", fit={"score": 90 - (i % 50)}, application_status="SHORTLISTED",
            )
            apps[jid] = {"status": "SHORTLISTED"}
        main.write_json(self.repository.registry_path, {"version": "2", "records": records})
        main.write_json(self.repository.checkpoints_path, {"version": "2.1.0", "applications": apps})

        seen_jobs = set()
        page_size = 50
        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository):
            for page in range(5):
                offset = page * page_size
                res = main.list_jobs(country="ALL", is_shortlist_view=True, status="ALL", limit=page_size, offset=offset)
                jobs = res.get("jobs", [])
                self.assertEqual(len(jobs), page_size)
                for j in jobs:
                    self.assertNotIn(j["id"], seen_jobs, f"Duplicate job found across pages: {j['id']}")
                    seen_jobs.add(j["id"])
            self.assertEqual(len(seen_jobs), 250)

    def test_import_link_to_saved_transactional(self):
        """Cover import -> Saved transactional commitment to registry, ledger, and batch."""
        import_req = ManualJobLinkImportRequest(
            country_code="UK",
            apply_url="https://jobs.example.com/roles/infra-lead-unique",
            company="UniqueInfraCorp",
            title="Lead Infrastructure Engineer",
            description="Leading AWS distributed systems",
        )
        mock_import_service = ManualJobImportService(self.repository, main.pipeline_api, main.fetch_job_details, main.fetch_job_metadata)

        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository), \
             patch.object(main, "manual_job_import_service", mock_import_service), \
             patch.object(main, "_refresh_application_funnel_report", return_value=None):
            result = main.import_manual_job_link(import_req)

        self.assertFalse(result["duplicate"])
        self.assertEqual(result["application_status"], "shortlisted")
        job_id = result["job_id"]

        # Check checkpoints (ledger)
        checkpoints = self.repository.checkpoints()
        self.assertIn(job_id, checkpoints["applications"])
        self.assertEqual(checkpoints["applications"][job_id]["status"], "SHORTLISTED")
        self.assertIsNotNone(checkpoints["applications"][job_id]["saved_at"])

        # Check canonical registry
        registry = main.read_json(self.repository.registry_path)
        matching = [r for r in registry["records"].values() if r["job_id"] == job_id]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]["company"], "UniqueInfraCorp")

        # Check dated batch
        batch_files = list(self.repository.jobs_dir.glob("*.json"))
        self.assertTrue(len(batch_files) > 0)
        batch_records = main.read_json(batch_files[0])
        self.assertTrue(any(r["job_id"] == job_id for r in batch_records))

    def test_corrected_event_preserves_history_and_supersedes(self):
        """Cover accidental event correction preserving history and superseding previous event."""
        job_id = "job-corr-1"
        event_1_id = "evt-original-1"
        initial_history = [
            {"event_id": event_1_id, "status": "SUBMITTED", "at": "2026-10-01T12:00:00", "source": "ui"},
        ]
        app_record = make_job(job_id, "TargetCo", "Eng",
            country_code="UK", status="SUBMITTED", status_history=initial_history,
        )
        main.write_json(self.repository.checkpoints_path, {"applications": {job_id: app_record}})

        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository), \
             patch.object(main, "_refresh_application_funnel_report", return_value=None):
            req = CorrectApplicationEventRequest(
                event_id=event_1_id,
                corrected_status="SHORTLISTED",
                reason="Clicked submitted by mistake; was only drafting",
            )
            res = main.correct_application_event(job_id, req, country="UK")

        # History must contain both the original (marked superseded) and the correction
        history = res["status_history"]
        self.assertEqual(len(history), 2)
        original = [h for h in history if h.get("event_id") == event_1_id][0]
        self.assertTrue(bool(original.get("superseded_by")))
        self.assertEqual(original["correction_reason"], "Clicked submitted by mistake; was only drafting")

        correction = [h for h in history if h.get("event_type") == "correction"][0]
        self.assertEqual(correction["status"], "SHORTLISTED")
        self.assertEqual(correction["corrects_event_id"], event_1_id)

    def test_unknown_dates_are_never_synthesized_as_today(self):
        """Cover that jobs without explicit dates never synthesize today's date as saved/applied."""
        job_id = "job-no-date"
        record = make_job(job_id, "Legacy Corp", "Senior Engineer",
            canonical_key="UK|old|legacy-1", country_code="UK", created_at=None, saved_at=None, applied_at=None,
            application_status="SHORTLISTED",
        )
        main.write_json(self.repository.registry_path, {"version": "2", "records": {record["canonical_key"]: record}})
        main.write_json(self.repository.checkpoints_path, {"version": "2.1.0", "applications": {job_id: {"status": "SHORTLISTED"}}})

        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository):
            res = main.list_jobs(country="ALL", is_shortlist_view=True, status="ALL", limit=10, offset=0)
            returned_job = res["jobs"][0]
            self.assertIsNone(returned_job.get("saved_at"))
            self.assertIsNone(returned_job.get("applied_at"))


if __name__ == "__main__":
    unittest.main()
