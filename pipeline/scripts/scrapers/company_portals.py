#!/usr/bin/env python3
"""Company-portal emitters for proprietary career sites (no public ATS API).

Each emitter returns raw leads shaped for ingest.normalize_lead. Emitters do
plain-HTTP collection only: identity + URL + whatever text the portal serves.
Description-less leads become NEEDS_RESOLUTION (Stage-2 resolves them) — they
are never silently dropped and never gated without text.

Ported methods (MIT, with attribution):
  * Microsoft: ever-jobs source-company-microsoft (Eightfold/PCSX REST GET).
    Verified live 2026-09-22: plain GET, no auth/CSRF, 10/page.
  * Meta: ever-jobs source-company-meta (__NEXT_DATA__ parse). The current
    public job search renders its listings in the browser.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
import urllib.parse

from pipeline.schemas.employer_targets import BrowserRequired
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "scripts"))

from job_pipeline import fetch_json, fetch_url, strip_html  # noqa: E402

MS_PCSX_URL = "https://apply.careers.microsoft.com/api/pcsx/search"
MS_JOB_BASE = "https://jobs.careers.microsoft.com"
MS_PAGE_SIZE = 10
MS_PAGE_DELAY = 0.6  # polite: ever-jobs uses 500ms

META_JOBS_URL = "https://www.metacareers.com/jobs"


# -----------------------------------------------------------------------------
# Microsoft (Eightfold/PCSX) — verified live
# -----------------------------------------------------------------------------

def parse_microsoft_positions(payload: Any) -> List[Dict[str, Any]]:
    """Pure parser: PCSX search payload -> raw leads (no network)."""
    leads: List[Dict[str, Any]] = []
    inner = payload.get("data", payload) if isinstance(payload, dict) else {}
    positions = inner.get("positions") if isinstance(inner, dict) else None
    if not isinstance(positions, list):
        return leads
    for pos in positions:
        if not isinstance(pos, dict):
            continue
        name = pos.get("name")
        position_url = pos.get("positionUrl") or pos.get("canonicalPositionUrl")
        if not name or not position_url:
            continue
        if not str(position_url).startswith("http"):
            position_url = MS_JOB_BASE + str(position_url)
        locations = pos.get("locations") or pos.get("standardizedLocations") or []
        location = "; ".join(str(value) for value in locations if value) if locations else None
        posted = None
        for ts_key in ("postedTs", "creationTs"):
            ts_val = pos.get(ts_key)
            if isinstance(ts_val, (int, float)) and ts_val > 0:
                try:
                    stamp = ts_val / 1000.0 if ts_val > 10_000_000_000 else float(ts_val)
                    posted = dt.datetime.fromtimestamp(stamp, dt.timezone.utc).date().isoformat()
                except (OverflowError, OSError, ValueError):
                    posted = None
                break
        leads.append({
            "company": "Microsoft",
            "legal_employer_name": None,  # normalize_lead defaults to company (logged repair)
            "requisition_id": str(pos.get("displayJobId") or pos.get("atsJobId") or pos.get("id") or ""),
            "title": str(name),
            "location": str(location) if location else None,
            "apply_url": str(position_url),
            "description": None,  # PCSX search serves no description -> NEEDS_RESOLUTION
            "posted_at": posted,
            "salary": None,
            "source_name": "Microsoft Careers (PCSX)",
        })
    return leads


def fetch_microsoft_roles(query: str = "software engineer", location: str = "London", maximum: int = 30) -> List[Dict[str, Any]]:
    """Collect Microsoft leads via the public PCSX search API (read-only GET)."""
    import time

    leads: List[Dict[str, Any]] = []
    start = 0
    while len(leads) < maximum:
        params = urllib.parse.urlencode({
            "domain": "microsoft.com", "query": query, "location": location,
            "start": start, "sort_by": "timestamp",
        })
        data, _, error = fetch_json(f"{MS_PCSX_URL}?{params}")
        if error or not data:
            break
        batch = parse_microsoft_positions(data)
        if not batch:
            break
        leads.extend(batch)
        inner = data.get("data", data) if isinstance(data, dict) else {}
        total = inner.get("count") if isinstance(inner, dict) else None
        start += MS_PAGE_SIZE
        if isinstance(total, int) and start >= total:
            break
        time.sleep(MS_PAGE_DELAY)
    return leads[:maximum]


# -----------------------------------------------------------------------------
# Meta (__NEXT_DATA__) — best-effort, no regex (repo mandate: no `re` decisions)
# -----------------------------------------------------------------------------

def parse_meta_nextdata(html: str) -> List[Dict[str, Any]]:
    """Pure parser: metacareers jobs HTML -> raw leads via __NEXT_DATA__ (no network)."""
    leads: List[Dict[str, Any]] = []
    if not html or "__NEXT_DATA__" not in html:
        return leads
    marker = 'id="__NEXT_DATA__"'
    idx = html.find(marker)
    if idx < 0:
        return leads
    tag_end = html.find(">", idx)
    script_end = html.find("</script>", tag_end)
    if tag_end < 0 or script_end < 0:
        return leads
    try:
        payload = json.loads(html[tag_end + 1:script_end])
    except (json.JSONDecodeError, ValueError):
        return leads
    page_props = payload.get("props", {}).get("pageProps", {}) if isinstance(payload, dict) else {}
    jobs = page_props.get("jobs") or page_props.get("initialJobs") or []
    if not isinstance(jobs, list):
        return leads
    for job in jobs:
        if not isinstance(job, dict):
            continue
        job_id = job.get("id") or job.get("req_id")
        title = job.get("title")
        if not job_id or not title:
            continue
        locations = job.get("locations") or []
        location = ", ".join(str(x) for x in locations) if isinstance(locations, list) else job.get("location")
        url = job.get("url") if isinstance(job.get("url"), str) else None
        if url and not url.startswith("http"):
            url = "https://www.metacareers.com" + url
        if not url:
            url = f"https://www.metacareers.com/jobs/{job_id}"
        description = job.get("description")
        leads.append({
            "company": "Meta",
            "legal_employer_name": None,
            "requisition_id": str(job_id),
            "title": str(title),
            "location": str(location) if location else None,
            "apply_url": url,
            "description": strip_html(description) if isinstance(description, str) and description else None,
            "posted_at": job.get("posted_date"),
            "salary": None,
            "source_name": "Meta Careers (__NEXT_DATA__)",
        })
    return leads


def fetch_meta_roles(query: str = "software engineer", location: str = "London", maximum: int = 30) -> List[Dict[str, Any]]:
    """Collect Meta leads via server-rendered __NEXT_DATA__ (read-only GET).

    Raises when the returned page has no usable listing payload.
    """
    params = urllib.parse.urlencode({"q": query, "location": location})
    body, final_url, error = fetch_url(f"{META_JOBS_URL}?{params}")
    if error or not body:
        raise RuntimeError(f"Meta portal unreachable: {error or 'empty body'}")
    html = body.decode("utf-8", errors="replace") if isinstance(body, bytes) else str(body)
    leads = parse_meta_nextdata(html)
    if not leads and "__NEXT_DATA__" not in html:
        if urllib.parse.urlsplit(final_url or "").path.rstrip("/") == "/jobsearch":
            raise BrowserRequired("Meta redirected to its browser-rendered job search [META_BROWSER_REQUIRED]")
        raise RuntimeError("Meta Careers returned no job listing payload")
    return leads[:maximum]


PORTAL_EMITTERS = (
    {"name": "Microsoft Careers (PCSX)", "kind": "microsoft", "fetch": fetch_microsoft_roles},
    {"name": "Meta Careers (__NEXT_DATA__)", "kind": "meta", "fetch": fetch_meta_roles},
)
