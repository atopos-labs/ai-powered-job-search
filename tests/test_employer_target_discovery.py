from unittest.mock import Mock

from backend.services.discovery_results import browser_prompt
from pipeline.schemas.employer_targets import ats_board, employer_targets
from pipeline.schemas.markets import COUNTRY_MARKETS
from pipeline.scripts import discover_country_jobs as discovery
from pipeline.scripts.ingest import collect_isolated


def test_country_catalog_is_routed_and_canadian_targets_are_scoped():
    assert all(employer_targets(code) for code in COUNTRY_MARKETS)
    companies = {row["company"] for row in employer_targets("CA")}
    assert companies == {"Amazon", "Capital One", "Google", "Meta", "Microsoft", "Shopify", "Square"}
    emitters = discovery.international_emitters("CA", {"amazon_code": "CAN"}, 4, {}, [])
    assert {entry["name"] for entry in emitters} == companies - {"Amazon", "Meta", "Microsoft"}


def test_direct_tenant_is_deduplicated_and_missing_site_defers_to_browser(monkeypatch):
    rows = [{"company": "A", "careers_url": "https://jobs.lever.co/example/"},
            {"company": "B", "careers_url": None}]
    monkeypatch.setattr(discovery, "employer_targets", lambda _: rows)
    existing = [{"url": "https://jobs.lever.co/example"}]
    emitters = discovery.international_emitters("DE", {}, 5, {}, existing)
    result = collect_isolated(emitters, country_code="DE")
    assert [(s["name"], s["status"]) for s in result["coverage"]] == [("B", "BROWSER_REQUIRED")]
    assert result["leads"] == []


def test_known_ats_url_selects_specific_tenant_without_claiming_legal_identity(monkeypatch):
    mock = Mock(return_value=[])
    monkeypatch.setattr(discovery, "fetch_lever_roles", mock)
    monkeypatch.setattr(discovery, "employer_targets", lambda _: [{"company": "A", "careers_url": "https://jobs.lever.co/example/"}])
    discovery.international_emitters("DE", {}, 5, {}, [])[0]["fetch"]()
    mock.assert_called_once_with("example", "A", None)
    assert ats_board("https://jobs.lever.co.example.org/example") is None


def test_wider_browser_prioritizes_pending_employers_in_the_requested_country():
    prompt = browser_prompt("CA", "SENIOR", None, engine="opencode", pending_employers=["Square"], run_id="test")
    assert prompt.index("- Square:") < prompt.index("- Google:")
    assert "- Grab:" not in prompt
    assert "at most 16 browser tool calls" in prompt
