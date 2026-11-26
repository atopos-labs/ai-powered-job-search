"""Privacy and first-launch contracts using only temporary, synthetic state."""
import copy
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from backend import main
from backend.services.configuration import ConfigurationService
from backend.services.manual_job_import import ManualJobImportService
from backend.repositories.job_repository import JobRepository
from backend.schemas import ManualJobImportRequest, UpdateStatusRequest, UpdateApplicationTrackingRequest, GenerateOutreachRequest
import job_pipeline as api
from workspace_runtime import blank_profile, initialize_workspace
from scripts.launcher import seed_demo


def test_blank_first_run_is_valid_and_restart_preserves_settings(tmp_path):
    root = initialize_workspace(tmp_path / "pipeline")
    service = ConfigurationService(root)
    documents = service.load()
    candidate = documents["candidate_profile"]["candidate"]
    assert candidate["identity"]["full_name"] == ""
    assert candidate["verified_claims"] == []
    assert candidate["ats_screening_assertions"]["requires_visa_sponsorship"] is None
    documents["candidate_profile"]["candidate"]["identity"]["current_country"] = "CA"
    service.save({"candidate_profile": documents["candidate_profile"]})
    before = (root / "config/candidate_profile.json").read_bytes()
    initialize_workspace(root)
    assert (root / "config/candidate_profile.json").read_bytes() == before


def test_policy_edits_write_only_local_overrides(tmp_path):
    root = initialize_workspace(tmp_path / "pipeline")
    service = ConfigurationService(root)
    names = ["search_policy", "remote_search_policy", "visa_rules"]
    before = {n: (root / f"config/{n}.json").read_bytes() for n in names}
    payload = {n: copy.deepcopy(service.load()[n]) for n in names}
    for document in payload.values():
        document["version"] = "local-edit"
    service.save(payload)
    for name in names:
        assert (root / f"config/{name}.json").read_bytes() == before[name]
        assert (root / f"config/{name}.local.json").exists()
        assert service.load()[name]["version"] == "local-edit"
        assert api.read_json(root / f"config/{name}.json")["version"] == "local-edit"


@pytest.mark.parametrize("authorized,needs_sponsor,expected", [(True, False, "PASS"), (False, True, "FAIL"), (None, None, "FAIL")])
def test_sponsorship_is_candidate_specific(authorized, needs_sponsor, expected):
    profile = blank_profile()
    profile["candidate"]["identity"]["current_country"] = "CA"
    profile["candidate"]["ats_screening_assertions"]["work_authorization_by_country"] = {"CA": {"authorized": authorized, "requires_sponsorship": needs_sponsor}}
    result = api.evaluate_eligibility("Engineer", "No sponsorship; existing work rights required.", "CA", {}, True,
        profile=profile, precomputed_verdicts={"family": "SOFTWARE_ENGINEERING", "seniority": "SENIOR", "blocks": {"visa": True, "work": True}})
    assert result["overall"] == expected


def test_residence_and_seniority_change_gates():
    profile = blank_profile()
    profile["candidate"]["identity"]["current_country"] = "CA"
    profile["candidate"]["employment"]["target_levels"] = ["SDE_II"]
    profile["candidate"]["ats_screening_assertions"]["requires_visa_sponsorship"] = True
    verdicts = {"family": "SOFTWARE_ENGINEERING", "seniority": "SENIOR", "blocks": {"location": True}}
    result = api.evaluate_eligibility("Engineer", "Local applicants only", "CA", {}, True, profile=profile, precomputed_verdicts=verdicts)
    assert result["candidate_location"] == "PASS"
    assert result["seniority"] == "FAIL"
    profile["candidate"]["identity"]["current_country"] = "DE"
    result = api.evaluate_eligibility("Engineer", "Local applicants only", "CA", {}, True, profile=profile, precomputed_verdicts=verdicts)
    assert result["candidate_location"] == "FAIL"


def test_manual_import_tracking_followups_without_ai(tmp_path, monkeypatch):
    root = initialize_workspace(tmp_path / "pipeline")
    repository = JobRepository(root, api)
    service = ManualJobImportService(repository, api, None)
    request = ManualJobImportRequest(country_code="CA", csv_text="company,title,apply_url,description\nFictional Example,Engineer,https://example.com/jobs/1,Build software\n")
    service.import_jobs(request)
    assert service.preview(request)["duplicate_count"] == 1
    record = next(iter(repository.registry()["records"].values()))
    assert record["posting_status"] == "UNVERIFIED"
    assert not record["application_eligible"]
    monkeypatch.setattr(main, "PIPELINE_ROOT", root)
    monkeypatch.setattr(main, "job_repository", repository)
    monkeypatch.setattr(main, "_refresh_application_funnel_report", lambda: None)
    result = main.update_job_status(record["job_id"], UpdateStatusRequest(application_status="SHORTLISTED"), country="CA")
    assert result
    main.update_application_tracking(record["job_id"], UpdateApplicationTrackingRequest(next_action="Review role", next_action_due_at="2026-12-01"), country="CA")
    assert repository.checkpoints()["applications"][record["job_id"]]["next_action"] == "Review role"
    draft = main.generate_outreach(GenerateOutreachRequest(job_id=record["job_id"]), country="CA")
    assert "Not provided" in draft["screening_answers"]["notice_period"]
    assert "submitted my application" not in draft["outreach_message"]


def test_demo_seed_is_unverified_idempotent_and_separate(tmp_path):
    real = initialize_workspace(tmp_path / "real/pipeline")
    demo = initialize_workspace(tmp_path / "demo/pipeline")
    before = (real / "config/candidate_profile.json").read_bytes()
    seed_demo(demo)
    registry = api.read_json(demo / "jobs/registry/jobs.json")
    assert len(registry["records"]) == 5
    assert all(not x["application_eligible"] and x["posting_status"] == "UNVERIFIED" for x in registry["records"].values())
    state_before = (demo / "applications/application_checkpoints.json").read_bytes()
    seed_demo(demo)
    assert (demo / "applications/application_checkpoints.json").read_bytes() == state_before
    assert (real / "config/candidate_profile.json").read_bytes() == before
    assert not (real / "jobs/registry/jobs.json").exists()


def test_demo_blocks_external_actions_and_untrusted_origins(monkeypatch):
    monkeypatch.setattr(main, "is_demo", lambda: True)
    client = TestClient(main.app)
    for path in ("/api/run", "/api/outreach/generate", "/api/applications/autofill-v2/start", "/api/jobs/link/preview", "/api/extension/preparations"):
        assert client.post(path, json={}).status_code == 403
    assert client.get("/api/configuration", headers={"Origin": "https://untrusted.example"}).status_code == 403
    assert client.get("http://untrusted.example/api/health").status_code == 403


def test_unknown_screening_facts_are_not_resolved_to_no():
    from candidate_config import load_work_preferences
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as directory:
        prefs = load_work_preferences(Path(directory), blank_profile())
    assert prefs["ats_screening_defaults"]["requires_visa_sponsorship"] is None
    assert prefs["locations"]["notice_period_days"] is None


def test_import_review_permits_drafting_without_upgrading_evidence():
    from backend.services.preparation_eligibility import preparation_block
    job = {"exact_apply_url": "https://example.com/jobs/1", "source": {"manual_import": True},
           "posting_status": "UNVERIFIED", "application_eligible": False}
    assert preparation_block(job)[0] == "posting_unverified"
    reviewed = {**job, "_preparation_reviewed": True}
    assert preparation_block(reviewed) is None
    assert reviewed["application_eligible"] is False
    assert preparation_block({**reviewed, "fictional_demo": True})[0] == "fictional_demo"


def test_authorized_candidate_can_qualify_without_sponsorship(tmp_path):
    from pipeline.scripts.validate_job_records import validate_records
    root = initialize_workspace(tmp_path / "pipeline")
    policy = api.read_json(root / "config/search_policy.json")
    profile = blank_profile()
    profile["candidate"]["identity"]["current_country"] = "CA"
    profile["candidate"]["ats_screening_assertions"]["work_authorization_by_country"] = {
        "CA": {"authorized": True, "requires_sponsorship": False}}
    with patch.object(api, "assess_sponsorship", return_value={"status": "NO_SPONSORSHIP", "unresolved_questions": []}):
        record = api.make_record(company="Fictional Test", legal_employer_name=None, requisition_id="123",
            title="Engineer", country_code="CA", location="Toronto", apply_url="https://example.com/jobs/123",
            description="Build software. No sponsorship; must have existing work rights.", profile=profile,
            policy=policy, visa_rules={}, is_sponsor_capable=False, sponsor_source=None, source_name="test",
            precomputed_verdicts={"family": "SOFTWARE_ENGINEERING", "seniority": "SENIOR", "fit": (28, "Fixture skill evidence"),
                                  "blocks": {"visa": True, "work": True}})
    assert record["application_eligible"] is True
    assert record["sponsorship"]["status"] == "NO_SPONSORSHIP"
    assert validate_records([record], policy) == []
