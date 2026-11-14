"""Unit tests for SearchDiffService and /api/search/diff endpoints (Step 61 / N02)."""

import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services.search_diff import SearchDiffService


@pytest.fixture
def diff_service(tmp_path: Path):
    return SearchDiffService(tmp_path)


def test_first_run_all_roles_are_new(diff_service: SearchDiffService):
    roles = [
        {"job_id": "role-1", "company": "Alpha", "title": "Backend Eng", "location": "London", "sponsorship_status": "OFFERED"},
        {"job_id": "role-2", "company": "Beta", "title": "Platform Eng", "location": "Remote", "sponsorship_status": "UNKNOWN"},
    ]
    res = diff_service.compute_diff("search-1", roles)
    assert res["new_count"] == 2
    assert res["updated_count"] == 0
    assert res["unchanged_count"] == 0
    assert len(res["new_roles"]) == 2


def test_mark_reviewed_advances_cursor_and_unchanged_roles_never_new(diff_service: SearchDiffService):
    roles_initial = [
        {"job_id": "role-1", "company": "Alpha", "title": "Backend Eng", "location": "London", "sponsorship_status": "OFFERED"},
        {"job_id": "role-2", "company": "Beta", "title": "Platform Eng", "location": "Remote", "sponsorship_status": "UNKNOWN"},
    ]
    diff_service.mark_reviewed("search-1", roles_initial)

    # Next search with identical roles (e.g. re-audit of unchanged roles)
    diff = diff_service.compute_diff("search-1", roles_initial)
    assert diff["new_count"] == 0
    assert diff["updated_count"] == 0
    assert diff["unchanged_count"] == 2
    assert len(diff["new_roles"]) == 0
    assert len(diff["updated_roles"]) == 0


def test_genuine_new_roles_appear_under_new(diff_service: SearchDiffService):
    roles_initial = [
        {"job_id": "role-1", "company": "Alpha", "title": "Backend Eng", "location": "London", "sponsorship_status": "OFFERED"},
    ]
    diff_service.mark_reviewed("search-1", roles_initial)

    roles_updated = [
        {"job_id": "role-1", "company": "Alpha", "title": "Backend Eng", "location": "London", "sponsorship_status": "OFFERED"},
        {"job_id": "role-2", "company": "Gamma", "title": "Staff Eng", "location": "Remote", "sponsorship_status": "OFFERED"},
    ]
    diff = diff_service.compute_diff("search-1", roles_updated)
    assert diff["new_count"] == 1
    assert diff["updated_count"] == 0
    assert diff["unchanged_count"] == 1
    assert diff["new_roles"][0]["job_id"] == "role-2"


def test_changed_location_or_sponsorship_labeled_updated(diff_service: SearchDiffService):
    roles_initial = [
        {"job_id": "role-1", "company": "Alpha", "title": "Backend Eng", "location": "London", "sponsorship_status": "UNKNOWN", "posting_status": "OPEN"},
    ]
    diff_service.mark_reviewed("search-1", roles_initial)

    # Location and sponsorship change
    roles_modified = [
        {"job_id": "role-1", "company": "Alpha", "title": "Backend Eng", "location": "Manchester", "sponsorship_status": "CONFIRMED", "posting_status": "OPEN"},
    ]
    diff = diff_service.compute_diff("search-1", roles_modified)
    assert diff["new_count"] == 0
    assert diff["updated_count"] == 1
    assert diff["unchanged_count"] == 0
    updated_role = diff["updated_roles"][0]
    assert updated_role["job_id"] == "role-1"
    changed_fields = {cf["field"] for cf in updated_role["changed_fields"]}
    assert "location" in changed_fields
    assert "sponsorship_status" in changed_fields


def test_review_cursors_are_per_saved_search(diff_service: SearchDiffService):
    roles_search_a = [
        {"job_id": "role-1", "company": "Alpha", "title": "Backend Eng", "location": "London"},
    ]
    roles_search_b = [
        {"job_id": "role-2", "company": "Beta", "title": "Frontend Eng", "location": "Remote"},
    ]

    # Review search-a only
    diff_service.mark_reviewed("preset-a", roles_search_a)

    diff_a = diff_service.compute_diff("preset-a", roles_search_a)
    assert diff_a["new_count"] == 0
    assert diff_a["unchanged_count"] == 1

    diff_b = diff_service.compute_diff("preset-b", roles_search_b)
    # Search-b has never been reviewed, so its roles are new
    assert diff_b["new_count"] == 1
    assert diff_b["unchanged_count"] == 0


def test_api_search_diff_endpoints(monkeypatch, tmp_path: Path):
    test_service = SearchDiffService(tmp_path)
    from backend import main
    monkeypatch.setattr(main, "search_diff_service", test_service)

    client = TestClient(app)

    # GET /api/search/diff
    resp = client.get("/api/search/diff?search_key=test-preset&country=UK")
    assert resp.status_code == 200
    data = resp.json()
    assert "new_count" in data
    assert "updated_count" in data
    assert data["search_key"] == "test-preset"

    # POST /api/search/diff/mark-reviewed
    post_resp = client.post("/api/search/diff/mark-reviewed", json={"search_key": "test-preset", "country": "UK"})
    assert post_resp.status_code == 200
    post_data = post_resp.json()
    assert post_data["status"] == "success"
    assert post_data["search_key"] == "test-preset"

    # Re-running diff now shows 0 new roles
    recheck = client.get("/api/search/diff?search_key=test-preset&country=UK")
    assert recheck.status_code == 200
    assert recheck.json()["new_count"] == 0
