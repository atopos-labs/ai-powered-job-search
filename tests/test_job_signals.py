import csv
import io
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.services.job_signals import SIGNAL_PRIORITY, job_signal
from backend.services.saved_search_presets import SavedSearchPresetsService


def records():
    return [
        {"job_id": "conflict", "country_code": "UK", "company": "Conflict", "sponsorship": {"status": "ROLE_CONFIRMED"}, "hard_disqualifiers": ["EXPLICIT_NO_SPONSORSHIP"], "fit": {"score": 95}},
        {"job_id": "confirmed", "country_code": "UK", "company": "Confirmed", "sponsorship": {"status": "ROLE_CONFIRMED"}, "fit": {"score": 80}},
        {"job_id": "unknown", "country_code": "UK", "company": "Unknown", "fit": {"score": 99}},
        {"job_id": "remote", "country_code": "REMOTE", "company": "Remote", "engagement": {"status": "B2B_CONFIRMED"}, "fit": {"score": 85}},
    ]


@pytest.mark.parametrize("signal", list(SIGNAL_PRIORITY))
def test_signal_classifier_matches_all_supported_filters(signal):
    remote = signal.endswith("CONFIRMED") and signal != "ROLE_CONFIRMED" or signal == "ENGAGEMENT_UNKNOWN"
    record = {"country_code": "REMOTE" if remote else "UK"}
    record["engagement" if remote else "sponsorship"] = {"status": "UNKNOWN" if signal == "ENGAGEMENT_UNKNOWN" else "ROLE_CONFIRMED" if signal == "VISA_CONFLICT" else signal}
    if signal == "VISA_CONFLICT":
        record["eligibility"] = {"hard_disqualifiers": ["EXPLICIT_NO_SPONSORSHIP"]}
    if signal == "SPONSOR_AFFILIATE":
        record["sponsorship"] = {"status": "UNKNOWN", "sponsor_affiliate": {"licence_holder": "Facebook UK"}}
    assert job_signal(record) == signal


def test_meta_sponsor_affiliate_flag_preserves_role_eligibility_and_requires_verified_evidence():
    from job_pipeline import flag_uk_sponsor_affiliate

    record = {
        "country_code": "UK", "company": "Meta", "legal_employer_name": "Meta",
        "exact_apply_url": "https://www.metacareers.com/profile/job_details/123/",
        "application_eligible": False, "sponsorship": {"status": "UNKNOWN", "evidence": []},
    }
    source = "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers"
    lookup = lambda org: org == "Facebook UK"
    assert not flag_uk_sponsor_affiliate(record, lambda _: False, source)
    assert not flag_uk_sponsor_affiliate({**record, "exact_apply_url": "https://example.com/meta"}, lookup, source)
    assert not flag_uk_sponsor_affiliate({**record, "sponsorship": {"status": "NO_SPONSORSHIP"}}, lookup, source)
    blocked = {**record, "hard_disqualifiers": ["EXISTING_WORK_RIGHTS_REQUIRED"]}
    assert not flag_uk_sponsor_affiliate(blocked, lookup, source)
    assert blocked["sponsorship"] == {"status": "UNKNOWN", "evidence": []}
    assert flag_uk_sponsor_affiliate(record, lookup, source)
    assert not flag_uk_sponsor_affiliate(record, lookup, source)
    assert record["sponsorship"]["status"] == "UNKNOWN"
    assert record["application_eligible"] is False
    assert record["sponsorship"]["sponsor_affiliate"]["licence_holder"] == "Facebook UK"
    assert record["sponsorship"]["evidence"][0]["source_url"] == source
    assert job_signal(record) == "SPONSOR_AFFILIATE"


@pytest.mark.parametrize("sort,expected", [
    ("signal_strength", ["remote", "confirmed", "unknown", "conflict"]),
    ("signal_review", ["conflict", "unknown", "remote", "confirmed"]),
])
def test_signal_sort_precedes_pagination_and_export_matches(sort, expected):
    client = TestClient(main.app)
    with patch.object(main.job_repository, "latest_records", return_value=records()), patch.object(main.job_repository, "checkpoints", return_value={"applications": {}}):
        query = {"country": "ALL", "is_shortlist_view": True, "application_status": "not_applied", "status": "ALL", "sort_by": sort}
        response = client.get("/api/jobs", params={**query, "limit": 2, "offset": 1})
        assert response.status_code == 200
        assert response.json()["total"] == 4
        assert [r["job_id"] for r in response.json()["jobs"]] == expected[1:3]
        exported = client.get("/api/jobs/export", params=query)
        assert exported.status_code == 200
        assert [r["job_id"] for r in csv.DictReader(io.StringIO(exported.text))] == expected


@pytest.mark.parametrize("signal,expected", [("VISA_CONFLICT", "conflict"), ("ROLE_CONFIRMED", "confirmed"), ("UNKNOWN", "unknown"), ("B2B_CONFIRMED", "remote")])
def test_signal_filter_matches_badge_and_export(signal, expected):
    client = TestClient(main.app)
    with patch.object(main.job_repository, "latest_records", return_value=records()), patch.object(main.job_repository, "checkpoints", return_value={"applications": {}}):
        query = {"country": "ALL", "is_shortlist_view": True, "application_status": "not_applied", "status": "ALL", "signal": signal}
        response = client.get("/api/jobs", params=query)
        assert response.status_code == 200
        assert response.json()["total"] == 1
        assert response.json()["jobs"][0]["job_id"] == expected
        assert response.json()["jobs"][0]["signal"] == signal
        exported = client.get("/api/jobs/export", params=query)
        assert [r["job_id"] for r in csv.DictReader(io.StringIO(exported.text))] == [expected]
        assert "signal" not in records()[0]  # Presentation must not mutate stored records.


def test_signal_preset_round_trip_and_invalid_values(tmp_path):
    service = SavedSearchPresetsService(tmp_path)
    preset = service.save_preset({"label": "Visa conflicts", "filters": {"signal": "VISA_CONFLICT", "sort_by": "signal_review"}})
    assert service.get_preset(preset["id"])["filters"]["signal"] == "VISA_CONFLICT"
    assert service.get_preset(preset["id"])["filters"]["sort_by"] == "signal_review"
    with pytest.raises(ValueError):
        service.save_preset({"label": "Bad signal", "filters": {"signal": "invented"}})
    client = TestClient(main.app)
    assert client.get("/api/jobs?signal=invented").status_code == 422
    assert client.get("/api/jobs/export?signal=invented").status_code == 422
