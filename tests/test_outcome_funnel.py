"""Outcome funnel cohorts use confirmed submissions and corrected events only."""

from datetime import datetime, timezone

from backend.services.outcome_funnel import build_outcome_funnel


NOW = datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc)
CONFIRMED = "User confirmed submission in Mission Control."


def submission(at, **extra):
    return {
        "status": "SUBMITTED", "at": at, "source": "mission_control_ui",
        "note": CONFIRMED, **extra,
    }


def test_confirmed_application_cohort_counts_later_response_interview_offer():
    apps = {
        "job-1": {
            "job_id": "job-1", "country_code": "UK", "resume_variant": "Platform v2",
            "status_history": [
                submission("2026-10-01T09:00:00Z"),
                {"event_type": "recruiter_response", "source": "mission_control_ui", "status": "RECRUITER_RESPONSE", "at": "2026-10-02T10:00:00Z"},
                {"status": "INTERVIEWING", "at": "2026-10-04T10:00:00Z"},
                {"status": "OFFER", "at": "2026-10-08T10:00:00Z"},
            ],
        }
    }
    records = [{"job_id": "job-1", "country_code": "UK", "source": {"name": "Greenhouse"}}]

    result = build_outcome_funnel(apps, records, days=30, country="ALL", now=NOW)

    assert result["summary"]["submitted"] == 1
    assert result["summary"]["response_count"] == 1
    assert result["summary"]["interview_count"] == 1
    assert result["summary"]["offer_count"] == 1
    assert result["summary"]["rates"] == {"response": None, "interview": None, "offer": None}
    assert result["by_source"][0]["source"] == "Greenhouse"
    assert result["by_resume"][0]["resume"] == "Platform v2"


def test_corrections_and_unconfirmed_submissions_do_not_enter_the_cohort():
    apps = {
        "corrected": {"country_code": "UK", "status_history": [
            {**submission("2026-10-01T09:00:00Z"), "superseded_by": "correction-1"},
            {"event_type": "correction", "status": "NOT_APPLIED", "at": "2026-10-02T09:00:00Z", "counts_as_status_event": False},
        ]},
        "unconfirmed": {"country_code": "UK", "status_history": [
            {"status": "SUBMITTED", "at": "2026-10-01T09:00:00Z", "source": "legacy"},
        ]},
        "too-old": {"country_code": "UK", "status_history": [submission("2026-01-01T09:00:00Z")]},
    }

    result = build_outcome_funnel(apps, [], days=30, country="UK", now=NOW)

    assert result["summary"]["submitted"] == 0
    assert result["by_market"] == []


def test_actual_historical_applied_date_controls_the_submission_window():
    apps = {
        "job-1": {
            "country_code": "UK",
            "applied_at": "2026-01-05T09:00:00Z",
            "status_history": [submission("2026-10-01T09:00:00Z")],
        }
    }

    result = build_outcome_funnel(apps, [], days=30, country="UK", now=NOW)

    assert result["summary"]["submitted"] == 0


def test_small_samples_show_counts_not_rates_and_market_filter_is_exact():
    apps = {
        f"uk-{index}": {
            "job_id": f"uk-{index}", "country_code": "UK",
            "status_history": [submission("2026-10-01T09:00:00Z")],
        }
        for index in range(5)
    }
    apps["ca-1"] = {
        "job_id": "ca-1", "country_code": "CA",
        "status_history": [submission("2026-10-01T09:00:00Z")],
    }
    records = [
        {"job_id": f"uk-{index}", "country_code": "UK", "source_name": "Lever"}
        for index in range(5)
    ] + [{"job_id": "ca-1", "country_code": "CA", "source_name": "Greenhouse"}]

    uk = build_outcome_funnel(apps, records, days=30, country="UK", now=NOW)
    all_markets = build_outcome_funnel(apps, records, days=30, country="ALL", now=NOW)

    assert uk["summary"]["submitted"] == 5
    assert uk["summary"]["counts_only"] is False
    assert uk["by_source"][0]["source"] == "Lever"
    assert all_markets["summary"]["submitted"] == 6
    assert all_markets["by_market"][0]["market"] == "CA"
