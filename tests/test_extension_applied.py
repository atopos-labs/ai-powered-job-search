"""Recording from the extension uses disposable real storage, without a browser or employer calls."""

import datetime as dt
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.repositories.job_repository import JobRepository
from backend.schemas import ManualJobLinkImportRequest
from backend.services.chrome_extension import ChromeExtensionService
from backend.services.manual_job_import import ManualJobImportService
from pipeline.scripts import job_pipeline

POSTING = "https://job-boards.greenhouse.io/robinhood/jobs/8186166"
CONFIRMATION = POSTING + "/confirmation?gh_src=fixture"
DETAILS = dict(company="Robinhood", title="Staff Software Engineer", description="Build reliable exchange systems.", location="London, UK")


@pytest.fixture
def tracker(tmp_path, monkeypatch):
    repository = JobRepository(tmp_path, job_pipeline)
    fetch = Mock(return_value=(DETAILS['title'], DETAILS['description'], POSTING, None))
    importer = ManualJobImportService(repository, job_pipeline, fetch)
    launch = Mock(side_effect=AssertionError("Recording must not launch an agent"))
    service = ChromeExtensionService(tmp_path, job_pipeline, main.CHROME_EXTENSION_ID, importer, object(), lambda _: {}, launch)
    monkeypatch.setattr(service, "authenticate", lambda token: {"pairing_id": "fixture", "app_origin": "http://localhost:5173"} if token == "fixture" else None)
    monkeypatch.setattr(main, "chrome_extension_service", service)
    monkeypatch.setattr(main, "job_repository", repository)
    monkeypatch.setattr(main, "PIPELINE_ROOT", tmp_path)
    monkeypatch.setattr(main, "_refresh_application_funnel_report", lambda: None)

    def lookup(job_id, country=None):
        return next(r for r in repository.registry()["records"].values() if r["job_id"] == job_id)

    monkeypatch.setattr(main, "get_job", lookup)
    client = TestClient(main.app, base_url="http://127.0.0.1:8050")
    try:
        yield SimpleNamespace(client=client, repository=repository, importer=importer, service=service, fetch=fetch, launch=launch,
                              headers={"X-Mission-Control-Extension-Id": main.CHROME_EXTENSION_ID, "Authorization": "Bearer fixture"})
    finally:
        client.close()
    launch.assert_not_called()


def seed(tracker):
    return tracker.importer.import_link(ManualJobLinkImportRequest(country_code="UK", apply_url=POSTING, **DETAILS))["job_id"]


def save(tracker, **extra):
    return tracker.client.post("/api/extension/applied", headers=tracker.headers,
                               json={"country_code": "UK", "url": CONFIRMATION, "confirmed_submission": True, **extra})


def test_confirmation_updates_saved_role_and_retry_preserves_history_and_dates(tracker):
    job_id = seed(tracker)
    preview = tracker.client.post("/api/extension/applied-preview", headers=tracker.headers, json={"country_code": "CA", "url": CONFIRMATION})
    assert preview.json()["job_id"] == job_id
    assert preview.json()["country_code"] == "UK"
    assert tracker.repository.checkpoints()["applications"][job_id]["status"] == "SHORTLISTED"
    first = save(tracker, country_code="CA")
    assert first.status_code == 200, first.text
    assert first.json()["already_applied"] is False
    state = tracker.repository.checkpoints()
    application = state["applications"][job_id]
    assert application["status"] == "SUBMITTED"
    assert application["next_action_due_at"] == (dt.date.today() + dt.timedelta(days=7)).isoformat()
    assert application["notes"][-1]["text"] == "User marked applied from the Job Search Companion Chrome extension."
    assert state["funnel_metrics"]["submitted"] == 1
    assert next(iter(tracker.repository.registry()["records"].values()))["application_status"] == "APPLIED"
    assert save(tracker).json()["already_applied"] is True
    assert tracker.repository.checkpoints() == state
    tracker.fetch.assert_not_called()


def test_new_role_requires_review_then_imports_and_marks_applied(tracker):
    incomplete = save(tracker)
    assert incomplete.status_code == 400
    assert tracker.repository.registry()["records"] == {}
    preview = tracker.client.post("/api/extension/applied-preview", headers=tracker.headers, json={"country_code": "UK", "url": CONFIRMATION})
    assert preview.status_code == 200
    assert preview.json()["apply_url"] == POSTING
    assert preview.json()["review_required"] is True
    assert tracker.fetch.call_args.args[0]["exact_apply_url"] == POSTING
    result = save(tracker, reviewed_apply_url=POSTING, **DETAILS)
    assert result.status_code == 200, result.text
    assert result.json()["application_status"] == "applied"
    assert len(tracker.repository.registry()["records"]) == 1
    assert "view=jobs" in result.json()["pipeline_url"]
    assert save(tracker).json()["already_applied"] is True
    assert len(tracker.repository.registry()["records"]) == 1


def test_later_stage_is_not_overwritten(tracker):
    job_id = seed(tracker)
    state = tracker.repository.checkpoints()
    state["applications"][job_id]["status"] = "INTERVIEWING"
    job_pipeline.write_json(tracker.repository.checkpoints_path, state)
    assert save(tracker).status_code == 409
    assert tracker.repository.checkpoints() == state


def test_changed_reviewed_link_is_rejected_without_import(tracker):
    result = save(tracker, reviewed_apply_url=POSTING + "99", **DETAILS)
    assert result.status_code == 409
    assert tracker.repository.registry()["records"] == {}


@pytest.mark.parametrize("url", ["https://employer.example/confirmation", "http://127.0.0.1/job", "https://employer.example/success"])
def test_unsupported_confirmation_or_private_url_is_not_saved(tracker, url):
    assert save(tracker, url=url).status_code == 400
    tracker.fetch.assert_not_called()
    assert tracker.repository.registry()["records"] == {}


def test_authentication_and_explicit_confirmation_are_required(tracker):
    seed(tracker)
    state = tracker.repository.checkpoints()
    assert save(tracker, confirmed_submission=False).status_code == 400
    for endpoint in ("applied", "applied-preview"):
        response = tracker.client.post("/api/extension/" + endpoint, headers={"X-Mission-Control-Extension-Id": main.CHROME_EXTENSION_ID},
                                       json={"country_code": "UK", "url": CONFIRMATION, "confirmed_submission": True})
        assert response.status_code == 401
    assert tracker.repository.checkpoints() == state


def test_ambiguous_matches_and_corrupt_registry_fail_without_changing_application(tracker):
    job_id = seed(tracker)
    state = tracker.repository.checkpoints()
    registry = tracker.repository.registry()
    original = next(iter(registry["records"].values()))
    registry["records"]["duplicate"] = {**original, "job_id": job_id + "-duplicate"}
    job_pipeline.write_json(tracker.repository.registry_path, registry)
    assert save(tracker).status_code == 409
    tracker.repository.registry_path.write_text('{"broken":', encoding='utf-8')
    assert save(tracker).status_code == 503
    assert tracker.repository.checkpoints() == state
    tracker.fetch.assert_not_called()
