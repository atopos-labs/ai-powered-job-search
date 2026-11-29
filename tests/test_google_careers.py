"""Regression coverage for Google's public, country-scoped Careers listings."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from pipeline.schemas.employer_targets import BrowserRequired
from pipeline.scripts.scrapers import international_portals

SEARCH = "https://www.google.com/about/careers/applications/jobs/results/?location=Poland&q=software+engineer"


def _row(job_id, title, country="PL", organization="Google"):
    locations = [["Warsaw, Poland", ["Warsaw, Poland"], "Warsaw", None, None, country]]
    qualifications = [None, "<h3>Minimum qualifications:</h3><ul><li>5 years of experience with software development.</li></ul>"]
    return [job_id, title, None, [None, "<p>Own production systems.</p>"], qualifications, None, None,
            organization, "en-US", locations, [None, "<p>Build distributed systems.</p>"]]


def _body(rows, total=None, hidden_job_ids=()):
    links = "".join(
        f'<a href="jobs/results/{row[0]}-software-engineer?location=Poland">{row[1]}</a>'
        for row in rows if row[0] not in hidden_job_ids
    )
    payload = json.dumps([rows, None, len(rows) if total is None else total, len(rows)])
    return f"<html>{links}<script>AF_initDataCallback({{key: 'ds:1', hash: '2', data:{payload}, sideChannel: {{}}}});</script></html>".encode()


def test_google_careers_filters_market_and_requires_a_link(monkeypatch):
    rows = [
        _row("1234", "Senior Software Engineer"),
        _row("2345", "US posting", country="US"),
        _row("3456", "Other employer", organization="Waymo"),
        _row("4567", "Unlinked listing"),
    ]

    def fetch(url, **kwargs):
        return _body(rows, hidden_job_ids={"4567"}), url, None

    monkeypatch.setattr(international_portals, "fetch_url", fetch)
    roles = international_portals.fetch_career_site({"careers_url": SEARCH}, "PL", 10)
    assert [role["requisition_id"] for role in roles] == ["1234"]
    assert roles[0]["location"] == "Warsaw, Poland"
    assert roles[0]["apply_url"] == "https://www.google.com/about/careers/applications/jobs/results/1234-software-engineer"
    assert "5 years of experience with software development." in roles[0]["description"]
    assert "Own production systems." in roles[0]["description"]


def test_google_careers_ranks_across_pages_and_deduplicates(monkeypatch):
    junior = _row("1000", "Software Engineer II")
    senior = _row("2000", "Senior Software Engineer")
    requested = []

    def fetch(url, **kwargs):
        page = parse_qs(urlsplit(url).query).get("page", ["1"])[0]
        requested.append(page)
        rows = [junior] if page == "1" else [junior, senior]
        return _body(rows, total=22), url, None

    class Priority:
        @staticmethod
        def rank(title, description):
            assert "Minimum qualifications:" in description
            return title.startswith("Senior")

    monkeypatch.setattr(international_portals, "fetch_url", fetch)
    roles = international_portals.fetch_career_site({"careers_url": SEARCH}, "PL", 2, search_priority=Priority())
    assert requested == ["1", "2"]
    assert [role["requisition_id"] for role in roles] == ["2000", "1000"]


def test_google_careers_reports_unreadable_page_as_browser_required(monkeypatch):
    monkeypatch.setattr(international_portals, "fetch_url", lambda url, **kwargs: (b"<html></html>", url, None))
    with pytest.raises(BrowserRequired, match="public results data"):
        international_portals.fetch_career_site({"careers_url": SEARCH}, "PL", 2)


def test_google_careers_keeps_verified_first_page_if_page_two_times_out(monkeypatch):
    def fetch(url, **kwargs):
        if "page=2" in url:
            return None, url, "TIMEOUT"
        return _body([_row("1234", "Senior Software Engineer")], total=21), url, None

    monkeypatch.setattr(international_portals, "fetch_url", fetch)
    roles = international_portals.fetch_career_site({"careers_url": SEARCH}, "PL", 2)
    assert [role["requisition_id"] for role in roles] == ["1234"]


def test_google_careers_missing_local_qualifications_requires_browser(monkeypatch):
    row = _row("1234", "Senior Software Engineer")
    row[4] = None
    monkeypatch.setattr(international_portals, "fetch_url", lambda url, **kwargs: (_body([row]), url, None))
    with pytest.raises(BrowserRequired, match="qualifications"):
        international_portals.fetch_career_site({"careers_url": SEARCH}, "PL", 2)
