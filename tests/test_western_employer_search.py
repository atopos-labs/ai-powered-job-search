import json

import pytest

from pipeline.scripts.scrapers import international_portals as portals


def _job(organization, title, city, country):
    return {
        "@type": "JobPosting",
        "hiringOrganization": {"name": organization},
        "title": title,
        "jobLocation": {"address": {"addressLocality": city, "addressCountry": country}},
    }


def _collect(monkeypatch, listing, exact, detail, country):
    responses = {listing: f'<a href="{exact}">Role</a>', exact: detail}
    monkeypatch.setattr(portals, "fetch_url", lambda url, **kwargs: (responses[url].encode(), url, None))
    return portals.fetch_career_site({"company": "Directory", "careers_url": listing}, country, 4)


def test_optiver_detail_collects_exact_slug_and_role_sponsorship(monkeypatch):
    listing = "https://www.optiver.com/join-us/jobs/?location=amsterdam"
    exact = "https://www.optiver.com/join-us/jobs/technology/amsterdam/software-engineer/"
    posting = {**_job("Optiver", "Software Engineer", "Amsterdam", "NL"), "url": exact}
    posting["jobLocation"] = {"@type": "Place", "name": "Amsterdam"}
    description = "<p>Visa sponsorship where necessary for expats.</p>"
    markup = (
        f'<script type="application/ld+json">{json.dumps(posting)}</script>'
        f'<script>React.createElement(Components.RichText,{{"text":{json.dumps(description)}}})</script>'
    )
    lead, = _collect(monkeypatch, listing, exact, markup, "NL")
    assert lead["apply_url"] == exact
    assert lead["location"] == "Amsterdam"
    assert lead["description"] == "Visa sponsorship where necessary for expats."


def test_picnic_detail_reads_the_structured_job_from_hydration(monkeypatch):
    listing = "https://jobs.picnic.app/en/tech"
    exact = "https://jobs.picnic.app/en/vacancies/JT8TU1ZC/engineering/tech-lead-java"
    posting = {**_job("Picnic", "Tech Lead (Java)", "Amsterdam", "NL"), "url": exact}
    metadata = {
        "id": "structured-job-data",
        "type": "application/ld+json",
        "dangerouslySetInnerHTML": {"__html": json.dumps(posting)},
    }
    hydration = json.dumps(["$", "script", None, metadata], separators=(",", ":"))
    markup = (
        f"<script>self.__next_f.push([1,{json.dumps(hydration)}])</script>"
        '<section id="picnic-perks"><p>Relocation support for expats.</p></section>'
    )
    lead, = _collect(monkeypatch, listing, exact + "/amsterdam/north-holland/netherlands", markup, "NL")
    assert lead["apply_url"] == exact
    assert lead["title"] == "Tech Lead (Java)"
    assert lead["description"] == "Relocation support for expats."


@pytest.mark.parametrize(("location", "expected"), [("Remote - Canada", True), ("Remote - Americas", False)])
def test_shopify_detail_uses_posting_location_evidence(monkeypatch, location, expected):
    listing = "https://www.shopify.com/careers/jobs"
    identifier = "e28aaaa8-34bd-4925-a173-fff1b379b420"
    exact = f"https://www.shopify.com/careers/senior-platform-engineer_{identifier}"
    markup = (
        f'<article itemscope itemtype="https://schema.org/JobPosting" data-job="{identifier}">'
        '<div itemprop="hiringOrganization"><span itemprop="name">Shopify</span></div>'
        '<span itemprop="title" content="Senior Platform Engineer"></span>'
        f'<span itemprop="address" content="{location}"></span>'
        '<section data-section-name="job-description"><p>Build platform tooling.</p></section></article>'
    )
    leads = _collect(monkeypatch, listing, exact, markup, "CA")
    assert bool(leads) == expected
    if expected:
        assert leads[0]["requisition_id"] == identifier
        assert leads[0]["description"] == "Build platform tooling."
