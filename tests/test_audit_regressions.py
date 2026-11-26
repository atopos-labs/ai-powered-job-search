from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.repositories.job_repository import JobRepository
from backend.schemas import CapturedJobImportRequest, ManualJobLinkImportRequest, GenerateOutreachRequest
from backend.services.application_autofill import ApplicationAutofillError, ApplicationAutofillService
from backend.services.manual_job_import import ManualJobImportService
from pipeline.scripts import job_pipeline


def test_captured_duplicate_keeps_existing_submission_history(tmp_path, repository):
    service = ManualJobImportService(repository, job_pipeline, MagicMock())
    linked = service.import_link(ManualJobLinkImportRequest(
        country_code="UK", apply_url="https://example.com/roles/123", company="Acme",
        title="Backend Engineer", description="Build reliable APIs", already_applied=True,
    ))
    before = repository.checkpoints()
    captured = service.import_captured_text(CapturedJobImportRequest(
        country_code="UK", company="Acme", title="Backend Engineer", description="Build reliable APIs",
    ))
    assert captured["duplicate"] is True
    assert captured["job_id"] == linked["job_id"]
    assert captured["application_status"] == "submitted"
    assert repository.checkpoints() == before
    assert len(repository.registry()["records"]) == 1


def test_distinct_requisitions_with_same_title_are_not_merged(tmp_path):
    service = ManualJobImportService(JobRepository(tmp_path, job_pipeline), job_pipeline, MagicMock())
    requests = [CapturedJobImportRequest(country_code="UK", company="Acme", title="Engineer",
                description="Build APIs", requisition_id=identity) for identity in ("123", "456")]
    results = [service.import_captured_text(request) for request in requests]
    assert all(not result["duplicate"] for result in results)
    assert results[0]["job_id"] != results[1]["job_id"]


def test_today_queue_allows_unsaved_closed_roles_but_requires_a_secure_exact_url(monkeypatch):
    records = {identity: {"job_id": identity, "country_code": "UK", "exact_apply_url": "https://example.com/job",
                        "application_eligible": True, "posting_status": "OPEN", "link_quality": "EXACT_REQUISITION",
                        "eligibility": {"overall": "PASS"}, "sponsorship": {"status": "ROLE_CONFIRMED"}}
               for identity in ("new", "closed", "no-url", "saved")}
    records["closed"]["posting_status"] = "CLOSED"
    records["no-url"]["exact_apply_url"] = ""
    ledger = {identity: {"status": "SHORTLISTED"} for identity in ("closed", "no-url", "saved")}
    monkeypatch.setattr(main.job_repository, "registry", lambda: {"records": records})
    monkeypatch.setattr(main.job_repository, "checkpoints", lambda: {"applications": ledger})
    result = main.get_today_workspace()
    assert result["summary"]["ready_to_prepare_count"] == 3
    assert {item["job_id"] for item in result["ready_to_prepare"]["items"]} == {"new", "closed", "saved"}


def test_preparation_close_blocks_live_process_and_releases_completed_review(tmp_path):
    service = ApplicationAutofillService(tmp_path, MagicMock())
    session_id = service.preparation_state.start(
        job_id="role", company="Acme", title="Engineer", country_code="UK", apply_url="https://example.com/job",
        engine="codex", model="test", resume_filename=None, resume_sha256=None, resume_attachment_confirmed=False,
    )
    service.preparation_state.update(session_id, "REVIEW_REQUIRED")
    process = MagicMock()
    process.poll.return_value = None
    service._autofill_processes["role"] = process
    with pytest.raises(ApplicationAutofillError) as error:
        service.close_preparation_session(session_id)
    assert error.value.status_code == 409
    assert service.preparation_state.get(session_id)["state"] == "REVIEW_REQUIRED"
    process.poll.return_value = 0
    assert service.close_preparation_session(session_id)["state"] == "CLOSED"
    assert "role" not in service._autofill_processes


@pytest.mark.parametrize("ledger", [[], {"applications": []}, {"applications": {"role": {"status": "SHORTLISTED", "status_history": "corrupt"}}}])
def test_draft_checkpoint_preserves_invalid_ledger(tmp_path, ledger):
    path = tmp_path / "applications" / "application_checkpoints.json"
    job_pipeline.write_json(path, ledger)
    before = path.read_bytes()
    service = ApplicationAutofillService(tmp_path, MagicMock())
    with pytest.raises(ApplicationAutofillError) as error:
        service._record_drafted_checkpoint({"job_id": "role"})
    assert error.value.status_code == 503
    assert path.read_bytes() == before


@pytest.mark.parametrize("stage", ["SUBMITTED", "INTERVIEWING", "REJECTED", "WITHDRAWN", "ARCHIVED"])
def test_preparation_does_not_overwrite_stage_changed_during_run(tmp_path, stage):
    path = tmp_path / "applications" / "application_checkpoints.json"
    job_pipeline.write_json(path, {"applications": {"role": {"status": stage, "status_history": [{"status": stage}]}}})
    before = path.read_bytes()
    service = ApplicationAutofillService(tmp_path, MagicMock())
    with pytest.raises(ApplicationAutofillError) as error:
        service._record_drafted_checkpoint({"job_id": "role"})
    assert error.value.status_code == 409
    assert path.read_bytes() == before


def test_draft_checkpoint_retains_saved_history(tmp_path):
    path = tmp_path / "applications" / "application_checkpoints.json"
    saved = {"event_id": "save", "status": "SHORTLISTED", "at": "2026-10-09T00:00:00Z"}
    job_pipeline.write_json(path, {"applications": {"role": {"status": "SHORTLISTED", "status_history": [saved]}}})
    service = ApplicationAutofillService(tmp_path, MagicMock())
    service._record_drafted_checkpoint({"job_id": "role"})
    entry = job_pipeline.read_json(path)["applications"]["role"]
    assert entry["status"] == "DRAFTED"
    assert entry["status_history"][0] == saved
    assert entry["status_history"][1]["status"] == "DRAFTED"


def test_saved_search_diff_uses_saved_filters_across_full_registry(tmp_path, monkeypatch, repository, job_factory):
    from backend.services.saved_search_presets import SavedSearchPresetsService
    from backend.services.search_diff import SearchDiffService
    records = {
        key: job_factory(key, "Acme", title, country_code="UK", fit={"score": score}, posting_status="OPEN")
        for key, title, score in [("match", "Backend Engineer", 80), ("wrong-title", "Designer", 80), ("low-score", "Backend Engineer", 20)]
    }
    job_pipeline.write_json(repository.registry_path, {"records": records})
    job_pipeline.write_json(repository.checkpoints_path, {"applications": {"match": {"status": "SHORTLISTED"}}})
    presets = SavedSearchPresetsService(tmp_path)
    preset = presets.save_preset({"label": "Backend 75+", "filters": {"country": "UK", "search": "Backend", "minimum_score": 75, "status": "shortlisted"}})
    monkeypatch.setattr(main, "job_repository", repository)
    monkeypatch.setattr(main, "saved_search_presets_service", presets)
    service = SearchDiffService(tmp_path, repository, main._search_diff_roles)
    result = service.compute_diff(preset["id"], country="UK")
    assert [role["job_id"] for role in result["new_roles"]] == ["match"]
    service.mark_reviewed(preset["id"], country="UK")
    assert service.compute_diff(preset["id"], country="UK")["unchanged_count"] == 1
    assert service.compute_diff("DEFAULT", country="UK")["new_count"] == 3


def test_score_filter_treats_unassessed_as_missing(tmp_path, monkeypatch, repository):
    job_pipeline.write_json(repository.registry_path, {"records": {"role": {"job_id": "role", "fit": {"score": None}, "sponsorship": None}}})
    monkeypatch.setattr(main, "job_repository", repository)
    result = main.list_jobs(country="ALL", status="ALL", min_score=20, sort_by="best_fit", date_type=None)
    assert result["total"] == 0


@pytest.mark.parametrize("change,code", [
    ({"exact_apply_url": "http://example.com/job"}, "invalid_apply_url"),
])
def test_preparation_requires_secure_exact_url_only(tmp_path, monkeypatch, change, code):
    record = {"job_id": "role", "country_code": "UK", "exact_apply_url": "https://example.com/job", "application_eligible": True,
              "posting_status": "OPEN", "link_quality": "EXACT_REQUISITION", "eligibility": {"overall": "PASS"}, "sponsorship": {"status": "ROLE_CONFIRMED"}, **change}
    monkeypatch.setattr(main.job_repository, "registry", lambda: {"records": {"role": record}})
    monkeypatch.setattr(main.job_repository, "checkpoints", lambda: {"applications": {"role": {"status": "SHORTLISTED"}}})
    assert main.get_today_workspace()["summary"]["ready_to_prepare_count"] == 0
    assert main._job_view_fields(record)["preparation_block_reason"]
    service = ApplicationAutofillService(tmp_path, MagicMock())
    with pytest.raises(ApplicationAutofillError) as error:
        service._validate_target(record)
    assert error.value.code == code


def test_constructing_service_does_not_interrupt_another_live_session(tmp_path):
    first = ApplicationAutofillService(tmp_path, MagicMock())
    session_id = first.preparation_state.start(
        job_id="role", company="Acme", title="Engineer", country_code="UK", apply_url="https://example.com/job",
        engine="codex", model="test", resume_filename=None, resume_sha256=None, resume_attachment_confirmed=False,
    )
    second = ApplicationAutofillService(tmp_path, MagicMock())
    assert second.preparation_state.get(session_id)["state"] == "STARTING"
    assert second.preparation_state.recover_interrupted() == 1
    assert second.preparation_state.get(session_id)["state"] == "INTERRUPTED"


@pytest.mark.parametrize("submitted", [False, True])
def test_outreach_uses_verified_facts_and_confirmed_submission(tmp_path, monkeypatch, submitted, repository):
    history = [{"status": "SUBMITTED", "source": "mission_control_ui", "note": "User confirmed submission in Mission Control"}] if submitted else []
    job_pipeline.write_json(repository.checkpoints_path, {"applications": {"role": {"status": "SHORTLISTED", "status_history": history}}})
    monkeypatch.setattr(main, "job_repository", repository)
    monkeypatch.setattr(main, "get_job", lambda *args: {"company": "Acme", "title": "Engineer", "country_code": "UK", "fit": None})
    monkeypatch.setattr(main, "get_candidate_profile", lambda: {"candidate": {"identity": {"full_name": "Test"}, "verified_claims": []}})
    result = main.generate_outreach(GenerateOutreachRequest(job_id="role", channel="linkedin"))
    text = result["outreach_text"]
    assert ("I submitted my application" in text) is submitted
    assert "Uber" not in text and "Amazon" not in text and "8.5" not in text
    assert "Not provided" in result["screening_answers"]["total_yoe"]
    assert result["draft_saved"] is True
    assert len(repository.checkpoints()["applications"]["role"]["outreach_drafts"]) == 1


def test_outreach_preserves_corrupt_history(tmp_path, monkeypatch, repository):
    job_pipeline.write_json(repository.checkpoints_path, {"applications": {"role": {"status_history": "invalid"}}})
    before = repository.checkpoints_path.read_bytes()
    monkeypatch.setattr(main, "job_repository", repository)
    monkeypatch.setattr(main, "get_job", lambda *args: {"company": "Acme"})
    monkeypatch.setattr(main, "get_candidate_profile", lambda: {"candidate": {}})
    from backend.repositories.job_repository import RepositoryStateError
    with pytest.raises(RepositoryStateError):
        main.generate_outreach(GenerateOutreachRequest(job_id="role"))
    assert repository.checkpoints_path.read_bytes() == before


def test_system_presets_use_truthful_date_and_verification_filters(tmp_path, monkeypatch):
    from backend.services.saved_search_presets import SavedSearchPresetsService
    from datetime import datetime, timezone
    presets = {p["id"]: p for p in SavedSearchPresetsService(tmp_path).list_presets()}
    today = datetime.now(timezone.utc).date()
    assert presets["applied_recent"]["filters"]["date_from"] == today.replace(day=1).isoformat()
    assert presets["applied_recent"]["filters"]["date_to"] == today.isoformat()
    verified = {"job_id": "verified", "country_code": "UK", "application_eligible": True, "posting_status": "OPEN", "link_quality": "EXACT_REQUISITION", "exact_apply_url": "https://example.com/job", "eligibility": {"overall": "PASS"}, "sponsorship": {"status": "ROLE_CONFIRMED"}}
    # Opening a secure form does not establish that the role was verified.
    records = {"verified": verified, "unverified": {
        "job_id": "unverified", "country_code": "UK", "application_eligible": False,
        "exact_apply_url": "https://example.com/unverified-job",
    }, "applied": {"job_id": "applied"}}
    monkeypatch.setattr(main.job_repository, "latest_records", lambda *args, **kwargs: list(records.values()))
    monkeypatch.setattr(main.job_repository, "checkpoints", lambda: {"applications": {"applied": {"status": "SUBMITTED"}}})
    result = main.list_jobs(country="ALL", status="ALL", application_status="needs_verification", is_shortlist_view=True, sort_by="best_fit", date_type=None)
    assert [job["id"] for job in result["jobs"]] == ["unverified"]
