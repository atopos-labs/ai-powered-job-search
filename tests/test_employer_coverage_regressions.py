import io
import json
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from pipeline.schemas.employer_targets import BrowserRequired
from pipeline.scripts import discover_country_jobs as discovery
from pipeline.scripts.scrapers import international_portals as portals


def test_booking_routes_to_its_official_search_and_reads_later_pages(monkeypatch):
    pages = []

    def fetch(url, **kwargs):
        assert urlsplit(url).hostname == "jobs.booking.com"
        params = parse_qs(urlsplit(url).query)
        assert params["country"] == ["Netherlands"]
        page = int(params["page"][0])
        pages.append(page)
        return {"totalCount": 51, "jobs": [{"data": {
            "slug": str(page), "req_id": 100 + page, "title": "Software Engineer",
            "description": "<p>Develop services.</p>", "language": "en-US",
            "external": False, "searchable": True, "applyable": True,
            "full_location": "Manchester, United Kingdom",
            "additional_locations": [{"city": "Amsterdam", "state": "North Holland", "country": "Netherlands"}],
        }}]}, url, None

    monkeypatch.setattr(discovery, "fetch_json", fetch)
    source = next(entry for entry in discovery.international_emitters("NL", {}, 1, {}, [])
                  if entry["name"] == "Booking.com")
    assert source["type"] == "direct_career_portal"
    leads = source["fetch"]()
    assert pages == [1, 2]
    assert leads[1]["apply_url"] == "https://jobs.booking.com/booking/jobs/2?lang=en-us"
    assert leads[1]["description"] == "Develop services."
    assert leads[1]["requisition_id"] == "102"
    assert discovery.classify_location_country(leads[1]["location"], "NL") == "MATCH"


def test_workday_skips_foreign_page_before_applying_role_limit(monkeypatch):
    offsets = []

    def open_url(request, timeout):
        offset = json.loads(request.data)["offset"]
        offsets.append(offset)
        postings = [{"title": "Engineer", "externalPath": f"/job/{index}", "locationsText": "Paris, France"}
                    for index in range(20)] if offset == 0 else [
            {"title": "Backend Engineer", "externalPath": "/job/uk-role", "locationsText": "London, United Kingdom"},
        ]
        return io.BytesIO(json.dumps({"total": 21, "jobPostings": postings}).encode())

    monkeypatch.setattr(discovery, "open_url", open_url)
    role, = discovery.fetch_workday_roles("https://example.wd1.myworkdayjobs.com/careers", "Example", "UK", 1)
    assert offsets == [0, 20]
    assert role["apply_url"].endswith("/careers/job/uk-role")


def test_workday_rate_limit_reports_unresolved_coverage(monkeypatch):
    def open_url(request, timeout):
        raise HTTPError(request.full_url, 429, "Too Many Requests", {}, None)

    monkeypatch.setattr(discovery, "open_url", open_url)
    with pytest.raises(BrowserRequired, match="Workday refused HTTP access"):
        discovery.fetch_workday_roles("https://example.wd1.myworkdayjobs.com/careers", "Example", "DE", 1)


def test_unread_career_detail_cannot_report_a_checked_empty_country(monkeypatch):
    listing = "https://example.com/careers"
    seen = "https://example.com/jobs/1"
    missing = "https://example.com/jobs/2"
    posting = {"@type": "JobPosting", "title": "Engineer", "hiringOrganization": {"name": "Example"},
               "jobLocation": {"address": {"addressCountry": "FR"}}}
    pages = {listing: f'<a href="{seen}">Paris</a><a href="{missing}">London</a>',
             seen: f'<script type="application/ld+json">{json.dumps(posting)}</script>'}
    monkeypatch.setattr(portals, "fetch_url", lambda url, **_: (pages.get(url, "").encode(), url, None))
    with pytest.raises(BrowserRequired, match="Some career posting details"):
        portals.fetch_career_site({"careers_url": listing}, "UK", 5)


def test_public_career_links_use_visible_role_name_and_verified_host(monkeypatch):
    listing = "https://aiven.io/careers/job"
    role = "https://careers.aiven.io/openings/4981582101"
    unrelated_jobs = "".join(f'<a href="https://careers.aiven.io/openings/{i}">Account Executive</a>' for i in range(5))
    posting = {"@type": "JobPosting", "title": "Senior Software Engineer", "hiringOrganization": {"name": "Aiven"},
               "jobLocation": {"address": {"addressCountry": "GB"}}}
    pages = {listing: unrelated_jobs + f'<a href="{role}"><p>Senior Software Engineer</p></a>',
             role: f'<script type="application/ld+json">{json.dumps(posting)}</script>'}
    monkeypatch.setattr(portals, "fetch_url", lambda url, **_: (pages[url].encode(), url, None))
    lead, = portals.fetch_career_site({"careers_url": listing}, "UK", 1)
    assert lead["apply_url"] == role
