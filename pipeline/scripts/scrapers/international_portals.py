"""Bounded HTTP collection from standalone employer career pages."""

from __future__ import annotations

import json
import re
from urllib.parse import parse_qs, urldefrag, urljoin, urlsplit

from pipeline.schemas.employer_targets import BrowserRequired
from pipeline.schemas.identity import canonicalize_url, strip_html
from pipeline.schemas.location import classify_location_country
from pipeline.schemas.markets import COUNTRY_MARKETS

try:
    from ..audit_job_urls import _JobPageParser, _job_location_value, _job_postings_from_jsonld
    from ..job_pipeline import fetch_url
except ImportError:
    from audit_job_urls import _JobPageParser, _job_location_value, _job_postings_from_jsonld
    from job_pipeline import fetch_url


_MAX_DETAIL_REQUESTS = 4
_TECH_LINK = re.compile(r"engineer|software|developer|data[-_/ ](?:science|scientist|platform)|devops|backend|full[-_ ]?stack", re.I)
_DETAIL_PATH = re.compile(r"/(?:jobs?|vacancies|positions|requisitions)/(?:[^/]+/)*[^/]*\d[^/]*/?$", re.I)
_EXACT_QUERY = {"jobid", "job_id", "requisitionid", "reqid", "gh_jid"}
_DETAIL_SECTIONS = {"job", "jobs", "vacancies", "positions", "requisitions"}


class _CareerPageParser(_JobPageParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag == "a" and (href := dict(attrs).get("href")):
            self.links.append(href)


def _same_site(reference: str, url: str) -> bool:
    try:
        source, destination = urlsplit(reference), urlsplit(url)
        return bool(
            source.hostname and destination.hostname and destination.scheme == "https"
            and destination.username is None and destination.port in (None, 443)
            and source.hostname.removeprefix("www.") == destination.hostname.removeprefix("www.")
        )
    except ValueError:
        return False


def _detail_candidate(url: str) -> bool:
    parsed = urlsplit(url)
    return bool(_DETAIL_PATH.search(parsed.path) or _EXACT_QUERY.intersection(
        key.casefold() for key in parse_qs(parsed.query)
    ))


def _linked_url(base: str, href: str) -> str:
    try:
        return urldefrag(urljoin(base, href))[0]
    except ValueError:
        return ""


def _posting_id(posting: dict) -> str | None:
    identifier = posting.get("identifier")
    if isinstance(identifier, dict):
        identifier = identifier.get("value")
    if isinstance(identifier, (str, int)) and not isinstance(identifier, bool):
        return str(identifier).strip() or None
    return None


def _structured_detail_url(url: str, posting: dict) -> bool:
    if _detail_candidate(url):
        return True
    parts = urlsplit(url).path.casefold().strip("/").split("/")
    return bool(_posting_id(posting) and _DETAIL_SECTIONS.intersection(parts[:-1]))


def _parse_page(url: str) -> tuple[_CareerPageParser, str]:
    body, final_url, error = fetch_url(
        url, accept="text/html,application/xhtml+xml", retries=0, timeout_seconds=4,
    )
    final_url = final_url or url
    if error or not body or not _same_site(url, final_url):
        raise BrowserRequired(f"Career page could not be collected over HTTP ({error or 'empty or redirected page'})")
    parser = _CareerPageParser()
    parser.feed(body[:2_000_000].decode("utf-8", errors="replace"))
    parser.close()
    return parser, final_url


def _structured_postings(parser, page_url: str):
    postings = []
    for block in parser.jsonld:
        try:
            postings.extend(_job_postings_from_jsonld(json.loads(block)))
        except (ValueError, RecursionError):
            continue
    for posting in postings:
        declared = posting.get("url")
        if not isinstance(declared, str) or not declared.strip():
            if len(postings) != 1 or not _detail_candidate(page_url):
                continue
            declared = page_url
        url = _linked_url(page_url, declared)
        if not _same_site(page_url, url) or not _structured_detail_url(url, posting):
            continue
        if isinstance(posting.get("title"), str) and posting["title"].strip():
            lead = _raw_lead(url, posting)
            if lead["company"]:
                yield canonicalize_url(url), lead


def _raw_lead(url: str, posting: dict) -> dict:
    organization = posting.get("hiringOrganization")
    organization = organization if isinstance(organization, dict) else {}
    locations = posting.get("jobLocation")
    places = []
    for place in locations if isinstance(locations, list) else [locations]:
        if not isinstance(place, dict):
            continue
        address = place.get("address", place)
        if not isinstance(address, dict):
            continue
        country = address.get("addressCountry")
        if isinstance(country, dict):
            country = country.get("name")
        code = str(country or "").upper()
        market = COUNTRY_MARKETS.get("UK" if code == "GB" else code)
        places.append({"address": {**address, "addressCountry": market["name"] if market else country}})
    return {
        "company": organization.get("name") or organization.get("legalName"),
        "legal_employer_name": organization.get("legalName"),
        "requisition_id": _posting_id(posting),
        "title": posting["title"],
        "location": _job_location_value(places, posting.get("jobLocationType")),
        "apply_url": url,
        "description": strip_html(str(posting.get("description") or "")) or None,
        "posted_at": posting.get("datePosted"),
        "source_name": "Employer careers page (structured JobPosting)",
    }


def fetch_career_site(target: dict, country_code: str, maximum: int) -> list[dict]:
    """Return exact postings in the requested market, without inheriting directory identity."""
    if maximum <= 0:
        return []
    url = target.get("careers_url")
    if not isinstance(url, str) or not _same_site(url, url):
        raise BrowserRequired("No public HTTPS career page is configured")
    parser, page_url = _parse_page(url)
    observed = dict(_structured_postings(parser, page_url))
    matches = [lead for lead in observed.values() if classify_location_country(lead["location"], country_code) == "MATCH"]
    visited = {canonicalize_url(page_url), *observed}
    requests = 0
    # Spend the fixed detail budget on visible engineering links first. Role
    # classification still runs on the actual posting in the normal pipeline.
    for href in sorted(parser.links, key=lambda href: not _TECH_LINK.search(href)):
        if len(matches) >= maximum:
            break
        link = _linked_url(page_url, href)
        if not _same_site(page_url, link) or not _detail_candidate(link):
            continue
        key = canonicalize_url(link)
        if key in visited:
            continue
        if requests >= _MAX_DETAIL_REQUESTS:
            if not matches:
                raise BrowserRequired("More posting links need review to establish coverage in this country")
            break
        visited.add(key)
        requests += 1
        try:
            detail, detail_url = _parse_page(link)
        except BrowserRequired:
            continue
        for exact_url, lead in _structured_postings(detail, detail_url):
            if exact_url in observed:
                continue
            observed[exact_url] = lead
            if classify_location_country(lead["location"], country_code) == "MATCH":
                matches.append(lead)
    if not observed:
        raise BrowserRequired("Public career page contains no extractable exact postings")
    return matches[:maximum]
