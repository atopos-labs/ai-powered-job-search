#!/usr/bin/env python3
"""Regression tests for historical shortlist failures and evidence gates."""

from __future__ import annotations

from test_support.scenarios import engineering_candidate


import unittest
from pathlib import Path
from unittest.mock import patch

import audit_job_urls
import job_pipeline as jp
from test_support import offline_jev
import quarantine_historical_shortlists
from job_pipeline import canonical_key, evaluate_eligibility, make_record, merge_into_registry, normalize_entity_name, read_json


ROOT = Path(__file__).resolve().parent.parent


class JobPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.profile = engineering_candidate()
        cls.policy = read_json(ROOT / "defaults" / "search_policy.json")
        cls.visa_rules = read_json(ROOT / "defaults" / "visa_rules.json")

    def setUp(self):
        self.enterContext(offline_jev(jp))


    def test_clearance_and_nationality_role_fails_hard_gates(self) -> None:
        evaluation = evaluate_eligibility(
            "Senior Infrastructure Engineer",
            "Candidates must be Sole British National and hold active DV security clearance. Visa sponsorship is not available.",
            "UK", self.visa_rules, True,
        )
        self.assertEqual("FAIL", evaluation["overall"])
        self.assertEqual("FAIL", evaluation["clearance_or_nationality"])
        self.assertEqual("FAIL", evaluation["visa_sponsorship"])

    def test_no_relocation_assistance_is_not_a_sponsorship_denial(self) -> None:
        record = make_record(
            company="Example", legal_employer_name="Example Limited", requisition_id="REQ-1",
            title="Senior Backend Engineer", country_code="UK", location="London", apply_url="https://example.test/jobs/REQ-1",
            description="Visa sponsorship is available. No relocation assistance is provided. Java, Kafka, AWS, distributed systems and high availability.",
            profile=self.profile, policy=self.policy, visa_rules=self.visa_rules, is_sponsor_capable=True,
            sponsor_source="https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers", source_name="test",
        )
        self.assertEqual("ROLE_CONFIRMED", record["sponsorship"]["status"])
        self.assertEqual("NOT_PROVIDED", record["sponsorship"]["relocation_assistance"]["status"])
        self.assertTrue(record["application_eligible"])

    def test_explicit_cross_border_work_mode_conflicts_are_evidenced(self) -> None:
        profile = engineering_candidate()
        profile["candidate"]["identity"]["current_country"] = "India"
        profile["candidate"]["work_modes"] = {"reject_hybrid_or_in_person_relocation_roles": True}
        cases = [
            ("You will report to an Engineering Manager II and work onsite at the Singapore office.", True),
            ("You’ll work onsite in Singapore.", True),
            ("We support a hybrid model – with 3 days in the office per week.", True),
            ("About the team " * 65 + "Hybrid work arrangement , with three days per week in the office", True),
            ("We work from our office in Amsterdam – for a Tech Lead, being present makes a difference.", True),
            ("Work type: Hybrid. Relocation provided.", True),
            ("Work type: Hybrid. You can work fully remotely.", False),
            ("Work type: Hybrid or remote.", False),
            ("This role is hybrid, but you are not required to relocate.", True),
            ("You will work onsite if you choose.", False),
            ("Three days in the office are optional.", False),
            ("You are not required to work onsite.", False),
            ("There is no mandatory office attendance.", False),
            ("You will support customers who work onsite. We have a hybrid-work employee group.", False),
            ("Our hybrid culture gives teams flexibility.", False),
            ("You will work with distributed systems.", False),
        ]
        for description, should_reject in cases:
            with self.subTest(description=description):
                eligibility = evaluate_eligibility("Senior Backend Engineer", description, "SG", self.visa_rules, True, profile=profile)
                evidence = [item for item in eligibility["evidence"] if item["code"] == "RELOCATION_WORK_MODE_CONFLICT"]
                self.assertEqual(should_reject, bool(evidence))
                if should_reject:
                    self.assertEqual("FAIL", eligibility["overall"])
                    self.assertIn(evidence[0]["excerpt"], description)

    def test_work_mode_conflict_does_not_affect_local_or_opted_in_candidates(self) -> None:
        profile = engineering_candidate()
        profile["candidate"]["identity"]["current_country"] = "United Kingdom"
        profile["candidate"]["work_modes"] = {"reject_hybrid_or_in_person_relocation_roles": True}
        for country in ("UK", "REMOTE"):
            with self.subTest(country=country):
                result = evaluate_eligibility("Senior Backend Engineer", "This role is hybrid.", country, self.visa_rules, True, profile=profile)
                self.assertNotIn("RELOCATION_WORK_MODE_CONFLICT", result["reasons"])
        profile["candidate"]["identity"]["current_country"] = "India"
        profile["candidate"]["work_modes"]["reject_hybrid_or_in_person_relocation_roles"] = False
        result = evaluate_eligibility("Senior Backend Engineer", "This role is hybrid.", "UK", self.visa_rules, True, profile=profile)
        self.assertNotIn("RELOCATION_WORK_MODE_CONFLICT", result["reasons"])

    def test_work_mode_conflict_disqualifies_otherwise_eligible_record(self) -> None:
        profile = engineering_candidate()
        profile["candidate"]["identity"]["current_country"] = "India"
        profile["candidate"]["work_modes"] = {"reject_hybrid_or_in_person_relocation_roles": True}
        record = make_record(
            company="Example", legal_employer_name="Example Limited", requisition_id="REQ-WORK-MODE",
            title="Senior Backend Engineer", country_code="UK", location="London",
            apply_url="https://example.test/jobs/REQ-WORK-MODE", source_name="test",
            description="Visa sponsorship is available. This role is hybrid. Java, Kafka, AWS, distributed systems and high availability.",
            profile=profile, policy=self.policy, visa_rules=self.visa_rules, is_sponsor_capable=True,
            sponsor_source="https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers",
        )
        self.assertEqual("ROLE_CONFIRMED", record["sponsorship"]["status"])
        self.assertIn("RELOCATION_WORK_MODE_CONFLICT", record["hard_disqualifiers"])
        self.assertFalse(record["application_eligible"])
        title = record["title"]
        url = record["exact_apply_url"]
        with patch.object(audit_job_urls, "fetch_details", return_value=(title, record["description_text"], url, None)):
            audited, status = audit_job_urls.audit_record(record, profile, self.policy, self.visa_rules, set(), None)
        self.assertEqual("RESTRICTED", status)
        self.assertIn("RELOCATION_WORK_MODE_CONFLICT", audited["hard_disqualifiers"])
        self.assertFalse(audited["application_eligible"])

    def test_recruiter_title_can_never_be_eligible(self) -> None:
        record = make_record(
            company="Example", legal_employer_name="Example Limited", requisition_id="REQ-2",
            title="Senior Technical Recruiter - Engineering", country_code="UK", location="London", apply_url="https://example.test/jobs/REQ-2",
            description="Visa sponsorship is available. Java, Kafka, AWS, distributed systems and high availability.",
            profile=self.profile, policy=self.policy, visa_rules=self.visa_rules, is_sponsor_capable=True,
            sponsor_source="https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers", source_name="test",
        )
        self.assertEqual("NON_ENGINEERING", record["job_family"])
        self.assertFalse(record["application_eligible"])

    def test_legal_employer_key_deduplicates_brand_aliases(self) -> None:
        one = canonical_key("UK", "Amazon UK Services Ltd", "10487676", "https://www.amazon.jobs/en/jobs/10487676")
        two = canonical_key("UK", "Amazon UK Services Ltd.", "10487676", "https://www.amazon.jobs/en/jobs/10487676?ref=brand")
        self.assertEqual(one, two)

    def test_auditor_marks_restricted_lever_posting(self) -> None:
        record = {
            "job_id": "uk-test", "company": "Example", "legal_employer_name": "Example Limited", "requisition_id": "abc",
            "title": "Senior Backend Engineer", "country_code": "UK", "exact_apply_url": "https://jobs.lever.co/example/00000000-0000-0000-0000-000000000001",
            "description_text": "", "sponsorship": {"status": "UNKNOWN", "evidence": []}, "hard_disqualifiers": [],
            "fit": {"score": 0, "components": {}}, "decision_history": [], "application_eligible": False,
        }
        with patch.object(audit_job_urls, "fetch_details", return_value=("Senior Backend Engineer", "Sole British National. Active DV security clearance required.", record["exact_apply_url"], None)):
            updated, result = audit_job_urls.audit_record(record, self.profile, self.policy, self.visa_rules, {"example"}, "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers")
        self.assertEqual("RESTRICTED", result)
        self.assertFalse(updated["application_eligible"])

    def test_discovery_processes_exact_lead_into_registry(self) -> None:
        registry = {"version": "2.0.0", "updated_at": None, "records": {}}
        lead = {
            "company": "Example", "legal_employer_name": "Example Limited", "requisition_id": "REQ-3",
            "title": "Senior Platform Engineer", "location": "London", "apply_url": "https://example.test/jobs/REQ-3",
            "description": "Visa sponsorship is available. Java, Kafka, AWS, distributed systems, microservices, and high availability.",
            "posted_at": None, "source_name": "Example ATS",
        }
        record = make_record(
            company=lead["company"], legal_employer_name=lead["legal_employer_name"], requisition_id=lead["requisition_id"],
            title=lead["title"], country_code="UK", location=lead["location"], apply_url=lead["apply_url"], description=lead["description"],
            profile=self.profile, policy=self.policy, visa_rules=self.visa_rules,
            is_sponsor_capable=normalize_entity_name(lead["legal_employer_name"]) in {"example"},
            sponsor_source="https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers", source_name=lead["source_name"],
        )
        merge_into_registry(registry, record)
        self.assertEqual(1, len(registry["records"]))
        self.assertTrue(next(iter(registry["records"].values()))["application_eligible"])

    def test_historical_duplicate_is_collapsed_without_losing_snapshot(self) -> None:
        record = {"canonical_key": "UK|example|REQ-4", "decision_history": [{"at": "2026-09-20T00:00:00+00:00"}], "hard_disqualifiers": []}
        unique, duplicate_count = quarantine_historical_shortlists.collapse_duplicates([record, {**record, "historical_snapshot": {"old_job_id": "duplicate"}}])
        self.assertEqual(1, duplicate_count)
        self.assertEqual(1, len(unique))
        self.assertEqual("duplicate", unique[0]["historical_duplicates"][0]["old_job_id"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
