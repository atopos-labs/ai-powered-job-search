"""Explicit recruiter response tracking does not mutate application stage."""

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import app


class FakeJobRepository:
    def __init__(self, path: Path):
        self.checkpoints_path = path
        self.state = {"applications": {
            "job-1": {
                "job_id": "job-1", "country_code": "UK", "status": "SUBMITTED",
                "resume_variant": "Platform v2",
                "status_history": [{
                    "event_id": "submit-1", "status": "SUBMITTED",
                    "at": datetime.now(timezone.utc).isoformat(),
                    "source": "mission_control_ui",
                    "note": "User confirmed submission in Mission Control.",
                }],
            },
        }}

    def checkpoints(self):
        return deepcopy(self.state)

    def latest_records(self, country="ALL"):
        return [{"job_id": "job-1", "country_code": "UK", "source": {"name": "Greenhouse"}}]


def test_record_and_correct_response_keeps_application_stage_unchanged(monkeypatch, tmp_path):
    from backend import main

    repository = FakeJobRepository(tmp_path / "checkpoints.json")
    monkeypatch.setattr(main, "job_repository", repository)
    monkeypatch.setattr(main, "PIPELINE_ROOT", tmp_path / "pipeline")
    monkeypatch.setattr(main, "_refresh_application_funnel_report", lambda: None)

    def persist(_root, updates):
        repository.state = deepcopy(updates[repository.checkpoints_path])

    monkeypatch.setattr(main, "commit_json_transaction_locked", persist)
    client = TestClient(app)

    rejected = client.post("/api/applications/job-1/responses", json={"confirmed_response": False})
    assert rejected.status_code == 400

    recorded = client.post("/api/applications/job-1/responses", json={"confirmed_response": True, "note": "Recruiter asked to schedule a call"})
    assert recorded.status_code == 200
    payload = recorded.json()
    assert payload["status"] == "SUBMITTED"
    assert payload["recorded_response"]["event_type"] == "recruiter_response"
    assert payload["funnel_metrics"]["recruiter_responses"] == 1

    event_id = payload["recorded_response"]["event_id"]
    corrected = client.patch(
        f"/api/applications/job-1/responses/{event_id}/correction",
        json={"reason": "This was an automated rejection notice, not a recruiter response."},
    )
    assert corrected.status_code == 200
    assert corrected.json()["status"] == "SUBMITTED"
    assert corrected.json()["funnel_metrics"]["recruiter_responses"] == 0
    response_event = next(event for event in corrected.json()["status_history"] if event.get("event_id") == event_id)
    assert corrected.json()["corrected_response_event_id"] == event_id
    assert response_event["superseded_by"] == corrected.json()["correction_event_id"]


def test_outcome_endpoint_groups_confirmed_submission_by_market_source_and_resume(monkeypatch, tmp_path):
    from backend import main

    repository = FakeJobRepository(tmp_path / "checkpoints.json")
    monkeypatch.setattr(main, "job_repository", repository)
    monkeypatch.setattr(main, "PIPELINE_ROOT", tmp_path / "pipeline")
    client = TestClient(app)

    response = client.get("/api/application-outcomes?country=UK&days=3650")

    assert response.status_code == 200
    result = response.json()
    assert result["summary"]["submitted"] == 1
    assert result["by_market"][0]["market"] == "UK"
    assert result["by_source"][0]["source"] == "Greenhouse"
    assert result["by_resume"][0]["resume"] == "Platform v2"
