"""Captured pre-3A JSON contracts; no discovery, model calls or live state writes."""

import copy
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

# Exercise the standalone pipeline imports without importing the backend app.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline" / "scripts"))
from pipeline.schemas import JobRecord
import ingest
import job_pipeline as jp
import remote_pipeline as rp


FIXTURE = Path(__file__).parent / "fixtures" / "job_record_contracts.json"
CHECKED = "2026-10-13T10:20:30+00:00"
FIT = {"score": 80, "components": {}, "matched_claim_ids": [], "matched_terms": []}
ELIGIBILITY = {
    "role_family": "PASS", "seniority": "PASS", "live_requisition": "PASS",
    "visa_sponsorship": "PASS", "work_authorization": "PASS",
    "clearance_or_nationality": "PASS", "candidate_location": "PASS",
    "reasons": [], "evidence": [], "unresolved_questions": [], "overall": "PASS",
}
SPONSORSHIP = {
    "status": "ROLE_CONFIRMED", "visa_sponsorship": {"status": "CONFIRMED"},
    "offshore_hiring": {"status": "UNKNOWN"}, "relocation_assistance": {"status": "UNKNOWN"},
    "employer_capability": {"status": "CONFIRMED", "legal_employer_verified": True},
    "evidence": [], "unresolved_questions": ["Confirm employer entity."],
}


def contract_outputs():
    result = {}
    policy = {"application_thresholds": {
        "minimum_fit_score": 70, "allowed_sponsorship_statuses": ["ROLE_CONFIRMED"],
    }}
    with patch.dict(os.environ, {"TYPESAFE_API_KEY": ""}), \
         patch.object(jp, "iso_now", return_value=CHECKED), \
         patch.object(jp, "classify_job_family", return_value="SOFTWARE_ENGINEERING"), \
         patch.object(jp, "classify_level", return_value="SENIOR"), \
         patch.object(jp, "score_record", return_value=copy.deepcopy(FIT)), \
         patch.object(jp, "evaluate_eligibility", return_value=copy.deepcopy(ELIGIBILITY)), \
         patch.object(jp, "assess_sponsorship", return_value=copy.deepcopy(SPONSORSHIP)):
        for market, url, legal_name, req in (
            ("uk", "https://EXAMPLE.test/jobs/123/?utm_source=test", "Example Ltd.", 123),
            ("DE", "https://jobs.lever.co/example/abc/apply?source=test", None, None),
            ("NL", "https://example.test/job?b=2&a=1", None, None),
        ):
            result["relocation_" + market] = jp.make_record(
                company="Example", legal_employer_name=legal_name, requisition_id=req,
                title=" Senior Engineer ", country_code=market, location=None, apply_url=url,
                description="Build reliable systems.", profile={}, policy=policy, visa_rules={},
                is_sponsor_capable=True, sponsor_source=None, source_name="contract",
                original_url="https://source.test/job", posted_at=None, salary=None,
                precomputed_verdicts={},
            )
        eligibility = copy.deepcopy(ELIGIBILITY)
        eligibility.update(overall="FAIL", reasons=["NOT_TARGET", "NOT_TARGET"])
        sponsorship = copy.deepcopy(SPONSORSHIP)
        sponsorship["status"] = "NO_SPONSORSHIP"
        with patch.object(jp, "evaluate_eligibility", return_value=eligibility), \
             patch.object(jp, "assess_sponsorship", return_value=sponsorship):
            result["relocation_ineligible"] = jp.make_record(
                company="Amazon", legal_employer_name="Amazon Ltd", requisition_id="456",
                title="Engineer", country_code="UK", location="London", apply_url="https://example.test/456",
                description="No sponsorship.", profile={}, policy=policy, visa_rules={},
                is_sponsor_capable=False, sponsor_source=None, source_name="contract", precomputed_verdicts={},
            )

    geo = {"status": "GLOBAL_CONFIRMED", "confidence": "HIGH", "evidence": []}
    engagement = {"status": "B2B_CONFIRMED", "confidence": "HIGH", "evidence": []}
    comp = {"currency": "USD", "rate_interval": "ANNUAL", "min_amount": 100000,
            "max_amount": 150000, "annualized_usd_estimate": 125000}
    remote_eligibility = {**ELIGIBILITY, "remote_eligibility": "PASS"}
    remote_policy = {"application_thresholds": {
        "minimum_fit_score": 70, "eligible_geo_statuses": ["GLOBAL_CONFIRMED"],
    }}
    with patch.dict(os.environ, {"TYPESAFE_API_KEY": ""}), \
         patch.object(rp, "load_remote_policy", return_value=remote_policy), \
         patch.object(jp, "iso_now", return_value=CHECKED), \
         patch.object(jp, "classify_level", return_value="SENIOR"), \
         patch.object(rp, "classify_remote_role_family", return_value="SOFTWARE_ENGINEERING"), \
         patch.object(rp, "evaluate_geo_eligibility", return_value=geo), \
         patch.object(rp, "classify_engagement", return_value=engagement), \
         patch.object(rp, "calculate_gross_compensation", return_value=comp), \
         patch.object(rp, "evaluate_remote_eligibility", return_value=remote_eligibility), \
         patch.object(rp, "classify_remote_category", return_value="CONVENTIONAL_ENGINEERING"), \
         patch.object(rp, "score_remote_record", return_value=copy.deepcopy(FIT)):
        for label, hq, posting, opportunity, posted in (
            ("open", "US", "OPEN", "EXACT_REQUISITION", "Tue, 13 Oct 2026 09:00:00 GMT"),
            ("closed", None, "CLOSED", "EXACT_REQUISITION", None),
            ("network", " India ", "OPEN", "TALENT_NETWORK_OPPORTUNITY", "invalid"),
        ):
            result["remote_" + label] = rp.make_remote_record(
                company="Example", company_hq_country=hq, requisition_id="ABC", title=" Senior Engineer ",
                location_str=None, apply_url="https://source.test/jobs/ABC", description="Remote systems.",
                profile={}, source_name="contract", posted_at=posted, opportunity_type=opportunity,
                audit_override={"checked_at": CHECKED, "status": posting, "link_quality": "EXACT_REQUISITION",
                                "final_url": "https://EXAMPLE.test/jobs/ABC/?ref=redirect", "detail": "redirected"},
            )
    raw_cases = [
        {"companyName": " Example ", "title": " Engineer ", "job_url": "https://example.test/jobs/123?utm_source=x",
         "description_text": "<p>Build &amp; maintain systems.</p>", "_emitter": "fixture"},
        {"company": "Example", "title": "Engineer", "apply_url": "https://example.test/job",
         "location": {"postalAddress": {"addressLocality": "London", "addressCountry": "UK"}}},
        {"company": "Example", "title": "Engineer", "url": "https://example.test/job", "description": "<p></p>"},
        {"company": "", "title": "", "url": "ftp://example.test/job"}, "not-a-dict",
    ]
    result["normalized_leads"] = [ingest.normalize_lead(raw, default_location="UK") for raw in raw_cases]
    repair_input = [
        {"company": "Example", "title": "Engineer", "exact_apply_url": "https://example.test/job?ref=x",
         "description": "Text", "custom": {"keep": True}},
        {"company": "Example", "title": "Engineer", "url": "https://example.test/old",
         "description_text": "Text", "fit": {"score": None}, "level": "legacy-level", "source": {}, "decision_history": []},
        {"title": " ", "company": 12, "url": None}, "not-a-dict",
    ]
    result["batch_repair"] = ingest.repair_batch_records(repair_input)
    result["repair_mutations"] = repair_input
    for label, audit in (
        ("closed", {"status": "CLOSED", "detail": "HTTP_404"}),
        ("failed", {"status": "CHECK_FAILED", "detail": "timeout"}),
        ("empty", {"status": "OPEN", "page_text": ""}),
    ):
        record = {"job_id": "thin-" + label, "company": "Example", "title": "Engineer",
                  "exact_apply_url": "https://example.test/job", "application_eligible": True,
                  "fit": {"score": 80}, "decision_history": [{"source": "agent"}]}
        with patch.object(rp, "audit_remote_url", return_value={**audit, "checked_at": CHECKED}), \
             patch.object(jp, "jev_cache_save"), patch.object(jp, "iso_now", return_value=CHECKED):
            result["stage2_" + label] = rp.verify_stage2_appends([record], {}, remote_policy, max_workers=1)
    old = copy.deepcopy(result["relocation_uk"])
    new = copy.deepcopy(old)
    old["job_id"] = "old-id"
    old["sponsorship"]["evidence"] = [jp.evidence("fixture", "https://example.test", CHECKED, "Old observation")]
    new["sponsorship"]["evidence"] = [jp.evidence("fixture", "https://example.test", CHECKED, "Old observation"),
                                         jp.evidence("fixture", "https://example.test/new", CHECKED, "New observation")]
    with patch.object(jp, "iso_now", return_value=CHECKED):
        registry = {"records": {old["canonical_key"]: old}}
        result["registry_merge"] = jp.merge_into_registry(registry, new)
        result["registry_mutations"] = registry
    with tempfile.TemporaryDirectory() as directory:
        jobs = Path(directory)
        jp.write_json(jobs / "uk_jobs_2026-10-12.json", [old])
        jp.write_json(jobs / "uk_jobs_2026-10-13_run2.json", [new, {"job_id": "sparse", "custom": 1}])
        result["deduped_view"] = jp.build_deduped_view("uk", jobs)
    return result


def test_pre_refactor_record_json_contracts():
    # JSON round-trip includes tuple-to-array conversion in stage-2 results.
    assert json.loads(json.dumps(contract_outputs())) == json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_model_preserves_unknown_fields_nulls_numbers_and_missing_optional_keys():
    record = json.loads(FIXTURE.read_text(encoding="utf-8"))["relocation_uk"]
    record["custom_emitter_metadata"] = {"integer": 1, "float": 1.0, "nullable": None}
    del record["salary"]
    del record["source"]
    before = copy.deepcopy(record)
    dumped = JobRecord.model_validate(record).model_dump(exclude_unset=True)
    assert dumped == record
    assert "salary" not in dumped and "source" not in dumped
    assert dumped["posted_at"] is None
    assert type(dumped["custom_emitter_metadata"]["integer"]) is int
    assert type(dumped["custom_emitter_metadata"]["float"]) is float
    assert record == before


@pytest.mark.parametrize("field,value", [
    ("job_id", 123), ("application_eligible", "true"),
    ("audit", []), ("decision_history", "not-history"),
])
def test_complete_record_rejects_wrong_types_without_coercion(field, value):
    record = json.loads(FIXTURE.read_text(encoding="utf-8"))["relocation_uk"]
    record[field] = value
    before = copy.deepcopy(record)
    with pytest.raises(ValidationError):
        JobRecord.model_validate(record)
    assert record == before


def test_partial_repair_does_not_fabricate_canonical_identity_or_gate_verdicts():
    record = {"company": "Example", "title": "Engineer", "url": "https://example.test/123"}
    result = ingest.repair_batch_records([record])
    assert result["repaired"][0] is record
    assert record["needs_verification"] is True
    for field in ("job_id", "canonical_key", "application_eligible", "eligibility", "sponsorship", "fit"):
        assert field not in record
    with pytest.raises(ValidationError):
        JobRecord.model_validate(record)
