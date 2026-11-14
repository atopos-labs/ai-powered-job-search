"""Cohort outcome funnel from explicitly confirmed application events."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def is_confirmed_submission_event(event: dict[str, Any]) -> bool:
    if str(event.get("status") or "").upper() not in {"SUBMITTED", "APPLIED"}:
        return False
    if event.get("event_type") == "correction" or event.get("superseded_by"):
        return False
    note = str(event.get("note") or "")
    return (
        event.get("source") == "mission_control_ui"
        and "user confirmed submission in mission control" in note.lower()
    )


def _valid_milestones(history: Any) -> list[tuple[datetime, str]]:
    if not isinstance(history, list):
        return []
    milestones: list[tuple[datetime, str]] = []
    for event in history:
        if not isinstance(event, dict) or event.get("superseded_by"):
            continue
        if event.get("event") == "tracking_updated" or event.get("event_type") == "correction":
            continue
        timestamp = _parse_time(event.get("at"))
        if timestamp is None:
            continue
        status = str(event.get("status") or "").upper()
        if status in {"RECRUITER_RESPONSE", "RECRUITER_RESPONDED", "RESPONSE"} and (
            event.get("event_type") == "recruiter_response"
            and event.get("source") == "mission_control_ui"
        ):
            milestones.append((timestamp, "response"))
        elif status in {"INTERVIEWING", "INTERVIEW", "SCREEN", "TECHNICAL_SCREEN", "ONSITE"}:
            milestones.append((timestamp, "interview"))
        elif status == "OFFER":
            milestones.append((timestamp, "offer"))
    return milestones


def _segment_record(key: str, cohorts: list[dict[str, Any]], dimension: str) -> dict[str, Any]:
    n = len(cohorts)
    counts = {
        stage: sum(1 for cohort in cohorts if cohort[stage])
        for stage in ("response", "interview", "offer")
    }
    rates = {stage: round(count / n, 4) if n >= 5 else None for stage, count in counts.items()}
    return {
        dimension: key,
        "sample_size": n,
        "submitted": n,
        **{f"{stage}_count": count for stage, count in counts.items()},
        "rates": rates,
        "counts_only": n < 5,
    }


def build_outcome_funnel(
    applications: Any,
    records: Iterable[dict[str, Any]],
    *,
    days: int = 90,
    country: str = "ALL",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build distinct-role application cohorts and outcome segments.

    Only submission events created by the explicit Mission Control confirmation
    flow count. The selected window applies to the cohort submission date;
    subsequent valid milestones are followed through the current snapshot.
    Small samples return counts without rates.
    """
    if not 1 <= int(days) <= 3650:
        raise ValueError("days must be between 1 and 3650")
    current_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff = current_time - timedelta(days=int(days))
    selected_country = str(country or "ALL").strip().upper()
    record_by_id = {
        str(record.get("job_id")): record
        for record in records
        if isinstance(record, dict) and record.get("job_id")
    }
    app_items = applications.items() if isinstance(applications, dict) else []
    cohorts: list[dict[str, Any]] = []

    for app_id, application in app_items:
        if not isinstance(application, dict):
            continue
        record = record_by_id.get(str(application.get("job_id") or app_id), {})
        market = str(application.get("country_code") or record.get("country_code") or "UNKNOWN").upper()
        if selected_country not in {"ALL", "*"} and market != selected_country:
            continue
        history = application.get("status_history")
        if not isinstance(history, list):
            continue
        submissions = [
            (timestamp, event)
            for event in history if isinstance(event, dict) and is_confirmed_submission_event(event)
            if (timestamp := (
                _parse_time(event.get("applied_at"))
                or _parse_time(application.get("applied_at"))
                or _parse_time(event.get("at"))
            )) is not None
            and cutoff <= timestamp <= current_time
        ]
        if not submissions:
            continue
        submitted_at, _submission = min(submissions, key=lambda pair: pair[0])
        milestones = _valid_milestones(history)
        source_meta = record.get("source")
        if isinstance(source_meta, dict):
            source = source_meta.get("name")
        else:
            source = source_meta
        source = str(source or record.get("source_name") or "Unknown source").strip()
        resume = str(application.get("resume_variant") or "Unknown resume").strip()
        cohorts.append({
            "market": market,
            "source": source or "Unknown source",
            "resume": resume or "Unknown resume",
            "response": any(submitted_at <= ts <= current_time for ts, stage in milestones if stage == "response"),
            "interview": any(submitted_at <= ts <= current_time for ts, stage in milestones if stage == "interview"),
            "offer": any(submitted_at <= ts <= current_time for ts, stage in milestones if stage == "offer"),
        })

    summary = _segment_record("All markets" if selected_country in {"ALL", "*"} else selected_country, cohorts, "label")
    by_dimension: dict[str, list[dict[str, Any]]] = {}
    for dimension in ("market", "source", "resume"):
        groups: dict[str, list[dict[str, Any]]] = {}
        for cohort in cohorts:
            groups.setdefault(cohort[dimension], []).append(cohort)
        by_dimension[dimension] = [
            _segment_record(key, group, dimension)
            for key, group in sorted(groups.items(), key=lambda item: item[0].casefold())
        ]
    return {
        "window_days": int(days),
        "cohort_definition": "Distinct roles with an explicitly user-confirmed submission in the window; later valid status milestones are included.",
        "submission_source_rule": "Only Mission Control events with the explicit submission-confirmation note count.",
        "rate_minimum_sample_size": 5,
        "summary": summary,
        "by_market": by_dimension["market"],
        "by_source": by_dimension["source"],
        "by_resume": by_dimension["resume"],
    }
