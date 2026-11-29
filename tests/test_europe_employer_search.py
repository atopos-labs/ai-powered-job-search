import json

import pytest

from pipeline.schemas.employer_targets import ats_board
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
        {"shortcode": "../invalid", "title": "Invalid job ID"},
    ]}

    def feed(url, **kwargs):
        assert url == "https://www.workable.com/api/accounts/mercari?details=true"
        return json.dumps(response).encode(), url, None

    monkeypatch.setattr(workable, "fetch_public_url", feed)
    source = next(item for item in international_emitters("JP", {}, 5, {}, []) if item["name"] == "Mercari")
    result = collect_isolated([source], country_code="JP")
    assert len(result["leads"]) == 1
    lead = result["leads"][0]
    assert lead["apply_url"] == "https://apply.workable.com/mercari/j/3D89AD56C4/"
    assert lead["legal_employer_name"] is None
    assert lead["location"] == "Minato City, Tokyo, Japan"
    assert lead["description"] == "Design payment systems. Build backend services."
    assert lead["posted_at"] == "2026-07-21"
    assert ats_board("https://apply.workable.com/j/3D89AD56C4") is None


@pytest.mark.parametrize("body,error", [(None, "RESPONSE_TOO_LARGE"), (b'{"error": "Unavailable"}', None)])
def test_workable_failures_do_not_report_empty_boards(monkeypatch, body, error):
    monkeypatch.setattr(workable, "fetch_public_url", lambda *args, **kwargs: (body, None, error))
    with pytest.raises(RuntimeError, match="Workable board followloop unavailable"):
        workable.fetch_workable_roles("followloop", "Agentur LOOP", None)
