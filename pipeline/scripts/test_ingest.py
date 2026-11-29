#!/usr/bin/env python3
"""Tests for the unified ingestion layer (ingest.py + company portal parsers).

All Jev/network access is faked: deterministic content-based double, no I/O.
"""

from __future__ import annotations

from test_support.scenarios import engineering_candidate


import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import ingest
import job_pipeline as jp
from test_support import offline_jev
from job_pipeline import normalize_entity_name, read_json
from scrapers.company_portals import fetch_meta_roles, parse_meta_nextdata, parse_microsoft_positions


ROOT = Path(__file__).resolve().parent.parent

PASS_DESC = (
    "Visa sponsorship is available. Java, Kafka, AWS, distributed systems, "
    "microservices, and high availability. 5+ years of experience."
)


class IngestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.profile = engineering_candidate()
        cls.policy = read_json(ROOT / "defaults" / "search_policy.json")
        cls.visa_rules = read_json(ROOT / "defaults" / "visa_rules.json")

    def setUp(self):
        self._urlopen_mock = self.enterContext(offline_jev(jp))


    # -- normalize_lead --------------------------------------------------------

    def test_normalize_repairs_mixed_key_shapes(self) -> None:
        raw = {
            "companyName": "Example", "title": "Senior Backend Engineer",
            "job_url": "https://example.test/jobs/REQ-9?ref=x",
            "description_text": "<p>Backend role.</p>",
            "ats_id": "REQ-9", "_emitter": "Example (Greenhouse)",
        }
        result = ingest.normalize_lead(raw, default_location="United Kingdom")
        self.assertEqual("OK", result["status"])
        lead = result["lead"]
        self.assertEqual("Example", lead["company"])
        self.assertEqual("REQ-9", lead["requisition_id"])
        self.assertEqual("Backend role.", lead["description"])
        self.assertIn("defaulted_legal_name", result["repairs"])
        self.assertIsNone(lead["location"])
        self.assertIn("missing_location", result["repairs"])

    def test_normalize_flattens_structured_location(self) -> None:
        location = {
            "postalAddress": {
                "postalCode": "N1 7BQ", "addressRegion": "London",
                "addressCountry": "United Kingdom", "addressLocality": "London",
            }
        }
        result = ingest.normalize_lead(self._lead(location=location))
        self.assertEqual("London, United Kingdom", result["lead"]["location"])
        self.assertTrue(result["lead"]["legal_employer_name_provided"])

    def test_location_country_gate_handles_aliases_and_conflicts(self) -> None:
        classify = ingest.classify_location_country
        self.assertEqual("MATCH", classify("London, England, United Kingdom", "UK", self.visa_rules))
        self.assertEqual("MATCH", classify("London; Amsterdam", "UK", self.visa_rules))
        self.assertEqual("NO_MATCH", classify("Nicosia, Cyprus", "UK", self.visa_rules))
        self.assertEqual("NO_MATCH", classify("London, Ontario, Canada", "UK", self.visa_rules))
        self.assertEqual("NO_MATCH", classify("New South Wales, Australia", "UK", self.visa_rules))
        self.assertEqual("UNKNOWN", classify("Remote", "UK", self.visa_rules))

    def test_location_resolver_handles_audit_cities_without_iso_code_collisions(self) -> None:
        classify = ingest.classify_location_country
        for location in (
            "New York, NY", "San Francisco, California", "Sunnyvale",
            "Washington, D.C.", "Chicago, Illinois", "Chicago, IL",
            "Gurugram", "Bengaluru", "Riga, Latvia", "Remote - Colombia",
            "Barcelona", "Tel Aviv", "Kuala Lumpur", "Vilnius, Lithuania",
            "Budapest, Hungary", "Ljubljana, Slovenia",
        ):
            with self.subTest(location=location):
                self.assertEqual("NO_MATCH", classify(location, "UK", self.visa_rules))
        # Do not treat the ordinary preposition "in" as the ISO code for India.
        self.assertEqual("MATCH", classify("Remote in London", "UK", self.visa_rules))
        self.assertEqual("MATCH", classify("Chicago, Illinois", "US", self.visa_rules))
        # A mixed-location role is still viable if at least one explicit option is in target.
        self.assertEqual("MATCH", classify("London; Chicago", "UK", self.visa_rules))

    def test_normalize_quarantines_identity_failures(self) -> None:
        self.assertEqual("QUARANTINED", ingest.normalize_lead(
            {"company": "Example", "description": "x", "apply_url": "https://example.test/1"},
            )["status"])  # missing title
        res = ingest.normalize_lead({"company": "Example", "title": "Eng", "description": "x"})
        self.assertEqual("QUARANTINED", res["status"])
        self.assertIn("missing_url", res["reasons"])
        res = ingest.normalize_lead("not-a-dict")
        self.assertEqual("QUARANTINED", res["status"])
        self.assertIn("not_a_dict", res["reasons"])

    def test_normalize_routes_textless_leads_to_resolution(self) -> None:
        raw = {"company": "Microsoft", "title": "Senior Software Engineer",
               "apply_url": "https://jobs.careers.microsoft.com/careers/job/123",
               "location": "London", "description": None}
        result = ingest.normalize_lead(raw)
        self.assertEqual("NEEDS_RESOLUTION", result["status"])
        self.assertIn("missing_description", result["reasons"])
        self.assertEqual("Microsoft", result["lead"]["company"])

    # -- collect_isolated -------------------------------------------------------

    def test_isolated_collection_contains_failures(self) -> None:
        def _boom():
            raise RuntimeError("board down")

        out = ingest.collect_isolated([
            {"name": "Good", "url": "https://example.test/good", "type": "direct_ats",
             "fetch": lambda: [{"company": "A", "title": "T"}]},
            {"name": "Bad", "url": "https://example.test/bad", "type": "direct_ats",
             "fetch": _boom},
        ])
        self.assertEqual(1, len(out["leads"]))
        by_name = {c["name"]: c for c in out["coverage"]}
        self.assertEqual("CHECKED", by_name["Good"]["status"])
        self.assertEqual("FAILED", by_name["Bad"]["status"])
        self.assertIn("board down", by_name["Bad"]["notes"])

    def test_country_scope_filters_before_gates_and_audits_every_outcome(self) -> None:
        rows = [
            {"company": "Example", "title": "Foreign role", "location": "New York, NY",
             "apply_url": "https://example.test/jobs/us-1"},
            {"company": "Example", "title": "UK role 1", "location": "London, UK",
             "apply_url": "https://example.test/jobs/uk-1"},
            {"company": "Example", "title": "Unknown role", "location": None,
             "apply_url": "https://example.test/jobs/unknown"},
            {"company": "Example", "title": "UK role 2", "location": "Edinburgh, UK",
             "apply_url": "https://example.test/jobs/uk-2"},
        ]
        audit_rows = []

        def capture_audit(_path, **row):
            audit_rows.append(row)
            return True

        with mock.patch.object(ingest, "append_role_audit", side_effect=capture_audit):
            out = ingest.collect_isolated(
                [{"name": "Example ATS", "fetch": lambda: rows}],
                country_code="UK", visa_rules=self.visa_rules, max_per_source=1,
                audit_path=Path("audit.jsonl"), audit_run_id="scope-test",
            )

        self.assertEqual(["UK role 1"], [lead["title"] for lead in out["leads"]])
        coverage = out["coverage"][0]
        self.assertEqual(4, coverage["fetched"])
        self.assertEqual(1, coverage["forwarded"])
        self.assertEqual(1, coverage["country_dropped"])
        self.assertEqual(1, coverage["country_unknown"])
        self.assertEqual(1, coverage["source_limit_skipped"])
        self.assertEqual(3, out["audit_count"])
        self.assertEqual(
            {"source_country_gate", "source_limit"},
            {row["stage"] for row in audit_rows},
        )
        self.assertTrue(any(row["decision"] == "DROPPED" for row in audit_rows))
        self.assertTrue(any(row["decision"] == "DEFERRED" for row in audit_rows))

    # -- gate_leads --------------------------------------------------------------

    def _gate_kwargs(self, **over):
        base = dict(country_code="UK", profile=self.profile, policy=self.policy,
                    visa_rules=self.visa_rules, sponsor_lookup={"example"},
                    sponsor_source="test-register", default_location="United Kingdom")
        base.update(over)
        return base

    def _lead(self, **over):
        base = {"company": "Example", "legal_employer_name": "Example Limited",
                "requisition_id": "REQ-G1", "title": "Senior Backend Engineer",
                "location": "London, England",
                "apply_url": "https://example.test/jobs/REQ-G1",
                "description": PASS_DESC, "source_name": "Example ATS"}
        base.update(over)
        return base

    def test_gate_passes_eligible_and_rejects_with_reasons(self) -> None:
        out = ingest.gate_leads([
            self._lead(),
            self._lead(requisition_id="REQ-G2", title="Senior Technical Recruiter - Engineering"),
            self._lead(),  # exact dupe of first
        ], **self._gate_kwargs())
        self.assertEqual(1, len(out["eligible"]))
        self.assertEqual(1, out["seen_dupes"])
        self.assertTrue(any("duplicate_lead" in r["reasons"] for r in out["rejected"]))
        recruiter = next(r for r in out["rejected"] if "Recruiter" in r["title"])
        self.assertTrue(recruiter["reasons"])
        self.assertEqual("NON_ENGINEERING", recruiter["family"])

    def test_gate_country_mismatch_is_diagnosable(self) -> None:
        out = ingest.gate_leads(
            [self._lead(location="Paris, France")], **self._gate_kwargs()
        )
        self.assertEqual(0, len(out["eligible"]))
        self.assertEqual(1, len(out["rejected"]))
        self.assertTrue(out["rejected"][0]["reasons"][0].startswith("country:NO_MATCH"))
        self.assertEqual(1, out["completed_count"])

    def test_country_model_cannot_reject_explicit_uk_or_accept_cyprus(self) -> None:
        original = ingest.jev_verdicts

        def _false_uk_rejection(*args, **kwargs):
            verdicts = original(*args, **kwargs)
            verdicts["country"] = "NO_MATCH"
            return verdicts

        with mock.patch.object(ingest, "jev_verdicts", side_effect=_false_uk_rejection):
            uk_out = ingest.gate_leads([self._lead()], **self._gate_kwargs())
        self.assertFalse(any(
            reason.startswith("country:NO_MATCH")
            for row in uk_out["rejected"] for reason in row["reasons"]
        ))
        self.assertEqual(1, uk_out["completed_count"])

        with mock.patch.object(ingest, "jev_verdicts", return_value={"country": "MATCH"}):
            cyprus_out = ingest.gate_leads(
                [self._lead(location="Nicosia, Cyprus")], **self._gate_kwargs()
            )
        self.assertEqual(0, len(cyprus_out["eligible"]))
        self.assertTrue(cyprus_out["rejected"][0]["reasons"][0].startswith("country:NO_MATCH"))

    def test_sponsor_only_guidance_rejects_employer_capability_alone(self) -> None:
        out = ingest.gate_leads(
            [self._lead(description="Java, Kafka, AWS, and distributed systems.")],
            **self._gate_kwargs(guidance="100% Confirmed Visa Sponsors Only (Exclude Capable-only)"),
        )
        self.assertEqual("EMPLOYER_CAPABLE", out["evaluated"][0]["sponsorship"]["status"])
        self.assertFalse(out["eligible"])
        self.assertIn("sponsorship:EMPLOYER_CAPABLE", out["rejected"][0]["reasons"])
        self.assertTrue(out["strict_sponsorship_only"])

    def test_explicit_sponsor_evidence_resolves_conflicting_guidance(self) -> None:
        original = ingest.jev_verdicts

        def _off_guidance(*args, **kwargs):
            verdicts = original(*args, **kwargs)
            verdicts["guidance"] = "OFF_GUIDANCE"
            return verdicts

        with mock.patch.object(ingest, "jev_verdicts", side_effect=_off_guidance):
            out = ingest.gate_leads(
                [self._lead()],
                **self._gate_kwargs(guidance="100% Confirmed Visa Sponsors Only (Exclude Capable-only)"),
            )
        self.assertEqual(1, len(out["eligible"]))
        self.assertEqual("ROLE_CONFIRMED", out["eligible"][0]["sponsorship"]["status"])
        self.assertTrue(out["strict_sponsorship_only"])

    def test_unknown_location_is_deferred_and_progress_counts_all_inputs(self) -> None:
        progress = []
        out = ingest.gate_leads(
            [self._lead(location="Remote"), self._lead(requisition_id="REQ-G2", description=None)],
            **self._gate_kwargs(progress=lambda done, total: progress.append((done, total))),
        )
        self.assertEqual(2, out["input_count"])
        self.assertEqual(2, out["completed_count"])
        self.assertEqual(1, out["country_unresolved_count"])
        self.assertEqual((2, 2), progress[-1])
        self.assertEqual(0, len(out["evaluated"]))

    def test_role_audit_logs_early_and_final_decisions(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "role_decisions.jsonl"
            ingest.initialize_role_audit(audit_path)
            with mock.patch.object(ingest, "preclassify_roles_jev"), mock.patch.object(
                ingest, "jev_verdicts", return_value={"country": "NO_MATCH"}
            ):
                out = ingest.gate_leads(
                    [self._lead(location="Paris, France")],
                    **self._gate_kwargs(audit_path=audit_path, audit_run_id="audit-test-1"),
                )
            rows = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()]

        self.assertEqual(1, out["audit_count"])
        self.assertEqual(1, len(rows))
        self.assertEqual("DROPPED", rows[0]["decision"])
        self.assertEqual("country_gate", rows[0]["stage"])
        self.assertEqual(["country:NO_MATCH:Paris, France (location_normalizer)"], rows[0]["reasons"])
        self.assertEqual("Senior Backend Engineer", rows[0]["title"])
        self.assertNotIn("description", rows[0])

    def test_role_audit_counts_kept_ineligible_and_duplicate_roles(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "role_decisions.jsonl"
            ingest.initialize_role_audit(audit_path)
            out = ingest.gate_leads([
                self._lead(),
                self._lead(requisition_id="REQ-G2", title="Senior Technical Recruiter - Engineering"),
                self._lead(),
            ], **self._gate_kwargs(audit_path=audit_path, audit_run_id="audit-test-2"))
            rows = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()]

        self.assertEqual(3, out["audit_count"])
        self.assertEqual(3, len(rows))
        self.assertEqual(1, sum(row["decision"] == "ELIGIBLE" for row in rows))
        self.assertTrue(any("duplicate_lead" in row["reasons"] for row in rows))
        self.assertTrue(any(row["stage"] == "eligibility_gate" and row["decision"] == "DROPPED" for row in rows))

    def test_gate_reuses_warmed_verdicts_without_serial_jev_calls(self) -> None:
        out = ingest.gate_leads([self._lead()], **self._gate_kwargs())
        self.assertEqual(1, len(out["eligible"]))
        self.assertEqual(1, self._urlopen_mock.call_count)

    def test_gate_routes_textless_leads_without_jev(self) -> None:
        out = ingest.gate_leads([
            {"company": "Microsoft", "title": "Senior Software Engineer",
             "apply_url": "https://jobs.careers.microsoft.com/careers/job/123",
             "location": "London", "description": None},
        ], **self._gate_kwargs())
        self.assertEqual(1, len(out["resolution_queue"]))
        self.assertEqual(0, len(out["evaluated"]))

    def test_reject_histogram_counts(self) -> None:
        hist = ingest.reject_histogram([
            {"reasons": ["fit:40<70"]}, {"reasons": ["fit:40<70", "hard:X"]},
        ])
        self.assertEqual({"fit:40<70": 2, "hard:X": 1}, hist)

    # -- repair_batch_records ----------------------------------------------------

    def test_repair_backfills_apply_url_and_flags_unverified(self) -> None:
        broken = {
            "company": "Intercom", "legal_employer_name": "Intercom Software UK Limited",
            "requisition_id": "7784684", "title": "Engineering Manager, AI Models Infrastructure",
            "location": "Dublin, Ireland; London, England", "apply_url": None,
            "exact_apply_url": "https://job-boards.greenhouse.io/intercom/jobs/7784684",
            "source_name": None, "country_code": "UK",
        }
        out = ingest.repair_batch_records([broken, {"junk": True}, "nope"])
        self.assertEqual(1, len(out["repaired"]))
        fixed = out["repaired"][0]
        self.assertEqual("https://job-boards.greenhouse.io/intercom/jobs/7784684", fixed["apply_url"])
        self.assertTrue(fixed["needs_verification"])
        self.assertEqual(2, len(out["quarantined"]))
        self.assertGreaterEqual(out["repairs"], 2)

    # -- build_manifest -----------------------------------------------------------

    def test_manifest_assembler_is_deterministic(self) -> None:
        first = ingest.build_manifest(
            country_code="UK", run_number=2, date_run_str="2026-09-22_run2",
            inspected=10, eligible_count=3, saved_count=3,
            quarantine=[{"reasons": ["contract:missing_title"]}],
            reject_histogram={"fit:40<70": 2}, seen_dupes=1, run_at="2026-09-22T00:00:00+00:00")
        self.assertEqual("2026-09-22T00:00:00+00:00", first["run_at"])
        self.assertEqual(1, first["quarantine_count"])
        self.assertEqual({"fit:40<70": 2}, first["reject_histogram"])
        self.assertEqual(2, first["run_number"])
        self.assertNotIn("requested_maximum", first)
        second = ingest.build_manifest(
            country_code="UK", run_number=2, date_run_str="2026-09-22_run2",
            inspected=10, eligible_count=3, saved_count=3,
            quarantine=[{"reasons": ["contract:missing_title"]}],
            reject_histogram={"fit:40<70": 2}, seen_dupes=1, run_at="2026-09-22T00:00:00+00:00")
        self.assertEqual(first, second)

    # -- portal parsers (offline fixtures) -----------------------------------------

    def test_microsoft_parser_maps_verified_shape(self) -> None:
        payload = {"data": {"count": 1, "positions": [{
            "name": "Senior Software Engineer", "positionUrl": "/careers/job/1970393556991730",
            "displayJobId": "200054359", "locations": [
                "United States, Washington, Redmond", "United Kingdom, England, London",
            ],
            "department": "Engineering", "postedTs": 1758240000000,
        }]}}
        leads = parse_microsoft_positions(payload)
        self.assertEqual(1, len(leads))
        lead = leads[0]
        self.assertEqual("Microsoft", lead["company"])
        self.assertEqual("200054359", lead["requisition_id"])
        self.assertTrue(lead["apply_url"].startswith("https://jobs.careers.microsoft.com/careers/job/"))
        self.assertIn("London", lead["location"])
        self.assertIn("Redmond", lead["location"])
        self.assertIsNone(lead["description"])
        self.assertEqual([], parse_microsoft_positions({"data": {"positions": []}}))
        self.assertEqual([], parse_microsoft_positions({}))

    def test_meta_parser_extracts_nextdata_without_regex(self) -> None:
        jobs = [{"id": "123", "title": "Software Engineer",
                 "locations": ["London, UK"], "url": "/jobs/123",
                 "description": "<p>Build things.</p>", "posted_date": "2026-09-01"}]
        html = '<html><body><script id="__NEXT_DATA__" type="application/json">' + \
            '{"props":{"pageProps":{"jobs": ' + __import__("json").dumps(jobs) + '}}}' + \
            '</script></body></html>'
        leads = parse_meta_nextdata(html)
        self.assertEqual(1, len(leads))
        self.assertEqual("Meta", leads[0]["company"])
        self.assertEqual("Build things.", leads[0]["description"])
        self.assertTrue(leads[0]["apply_url"].endswith("/jobs/123"))
        self.assertEqual([], parse_meta_nextdata("<html>bot screen</html>"))
        self.assertEqual([], parse_meta_nextdata(""))

    def test_meta_redirect_reports_browser_required_without_claiming_a_block(self) -> None:
        with mock.patch("scrapers.company_portals.fetch_url", return_value=(b"<title>Meta Careers</title>",
                          "https://www.metacareers.com/jobsearch/?q=software+engineer", None)):
            from ingest import collect_isolated
            output = collect_isolated([{"name": "Meta", "fetch": fetch_meta_roles}])
            self.assertEqual("BROWSER_REQUIRED", output["coverage"][0]["status"])
            self.assertIn("META_BROWSER_REQUIRED", output["coverage"][0]["notes"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
