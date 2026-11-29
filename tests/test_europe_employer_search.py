import json

import pytest

from pipeline.schemas.employer_targets import BrowserRequired, ats_board
from pipeline.scripts.scrapers import bending_spoons, international_portals
from pipeline.scripts.discover_country_jobs import international_emitters
from pipeline.scripts.ingest import collect_isolated
from scrapers import workable


def test_workable_routes_exact_visible_locations_through_country_collection(monkeypatch):
    response = {"jobs": [
        {
            "shortcode": "3D89AD56C4",
            "title": "Senior Product Engineer, Backend - Merpay",
            "locations": [
                {"city": "Minato City", "region": "Tokyo", "country": "Japan", "hidden": False},
                {"city": "Singapore", "country": "Singapore", "hidden": True},
            ],
            "description": "<p>Design payment systems.</p>",
            "requirements": "<p>Build backend services.</p>",
            "published_on": "2026-07-21",
        },
        {
            "shortcode": "3D89AD56C4",
            "title": "Senior Product Engineer, Backend - Merpay",
            "locations": [{"city": "Fukuoka", "country": "Japan", "hidden": False}],
        },
        {"shortcode": "../invalid", "title": "Invalid job ID"},
    ]}

    def feed(url, **kwargs):
        assert url == "https://apply.workable.com/api/v1/widget/accounts/mercari?details=true"
        return json.dumps(response).encode(), url, None

    monkeypatch.setattr(workable, "fetch_public_url", feed)
    source = next(item for item in international_emitters("JP", {}, 5, {}, []) if item["name"] == "Mercari")
    result = collect_isolated([source], country_code="JP")
    assert len(result["leads"]) == 1
    lead = result["leads"][0]
    assert lead["apply_url"] == "https://apply.workable.com/mercari/j/3D89AD56C4/"
    assert lead["legal_employer_name"] is None
    assert lead["location"] == "Minato City, Tokyo, Japan / Fukuoka, Japan"
    assert lead["description"] == "Design payment systems. Build backend services."
    assert lead["posted_at"] == "2026-07-21"
    assert ats_board("https://apply.workable.com/j/3D89AD56C4") is None


@pytest.mark.parametrize("body,error", [(None, "RESPONSE_TOO_LARGE"), (b'{"error": "Unavailable"}', None)])
def test_workable_failures_do_not_report_empty_boards(monkeypatch, body, error):
    monkeypatch.setattr(workable, "fetch_public_url", lambda *args, **kwargs: (body, None, error))
    with pytest.raises(RuntimeError, match="Workable board followloop unavailable"):
        workable.fetch_workable_roles("followloop", "Agentur LOOP", None)


def test_workable_retries_timeout_with_compact_widget(monkeypatch):
    calls = []

    def feed(url, **kwargs):
        calls.append(url.partition("?")[2])
        if calls[-1] == "details=true":
            return None, None, "TIMEOUT"
        jobs = [
            {"shortcode": "A123", "title": "Backend Engineer", "city": "Vienna", "country": "Austria"},
            {"shortcode": "A123", "title": "Backend Engineer", "city": "Salzburg", "country": "Austria",
             "description": "<p>Run backend systems.</p>"},
            {"shortcode": "B456", "title": "Platform Engineer", "city": "Vienna", "country": "Austria"},
        ]
        return json.dumps({"jobs": jobs}).encode(), url, None

    monkeypatch.setattr(workable, "fetch_public_url", feed)
    backend, platform = workable.fetch_workable_roles("followloop", "Agentur LOOP", None)
    assert calls == ["details=true", "details=false"]
    assert backend["location"] == "Vienna, Austria / Salzburg, Austria"
    assert backend["description"] == "Run backend systems."
    assert platform["description"] is None


def test_bending_spoons_lists_active_italian_offices_with_exact_description(monkeypatch):
    url = "https://jobs.bendingspoons.com/?officeLocation=Milan"
    italy = {"title": "Milan (Italy)", "country": {"isoCode": "IT", "name": "Italy"}}
    poland = {"title": "Warsaw (Poland)", "country": {"isoCode": "PL", "name": "Poland"}}
    role = {
        "id": "69c3ec6cf2164aed6ede175b",
        "status": "active",
        "jobTitle": "Software engineer",
        "officeLocations": [italy, poland],
        "highLevelDescription": "<p>Develop software.</p>",
        "responsibilities": ["<span>Own backend systems.</span>"],
        "requirements": [{"title": "Experience.", "description": "Build and operate services."}],
    }
    jobs = [
        role,
        {**role, "id": "a" * 24, "status": "closed"},
        {**role, "id": "b" * 24, "officeLocations": [poland]},
        {**role, "id": "c" * 24, "isEvent": True},
    ]
    data = json.dumps({"props": {"pageProps": {"list": jobs}}})
    html = f'<script id="__NEXT_DATA__" type="application/json">{data}</script>'.encode()
    monkeypatch.setattr(bending_spoons, "fetch_public_url", lambda *args, **kwargs: (html, url, None))
    lead, = international_portals.fetch_career_site(
        {"company": "Bending Spoons", "careers_url": url}, "IT", 20,
    )
    assert lead["title"] == "Software engineer"
    assert lead["location"] == "Milan, Italy / Warsaw, Poland"
    assert lead["apply_url"] == f"https://jobs.bendingspoons.com/positions/{role['id']}"
    assert lead["description"] == "Develop software. Own backend systems. Experience. Build and operate services."


def test_bending_spoons_missing_posting_data_requires_browser(monkeypatch):
    url = "https://jobs.bendingspoons.com/"
    monkeypatch.setattr(bending_spoons, "fetch_public_url", lambda *args, **kwargs: (b"<html></html>", url, None))
    with pytest.raises(BrowserRequired, match="did not expose its posting list"):
        bending_spoons.fetch_bending_spoons_roles(url, "Bending Spoons", "IT", 20)
