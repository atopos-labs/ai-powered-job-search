"""Explicit market membership and exact-posting identity contracts."""

import pytest

from backend.services.market_scope import scope_market_records, unique_country_postings


@pytest.mark.parametrize("country,expected_ids", [
    ("REMOTE", ["rem-1", "rem-2"]), ("ALL", ["uk-1", "rem-1", "rem-2"]), ("UK", None),
])
def test_market_scope_stays_distinct(country, expected_ids):
    records = [
        {"job_id": "uk-1", "country_code": "UK", "track": "UK"},
        {"job_id": "rem-1", "country_code": "US", "track": "GLOBAL_REMOTE"},
        {"job_id": "rem-2", "country_code": "REMOTE", "track": "UNKNOWN"},
    ]
    result = scope_market_records(records, country)
    if country == "REMOTE":
        assert [record["job_id"] for record in result] == expected_ids
    elif country == "ALL":
        assert result == records
    else:
        assert result is None


@pytest.mark.parametrize("country", ["UK", "DE"])
def test_multicountry_posting_prefers_selected_market_without_mutating_records(country):
    url = "https://careers.datadoghq.com/detail/7959966?gh_jid=7959966"
    uk = {"job_id": "uk-role", "country_code": "UK", "exact_apply_url": url, "link_quality": "EXACT_REQUISITION"}
    de = {**uk, "job_id": "de-role", "country_code": "DE"}
    records, expected = ([de, uk], [uk]) if country == "UK" else ([uk, de], [de])
    assert unique_country_postings(records, country) == expected
    assert de["country_code"] == "DE"


def test_same_title_with_distinct_requisitions_is_preserved():
    records = [{"company": "Acme", "title": "Engineer", "exact_apply_url": f"https://boards.greenhouse.io/acme/jobs/{req_id}"} for req_id in (123, 456)]
    assert unique_country_postings(records, "UK") == records


def test_records_without_exact_posting_identity_are_preserved():
    records = [{"job_id": str(index), "exact_apply_url": "https://example.com/careers", "link_quality": "GENERIC_CAREERS_PAGE"} for index in (1, 2)]
    assert unique_country_postings(records, "UK") == records
