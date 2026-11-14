#!/usr/bin/env python3
"""Integration tests for Job Search Mission Control API & Frontend serving."""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from backend import main
from backend.repositories.job_repository import JobRepository
from backend.services.configuration import DEFAULT_APP_SETTINGS
from backend.services.discovery_run_state import DiscoveryRunStateStore
from pipeline.scripts import job_pipeline



client = TestClient(main.app)


@pytest.fixture(autouse=True)
def isolated_pipeline(tmp_path, monkeypatch):
    """API tests must never write to the user's ledger or launch discovery."""
    repository = JobRepository(tmp_path, job_pipeline)
    job = {
        "job_id": "test-job-verification-status-id", "country_code": "UK",
        "company": "Test Company", "title": "Backend Engineer", "level": "SENIOR",
        "location": "London, United Kingdom", "source": {"manual_import": True},
        "exact_apply_url": "https://jobs.example.test/123", "application_eligible": True,
        "posting_status": "OPEN", "link_quality": "EXACT_REQUISITION",
        "eligibility": {"overall": "PASS"}, "sponsorship": {"status": "ROLE_CONFIRMED"},
        "fit": {"score": 90},
    }
    job_pipeline.write_json(repository.registry_path, {"records": {job["job_id"]: job}})
    job_pipeline.write_json(repository.jobs_dir / "uk_jobs_2026-10-10.json", [job])
    job_pipeline.write_json(repository.checkpoints_path, {"applications": {}})
    job_pipeline.write_json(tmp_path / "config" / "candidate_profile.json", {
        "candidate": {"identity": {"full_name": "Test Candidate"}, "verified_claims": []},
    })
    monkeypatch.setattr(main, "PIPELINE_ROOT", tmp_path)
    monkeypatch.setattr(main, "job_repository", repository)
    configuration = MagicMock()
    configuration.load.return_value = {"app_settings": dict(DEFAULT_APP_SETTINGS)}
    configuration.resolve_cli.return_value = "test-cli-not-executed"
    monkeypatch.setattr(main, "configuration_service", configuration)
    monkeypatch.setattr(main, "DISCOVERY_RUN_STATE", DiscoveryRunStateStore(tmp_path))
    monkeypatch.setattr(main, "RUNS", {})
    monkeypatch.setattr(main, "RUN_TASKS", {})
    monkeypatch.setattr(main, "_refresh_application_funnel_report", lambda: None)

    def retain_without_launching(coroutine, **kwargs):
        coroutine.close()
        return MagicMock()

    monkeypatch.setattr(main.asyncio, "create_task", retain_without_launching)


def test_health():
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_stats():
    res = client.get("/api/stats")
    assert res.status_code == 200
    data = res.json()
    assert "total_evaluated" in data
    assert "eligible_count" in data
    assert data["eligible_count"] > 0


def test_jobs_list_and_detail():
    res = client.get("/api/jobs?limit=10")
    assert res.status_code == 200
    data = res.json()
    assert "jobs" in data
    assert len(data["jobs"]) > 0

    first_job = data["jobs"][0]
    job_id = first_job["id"]

    # Test single job detail
    detail_res = client.get(f"/api/jobs/{job_id}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["id"] == job_id
    assert "title" in detail
    assert "company" in detail


def test_outreach_generation():
    # Fetch first job
    jobs_res = client.get("/api/jobs?limit=1")
    job_id = jobs_res.json()["jobs"][0]["id"]

    res = client.post(
        "/api/outreach/generate",
        json={
            "job_id": job_id,
            "channel": "linkedin",
            "recipient_type": "recruiter"
        }
    )
    assert res.status_code == 200
    data = res.json()
    assert "outreach_text" in data
    assert len(data["outreach_text"]) > 0
    assert "screening_answers" in data


def test_frontend_serving():
    # Root index.html
    res = client.get("/")
    assert res.status_code == 200
    assert "<div id=\"root\"></div>" in res.text

    # Check that static asset returns 200
    # Search index.html for bundled asset link
    import re
    match = re.search(r'src="(/assets/[^"]+)"', res.text)
    if match:
        asset_url = match.group(1)
        asset_res = client.get(asset_url)
        assert asset_res.status_code == 200
        assert len(asset_res.content) > 0


def test_job_filtering_and_status_update():
    # Test filtering by min_score
    res = client.get("/api/jobs?min_score=85")
    assert res.status_code == 200
    data = res.json()
    assert all(j.get("fit_score", 0) >= 85 for j in data["jobs"])

    # Test filtering by search query
    res = client.get("/api/jobs?search=Engineer")
    assert res.status_code == 200

    # Test status update on a dedicated test job ID so real candidate data is never corrupted
    test_job_id = "test-job-verification-status-id"
    update_res = client.patch(
        f"/api/jobs/{test_job_id}/status",
        json={"application_status": "SHORTLISTED", "notes": "Automated test shortlisting"}
    )
    assert update_res.status_code == 200
    assert update_res.json()["status"] == "success"

    # Test transitioning it to NOT_APPLIED
    reset_res = client.patch(
        f"/api/jobs/{test_job_id}/status",
        json={"application_status": "NOT_APPLIED", "notes": "Reset after test"}
    )
    assert reset_res.status_code == 200
    assert reset_res.json()["application_status"] == "not_applied"


def test_skill_runner():
    # Test launching skill in dry_run
    res = client.post(
        "/api/skills/run",
        json={
            "skill": "discover_uk_jobs",
            "max_per_source": 1,
            "dry_run": True
        }
    )
    assert res.status_code == 200
    data = res.json()
    assert "run_id" in data
    assert data["status"] == "RUNNING"
    run_id = data["run_id"]

    # Test listing runs
    runs_res = client.get("/api/skills/runs")
    assert runs_res.status_code == 200
    runs = runs_res.json()
    assert any(r["run_id"] == run_id for r in runs)


def test_countries_and_shortlist_view():
    # Test countries endpoint
    res = client.get("/api/countries")
    assert res.status_code == 200
    data = res.json()
    assert "countries" in data
    assert len(data["countries"]) >= 4
    uk_info = next((c for c in data["countries"] if c["code"] == "UK"), None)
    assert uk_info is not None
    assert uk_info["total_jobs"] > 0
    assert len(uk_info["weeks"]) > 0

    # Test master shortlist view
    shortlist_res = client.get("/api/jobs?is_shortlist_view=true")
    assert shortlist_res.status_code == 200
    shortlist_data = shortlist_res.json()
    assert "jobs" in shortlist_data
    assert "total" in shortlist_data


if __name__ == "__main__":
    raise SystemExit(pytest.main([str(Path(__file__).resolve()), "-q"]))
