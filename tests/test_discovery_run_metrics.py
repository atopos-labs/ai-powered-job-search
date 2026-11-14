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
