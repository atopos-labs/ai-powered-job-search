import json
from pathlib import Path

import audit_job_urls

from pipeline.schemas.location import classify_location_country
from pipeline.schemas.record_ops import is_source_observed_audit
from pipeline.schemas.search_priority import SearchPriority
from pipeline.scripts.candidate_config import load_work_preferences
from pipeline.scripts.ingest import collect_isolated, verify_liveness
from pipeline.scripts.job_pipeline import (
    _required_office_excerpt, explicit_visa_sponsorship_excerpt, make_record, merge_into_registry,
)
from pipeline.scripts.validate_job_records import validate_records
from test_support.scenarios import engineering_candidate


def test_requested_level_competes_before_specialty_for_technical_titles():
    priority = SearchPriority(("Senior Backend Engineer",), "SENIOR")
    assert priority.rank("Senior Frontend Engineer") > priority.rank("Junior Backend Engineer")
    assert priority.rank("Senior Backend Engineer") > priority.rank("Lead Recruiter, Backend")
    assert priority.rank("Backend Engineer III") > priority.rank("Backend Engineer II")


def test_hybrid_language_distinguishes_mandate_from_optional_perks():
    assert _required_office_excerpt("This role is hybrid with optional remote days.")
    assert _required_office_excerpt("This role is hybrid. You can work fully remotely after onboarding.")
    assert _required_office_excerpt("<p>Benefits: no dress code</p><p>Work type: Hybrid</p>")
    assert _required_office_excerpt("This role is hybrid. You can work fully remotely.") is None
    assert _required_office_excerpt("This role is hybrid with optional office attendance.") is None


def test_city_and_province_context_and_separate_posting_locations():
    assert classify_location_country("London, ON", "UK") == "NO_MATCH"
    assert classify_location_country("London, ON", "CA") == "MATCH"
    assert classify_location_country("Cambridge, MA", "UK") == "NO_MATCH"
    assert classify_location_country("Cambridge, MA", "US") == "MATCH"
    assert classify_location_country("ON", "CA") == "UNKNOWN"
    assert classify_location_country("Amsterdam, NL", "NL") == "MATCH"
    assert classify_location_country("Amsterdam, NL", "CA") == "NO_MATCH"
    assert classify_location_country("Toronto, CA", "CA") == "MATCH"
    assert classify_location_country(["Toronto, Canada", "London"], "UK") == "MATCH"


def test_tracking_url_variants_do_not_exhaust_country_cap():
    jobs = [{"location": "London", "apply_url": f"https://example.test/jobs/{path}"}
            for path in ("1?utm_source=board", "1?utm_source=email", "2")]
    result = collect_isolated([{"fetch": lambda: jobs}], country_code="UK", max_per_source=2)
    assert result["leads"] == [jobs[0], jobs[2]]
    assert result["coverage"][0]["duplicate_urls"] == 1


def test_sponsorship_excerpt_requires_actual_offer():
    assert explicit_visa_sponsorship_excerpt("Candidates needing visa sponsorship should review the available positions.") is None
    assert explicit_visa_sponsorship_excerpt("Visa sponsorship will not be offered for this role.") is None
    assert explicit_visa_sponsorship_excerpt("We advise on visa sponsorship for customers when possible.") is None
    assert explicit_visa_sponsorship_excerpt("Ask the recruiter whether visa sponsorship is available.") is None
    assert explicit_visa_sponsorship_excerpt("Visa sponsorship is available for other positions.") is None
    assert explicit_visa_sponsorship_excerpt("Visa sponsorship will not be offered for this role.", negative=True)
    assert explicit_visa_sponsorship_excerpt("Visa sponsorship is available for this position.")
    assert explicit_visa_sponsorship_excerpt("We can sponsor a Skilled Worker visa for this position.")


def test_partial_split_preferences_override_modes_with_preloaded_profile(tmp_path):
    profile = engineering_candidate()
    profile["candidate"]["work_modes"] = {"reject_hybrid_or_in_person_relocation_roles": False}
    modes = {"reject_hybrid_or_in_person_relocation_roles": True}
    (tmp_path / "work_preferences.json").write_text(json.dumps({"work_modes": modes}), encoding="utf-8")
    assert load_work_preferences(tmp_path, profile=profile)["work_modes"] == modes


def test_audit_marks_only_attempted_exact_links_and_preserves_state_on_transport_failure(monkeypatch):
    profile = engineering_candidate()
    policy = json.loads((Path(__file__).resolve().parents[1] / "pipeline/defaults/search_policy.json").read_text(encoding="utf-8"))
    records = [
        make_record(company="Example", legal_employer_name="Example Ltd", requisition_id=str(index),
                    title="Senior Backend Engineer", country_code="UK", location="London",
                    apply_url=f"https://example.test/jobs/{index}", description="Build APIs. Visa sponsorship is available.",
                    profile=profile, policy=policy, visa_rules={}, is_sponsor_capable=True,
                    sponsor_source="https://gov.example/register", source_name="Board",
                    precomputed_verdicts={"family": "SOFTWARE_ENGINEERING", "seniority": "SENIOR", "fit": (28, "Fixture"),
                                          "blocks": {"visa": False, "work": False, "clearance": False, "location": False}})
        for index in range(4)
    ]
    assert all(is_source_observed_audit(record) for record in records)
    assert all(record["application_eligible"] for record in records)
    source_observation = {**records[0], "audit": records[0]["audit"].copy()}
    old_evidence = records[2]["sponsorship"].copy()

    def fetch(record, **_kwargs):
        url = record["exact_apply_url"]
        return {
            "0": ("Engineer", "Exact text", url, None),
            "1": (None, None, url, "HTTP_404"),
            "2": (None, None, None, "HTTP_503"),
        }[url[-1]]

    monkeypatch.setattr(audit_job_urls, "fetch_details", fetch)
    result = verify_liveness(records, limit=3)
    assert (result["verified"], result["closed"], result["check_failed"]) == (1, 1, 1)
    assert [record["audit"]["result"] for record in records] == ["OPEN", "CLOSED", "OPEN", "OPEN"]
    assert records[0]["audit"]["exact_link_checked"] is True
    assert records[2]["audit"]["last_attempt"]["result"] == "CHECK_FAILED"
    assert [record["posting_status"] for record in records] == ["OPEN", "CLOSED", "OPEN", "OPEN"]
    assert records[2]["sponsorship"] == old_evidence
    assert validate_records(records, policy) == []

    registry = {"records": {records[0]["canonical_key"]: records[0]}}
    merged = merge_into_registry(registry, source_observation)
    assert merged["audit"] == records[0]["audit"]
    assert not is_source_observed_audit(merged)
