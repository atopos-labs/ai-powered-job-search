import unittest
from unittest.mock import patch

from backend import main
from backend.schemas import GenerateOutreachRequest, SaveOutreachDraftRequest
from test_support import JobFactory, PipelineTestCase


make_job = JobFactory()


class TestApplicationArtifacts(PipelineTestCase):
    def setUp(self):
        super().setUp()

        # Mock resume
        self.resume_path = self.pipeline_root / "config" / "Resume.pdf"
        self.resume_path.write_bytes(b"%PDF-1.4 test resume bytes")

        # Mock candidate profile
        self.profile_path = self.pipeline_root / "config" / "candidate_profile.json"
        main.write_json(self.profile_path, {
            "candidate": {
                "identity": {"full_name": "Test Candidate"},
                "employment": {"current_company": "Uber", "total_years_experience": 8.5},
                "verified_claims": [
                    {
                        "claim_id": "claim-distributed-systems",
                        "statement": "Architected low-latency distributed transactions",
                        "achievement": "scaled high-concurrency event-driven distributed systems at Uber",
                    }
                ],
                "ats_screening_assertions": {
                    "sponsorship_notes": {"UK": "Requires Skilled Worker visa sponsorship."},
                },
            }
        })

        self.seed_state({}, {})

    def test_get_application_artifacts_defaults_and_local_guarantee(self):
        job_id = "test-artifacts-job-1"
        canonical_record = make_job(job_id, "Monzo", "Backend Platform Engineer",
            country_code="UK", application_status="applied",
        )
        app_record = make_job(job_id, "Monzo", "Backend Platform Engineer",
            country_code="UK", status="APPLIED", resume_variant="Backend Platform Variant",
            saved_at="2026-10-01T10:00:00", applied_at="2026-10-05T14:30:00",
            status_history=[
                {"status": "SHORTLISTED", "at": "2026-10-01T10:00:00", "note": "Saved to review"},
                {"status": "APPLIED", "at": "2026-10-05T14:30:00", "note": "Submitted application"},
            ],
            approved_answers=[
                {
                    "field_id": "years_experience",
                    "label": "Total Years of Software Engineering Experience",
                    "value": "8+",
                    "source": "profile",
                    "reason": "Derived from 8.5 YOE in candidate profile",
                }
            ],
            interviews=[
                {
                    "round": "Technical Phone Screen",
                    "scheduled_at": "2026-10-12T15:00:00",
                    "interviewer": "Sarah Senior Eng",
                }
            ],
        )
        main.write_json(self.repository.checkpoints_path, {"applications": {job_id: app_record}})

        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository), \
             patch.object(main, "get_job", return_value=canonical_record):
            artifacts = main.get_application_artifacts(job_id, country="UK")

        # Resume artifact checks
        self.assertEqual(artifacts["resume"]["variant"], "Backend Platform Variant")
        self.assertEqual(artifacts["resume"]["filename"], "Resume.pdf")
        self.assertTrue(artifacts["resume"]["is_local"])
        self.assertIsNotNone(artifacts["resume"]["sha256"])
        self.assertIn("local", artifacts["resume"]["storage_notice"].lower())

        # Fact traceability
        self.assertEqual(len(artifacts["answers"]), 1)
        self.assertEqual(artifacts["answers"][0]["source"], "profile")
        self.assertEqual(artifacts["answers"][0]["reason"], "Derived from 8.5 YOE in candidate profile")

        # Timeline checks
        timeline_events = [t["event"] for t in artifacts["timeline"]]
        self.assertTrue(any("Saved" in e for e in timeline_events))
        self.assertTrue(any("SUBMITTED" in e or "Applied" in e for e in timeline_events))
        self.assertTrue(any("Interview: Technical Phone Screen" in e for e in timeline_events))

        # Authorization guarantee
        self.assertIn("never sent or submitted without explicit user authorization", artifacts["authorization_notice"].lower())

    def test_save_outreach_draft_persists_without_sending(self):
        job_id = "test-outreach-job-2"
        canonical_record = make_job(job_id, "Revolut", "Lead Software Engineer",
            country_code="UK",
        )

        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository), \
             patch.object(main, "get_job", return_value=canonical_record):
            req = SaveOutreachDraftRequest(
                recipient_role="Engineering Manager",
                channel="LinkedIn",
                message="Hi, I noticed your opening and have relevant high-scale experience at Uber.",
                matched_claim_id="claim-distributed-systems",
            )
            res = main.save_outreach_draft(job_id, req, country="UK")

        self.assertEqual(res["status"], "success")
        draft = res["draft"]
        self.assertEqual(draft["status"], "draft_only")
        self.assertEqual(draft["recipient_role"], "Engineering Manager")
        self.assertEqual(draft["matched_claim_id"], "claim-distributed-systems")

        # Verify stored in artifacts
        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository), \
             patch.object(main, "get_job", return_value=canonical_record):
            artifacts = main.get_application_artifacts(job_id, country="UK")
            self.assertEqual(len(artifacts["outreach_drafts"]), 1)
            self.assertEqual(artifacts["outreach_drafts"][0]["status"], "draft_only")

    def test_generate_outreach_traces_claim_and_saves_draft(self):
        job_id = "test-generate-outreach-3"
        canonical_record = make_job(job_id, "DeepMind", "Staff Platform Engineer",
            country_code="UK", fit={"matched_claim_ids": ["claim-distributed-systems"]},
        )
        main.write_json(self.repository.checkpoints_path, {"applications": {job_id: make_job(job_id, "DeepMind", "Staff Platform Engineer",
            status="SAVED", outreach_drafts=[],
)}})

        with patch.object(main, "PIPELINE_ROOT", self.pipeline_root), \
             patch.object(main, "job_repository", self.repository), \
             patch.object(main, "get_job", return_value=canonical_record):
            gen_req = GenerateOutreachRequest(
                job_id=job_id,
                country="UK",
                recipient_role="Hiring Manager",
                channel="LinkedIn",
            )
            gen_res = main.generate_outreach(gen_req, country="UK")

        self.assertEqual(gen_res["matched_claim"]["claim_id"], "claim-distributed-systems")
        self.assertIn("Uber", gen_res["outreach_message"])
        self.assertIn("never sent automatically", gen_res["authorization_notice"].lower())

        # Check persisted in application checkpoint
        persisted = self.repository.checkpoints()["applications"][job_id]
        self.assertEqual(len(persisted["outreach_drafts"]), 1)
        self.assertEqual(persisted["outreach_drafts"][0]["matched_claim_id"], "claim-distributed-systems")


if __name__ == "__main__":
    unittest.main()
