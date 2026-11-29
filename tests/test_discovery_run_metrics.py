"""Truthful discovery run metric definitions (Step 63 / P06)."""

from backend.main import _count_verified_posting_states


def test_verified_count_requires_successful_exact_link_state_not_timestamp_alone():
    records = [
        {"audit": {"checked_at": "2026-10-10T10:00:00Z", "result": "OPEN"}},
        {"audit": {"checked_at": "2026-10-10T10:00:00Z", "result": "CLOSED"}},
        {"audit": {"checked_at": "2026-10-10T10:00:00Z", "result": "CHECK_FAILED"}},
        {"audit": {"checked_at": "2026-10-10T10:00:00Z", "result": "UNVERIFIED"}},
        {"audit": {"result": "OPEN"}},
        {"audit": {"checked_at": "2026-10-10T10:00:00Z"}},
    ]

    assert _count_verified_posting_states(records) == 2


def test_preview_keeps_source_observation_separate_from_exact_link_check(monkeypatch, capsys):
    import json
    from pipeline.scripts.cli_support import emit_discovery_preview

    checked = "2026-11-29T06:00:00Z"
    source = {"name": "Example Careers", "checked_at": checked}
    audit = {"source": source["name"], "result": "OPEN", "checked_at": checked}
    observations = [
        {"canonical_key": "a", "source": source, "audit": audit},
        {"canonical_key": "b", "source": source, "audit": {**audit, "exact_link_checked": True}},
        {"canonical_key": "c", "source": source, "audit": {**audit, "last_attempt": {"result": "CHECK_FAILED"}}},
    ]
    assert _count_verified_posting_states(observations) == 1
    monkeypatch.setenv("JOB_SEARCH_PREVIEW_COUNTS", "1")
    emit_discovery_preview(observations)
    preview = [json.loads(line.removeprefix("[DISCOVERY_PREVIEW] ")) for line in capsys.readouterr().out.splitlines()]
    assert _count_verified_posting_states(preview) == 1
