"""Bounded HTTP collection from standalone employer career pages."""

from __future__ import annotations

import json
import re
from html import unescape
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
_EMPLOYER_DETAIL_PATHS = {
    "careers.aiven.io": re.compile(r"/openings/[0-9]+/?"),
    "jobs.picnic.app": re.compile(r"/[a-z]{2}/vacancies/J[A-Z0-9]+(?:/[a-z0-9-]+){2,5}/?"),
    "optiver.com": re.compile(r"/join-us/jobs/[a-z0-9-]+/[a-z0-9-]+/[a-z0-9-]+/?"),
    "riga.swisscom.com": re.compile(r"/o/[a-z0-9]+(?:-[a-z0-9]+)*/?"),
    "shopify.com": re.compile(r"/careers/[a-z0-9-]+_[0-9a-f-]{36}/?"),
}
_JSON_STRING = r'"(?:[^"\\]|\\.)*"'
_NEXT_SCRIPT = re.compile(r'self\.__next_f\.push\(\[1,(' + _JSON_STRING + r')\]\)')
_PICNIC_POSTING = re.compile(
    r'"id":"structured-job-data","type":"application/ld\+json","dangerouslySetInnerHTML":\{"__html":('
    + _JSON_STRING + r')'
)
_PICNIC_PERKS = re.compile(r'<section\s+id="picnic-perks"[^>]*>(.*?)</section>', re.I | re.S)
_OPTIVER_RICH_TEXT = re.compile(r'React\.createElement\(Components\.RichText,\{[^{}]*?"text":(' + _JSON_STRING + r')')
_SHOPIFY_DESCRIPTION = re.compile(
    r'<section\b[^>]*\bdata-section-name="job-description"[^>]*>(.*?)</section>', re.I | re.S
)
_SHOPIFY_LOCATION_ROW = re.compile(
    r'<a\s+href="([^"]+)"[^>]*\bdata-component-name="job-row"[^>]*>'
    r'(?:(?!</a>).)*?<p\s+id="[^"]+-location"[^>]*>(.*?)</p>', re.I | re.S
)


class _CareerPageParser(_JobPageParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.link_labels: dict[str, str] = {}
        self._current_link = None
        self._link_text: list[str] = []
        self.link_locations: dict[str, str] = {}
        self.detail_html = ""

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag == "a" and (href := dict(attrs).get("href")):
            self.links.append(href)
            self._current_link = href
            self._link_text = []

    def handle_data(self, data):
        super().handle_data(data)
        if self._current_link:
            self._link_text.append(data)

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if tag == "a" and self._current_link:
            label = " ".join(part.strip() for part in self._link_text if part.strip())
            if label:
                self.link_labels[self._current_link] = label
            self._current_link = None


def _same_site(reference: str, url: str) -> bool:
    try:
        source, destination = urlsplit(reference), urlsplit(url)
        return bool(
            source.hostname and destination.hostname and destination.scheme == "https"
            and destination.username is None and destination.port in (None, 443)
            and (
                source.hostname.removeprefix("www.") == destination.hostname.removeprefix("www.")
                or (source.hostname, destination.hostname) == ("aiven.io", "careers.aiven.io")
            )
        )
    except ValueError:
        return False


def _detail_candidate(url: str) -> bool:
    parsed = urlsplit(url)
    portal_path = _EMPLOYER_DETAIL_PATHS.get((parsed.hostname or "").removeprefix("www."))
    if portal_path and portal_path.fullmatch(parsed.path):
        return True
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
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    timeout = 8 if host in _EMPLOYER_DETAIL_PATHS else 4
    body, final_url, error = fetch_url(
        url, accept="text/html,application/xhtml+xml", retries=0, timeout_seconds=timeout,
    )
    final_url = final_url or url
    if error or not body or not _same_site(url, final_url):
        raise BrowserRequired(f"Career page could not be collected over HTTP ({error or 'empty or redirected page'})")
    parser = _CareerPageParser()
    page_html = body[:2_000_000].decode("utf-8", errors="replace")
    parser.feed(page_html)
    parser.close()
    host = (urlsplit(final_url).hostname or "").removeprefix("www.")
    if host == "shopify.com":
        parser.link_locations = {
            unescape(href): strip_html(location)
            for href, location in _SHOPIFY_LOCATION_ROW.findall(page_html)
        }
    if _detail_candidate(final_url) and host in _EMPLOYER_DETAIL_PATHS:
        parser.detail_html = page_html
    return parser, final_url


def _structured_postings(parser, page_url: str):
    postings = []
    for block in parser.jsonld:
        try:
            postings.extend(_job_postings_from_jsonld(json.loads(block)))
        except (ValueError, RecursionError):
            continue
    host = (urlsplit(page_url).hostname or "").removeprefix("www.")
    if parser.detail_html and not postings:
        if host == "jobs.picnic.app":
            for script in _NEXT_SCRIPT.finditer(parser.detail_html):
                try:
                    if match := _PICNIC_POSTING.search(json.loads(script[1])):
                        postings.extend(_job_postings_from_jsonld(json.loads(json.loads(match[1]))))
                except (ValueError, RecursionError):
                    continue
        elif host == "shopify.com":
            if posting := _shopify_posting(parser.detail_html):
                postings.append(posting)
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
            if host == "jobs.picnic.app" and parser.detail_html and _same_picnic_vacancy(page_url, url):
                perks = _PICNIC_PERKS.search(parser.detail_html)
                if perks:
                    posting["description"] = " ".join((str(posting.get("description") or ""), perks[1]))
            if host == "optiver.com" and url == page_url and not posting.get("description"):
                rich_text = _OPTIVER_RICH_TEXT.search(parser.detail_html)
                if rich_text:
                    try:
                        posting["description"] = json.loads(rich_text[1])
                    except ValueError:
                        pass
            lead = _raw_lead(url, posting)
            if lead["company"]:
                yield canonicalize_url(url), lead


def _same_picnic_vacancy(page_url: str, posting_url: str) -> bool:
    vacancy_path = re.compile(r"/[a-z]{2}/(?:jobs|vacancies)/(J[A-Z0-9]+)(?:/|$)")
    page = vacancy_path.match(urlsplit(page_url).path)
    posting = vacancy_path.match(urlsplit(posting_url).path)
    return bool(page and posting and page[1] == posting[1])


def _shopify_posting(page_html: str) -> dict | None:
    scope = re.search(r'\bitemtype="https://schema.org/JobPosting"\s+data-job="([0-9a-f-]{36})"', page_html, re.I)
    if not scope:
        return None
    posting_html = page_html[scope.end():]
    description = _SHOPIFY_DESCRIPTION.search(posting_html)
    name = re.search(r'\bitemprop="name">([^<]+)</span>', posting_html, re.I)

    def content(prop: str) -> str | None:
        match = re.search(r'\bitemprop="' + prop + r'"\s+content="([^"]+)"', posting_html, re.I)
        return unescape(match[1]) if match else None

    address = content("address")
    return {
        "title": content("title"),
        "identifier": scope[1],
        "hiringOrganization": {"name": unescape(name[1])} if name else None,
        "jobLocation": {"address": {"addressLocality": address}} if address else None,
        "description": description[1] if description else None,
        "datePosted": content("datePosted"),
    }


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
        if place.get("@type") == "Place" and not address.get("addressLocality") and isinstance(place.get("name"), str):
            address = {**address, "addressLocality": place["name"]}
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
        "title": posting["title"].strip(),
        "location": _job_location_value(places, posting.get("jobLocationType")),
        "apply_url": url,
        "description": strip_html(str(posting.get("description") or "")) or None,
        "posted_at": posting.get("datePosted"),
        "source_name": "Employer careers page (structured JobPosting)",
    }


def fetch_career_site(target: dict, country_code: str, maximum: int, *, search_priority=None) -> list[dict]:
    """Return exact postings in the requested market, without inheriting directory identity."""
    if maximum <= 0:
        return []
    url = target.get("careers_url")
    if not isinstance(url, str) or not _same_site(url, url):
        raise BrowserRequired("No public HTTPS career page is configured")
    if urlsplit(url).hostname == "jobs.bendingspoons.com":
        from .bending_spoons import fetch_bending_spoons_roles

        return fetch_bending_spoons_roles(url, target["company"], country_code, maximum, search_priority=search_priority)
    from .google_careers import fetch_google_roles, is_google_search

    if is_google_search(url):
        return fetch_google_roles(url, country_code, maximum, fetch=fetch_url, search_priority=search_priority)
    parser, page_url = _parse_page(url)
    observed = dict(_structured_postings(parser, page_url))
    matches = [lead for lead in observed.values() if classify_location_country(lead["location"], country_code) == "MATCH"]
    visited = {canonicalize_url(page_url), *observed}
    requests = 0
    unresolved_details = False
    # Spend the fixed detail budget on visible engineering links first. Role
    # classification still runs on the actual posting in the normal pipeline.
    def link_label(href):
        return f"{parser.link_labels.get(href, '')} {href}"

    ordered_links = sorted(parser.links, key=lambda href: not _TECH_LINK.search(link_label(href)))
    if search_priority:
        ordered_links.sort(key=lambda href: search_priority.rank(link_label(href)), reverse=True)
    if parser.link_locations:
        ordered_links.sort(
            key=lambda href: classify_location_country(parser.link_locations.get(href), country_code) != "MATCH"
        )
    for href in ordered_links:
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
            unresolved_details = True
            continue
        detail_postings = list(_structured_postings(detail, detail_url))
        unresolved_details |= not detail_postings
        for exact_url, lead in detail_postings:
            if exact_url in observed:
                continue
            observed[exact_url] = lead
            if classify_location_country(lead["location"], country_code) == "MATCH":
                matches.append(lead)
    if not observed:
        raise BrowserRequired("Public career page contains no extractable exact postings")
    if not matches and unresolved_details:
        raise BrowserRequired("Some career posting details could not be read to establish country coverage")
    if search_priority:
        matches.sort(key=lambda lead: search_priority.rank(lead["title"], lead.get("description")), reverse=True)
    return matches[:maximum]
