"""Read active postings from the public Bending Spoons recruitment board."""

import json
import re
from urllib.parse import urlsplit

from pipeline.schemas.employer_targets import BrowserRequired
from pipeline.schemas.identity import strip_html

try:
    from ..safe_job_fetch import fetch_public_url
except ImportError:
    from safe_job_fetch import fetch_public_url


BOARD_HOST = "jobs.bendingspoons.com"
_NEXT_DATA = re.compile(rb'<script\b[^>]*\bid=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', re.S)


def _office_locations(job):
    locations = {}
    for office in job.get("officeLocations") or ():
        if not isinstance(office, dict) or not isinstance(office.get("country"), dict):
            continue
        title = office.get("title")
        country = office["country"]
        code = country.get("isoCode")
        name = country.get("name")
        if not all(isinstance(field, str) and field.strip() for field in (title, code, name)):
            continue
        qualifier = "UK" if code == "GB" else name
        city = title.strip().removesuffix(f" ({qualifier})")
        locations[f"{city}, {name}"] = "UK" if code == "GB" else code
    return locations


def _description(job):
    parts = [job.get("highLevelDescription")]
    for field in ("responsibilities", "requirements", "sellingPoints"):
        for part in job.get(field) or ():
            if isinstance(part, dict):
                parts.extend((part.get("title"), part.get("description")))
            else:
                parts.append(part)
    return " ".join(strip_html(part) for part in parts if isinstance(part, str) and part.strip()) or None


def fetch_bending_spoons_roles(url, company, country_code, maximum, *, search_priority=None):
    body, final_url, error = fetch_public_url(url, accept="text/html", retries=0, timeout_seconds=8)
    if error or not body or urlsplit(final_url or "").hostname != BOARD_HOST:
        raise BrowserRequired(f"Bending Spoons board could not be read ({error or 'empty or redirected page'})")
    try:
        match = _NEXT_DATA.search(body)
        jobs = json.loads(match[1])["props"]["pageProps"]["list"] if match else None
    except (KeyError, TypeError, ValueError, RecursionError):
        jobs = None
    if not isinstance(jobs, list):
        raise BrowserRequired("Bending Spoons board did not expose its posting list")

    roles = {}
    for job in jobs:
        if not isinstance(job, dict) or job.get("status") != "active" or job.get("isEvent"):
            continue
        requisition_id = job.get("id")
        title = job.get("jobTitle")
        if not isinstance(requisition_id, str) or not re.fullmatch(r"[a-f0-9]{24}", requisition_id):
            continue
        if not isinstance(title, str) or not title.strip():
            continue
        locations = _office_locations(job)
        if country_code not in locations.values():
            continue
        roles[requisition_id] = {
            "company": company,
            "legal_employer_name": None,
            "requisition_id": requisition_id,
            "title": title.strip(),
            "location": " / ".join(locations),
            "apply_url": f"https://{BOARD_HOST}/positions/{requisition_id}",
            "description": _description(job),
            "source_name": "Bending Spoons Careers",
        }
    results = list(roles.values())
    if search_priority:
        results.sort(key=lambda lead: search_priority.rank(lead["title"], lead["description"]), reverse=True)
    return results[:maximum]
