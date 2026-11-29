import json

import pytest

from pipeline.scripts.scrapers import international_portals as portals


CAREERS = "https://careers.example.com/jobs"
TARGET = {"company": "Directory Brand", "careers_url": CAREERS}


def _posting(url=None, *, country="CA", organization=None):
    return {
        "@type": "JobPosting",
        "title": "Backend Engineer",
        "url": url,
        "identifier": {"value": "103"},
        "hiringOrganization": organization or {"name": "Actual Brand", "legalName": "Actual Canada Inc."},
        "jobLocation": {"address": {"addressLocality": "Vancouver" if country == "CA" else "Seattle",
                                    "addressCountry": country}},
        "description": "<p>Build services.</p>",
    }


def _structured(*items):
    return f'<script type="application/ld+json">{json.dumps({"@graph": items})}</script>'.encode()


def test_standalone_portal_preserves_posting_identity_and_market(monkeypatch):
    body = _structured(
        _posting("/jobs/102", country="US"),
        _posting("/jobs/backend-engineer"),
        _posting("https://unrelated.example.com/jobs/104"),
    )
    monkeypatch.setattr(portals, "fetch_url", lambda url, **kwargs: (body, url, None))

    results = portals.fetch_career_site(TARGET, "CA", 20)

    assert len(results) == 1
    lead = results[0]
    assert lead["apply_url"] == CAREERS + "/backend-engineer"
    assert lead["company"] == "Actual Brand"
    assert lead["legal_employer_name"] == "Actual Canada Inc."
    assert lead["location"] == "Vancouver, Canada"
    assert lead["description"] == "Build services."
    assert "sponsorship" not in lead


def test_standalone_portal_limits_http_to_same_site_detail_candidates(monkeypatch):
    visited = []
    anchors = '<a href="https://foreign.example.com/jobs/123">skip</a><a href="/about">skip</a>'
    anchors += "".join(f'<a href="/jobs/{job}">role</a>' for job in range(100, 120))

    def fetch(url, **kwargs):
        visited.append(url)
        assert kwargs["retries"] == 0
        assert kwargs["timeout_seconds"] == 4
        if url == CAREERS:
            return anchors.encode(), url, None
        if url == CAREERS + "/103":
            return _structured(_posting(organization={"name": "Actual Brand"})), url, None
        return b"<main>Nothing available</main>", url, None

    monkeypatch.setattr(portals, "fetch_url", fetch)
    result = portals.fetch_career_site(TARGET, "CA", 20)
    assert visited == [CAREERS, *(CAREERS + f"/{job}" for job in range(100, 104))]
    assert result[0]["legal_employer_name"] is None


def test_standalone_portal_requests_browser_for_index_only_html(monkeypatch):
    body = _structured(_posting())
    monkeypatch.setattr(portals, "fetch_url", lambda url, **kwargs: (body, url, None))
    with pytest.raises(portals.BrowserRequired, match="no extractable exact postings"):
        portals.fetch_career_site(TARGET, "CA", 10)
