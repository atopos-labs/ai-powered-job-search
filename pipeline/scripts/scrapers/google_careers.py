"""Collect Google Careers openings from the public search page's rendered data."""

import json
import re
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pipeline.schemas.employer_targets import BrowserRequired
from pipeline.schemas.identity import strip_html

_RESULTS_PATH = "/about/careers/applications/jobs/results"
_HOST = "www.google.com"
_RESULTS_DATA = re.compile(r"AF_initDataCallback\(\s*\{\s*key:\s*'ds:1',\s*hash:\s*'[^']*',\s*data:\s*")
_DETAIL_PATH = re.compile(r"(?:/?about/careers/applications/|/)?jobs/results/(\d+)(-[a-z0-9-]+)?/?")
_MAX_PAGES = 3
_PAGE_SIZE = 20


def is_google_search(url):
    parsed = urlsplit(url)
    return (
        parsed.scheme == "https"
        and parsed.netloc == _HOST
        and parsed.path.rstrip("/") == _RESULTS_PATH
    )


class _JobLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = {}

    def handle_starttag(self, tag, attrs):
        if tag != "a" or not (href := dict(attrs).get("href")):
            return
        parsed = urlsplit(href)
        if parsed.netloc and (parsed.scheme != "https" or parsed.netloc != _HOST):
            return
        if match := _DETAIL_PATH.fullmatch(parsed.path):
            requisition, slug = match.groups()
            self.paths.setdefault(requisition, f"{_RESULTS_PATH}/{requisition}{slug or ''}")


def _search_page(html):
    marker = _RESULTS_DATA.search(html)
    if not marker:
        raise BrowserRequired("Google Careers search did not return its public results data")
    try:
        payload, _ = json.JSONDecoder().raw_decode(html, marker.end())
    except ValueError as error:
        raise BrowserRequired("Google Careers search data could not be parsed") from error
    if (
        not isinstance(payload, list)
        or len(payload) < 3
        or not isinstance(payload[0], list)
        or type(payload[2]) is not int
        or payload[2] < len(payload[0])
    ):
        raise BrowserRequired("Google Careers search data did not contain a results list")
    links = _JobLinks()
    links.feed(html)
    links.close()
    return payload[0], payload[2], links.paths


def _html_field(value):
    if isinstance(value, list) and len(value) >= 2 and isinstance(value[1], str):
        return strip_html(value[1]) or ""
    return ""


def _parse_role(row, paths, country_code):
    if not isinstance(row, list) or len(row) < 11 or not isinstance(row[7], str) or not row[7]:
        raise BrowserRequired("Google Careers result is missing employer or posting data")
    if row[7] != "Google":
        return None
    if not isinstance(row[9], list):
        raise BrowserRequired("Google Careers result is missing locations")
    locations = [
        entry for entry in row[9]
        if isinstance(entry, list) and len(entry) > 5
        and isinstance(entry[0], str) and entry[0].strip()
    ]
    if not any(entry[5] == country_code for entry in locations):
        if len(locations) != len(row[9]) or not locations or not all(
            isinstance(entry[5], str) and re.fullmatch(r"[A-Z]{2}", entry[5]) for entry in locations
        ):
            raise BrowserRequired("Google Careers result is missing explicit location countries")
        return None
    requisition, title = row[:2]
    qualifications = _html_field(row[4])
    if (
        not isinstance(requisition, str)
        or requisition not in paths
        or not isinstance(title, str)
        or not title.strip()
        or not qualifications
    ):
        raise BrowserRequired("Google Careers result is missing an exact job link, title, or qualifications")
    return {
        "company": row[7],
        "requisition_id": requisition,
        "title": title.strip(),
        "location": "; ".join(dict.fromkeys(entry[0] for entry in locations)),
        "apply_url": f"https://{_HOST}{paths[requisition]}",
        "description": "\n\n".join(filter(None, (qualifications, _html_field(row[10]), _html_field(row[3])))),
        "source_name": "Google Careers",
    }


def _fetch_search_page(url, fetch):
    body, final_url, error = fetch(
        url, accept="text/html,application/xhtml+xml", retries=0, timeout_seconds=8,
        max_bytes=2_000_000,
    )
    if error or not body or not is_google_search(final_url or url):
        raise BrowserRequired(f"Google Careers search could not be collected ({error or 'empty or redirected page'})")
    return _search_page(body.decode("utf-8", errors="replace"))


def fetch_google_roles(url, country_code, maximum, *, fetch, search_priority=None):
    """Return at most maximum exact job links observed in up to three results pages."""
    if maximum <= 0:
        return []
    country_code = "GB" if country_code.upper() == "UK" else country_code.upper()
    parsed = urlsplit(url)
    params = [(key, value) for key, value in parse_qsl(parsed.query) if key != "page"]
    roles = {}
    incomplete = None
    for page in range(1, _MAX_PAGES + 1):
        query = urlencode(params if page == 1 else [*params, ("page", page)])
        page_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, ""))
        try:
            rows, total, paths = _fetch_search_page(page_url, fetch)
            if not rows and total > (page - 1) * _PAGE_SIZE:
                raise BrowserRequired("Google Careers reported openings without returning the expected page")
        except BrowserRequired as error:
            incomplete = error
            break
        for row in rows:
            try:
                if role := _parse_role(row, paths, country_code):
                    roles.setdefault(role["requisition_id"], role)
            except BrowserRequired as error:
                incomplete = error
        if page * _PAGE_SIZE >= total or (len(roles) >= maximum and not search_priority):
            break
    else:
        incomplete = incomplete or BrowserRequired("More Google Careers results require review")
    if not roles and incomplete:
        raise incomplete
    ordered = list(roles.values())
    if search_priority:
        ordered.sort(key=lambda lead: search_priority.rank(lead["title"], lead["description"]), reverse=True)
    return ordered[:maximum]
