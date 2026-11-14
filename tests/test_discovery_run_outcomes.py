import unittest

from backend.services.discovery_run_outcomes import summarize_discovery_outcome


class DiscoveryRunOutcomeTests(unittest.TestCase):
    def test_partial_source_sweep_never_claims_complete_coverage(self):
        for saved, expected in [(0, "FAILED"), (3, "PARTIAL")]:
            with self.subTest(saved=saved):
                result = summarize_discovery_outcome({"stage1": {"status": "PARTIAL", "exit_code": 3}, "stage2": {"status": "SKIPPED"}}, saved)
                self.assertEqual(result["status"], expected)
                self.assertIn("incomplete (some sources failed)", result["source_coverage"])
                self.assertIn("Deterministic discovery", result["failed_stages"])

    def test_nonzero_stage_with_saved_roles_is_partial_and_names_failed_stage(self):
        result = summarize_discovery_outcome({
            "stage1": {"status": "COMPLETED", "exit_code": 0},
            "stage2": {"status": "FAILED", "exit_code": 7},
        }, 3)
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(result["failed_stages"], ["Browser discovery"])
        self.assertIn("Browser discovery failed (exit 7)", result["source_coverage"])
        self.assertIn("3 eligible role(s) saved", result["summary"])

    def test_failed_run_without_saved_roles_is_failed(self):
        result = summarize_discovery_outcome({
            "stage1": {"status": "FAILED", "exit_code": 2},
            "stage2": {"status": "SKIPPED"},
        }, 0)
        self.assertEqual(result["status"], "FAILED")
        self.assertIn("Deterministic discovery", result["failed_stages"])

    def test_success_with_zero_qualifying_roles_is_completed(self):
        result = summarize_discovery_outcome({
            "stage1": {"status": "COMPLETED", "exit_code": 0},
            "stage2": {"status": "SKIPPED"},
        }, 0)
        self.assertEqual(result["status"], "COMPLETED")
        self.assertEqual(result["failed_stages"], [])

    def test_country_scope_failure_cannot_be_reported_partial_success(self):
        result = summarize_discovery_outcome({
            "stage1": {"status": "COMPLETED", "exit_code": 0},
        }, 4, country_scope_failed=True)
        self.assertEqual(result["status"], "FAILED")

    def test_explicit_stop_is_stopped_even_with_saved_roles(self):
        result = summarize_discovery_outcome({
            "stage1": {"status": "COMPLETED", "exit_code": 0},
        }, 2, stopped=True)
        self.assertEqual(result["status"], "STOPPED")


if __name__ == "__main__":
    unittest.main()
