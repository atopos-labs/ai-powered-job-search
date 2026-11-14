"""Pipeline filters, counts and writes share one disposable registry."""

import pytest
from fastapi.testclient import TestClient

from backend import main
from test_support import PipelineWorkspace


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    workspace = PipelineWorkspace(tmp_path / "pipeline")
    definitions = [
        ("new", "NOT_APPLIED", "ACTIVE"), ("saved", "SHORTLISTED", "ACTIVE"),
        ("draft", "DRAFTED", "ACTIVE"), ("legacy-applied", "APPLIED", "ACTIVE"),
        ("applied", "SUBMITTED", "ACTIVE"), ("rejected", "REJECTED", "ACTIVE"),
        ("expired-new", "NOT_APPLIED", "EXPIRED"), ("expired-applied", "SUBMITTED", "EXPIRED"),
        ("invalid", "SHORTLISTED", "INVALID"), ("foreign", "SUBMITTED", "ACTIVE"),
    ]
    records, applications = {}, {}
    for job_id, status, validity in definitions:
        records[job_id] = {
            "job_id": job_id, "canonical_key": job_id, "country_code": "DE" if job_id == "foreign" else "UK",
            "company": "Orbit" if job_id == "saved" else "Keystone", "title": "Backend Engineer",
            "level": "STAFF" if job_id == "saved" else "SENIOR", "fit": {"score": 95 if job_id == "saved" else 80},
            "source": {"manual_import": True}, "posting_status": "OPEN",
            "exact_apply_url": f"https://example.test/{job_id}",
        }
        applications[job_id] = {"status": status, "role_disposition": validity, "saved_at": "2026-10-01T00:00:00Z"}
        if status in {"APPLIED", "SUBMITTED"}:
            applications[job_id]["applied_at"] = "2026-10-05T00:00:00Z"
    workspace.seed(records, applications)
    monkeypatch.setattr(main, "PIPELINE_ROOT", workspace.root)
    monkeypatch.setattr(main, "job_repository", workspace.repository)
    monkeypatch.setattr(main, "_refresh_application_funnel_report", lambda: None)
    client = TestClient(main.app)

    def listing(**filters):
        response = client.get("/api/jobs", params={"country": "UK", "status": "ALL", "is_shortlist_view": True,
                                                     "application_status": "ALL", **filters})
        assert response.status_code == 200, response.text
        return response.json()
    return client, listing


@pytest.mark.parametrize("validity,total,new,applied", [("ACTIVE", 6, 1, 2), ("EXPIRED", 2, 1, 1), ("INVALID", 1, 0, 0), ("ALL", 9, 2, 3)])
def test_stage_totals_match_validity_and_keep_new_and_closed_roles(pipeline, validity, total, new, applied):
    _, listing = pipeline
    result = listing(role_disposition=validity, limit=1)
    assert result["total"] == result["stage_counts"]["ALL"] == total
    assert result["stage_counts"]["not_applied"] == new
    assert result["stage_counts"]["applied"] == applied
    subset = listing(role_disposition=validity, application_status="applied")
    assert subset["total"] == applied
    assert subset["stage_counts"] == result["stage_counts"]
    closed = listing(role_disposition=validity, application_status="CLOSED")
    assert all(job["application_status"] in {"archived", "rejected", "withdrawn"} for job in closed["jobs"])
    assert closed["total"] == result["stage_counts"]["rejected"]


@pytest.mark.parametrize("filters", [{"level": "STAFF"}, {"min_score": 90}, {"search": "Orbit"}, {"company": "orbit"}])
def test_counts_respect_other_filters_even_when_selected_stage_is_empty(pipeline, filters):
    _, listing = pipeline
    result = listing(application_status="applied", **filters)
    assert result["total"] == 0
    assert result["stage_counts"]["ALL"] == result["stage_counts"]["shortlisted"] == 1
    assert result["stage_counts"]["applied"] == 0


def test_applied_date_filter_scopes_counts_before_stage_and_pagination(pipeline):
    _, listing = pipeline
    result = listing(date_type="applied", date_from="2026-10-01", date_to="2026-10-31", limit=1)
    assert result["total"] == result["stage_counts"]["ALL"] == result["stage_counts"]["applied"] == 2
    assert len(result["jobs"]) == 1


def test_applied_expired_restored_and_closed_writes_update_membership_and_counts(pipeline):
    client, listing = pipeline
    url = "/api/jobs/new/status?country=UK"
    assert client.patch(url, json={"application_status": "applied"}).status_code == 400
    assert listing(application_status="not_applied")["total"] == 1
    assert client.patch(url, json={"application_status": "applied", "confirmed_submission": True}).status_code == 200
    assert listing(application_status="applied")["total"] == 3
    assert client.patch("/api/jobs/new/disposition", json={"role_disposition": "EXPIRED"}).status_code == 200
    expired = listing(role_disposition="EXPIRED", application_status="applied")
    assert expired["total"] == expired["stage_counts"]["applied"] == 2
    assert listing(application_status="applied")["total"] == 2
    assert client.patch("/api/jobs/new/disposition", json={"role_disposition": "ACTIVE"}).status_code == 200
    assert listing(application_status="applied")["total"] == 3
    assert client.patch(url, json={"application_status": "archived"}).status_code == 200
    assert listing(application_status="CLOSED")["total"] == 2
