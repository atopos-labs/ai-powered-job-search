#!/usr/bin/env python3
"""Evidence-focused unit tests for the global remote pipeline."""



from test_support.scenarios import engineering_candidate
import os
import unittest
import unittest.mock as mock
from pathlib import Path

import job_pipeline as jp
from test_support import offline_jev
import remote_pipeline as rp


ROOT = Path(__file__).resolve().parent.parent
OPEN_AUDIT = {
    "status": "OPEN",
    "link_quality": "EXACT_REQUISITION",
    "checked_at": "2026-09-20T00:00:00+00:00",
    "final_url": "https://globalscale.test/jobs/req-1",
    "detail": "Fixture audit.",
}


class RemotePipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = engineering_candidate()

    def setUp(self):
        self.enterContext(offline_jev(jp))
        self.enterContext(mock.patch("candidate_config.load_candidate_profile", return_value=self.profile))
        policy = jp.read_json(ROOT / "defaults/remote_search_policy.json")
        policy["hard_gates"].update(require_non_india_hq=True, reject_india_based_roles=True, reject_inr_salary=True)
        policy["application_thresholds"]["eligible_geo_statuses"] += ["INDIA_CONFIRMED", "APAC_ELIGIBLE"]
        self.enterContext(mock.patch.object(rp, "load_remote_policy", return_value=policy))


    def test_hourly_compensation_uses_minimum_for_high_pay(self):
        valid = rp.calculate_gross_compensation("$120-$160/hr")
        self.assertTrue(valid["is_very_high_pay"])
        self.assertEqual(249600.0, valid["calculated_annual_gross_min"])
        low_minimum = rp.calculate_gross_compensation("$80-$160/hr")
        self.assertFalse(low_minimum["is_very_high_pay"])

    def test_unknown_currency_is_not_invented(self):
        comp = rp.calculate_gross_compensation("Competitive salary")
        self.assertIsNone(comp["currency"])
        self.assertEqual("UNSTATED", comp["evidence_status"])

    def test_invalid_equity_range_is_not_salary(self):
        comp = rp.calculate_gross_compensation("0.1% equity and up to $230k/year")
        self.assertEqual(230000.0, comp["min_amount"])
        self.assertEqual(230000.0, comp["max_amount"])

    def test_geography_precedence(self):
        global_role = rp.evaluate_geo_eligibility(
            description="This role is open globally. Work from anywhere.",
            location_str="Remote", posting_url="https://example.test/jobs/1", checked_at="2026-09-20T00:00:00+00:00",
        )
        self.assertEqual("GLOBAL_CONFIRMED", global_role["status"])
        restricted = rp.evaluate_geo_eligibility(
            description="We hire globally, but this role is remote in the United States only.",
            location_str="United States (Remote)", posting_url="https://example.test/jobs/2", checked_at="2026-09-20T00:00:00+00:00",
        )
        self.assertEqual("REGION_RESTRICTED", restricted["status"])
        sparse_restricted = rp.evaluate_geo_eligibility(
            description="Build reliable backend systems.", location_str="Canada (Remote)",
            posting_url="https://example.test/jobs/2b", checked_at="2026-09-20T00:00:00+00:00",
        )
        self.assertEqual("REGION_RESTRICTED", sparse_restricted["status"])
        unknown = rp.evaluate_geo_eligibility(
            description="We are a global company with a distributed team.",
            location_str="Remote", posting_url="https://example.test/jobs/3", checked_at="2026-09-20T00:00:00+00:00",
        )
        self.assertEqual("UNKNOWN", unknown["status"])

    def test_official_global_policy_is_valid_only_without_role_restriction(self):
        policy = {
            "text": "We hire team members globally through legal entities or approved hiring partners.",
            "url": "https://company.example/remote-policy",
        }
        allowed = rp.evaluate_geo_eligibility(
            description="This is a remote role.", location_str="Remote",
            posting_url="https://company.example/jobs/1", checked_at="2026-09-20T00:00:00+00:00",
            company_global_policy=policy,
        )
        self.assertEqual("GLOBAL_POLICY_CONFIRMED", allowed["status"])
        self.assertEqual(policy["url"], allowed["evidence"][0]["source_url"])
        restricted = rp.evaluate_geo_eligibility(
            description="Remote in Canada only.", location_str="Canada (Remote)",
            posting_url="https://company.example/jobs/2", checked_at="2026-09-20T00:00:00+00:00",
            company_global_policy=policy,
        )
        self.assertEqual("REGION_RESTRICTED", restricted["status"])

    def test_engagement_requires_explicit_evidence(self):
        unknown = rp.classify_engagement(
            description="Remote contract role with a great team.", location_str="Remote",
            posting_url="https://example.test/jobs/1", checked_at="2026-09-20T00:00:00+00:00", source_name="Fixture",
        )
        self.assertEqual("UNKNOWN", unknown["status"])
        b2b = rp.classify_engagement(
            description="Work as an independent contractor under a B2B agreement; submit monthly invoices.", location_str="Worldwide Remote",
            posting_url="https://example.test/jobs/2", checked_at="2026-09-20T00:00:00+00:00", source_name="Fixture",
        )
        self.assertEqual("B2B_CONFIRMED", b2b["status"])
        self.assertTrue(b2b["invoicing_confirmed"])

    def test_sde_ii_is_distinct_from_junior_and_senior(self):
        for title in ("Software Development Engineer II", "Software Development Engineer 2", "SDE II", "SDE 2", "Backend Engineer II"):
            self.assertEqual("SDE_II", jp.classify_level(title), title)
        self.assertEqual("SDE_I", jp.classify_level("SDE I"))
        self.assertEqual("SENIOR", jp.classify_level("Software Engineer III"))
        # Experience-based seniority is decided by Jev, not keywords: mock one verdict per description.
        import json as _json
        import unittest.mock as mock

        def _choice_for(state):
            s = state.lower()
            if "3-5" in s or "4 years" in s:
                return "SDE_II"
            if "5+" in s or "5 years" in s or "6 years" in s:
                return "SENIOR"
            return "MID_OR_JUNIOR"

        def _fake_urlopen(req, timeout=None):
            payload = _json.loads(req.data.decode("utf-8"))
            choice = _choice_for(payload.get("state", ""))
            resp = mock.MagicMock()
            resp.read.return_value = _json.dumps({"answers": {"seniority": {"choice": choice}}}).encode()
            ctx = mock.MagicMock()
            ctx.__enter__.return_value = resp
            return ctx

        with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "test-key"}):
            with mock.patch("job_pipeline.open_url", side_effect=_fake_urlopen):
                self.assertEqual("SENIOR", jp.classify_level("Software Engineer", "Requires 5+ years of software engineering experience"))
                self.assertEqual("SENIOR", jp.classify_level("Software Engineer", "At least 5 years of experience"))
                self.assertEqual("SENIOR", jp.classify_level("Software Engineer", "Minimum 6 years of experience"))
                self.assertEqual("SDE_II", jp.classify_level("Software Engineer", "Requires 3-5 years of software engineering experience"))
                self.assertEqual("SDE_II", jp.classify_level("Software Engineer", "Requires 4 years of experience"))
                self.assertEqual("SDE_I", jp.classify_level("Software Engineer", "Requires 1 year of experience"))

    def test_classify_level_jev_mocked(self):
        import unittest.mock as mock
        mock_resp = mock.MagicMock()
        mock_resp.read.return_value = b'{"answers": {"seniority": {"choice": "SENIOR", "confidence": 0.98}}}'
        with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "test-key"}):
            with mock.patch("job_pipeline.open_url") as mock_urlopen:
                mock_urlopen.return_value.__enter__.return_value = mock_resp
                result = jp.classify_level_jev("Member of Technical Staff Unique Key", "Distributed consensus in Go")
                self.assertEqual("SENIOR", result)

    def test_classify_level_prioritizes_jev_when_fast_path_disabled(self):
        import unittest.mock as mock
        mock_resp = mock.MagicMock()
        mock_resp.read.return_value = b'{"answers": {"seniority": {"choice": "STAFF", "confidence": 0.99}}}'
        with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "test-key"}):
            with mock.patch("job_pipeline.open_url") as mock_urlopen:
                mock_urlopen.return_value.__enter__.return_value = mock_resp
                result = jp.classify_level("Software Engineer Random Unique", "Generic description")
                self.assertEqual("STAFF", result)

    def test_generic_links_cannot_be_exact_requisitions(self):
        self.assertEqual("GENERIC_CAREER_PAGE", rp.classify_link_quality("https://brilliant.org/careers"))
        self.assertEqual("GENERIC_CAREER_PAGE", rp.classify_link_quality("https://news.ycombinator.com/item?id=1"))
        self.assertEqual("EXACT_REQUISITION", rp.classify_link_quality("https://job-boards.greenhouse.io/gitlab/jobs/8512432002"))

    def test_make_remote_record_passes_only_with_all_evidence(self):
        record = rp.make_remote_record(
            company="GlobalScale", company_hq_country="US", requisition_id="REQ-REMOTE-1",
            title="Software Development Engineer II", location_str="Worldwide Remote",
            apply_url="https://globalscale.test/jobs/req-1",
            description="This role is open globally. Work as an independent contractor under a B2B agreement and invoice monthly. Go, Kafka, AWS, distributed systems.",
            profile=self.profile, source_name="Fixture", compensation_text="$150/hr", audit_override=OPEN_AUDIT,
        )
        self.assertTrue(record["application_eligible"])
        self.assertEqual("GLOBAL_CONFIRMED", record["geo_eligibility"]["status"])
        self.assertEqual("B2B_CONFIRMED", record["engagement"]["status"])
        self.assertEqual("SDE_II", record["level"])

    def test_us_remote_record_is_not_eligible(self):
        record = rp.make_remote_record(
            company="GlobalScale", company_hq_country="US", requisition_id="REQ-US-1",
            title="Senior Backend Engineer", location_str="United States (Remote)",
            apply_url="https://globalscale.test/jobs/req-us-1",
            description="Remote in the United States only. Go, Kafka, AWS.", profile=self.profile,
            source_name="Fixture", compensation_text="$250k/year", audit_override=OPEN_AUDIT,
        )
        self.assertFalse(record["application_eligible"])
        self.assertEqual("REGION_RESTRICTED", record["geo_eligibility"]["status"])

    def test_global_role_without_foreign_currency_is_not_eligible(self):
        # Updated policy: unstated currency passes with penalty (fit 6) and unresolved question,
        # only INR or known non-allowed currency hard-fails.
        record = rp.make_remote_record(
            company="GlobalScale", company_hq_country="US", requisition_id="REQ-GLOBAL-UNKNOWN-PAY",
            title="Senior Backend Engineer", location_str="Worldwide Remote",
            apply_url="https://globalscale.test/jobs/req-global-unknown-pay",
            description="This role is open globally. Go, Kafka, AWS, distributed systems.", profile=self.profile,
            source_name="Fixture", compensation_text=None, audit_override=OPEN_AUDIT,
        )
        self.assertNotIn("FOREIGN_CURRENCY_UNVERIFIED", record["hard_disqualifiers"])
        self.assertEqual("PASS", record["eligibility"]["overall"])
        # INR must still fail
        inr_record = rp.make_remote_record(
            company="GlobalScale", company_hq_country="US", requisition_id="REQ-INR-1",
            title="Senior Backend Engineer", location_str="Worldwide Remote",
            apply_url="https://globalscale.test/jobs/req-inr-1",
            description="This role is open globally. Go, Kafka, AWS.", profile=self.profile,
            source_name="Fixture", compensation_text="INR 50L/year", audit_override=OPEN_AUDIT,
        )
        self.assertIn("INR_COMPENSATION_REJECTED", inr_record["hard_disqualifiers"])
        self.assertFalse(inr_record["application_eligible"])

    def test_worldwide_anywhere_shorthand_is_global_confirmed(self):
        record = rp.make_remote_record(
            company="AggScale", company_hq_country="US", requisition_id="REQ-AGG-1",
            title="Senior Backend Engineer", location_str="Worldwide / Anywhere",
            apply_url="https://aggscale.test/jobs/req-agg-1",
            description="Backend role. Go, Kafka, AWS, distributed systems.", profile=self.profile,
            source_name="Fixture", compensation_text=None, audit_override=OPEN_AUDIT,
        )
        self.assertEqual("GLOBAL_CONFIRMED", record["geo_eligibility"]["status"])

    def test_india_hq_is_rejected_even_when_global(self):
        for hq in ("IN", "ind", " India ", "INDIA"):
            record = rp.make_remote_record(
                company="DesiScale", company_hq_country=hq, requisition_id=f"REQ-IN-{hq}",
                title="Senior Backend Engineer", location_str="Worldwide Remote",
                apply_url="https://desiscale.test/jobs/req-in",
                description="This role is open globally. Go, Kafka, AWS, distributed systems.",
                profile=self.profile, source_name="Fixture",
                compensation_text="$200k/year", audit_override=OPEN_AUDIT,
            )
            self.assertIn("INDIAN_HQ_EMPLOYER_EXCLUDED", record["hard_disqualifiers"])
            self.assertFalse(record["application_eligible"])

    def test_india_based_onsite_and_inr_markers_rejected(self):
        onsite = rp.make_remote_record(
            company="GlobalScale", company_hq_country="US", requisition_id="REQ-BLR-1",
            title="Senior Backend Engineer", location_str="Bangalore, India (Hybrid)",
            apply_url="https://globalscale.test/jobs/req-blr-1",
            description="Work hybrid from our Bangalore office. Go, Kafka, AWS.",
            profile=self.profile, source_name="Fixture",
            compensation_text="$200k/year", audit_override=OPEN_AUDIT,
        )
        self.assertIn("INDIA_BASED_ROLE_EXCLUDED", onsite["hard_disqualifiers"])
        self.assertFalse(onsite["application_eligible"])
        subsidiary = rp.make_remote_record(
            company="GlobalScale India Pvt Ltd", company_hq_country="US", requisition_id="REQ-SUB-1",
            title="Senior Backend Engineer", location_str="Worldwide Remote",
            apply_url="https://globalscale.test/jobs/req-sub-1",
            description="This role is open globally. Go, Kafka, AWS.",
            profile=self.profile, source_name="Fixture",
            compensation_text="$200k/year", audit_override=OPEN_AUDIT,
        )
        self.assertIn("INDIAN_SUBSIDIARY_EXCLUDED", subsidiary["hard_disqualifiers"])
        self.assertFalse(subsidiary["application_eligible"])
        lpa = rp.make_remote_record(
            company="GlobalScale", company_hq_country="US", requisition_id="REQ-LPA-1",
            title="Senior Backend Engineer", location_str="Worldwide Remote",
            apply_url="https://globalscale.test/jobs/req-lpa-1",
            description="This role is open globally. Salary 80 LPA. Go, Kafka, AWS.",
            profile=self.profile, source_name="Fixture",
            compensation_text="80 LPA", audit_override=OPEN_AUDIT,
        )
        self.assertIn("INR_COMPENSATION_REJECTED", lpa["hard_disqualifiers"])
        self.assertFalse(lpa["application_eligible"])

    def test_remote_in_india_for_foreign_employer_stays_allowed(self):
        record = rp.make_remote_record(
            company="GlobalScale", company_hq_country="US", requisition_id="REQ-RIN-1",
            title="Software Development Engineer II", location_str="Remote - India",
            apply_url="https://globalscale.test/jobs/req-rin-1",
            description="This role is open globally. Work as an independent contractor under a B2B agreement and invoice monthly. Go, Kafka, AWS, distributed systems.",
            profile=self.profile, source_name="Fixture", compensation_text="$150/hr",
            audit_override=OPEN_AUDIT,
        )
        self.assertTrue(record["application_eligible"])
        self.assertNotIn("INDIA_BASED_ROLE_EXCLUDED", record["hard_disqualifiers"])


if __name__ == "__main__":
    unittest.main()
