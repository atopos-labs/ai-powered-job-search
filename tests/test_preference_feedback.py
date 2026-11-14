import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from backend.schemas import PreferenceFeedbackRequest
from backend.services.preference_feedback import PreferenceFeedbackService
from pipeline.scripts import job_pipeline


class PreferenceFeedbackTests(unittest.TestCase):
    def test_explicit_approval_is_reversible_and_only_changes_overlay(self):
        with tempfile.TemporaryDirectory() as directory:
            service = PreferenceFeedbackService(Path(directory), job_pipeline)
            request = PreferenceFeedbackRequest(job_id="role-1", company="Example", title="Java Platform Engineer", outcome="saved", category="language", term="Java", reason="Strong fit with my recent backend work")
            proposal = service.propose(request)
            self.assertEqual(proposal["proposed_decision"], "prioritize")
            self.assertTrue(proposal["requires_approval"])
            self.assertEqual(service.list_rules(), [])
            saved = service.approve(request)
            self.assertEqual(saved["rule"]["decision"], "prioritize")
            self.assertEqual(len(service.list_rules()), 1)
            service.reset()
            self.assertEqual(service.list_rules(), [])

    def test_status_correction_is_not_a_feedback_input_and_gates_are_not_addressable(self):
        with tempfile.TemporaryDirectory() as directory:
            service = PreferenceFeedbackService(Path(directory), job_pipeline)
            with self.assertRaises(ValueError):
                service._validate(SimpleNamespace(job_id="r", company="C", title="T", outcome="rejected", category="domain", term="Backend", reason="Reason"))
            with self.assertRaises(ValueError):
                service._validate(SimpleNamespace(job_id="r", company="C", title="T", outcome="saved", category="sponsorship", term="Visa", reason="Reason"))


if __name__ == "__main__":
    unittest.main()
