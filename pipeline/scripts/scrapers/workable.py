"""Collect exact postings from the public Workable job widget."""

import json
import re

from pipeline.schemas.identity import strip_html

if "." in __package__:
    from ..safe_job_fetch import fetch_public_url
else:
    from safe_job_fetch import fetch_public_url


# Workable returns all descriptions in one response, including large multi-office boards.
_MAX_WIDGET_RESPONSE_BYTES = 4 * 1024 * 1024


def _workable_location(job):
    locations = job.get("locations")
    if not isinstance(locations, list) or not locations:
        locations = [{"city": job.get("city"), "region": job.get("state"), "country": job.get("country")}]
    labels = []
    for location in locations:
        if not isinstance(location, dict) or location.get("hidden"):
            continue
        parts = (location.get("city"), location.get("region"), location.get("country"))
        label = ", ".join(dict.fromkeys(part.strip() for part in parts if isinstance(part, str) and part.strip()))
        if label:
            labels.append(label)
    return " / ".join(dict.fromkeys(labels)) or None


def fetch_workable_roles(tenant, company, legal_name):
    url = f"https://apply.workable.com/api/v1/widget/accounts/{tenant}"
    body, _, error = fetch_public_url(
        f"{url}?details=true", accept="application/json", retries=0,
        timeout_seconds=10, max_bytes=_MAX_WIDGET_RESPONSE_BYTES,
    )
    if error == "TIMEOUT":
        body, _, error = fetch_public_url(
            f"{url}?details=false", accept="application/json", retries=0,
            timeout_seconds=6, max_bytes=_MAX_WIDGET_RESPONSE_BYTES,
        )
    if error or body is None:
        raise RuntimeError(f"Workable board {tenant} unavailable: {error or 'empty response'}")
    try:
        data = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise RuntimeError(f"Workable board {tenant} unavailable: invalid JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise RuntimeError(f"Workable board {tenant} unavailable: unexpected response")

    roles = {}
    for job in data["jobs"]:
        if not isinstance(job, dict):
            continue
        shortcode = job.get("shortcode")
        title = job.get("title")
        if not isinstance(shortcode, str) or not re.fullmatch(r"[A-Za-z0-9]+", shortcode):
            continue
        if not isinstance(title, str) or not title.strip():
            continue
        sections = (job.get("description"), job.get("requirements"), job.get("benefits"))
        description = " ".join(strip_html(section) for section in sections if isinstance(section, str) and section)
        location = _workable_location(job)
        if shortcode in roles:
            if description and not roles[shortcode]["description"]:
                roles[shortcode]["description"] = description
            merged = filter(None, (roles[shortcode]["location"], location))
            roles[shortcode]["location"] = " / ".join(dict.fromkeys(
                label for locations in merged for label in locations.split(" / ")
            )) or None
            continue
        roles[shortcode] = {
            "company": company,
            "legal_employer_name": legal_name,
            "title": title,
            "requisition_id": shortcode,
            "location": location,
            "apply_url": f"https://apply.workable.com/{tenant}/j/{shortcode}/",
            "description": description or None,
            "posted_at": job.get("published_on"),
            "source_name": f"{company} Careers",
        }
    return list(roles.values())
