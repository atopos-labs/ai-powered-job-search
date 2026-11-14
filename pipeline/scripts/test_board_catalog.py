#!/usr/bin/env python3
"""Tests for board catalog resolver, funded discovery, liveness, Workday parser.

All offline: vendored catalog data + fixtures, no network (fetchers mocked).
"""

from __future__ import annotations

import unittest
from unittest import mock

import board_resolver
import funded_discovery
import ingest
from discover_country_jobs import (
    fetch_greenhouse_roles,
    fetch_smartrecruiters_roles,
    parse_workday_postings,
)


class BoardCatalogTests(unittest.TestCase):
    def test_resolve_exact_greenhouse_slug(self) -> None:
        hits = board_resolver.resolve_company("Adyen", limit=5)
        self.assertTrue(hits)
        top = hits[0]
        self.assertEqual("greenhouse", top["ats"])
        self.assertEqual("adyen", top["slug"])
        self.assertEqual(1.0, top["score"])

    def test_resolve_strips_legal_suffix(self) -> None:
        hits = board_resolver.resolve_company("Datadog, Inc.", limit=5)
        slugs = [h["slug"] for h in hits]
        self.assertIn("datadog", slugs)

    def test_resolve_workday_triple_carries_tenant(self) -> None:
        hits = board_resolver.resolve_company("Kohls", limit=10)
        wd = [h for h in hits if h["ats"] == "workday"]
        self.assertTrue(wd)
        self.assertIn("tenant", wd[0]["extra"])
        self.assertIn("site", wd[0]["extra"])

    def test_resolve_empty_and_unknown(self) -> None:
        self.assertEqual([], board_resolver.resolve_company(""))
        self.assertEqual([], board_resolver.resolve_company("Xqztbl NoSuchCo 999"))

    def test_slug_exists(self) -> None:
        self.assertTrue(board_resolver.slug_exists("greenhouse", "adyen"))
        self.assertFalse(board_resolver.slug_exists("greenhouse", "no-such-board-xyz"))

    def test_normalize_skeleton(self) -> None:
        self.assertEqual("acme", board_resolver.normalize_match_name("Acme Ltd."))
        self.assertEqual("microsoft", board_resolver.normalize_match_name("Microsoft Corporation"))


class FundedDiscoveryTests(unittest.TestCase):
    def test_title_parser(self) -> None:
        self.assertEqual(
            ("Acme", "$10M to expand"),
            funded_discovery.parse_funding_title("Acme raises $10M to expand"),
        )
        self.assertIsNone(funded_discovery.parse_funding_title("Acme launches a product"))
        self.assertIsNone(funded_discovery.parse_funding_title("Raises $10M"))
        self.assertIsNone(funded_discovery.parse_funding_title(""))

    def test_recently_funded_with_mock_feed(self) -> None:
        feed = [
            {"title": {"rendered": "Acme raises $5M for robots"}, "link": "https://t.co/1", "date": "2026-09-01"},
            {"title": {"rendered": "Just a launch post"}, "link": "https://t.co/2", "date": "2026-09-01"},
        ]
        with mock.patch.object(funded_discovery, "fetch_funding_posts", return_value=feed):
            out = funded_discovery.recently_funded_companies(10)
        self.assertEqual(1, len(out["companies"]))
        self.assertEqual("Acme", out["companies"][0]["name"])
        self.assertEqual(1, out["skipped"])

    def test_targets_resolve_and_dedupe(self) -> None:
        companies = {"companies": [
            {"name": "Adyen", "amount_note": "$1", "announced_at": None, "source_url": None},
        ], "skipped": 0}
        with mock.patch.object(funded_discovery, "recently_funded_companies", return_value=companies):
            out = funded_discovery.funded_employer_targets(10)
        self.assertTrue(out["targets"])
        keys = [(t["ats"], t["slug"]) for t in out["targets"]]
        self.assertEqual(len(keys), len(set(keys)))


class LivenessTests(unittest.TestCase):
    def test_closed_signal_marks_record(self) -> None:
        rec = {"exact_apply_url": "https://example.test/jobs/1", "hard_disqualifiers": [],
               "decision_history": [], "application_eligible": True}
        with mock.patch("audit_job_urls.fetch_details", return_value=(None, None, None, "HTTP_404")):
            out = ingest.verify_liveness([rec], limit=10)
        self.assertEqual(1, out["closed"])
        self.assertFalse(rec["application_eligible"])
        self.assertEqual("CLOSED", rec["posting_status"])
        self.assertIn("AUDIT_HTTP_404", rec["hard_disqualifiers"])

    def test_network_failure_preserves_record(self) -> None:
        rec = {"exact_apply_url": "https://example.test/jobs/1", "hard_disqualifiers": [],
               "decision_history": [], "application_eligible": True}
        with mock.patch("audit_job_urls.fetch_details", side_effect=RuntimeError("down")):
            out = ingest.verify_liveness([rec], limit=10)
        self.assertEqual(1, out["check_failed"])
        self.assertTrue(rec["application_eligible"])

    def test_open_record_untouched(self) -> None:
        rec = {"exact_apply_url": "https://example.test/jobs/1", "hard_disqualifiers": [],
               "decision_history": [], "application_eligible": True}
        with mock.patch("audit_job_urls.fetch_details", return_value=("T", "D", "https://example.test/jobs/1", None)):
            out = ingest.verify_liveness([rec], limit=10)
        self.assertEqual(1, out["verified"])
        self.assertTrue(rec["application_eligible"])
        self.assertEqual([], rec["hard_disqualifiers"])

    def test_limit_bounds_checks(self) -> None:
        recs = [{"exact_apply_url": f"https://example.test/jobs/{i}"} for i in range(5)]
        with mock.patch("audit_job_urls.fetch_details", return_value=("T", "D", "u", None)) as m:
            out = ingest.verify_liveness(recs, limit=2)
        self.assertEqual(2, m.call_count)
        self.assertEqual(2, out["verified"])


class WorkdayParserTests(unittest.TestCase):
    def test_smartrecruiters_fallback_filters_roles_and_skips_foreign_detail_calls(self) -> None:
        postings = {"content": [
            {"id": "pt-1", "name": "Engineer", "location": {"city": "Lisbon", "country": "Portugal"}},
            {"id": "uk-1", "name": "Engineer", "location": {"city": "London", "country": "United Kingdom"}},
        ]}
        detail = {"jobAd": "Visa sponsorship is available."}
        with mock.patch("discover_country_jobs.fetch_json", side_effect=[
            ({"content": []}, None, None),
            (postings, None, None),
            (detail, None, None),
        ]) as fetch:
            leads = fetch_smartrecruiters_roles("wise", "Wise", "Wise Ltd", "UK", 1)

        scoped = ingest.scope_leads_to_country(leads, country_code="UK")
        self.assertEqual(["London, United Kingdom"], [lead["location"] for lead in scoped["leads"]])
        self.assertEqual(1, scoped["country_dropped"])
        self.assertEqual(3, fetch.call_count)  # filtered request, fallback list, UK detail only
        self.assertIn("country=gb", fetch.call_args_list[0].args[0])

    def test_greenhouse_does_not_invent_target_country_for_missing_location(self) -> None:
        payload = {"jobs": [{
            "id": 9, "title": "Senior Engineer", "location": None,
            "content": "Build reliable systems.",
            "absolute_url": "https://jobs.example.test/9",
        }]}
        with mock.patch("discover_country_jobs.fetch_json", return_value=(payload, None, None)):
            leads = fetch_greenhouse_roles("example", "Example", "Example Ltd")
        self.assertEqual(1, len(leads))
        self.assertIsNone(leads[0]["location"])

    def test_parse_fixture(self) -> None:
        payload = {"totalCount": 1, "jobPostings": [{
            "title": "Senior Backend Engineer", "externalPath": "/en-US/careers/job/ABC123",
            "bulletFields": ["London, England", "Full time"],
            "jobReqId": "ABC123", "postedOn": "30+ Days Ago",
        }]}
        leads = parse_workday_postings("https://acme.wd1.myworkdayjobs.com/acme", payload, "Acme", "UK")
        self.assertEqual(1, len(leads))
        self.assertTrue(leads[0]["apply_url"].endswith("/en-US/careers/job/ABC123"))
        self.assertEqual("ABC123", leads[0]["requisition_id"])
        self.assertEqual([], parse_workday_postings("https://x", {}, "Acme", "UK"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
