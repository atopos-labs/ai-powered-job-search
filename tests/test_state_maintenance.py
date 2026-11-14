"""Isolated coverage for local job-state backups and reconciliation."""

import json
import tempfile
import unittest
from pathlib import Path

from backend.services.state_maintenance import create_backup, reconcile_state, restore_backup


class StateMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.pipeline = self.base / "pipeline"
        self.registry_path = self.pipeline / "data" / "registry" / "jobs.json"
        self.ledger_path = self.pipeline / "state" / "application_checkpoints.json"
        self.batch_path = self.pipeline / "data" / "jobs" / "uk_jobs_2026-10-09.json"
        self.record = {"job_id": "job-1", "canonical_key": "company|role|london"}
        self._write_state()

    def tearDown(self):
        self.temporary.cleanup()

    def _write_state(self):
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.batch_path.parent.mkdir(parents=True, exist_ok=True)
        self.registry_path.write_text(json.dumps({"records": {"company|role|london": self.record}}), encoding="utf-8")
        self.ledger_path.write_text(json.dumps({"applications": {"job-1": {"status": "SHORTLISTED", "history": [{"status": "SHORTLISTED"}]}}}), encoding="utf-8")
        self.batch_path.write_text(json.dumps([self.record]), encoding="utf-8")

    def test_backup_restore_reproduces_state_and_preserves_pre_restore_snapshot(self):
        snapshot = self.base / "backup-before"
        create_backup(self.pipeline, snapshot)
        self.registry_path.write_text(json.dumps({"records": {}}), encoding="utf-8")
        self.ledger_path.write_text(json.dumps({"applications": {"orphan-job": {"status": "SUBMITTED", "history": [{"status": "SUBMITTED"}]}}}), encoding="utf-8")
        extra_batch = self.pipeline / "data" / "jobs" / "uk_jobs_2026-10-10.json"
        extra_batch.write_text(json.dumps([{"job_id": "later-job"}]), encoding="utf-8")

        result = restore_backup(self.pipeline, snapshot, self.base / "safety-backup")

        self.assertEqual(json.loads(self.registry_path.read_text(encoding="utf-8"))["records"]["company|role|london"]["job_id"], "job-1")
        history = json.loads(self.ledger_path.read_text(encoding="utf-8"))["applications"]["job-1"]["history"]
        self.assertEqual(history, [{"status": "SHORTLISTED"}])
        self.assertEqual(json.loads(self.batch_path.read_text(encoding="utf-8"))[0]["job_id"], "job-1")
        self.assertFalse(extra_batch.exists())
        self.assertIn("data/jobs/uk_jobs_2026-10-10.json", [item["path"] for item in json.loads((self.base / "safety-backup" / "manifest.json").read_text())["files"]])
        self.assertEqual(result["removed_from_live_state"], ["data/jobs/uk_jobs_2026-10-10.json"])

    def test_reconciliation_identifies_role_mismatch_without_modification(self):
        registry = json.loads(self.registry_path.read_text(encoding="utf-8"))
        registry["records"]["company|other|london"] = {"job_id": "registry-only"}
        self.registry_path.write_text(json.dumps(registry), encoding="utf-8")
        self.ledger_path.write_text(json.dumps({"applications": {"orphan-job": {"status": "SUBMITTED", "history": [{"status": "SUBMITTED"}]}}}), encoding="utf-8")
        before = self.registry_path.read_bytes(), self.ledger_path.read_bytes(), self.batch_path.read_bytes()

        report = reconcile_state(self.pipeline)

        self.assertTrue(report["read_only"])
        self.assertEqual(report["issue_count"], 2)
        issues = {issue["job_id"]: issue for issue in report["issues"]}
        self.assertEqual(issues["orphan-job"]["missing_from"], ["registry"])
        self.assertEqual(issues["registry-only"]["missing_from"], ["dated_batches"])
        self.assertTrue(issues["orphan-job"]["proposed_action"].startswith("Review source evidence"))
        self.assertEqual(before, (self.registry_path.read_bytes(), self.ledger_path.read_bytes(), self.batch_path.read_bytes()))

    def test_restore_rejects_tampered_snapshot_before_live_changes(self):
        snapshot = self.base / "backup-tampered"
        create_backup(self.pipeline, snapshot)
        self.registry_path.write_text(json.dumps({"records": {"live": {"job_id": "live"}}}), encoding="utf-8")
        original = self.registry_path.read_bytes()
        (snapshot / "data" / "registry" / "jobs.json").write_text("{}", encoding="utf-8")

        with self.assertRaises(ValueError):
            restore_backup(self.pipeline, snapshot, self.base / "unused-safety-backup")

        self.assertEqual(original, self.registry_path.read_bytes())
        self.assertFalse((self.base / "unused-safety-backup").exists())


if __name__ == "__main__":
    unittest.main()
