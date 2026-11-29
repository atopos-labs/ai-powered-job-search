"""Country-specific recruiting sites used for discovery."""

import json
import re
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit


class BrowserRequired(RuntimeError):
    """The recruiting site needs a browser to discover exact postings."""


@cache
def _targets_by_country():
    path = Path(__file__).resolve().parents[1] / "catalog/international_employer_targets.json"
    return json.loads(path.read_text(encoding="utf-8"))["countries"]


def employer_targets(country):
    return _targets_by_country().get(country.upper(), ())


def ats_board(url):
    """Resolve only a tenant identified in the supplied official recruiting URL."""
    parsed = urlsplit(url or "")
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
        return None
    parts = parsed.path.strip("/").split("/")
    tenant_pattern = r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*" if parsed.hostname == "jobs.ashbyhq.com" else r"[A-Za-z0-9_-]+"
    if not re.fullmatch(tenant_pattern, parts[0]):
        return None
    provider = {
        "boards.greenhouse.io": "greenhouse", "job-boards.greenhouse.io": "greenhouse",
        "jobs.lever.co": "lever", "jobs.ashbyhq.com": "ashby",
        "careers.smartrecruiters.com": "smartrecruiters", "jobs.smartrecruiters.com": "smartrecruiters",
        "apply.workable.com": "workable",
    }.get(parsed.hostname)
    if provider == "workable" and parts[0].lower() in {"api", "j"}:
        return None
    if provider and parts[0].lower() not in {"embed", "explore", "jobs", "search"}:
        return provider, parts[0]
    if re.fullmatch(r"[\w-]+\.wd\d+\.myworkdayjobs\.com", parsed.hostname):
        site = parts[1] if len(parts) > 1 and re.fullmatch(r"[a-z]{2}-[A-Z]{2}", parts[0]) else parts[0]
        if re.fullmatch(r"[\w-]+", site) and not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", site):
            return "workday", f"https://{parsed.hostname}/{site}"
    return None
