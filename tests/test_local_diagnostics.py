"""Tests for local diagnostics, redaction, and privacy controls (E08)."""

from __future__ import annotations

from test_support import IsolatedTestCase

import json
import os
import time
import unittest

from fastapi.testclient import TestClient

from backend import main
from backend.services.diagnostics import (
    BrowserSessionDiagnosticError,
    ConfigurationDiagnosticError,
    DiagnosticError,
    EligibilityDiagnosticError,
    ExtractionDiagnosticError,
    ProviderConnectionError,
    StorageTransactionError,
    create_diagnostic_bundle,
    prune_diagnostic_artifacts,
    redact_candidate_data,
    sanitize_diagnostics_dict,
)


class LocalDiagnosticsTests(IsolatedTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.pipeline_root = self.root
        (self.pipeline_root / "config").mkdir(parents=True, exist_ok=True)
        (self.pipeline_root / "searches" / "audits").mkdir(parents=True, exist_ok=True)
        (self.pipeline_root / "applications").mkdir(parents=True, exist_ok=True)

    def test_readable_error_classes_and_correlation_ids(self) -> None:
        cid = "test-corr-1234"
        err = ConfigurationDiagnosticError("Invalid model configuration", correlation_id=cid)
        self.assertEqual("configuration_error", err.code)
        self.assertEqual(cid, err.correlation_id)
        self.assertEqual(503, err.status_code)

        payload = err.to_dict()
        self.assertEqual("configuration_error", payload["error"])
        self.assertEqual(cid, payload["correlation_id"])
        self.assertEqual("Invalid model configuration", payload["message"])

        # Check other subclasses
        for cls, code, status in (
            (ProviderConnectionError, "provider_connection_error", 502),
            (ExtractionDiagnosticError, "extraction_error", 502),
            (BrowserSessionDiagnosticError, "browser_session_error", 502),
            (EligibilityDiagnosticError, "eligibility_error", 409),
            (StorageTransactionError, "storage_transaction_error", 503),
        ):
            instance = cls("Error occurred")
            self.assertEqual(code, instance.code)
            self.assertEqual(status, instance.status_code)
            self.assertTrue(instance.correlation_id)

    def test_redact_candidate_data_scrubs_pii_tokens_and_paths(self) -> None:
        token = "sk-" + "fixture" * 5
        raw_text = (
            "Contact Jane Doe at jane.doe@example.com or +1 555-123-4567. "
            f"Authorization: Bearer {token}. "
            r"Workspace stored at C:\Users\janedoe\AppData\Local\Temp"
        )
        redacted = redact_candidate_data(raw_text, candidate_terms=["Jane Doe"])
        self.assertNotIn("jane.doe@example.com", redacted)
        self.assertIn("[REDACTED_EMAIL]", redacted)
        self.assertNotIn("555-123-4567", redacted)
        self.assertIn("[REDACTED_PHONE]", redacted)
        self.assertNotIn(token, redacted)
        self.assertIn("[REDACTED_SECRET]", redacted)
        self.assertNotIn("janedoe", redacted)
        self.assertIn(r"C:\Users\[USER]", redacted)
        self.assertNotIn("Jane Doe", redacted)
        self.assertIn("[REDACTED_CANDIDATE]", redacted)

    def test_sanitize_diagnostics_dict_strips_forbidden_keys(self) -> None:
        payload = {
            "status": "failed",
            "password": "supersecretpassword",
            "candidate_answers": [{"field": "q1", "value": "my answer"}],
            "raw_stderr": "Process failed with code 1",
            "nested": {
                "api_key": "abc-123-token-xyz",
                "safe_field": "public_data",
            },
        }
        sanitized = sanitize_diagnostics_dict(payload)
        self.assertEqual("[REDACTED]", sanitized["password"])
        self.assertEqual("[REDACTED]", sanitized["candidate_answers"])
        self.assertEqual("[REDACTED]", sanitized["raw_stderr"])
        self.assertEqual("[REDACTED]", sanitized["nested"]["api_key"])
        self.assertEqual("public_data", sanitized["nested"]["safe_field"])

    def test_opt_in_diagnostic_bundle_generation(self) -> None:
        # Create a mock audit record
        audits_file = self.pipeline_root / "searches" / "audits" / "failures.jsonl"
        audits_file.write_text(json.dumps({"diagnostic_id": "d1", "code": "timeout"}) + "\n", encoding="utf-8")

        # Create a mock config file and a secrets file
        (self.pipeline_root / "config" / "settings.json").write_text(json.dumps({"engine": "gemini"}), encoding="utf-8")
        (self.pipeline_root / "config" / "secrets.local.json").write_text(json.dumps({"key": "secret"}), encoding="utf-8")

        bundle = create_diagnostic_bundle(self.pipeline_root, correlation_id="bundle-1")
        self.assertEqual("bundle-1", bundle["bundle_id"])
        self.assertIn("environment", bundle)
        self.assertIn("config_overview", bundle)
        self.assertEqual("[PROTECTED_LOCAL_SECRETS]", bundle["config_overview"]["secrets.local.json"]["keys"])
        self.assertIn("settings.json", bundle["config_overview"])
        self.assertIn("recent_audits", bundle)
        self.assertEqual(1, len(bundle["recent_audits"]))

    def test_prune_diagnostic_artifacts_cleans_only_expired_files(self) -> None:
        audits_dir = self.pipeline_root / "searches" / "audits"

        old_file = audits_dir / "old_audit.jsonl"
        old_file.write_text("old record", encoding="utf-8")
        # Backdate mtime to 20 days ago
        old_time = time.time() - (20 * 86400)
        os.utime(old_file, (old_time, old_time))

        new_file = audits_dir / "recent_audit.jsonl"
        new_file.write_text("recent record", encoding="utf-8")

        result = prune_diagnostic_artifacts(self.pipeline_root, max_age_days=14)
        self.assertEqual(1, result["pruned_files"])
        self.assertFalse(old_file.exists())
        self.assertTrue(new_file.exists())

    def test_diagnostics_endpoints_via_testclient(self) -> None:
        client = TestClient(main.app)
        res_bundle = client.get("/api/diagnostics/bundle")
        self.assertEqual(200, res_bundle.status_code)
        data = res_bundle.json()
        self.assertIn("bundle_id", data)
        self.assertIn("retention_policy", data)

        res_prune = client.post("/api/diagnostics/prune?max_age_days=30")
        self.assertEqual(200, res_prune.status_code)
        self.assertIn("pruned_files", res_prune.json())


if __name__ == "__main__":
    unittest.main()
