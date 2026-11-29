import json
from pathlib import Path

import pytest

import audit_job_urls
import job_pipeline as pipeline
from backend.services.job_signals import job_signal
from pipeline.schemas.sponsor_evidence import with_implicit_sponsor
from test_support import offline_jev
from test_support.scenarios import engineering_candidate


DEFAULTS = Path(__file__).resolve().parents[1] / "pipeline" / "defaults"
UK_REGISTER = "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers"


def posting(country, brand, url, **fields):
    return {
        "country_code": country,
        "company": brand,
        "exact_apply_url": url,
        "posting_status": "OPEN",
        "sponsorship": {"status": "UNKNOWN"},
        "application_eligible": False,
        **fields,
    }


def marker(record):
    return with_implicit_sponsor(record)["sponsorship"].get("implicit_sponsor")


@pytest.mark.parametrize(
    ("country", "brand", "legal_name", "site", "location", "kind"),
    [
        ("AU", "Atlassian", "Atlassian Pty Ltd", "www.atlassian.com", "Sydney", "historical"),
        ("CA", "Avalon Holographics", "Avalon Holographics Inc.", "avalonholographics.com",
         "St. John's, NL", "provincial_designation"),
        ("AE", "Emirates SkyCargo", "Emirates", "www.emiratesgroupcareers.com", "Dubai", "employer_policy"),
        ("SG", "Aaru", "Aaru APAC Pte. Ltd.", "aaru.com", "Singapore", "selected_roles"),
        ("DE", "Delivery Hero", "Delivery Hero SE", "careers.deliveryhero.com", "Berlin", "employer_policy"),
    ],
)
def test_country_catalog_distinguishes_legal_employer_from_brand(country, brand, legal_name, site, location, kind):
    record = posting(country, brand, f"https://{site}/jobs/123", location=location)
    group = marker(record)
    assert group["scope"] == "group"
    assert group["employer_name"].casefold() == legal_name.casefold()
    assert group["kind"] == kind
    assert group["relationship_url"].startswith("https://")

    direct = marker({**record, "legal_employer_name": legal_name})
    assert direct["scope"] == "employer"
    assert direct["source_url"] == group["source_url"]
    assert "relationship_url" not in direct
    assert marker({**record, "legal_employer_name": "Unrelated Legal Entity Ltd"}) is None
    assert marker({**record, "exact_apply_url": f"https://{site}.example.org/jobs/123"}) is None


def test_shared_ats_matches_only_the_verified_tenant():
    record = posting("AU", "Anthropic", "https://job-boards.greenhouse.io/anthropic/jobs/123", location="Sydney")
    assert marker(record)["scope"] == "group"
    for site in (
        "https://job-boards.greenhouse.io/anthropic-lookalike/jobs/123",
        "https://job-boards.greenhouse.io/other/jobs/123?company=anthropic",
        "https://job-boards.greenhouse.io/jobs/123",
    ):
        assert marker({**record, "exact_apply_url": site}) is None


def test_historical_evidence_uses_historical_signal():
    record = posting("AU", "Atlassian", "https://atlassian.com/jobs/123", legal_employer_name="Atlassian Pty Ltd")
    assert job_signal(with_implicit_sponsor(record)) == "HISTORICAL_PRECEDENT"


def test_unreviewed_canadian_provincial_designation_cannot_generate_a_badge():
    legal = "050523 NB Ltd"
    record = posting("CA", legal, "https://example.com/12", location="Fredericton, NB",
                     legal_employer_name=legal, source={"legal_employer_name_provided": True})
    assert marker(record) is None


def test_archive_only_badge_is_removed_and_reviewed_engineering_history_is_kept():
    base = posting("CA", "Applicant portal", "https://example.com/12", location="Canada")
    stored = {**base, "legal_employer_name": "Google Canada Corporation",
              "sponsorship": {"status": "UNKNOWN", "implicit_sponsor": {"kind": "historical"}}}
    assert marker(stored) is None
    current = marker({**base, "legal_employer_name": "Shopify Inc."})
    assert current["evidence_date"] == "2026-06-30"
    assert current["kind"] == "historical"


def test_microsoft_vancouver_badge_requires_core_staff_program_evidence():
    record = posting(
        "CA", "Microsoft Vancouver", "https://careers.microsoft.com/jobs/123",
        legal_employer_name="Microsoft Canada Development Centre Co.", location="Vancouver, BC, Canada",
    )
    assert marker(record) is None
    assert marker({**record, "description_text": "Software engineer who supports global training."}) is None
    program = "This core staff position supports global training under the Significant Investment Project."
    qualified = {**record, "description_text": program}
    assert marker(qualified)["kind"] == "selected_roles"
    assert marker({**qualified, "location": "Toronto, ON, Canada"}) is None
    assert marker({**qualified, "legal_employer_name": None})["scope"] == "group"
    assert marker({**qualified, "legal_employer_name": "Microsoft Canada Inc."}) is None


def test_standard_sponsor_snapshot_keeps_dated_source_for_an_exact_employer():
    record = posting("AU", "Ulti-Mech", "https://example.com/12", location="Australia",
                     legal_employer_name="Ulti-Mech Pty Ltd")
    evidence = marker(record)
    assert evidence["kind"] == "historical"
    assert evidence["evidence_date"] == "2025-04-30"
    assert "fa-250501968" in evidence["source_url"]
    assert "OCR" in evidence["summary"]
    assert marker({**record, "legal_employer_name": None}) is None


def test_german_research_register_requires_qualifying_work_and_listed_premises():
    record = posting("DE", "Microwave Photonics", "https://example.com/12", title="Postdoctoral researcher",
                     legal_employer_name="Microwave Photonics GmbH", location="Essener Str. 5, Oberhausen, Germany")
    assert marker(record)["kind"] == "research_host"
    assert with_implicit_sponsor(record)["application_eligible"] is False
    for location in ("Ardesstr. 69, Duisburg, Germany", "Essener Str. 50, Germany", "Oberhausen, Germany"):
        assert marker({**record, "location": location}) is None
    assert marker({**record, "title": "Senior Backend Engineer"}) is None
    assert marker({**record, "title": "Senior Backend Engineer", "legal_employer_name": "Hochschule Aalen"}) is None
    assert marker({**record, "legal_employer_name": "Hochschule Aalen"})["kind"] == "research_host"


def test_current_expiry_overrules_listed_research_host(monkeypatch):
    from datetime import date
    from pipeline.schemas import sponsor_evidence

    class FutureDate(date):
        @classmethod
        def today(cls):
            return cls(2030, 1, 1)

    monkeypatch.setattr(sponsor_evidence, "date", FutureDate)
    record = posting("DE", "Microwave Photonics", "https://example.com/12", title="Research scientist",
                     legal_employer_name="Microwave Photonics GmbH", location="Essener Str. 5, Germany")
    assert marker(record) is None


@pytest.mark.parametrize("location", ["Amsterdam", "Perth, Scotland"])
def test_foreign_location_overrules_an_open_catalog_match(location):
    record = posting("AU", "Atlassian", "https://atlassian.com/job/123", location=location)
    assert marker(record) is None
    assert marker({**record, "legal_employer_name": "Atlassian Pty Ltd"}) is None


def test_unqualified_department_shared_by_multiple_governments_is_ambiguous():
    record = posting("AU", "Public service", "https://example.com/12", location="Australia",
                     legal_employer_name="Department of Education")
    assert marker(record) is None


def test_review_posting_can_show_brand_evidence_only_on_verified_recruiting_site():
    pending = posting("AU", "IMC Trading", "https://job-boards.eu.greenhouse.io/imc/jobs/123",
                      link_quality="EXACT_REQUISITION", posting_status="UNVERIFIED", location="Sydney")
    assert marker(pending)["kind"] == "historical"
    assert with_implicit_sponsor(pending)["application_eligible"] is False
    assert marker({**pending, "link_quality": "GENERIC_CAREER_PAGE"}) is None
    assert marker({**pending, "location": None}) is None
    assert marker({**pending, "location": "Amsterdam"}) is None
    assert marker({**pending, "exact_apply_url": "https://job-boards.eu.greenhouse.io/other/jobs/123"}) is None


@pytest.mark.parametrize("status", ["ROLE_CONFIRMED", "NO_SPONSORSHIP"])
def test_authoritative_role_verdict_wins_over_curated_evidence(status):
    record = posting(
        "DE", "Delivery Hero", "https://careers.deliveryhero.com/jobs/123",
        sponsorship={"status": status}, application_eligible=status == "ROLE_CONFIRMED",
    )
    assert marker(record) is None
    assert with_implicit_sponsor(record) == record
    assert job_signal(record) == status


@pytest.mark.parametrize("location", ["St. John's", "Toronto, ON", "Halifax, Nova Scotia", None])
def test_canadian_designation_requires_matching_province(location):
    record = posting(
        "CA", "Avalon Holographics", "https://avalonholographics.com/jobs/123",
        legal_employer_name="Avalon Holographics Inc.", location=location,
    )
    assert marker(record) is None


@pytest.mark.parametrize(
    "change",
    [
        {"hard_disqualifiers": ["EXISTING_WORK_RIGHTS_REQUIRED"]},
        {"eligibility": {"reasons": ["LOCAL_CANDIDATE_REQUIRED"]}},
        {"sponsorship": {"status": "UNKNOWN", "offshore_hiring": {"status": "DENIED"}}},
        {"sponsorship": {"status": "UNKNOWN", "visa_sponsorship": "DENIED", "offshore_hiring": "UNKNOWN"}},
        {"description_text": "We do not offer visa sponsorship."},
        {"description_text": "We are unable to offer sponsorship."},
        {"description_text": "Applicants must have unrestricted Australian work rights."},
        {"description_text": "Für diese Stelle bieten wir keine Visa-Unterstützung."},
        {"posting_status": "CLOSED"},
    ],
)
def test_badge_is_suppressed_when_posting_is_blocked_or_closed(change):
    record = with_implicit_sponsor(posting("DE", "Delivery Hero", "https://careers.deliveryhero.com/jobs/123"))
    assert record["sponsorship"]["implicit_sponsor"]
    assert marker({**record, **change}) is None


def test_registry_card_and_job_detail_agree_for_preexisting_record(tmp_path, monkeypatch):
    from backend import main
    from backend.repositories.job_repository import JobRepository

    record = posting(
        "DE", "Delivery Hero", "https://careers.deliveryhero.com/jobs/123",
        job_id="de-existing", canonical_key="DE|delivery hero|123", title="Senior Backend Engineer",
    )
    repository = JobRepository(tmp_path, pipeline)
    repository.registry_path.parent.mkdir(parents=True)
    stored = {"records": {record["canonical_key"]: record}}
    repository.registry_path.write_text(json.dumps(stored), encoding="utf-8")
    monkeypatch.setattr(main, "job_repository", repository)

    card = repository.latest_records("ALL")[0]
    detail = main.get_job(record["job_id"], country="DE")
    assert card["sponsorship"]["implicit_sponsor"]["scope"] == "group"
    assert detail["sponsorship"]["implicit_sponsor"] == card["sponsorship"]["implicit_sponsor"]
    assert detail["sponsorship"]["status"] == card["sponsorship"]["status"] == "UNKNOWN"
    assert repository.registry() == stored


@pytest.mark.parametrize("explicit_offer", [False, True])
def test_make_record_and_non_uk_audit_keep_curated_evidence_out_of_decisions(explicit_offer):
    profile = engineering_candidate()
    policy = pipeline.read_json(DEFAULTS / "search_policy.json")
    visa_rules = pipeline.read_json(DEFAULTS / "visa_rules.json")
    title = "Senior Backend Engineer"
    url = "https://careers.deliveryhero.com/jobs/123"
    description = "Build backend services with Java, Kafka, AWS and distributed systems."
    if explicit_offer:
        description += " Visa sponsorship is available."

    with pipeline.analysis_settings({"JOB_SEARCH_ANALYSIS_PROVIDER": "jev"}), offline_jev(pipeline):
        record = pipeline.make_record(
            company="Delivery Hero", legal_employer_name="Delivery Hero SE", requisition_id="123",
            title=title, country_code="DE", location="Berlin, Germany", apply_url=url,
            description=description, profile=profile, policy=policy, visa_rules=visa_rules,
            is_sponsor_capable=False, sponsor_source=None, source_name="Employer careers page",
        )
        audited, result = audit_job_urls.audit_record(
            record, profile, policy, visa_rules, {pipeline.normalize_entity_name("Delivery Hero SE")}, UK_REGISTER,
            fetched_metadata={"title": title, "description": description, "final_url": url},
        )

    assert result == "OPEN"
    for observation in (record, audited):
        sponsorship = observation["sponsorship"]
        assert sponsorship["implicit_sponsor"]["scope"] == "employer"
        assert sponsorship["status"] == "UNKNOWN"
        assert sponsorship["visa_sponsorship"]["status"] == ("CONFIRMED" if explicit_offer else "UNKNOWN")
        assert sponsorship["employer_capability"]["status"] == "UNKNOWN"
        assert not observation["application_eligible"]
        assert all(item["source_url"] != UK_REGISTER for item in sponsorship["evidence"])
