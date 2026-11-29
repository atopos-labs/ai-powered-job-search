#!/usr/bin/env python3
"""Unified Multi-Country Job Discovery Engine.

Discovers, verifies, gates, and persists application-eligible software engineering
roles across international tech hubs (UK, Netherlands, Germany, Canada, Ireland, Australia, etc.)
using official direct ATS APIs (Greenhouse, Ashby, Lever, SmartRecruiters, Amazon).
"""

from __future__ import annotations

from workspace_runtime import runtime_pipeline, initialize_workspace
initialize_workspace()

try:
    from .http_client import open_url
except ImportError:
    from http_client import open_url

import typer
try:
    from .cli_support import run_cli, cli_error, Seniority, emit_discovery_preview
except ImportError:
    from cli_support import run_cli, cli_error, Seniority, emit_discovery_preview

import datetime as dt
from functools import partial
from urllib.parse import urlencode, urlsplit
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent
PIPELINE_ROOT = runtime_pipeline()
sys.path.append(str(ROOT / "scripts"))

from job_pipeline import (
    canonicalize_url,
    date_today,
    fetch_json,
    fetch_url,
    iso_now,
    json_file_lock,
    transact_json_files,
    load_registry,
    load_uk_sponsors,
    markdown_report,
    merge_into_registry,
    read_json,
    registry_records,
    resolve_run_paths,
    strip_html,
    write_json,
)

from ingest import (
    build_manifest,
    collect_isolated,
    classify_location_country,
    gate_leads,
    initialize_role_audit,
    reject_histogram,
    role_audit_path,
)
from candidate_config import load_candidate_profile
from pipeline.schemas.markets import COUNTRY_MARKETS
from pipeline.schemas.search_priority import SearchPriority
from pipeline.schemas.normalization import _location_value_text
from scrapers.company_portals import fetch_meta_roles, fetch_microsoft_roles
from pipeline.schemas.employer_targets import ats_board, employer_targets, BrowserRequired

TODAY = date_today()

# -----------------------------------------------------------------------------
# Country-Specific ATS Board Catalogs
# -----------------------------------------------------------------------------

COUNTRY_CONFIG: Dict[str, Dict[str, Any]] = {
    "NL": {
        "name": "Netherlands",
        "currency": "€",
        "visa_pathway": "Highly Skilled Migrant (IND Recognized Sponsor / 30% Ruling)",
        "greenhouse": {
            "miro": ("Miro", "Miro B.V."),
            "elastic": ("Elastic", "Elasticsearch B.V."),
            "databricks": ("Databricks", "Databricks B.V."),
            "backbase": ("Backbase", "Backbase B.V."),
            "bunq": ("bunq", "bunq B.V."),
            "bird": ("Bird (MessageBird)", "MessageBird B.V."),
            "bynder": ("Bynder", "Bynder B.V."),
            "mollie": ("Mollie", "Mollie B.V."),
            "catawiki": ("Catawiki", "Catawiki B.V."),
            "tiqets": ("Tiqets", "Tiqets International B.V."),
            "swapfiets": ("Swapfiets", "Swapfiets Netherlands B.V."),
            "reddit": ("Reddit", "Reddit Netherlands B.V."),
            "uber": ("Uber", "Uber B.V."),
            "stripe": ("Stripe", "Stripe Netherlands B.V."),
        },
        "ashby": {
            "monumental": ("Monumental", "Monumental Technologies B.V.", "monumental"),
        },
        "smartrecruiters": {
            "wearewaes": ("WAES", "WAES B.V."),
        },
        "lever": {
            "adyen": ("Adyen", "Adyen N.V."),
        },
    },
    "DE": {
        "name": "Germany",
        "currency": "€",
        "visa_pathway": "EU Blue Card",
        "greenhouse": {
            "deliveryhero": ("Delivery Hero", "Delivery Hero SE"),
            "n26": ("N26", "N26 Bank AG"),
            "traderepublic": ("Trade Republic", "Trade Republic Bank GmbH"),
            "personio": ("Personio", "Personio SE & Co. KG"),
            "celonis": ("Celonis", "Celonis SE"),
            "hellofresh": ("HelloFresh", "HelloFresh SE"),
            "flixbus": ("FlixBus", "Flix SE"),
            "tier": ("Tier Mobility", "Tier Mobility SE"),
            "grover": ("Grover", "Grover Group GmbH"),
            "blinkist": ("Blinkist", "Blinks Labs GmbH"),
            "deepl": ("DeepL", "DeepL SE"),
            "datadog": ("Datadog", "Datadog Germany GmbH"),
            "elastic": ("Elastic", "Elasticsearch GmbH"),
            "stripe": ("Stripe", "Stripe Germany GmbH"),
        },
        "ashby": {},
        "smartrecruiters": {},
        "lever": {
            "zalando": ("Zalando", "Zalando SE"),
        },
    },
    "CA": {
        "name": "Canada",
        "currency": "$",
        "visa_pathway": "Global Talent Stream (GTS) / LMIA",
        "greenhouse": {
            "wealthsimple": ("Wealthsimple", "Wealthsimple Technologies Inc."),
            "hopper": ("Hopper", "Hopper Inc."),
            "1password": ("1Password", "AgileBits Inc."),
            "clio": ("Clio", "Themis Solutions Inc."),
            "snowflake": ("Snowflake", "Snowflake Computing Canada Inc."),
            "datadog": ("Datadog", "Datadog Canada Inc."),
            "stripe": ("Stripe", "Stripe Canada Inc."),
        },
        "ashby": {
            "cohere": ("Cohere", "Cohere Inc.", "cohere"),
        },
        "smartrecruiters": {},
        "lever": {},
        "amazon_code": "CAN",
    },
    "IE": {
        "name": "Ireland",
        "currency": "€",
        "visa_pathway": "Critical Skills Employment Permit (CSEP)",
        "greenhouse": {
            "stripe": ("Stripe", "Stripe Payments Ireland Limited"),
            "intercom": ("Intercom", "Intercom Software Ireland Limited"),
            "datadog": ("Datadog", "Datadog Ireland Limited"),
            "mongodb": ("MongoDB", "MongoDB Ireland Limited"),
            "workhuman": ("Workhuman", "Globoforce Limited"),
            "toast": ("Toast", "Toast Systems Ireland Limited"),
            "personio": ("Personio", "Personio Ireland Limited"),
        },
        "ashby": {},
        "smartrecruiters": {},
        "lever": {
            "tiktok": ("TikTok", "TikTok Information Technologies Ireland Limited"),
        },
    },
    "UK": {
        "name": "United Kingdom",
        "currency": "Â£",
        "visa_pathway": "Skilled Worker Visa (Home Office Sponsor)",
        "greenhouse": {
            "deliveroo": ("Deliveroo", "Roofoods Ltd"),
            "wayve": ("Wayve", "Wayve Technologies Ltd"),
            "monzo": ("Monzo", "Monzo Bank Ltd"),
            "wheely": ("Wheely", "Wheely Technologies Ltd"),
            "robinhood": ("Robinhood", "Robinhood U.K Ltd."),
            "stripe": ("Stripe", "Stripe Payments UK Ltd"),
            "janestreet": ("Jane Street", "Jane Street Europe Limited"),
            "jumptrading": ("Jump Trading", "Jump Trading International Limited"),
            "datadog": ("Datadog", "Datadog Ireland Limited"),
            "gocardless": ("GoCardless", "GoCardless Ltd"),
            "truelayer": ("TrueLayer", "TrueLayer Limited"),
            "cleo": ("Cleo", "Cleo AI Ltd"),
            "graphcore": ("Graphcore", "Graphcore Limited"),
            "elastic": ("Elastic", "Elasticsearch Limited"),
            "canonical": ("Canonical", "Canonical UK Limited"),
            "mongodb": ("MongoDB", "MongoDB UK Limited"),
            "reddit": ("Reddit", "Reddit UK Ltd"),
            "twilio": ("Twilio", "Twilio UK Limited"),
            "tide": ("Tide", "Tide Platform Ltd"),
            "sumup": ("SumUp", "SumUp Payments Limited"),
            "intercom": ("Intercom", "Intercom Software UK Limited"),
            "figma": ("Figma", "Figma UK Limited"),
        },
        "ashby": {
            "checkout": ("Checkout.com", "Checkout Ltd", "checkout.com"),
            "thoughtmachine": ("Thought Machine", "Thought Machine Group Limited", "thought-machine"),
            "synthesia": ("Synthesia", "Synthesia Limited", "synthesia"),
            "paddle": ("Paddle", "Paddle.com Market Limited", "paddle"),
            "oaknorth": ("OakNorth", "OakNorth Bank plc", "oaknorth"),
            "marshmallow": ("Marshmallow", "Marshmallow Technology Limited", "marshmallow"),
            "zilch": ("Zilch", "Zilch Technology Limited", "zilch"),
            "improbable": ("Improbable", "Improbable Worlds Limited", "improbable"),
        },
        "smartrecruiters": {
            "wise": ("Wise", "Wise Payments Limited"),
        },
        "lever": {
            "palantir": ("Palantir", "Palantir Technologies UK Limited"),
        },
        "amazon_code": "GBR",
    },
    "AU": {
        "name": "Australia",
        "currency": "$",
        "visa_pathway": "TSS 482 / Global Talent",
        "greenhouse": {
            "datadog": ("Datadog", "Datadog Australia Pty Ltd"),
            "elastic": ("Elastic", "Elastic Australia Pty Ltd"),
            "mongodb": ("MongoDB", "MongoDB Australia Pty Ltd"),
            "stripe": ("Stripe", "Stripe Australia Pty Ltd"),
            "intercom": ("Intercom", "Intercom Software Australia Pty Ltd"),
            "reddit": ("Reddit", "Reddit Australia Pty Ltd"),
        },
        "ashby": {},
        "smartrecruiters": {
            "wise": ("Wise", "Wise Australia Pty Ltd"),
        },
        "lever": {
            "palantir": ("Palantir", "Palantir Technologies Australia Pty Ltd"),
        },
        "amazon_code": "AUS",
    },
}


# Location country is a deterministic source-scope gate. Jev still decides
# role family, seniority, guidance, fit, and sponsorship evidence. Some ATS
# APIs expose a whole-company board, so their payloads may be broad; only
# explicit target-country roles pass collection into the model gates.


# -----------------------------------------------------------------------------
# Direct ATS Fetchers
# -----------------------------------------------------------------------------

# Aggregate boards contain descriptions for all countries in one response.
BOARD_MAX_BYTES = 16_000_000


def fetch_greenhouse_roles(
    board: str, company: str, legal_name: str
) -> List[Dict[str, Any]]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"
    data, _, error = fetch_json(url, max_bytes=BOARD_MAX_BYTES)
    if error or not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise RuntimeError(f"Greenhouse board {board} unavailable: {error or 'unexpected response'}")

    results = []
    for job in data.get("jobs", []):
        title = job.get("title", "")
        location = job.get("location")
        loc_name = location.get("name", "") if isinstance(location, dict) else ""

        desc = strip_html(job.get("content"))
        posting_url = job.get("absolute_url") or f"https://job-boards.greenhouse.io/{board}/jobs/{job.get('id')}"
        if posting_url.startswith("http://www.squarespace.com/about/careers?"):
            posting_url = "https://" + posting_url.removeprefix("http://")
        results.append({
            "company": company,
            "legal_employer_name": legal_name,
            "requisition_id": str(job.get("id")),
            "title": title,
            "location": loc_name or None,
            "apply_url": posting_url,
            "description": desc,
            "posted_at": None,
            "source_name": f"{company} Careers",
        })
    return results


def fetch_ashby_roles(
    slug: str, company: str, legal_name: str
) -> List[Dict[str, Any]]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    data, _, error = fetch_json(url, max_bytes=BOARD_MAX_BYTES)
    if error or not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise RuntimeError(f"Ashby board {slug} unavailable: {error or 'unexpected response'}")

    results = []
    for job in data.get("jobs", []):
        if job.get("isListed") is False:
            continue
        title = job.get("title", "")
        locations = [job.get("location") or job.get("locationName"), job.get("address")]
        for extra in job.get("secondaryLocations") or []:
            if isinstance(extra, dict):
                locations.extend([extra.get("location"), extra.get("address")])
        loc_str = _location_value_text(locations)

        desc = strip_html(job.get("descriptionPlain") or job.get("descriptionHtml") or "")
        apply_url = job.get("jobUrl") or job.get("applyUrl") or f"https://jobs.ashbyhq.com/{slug}/{job.get('id')}"
        results.append({
            "company": company,
            "legal_employer_name": legal_name,
            "requisition_id": str(job["id"]) if job.get("id") else None,
            "title": title,
            "location": loc_str.strip() or None,
            "apply_url": apply_url,
            "description": desc,
            "posted_at": job.get("publishedAt"),
            "source_name": f"{company} Careers",
        })
    return results


def fetch_smartrecruiters_roles(
    company_slug: str, company: str, legal_name: str, country_code: str,
    maximum: int, visa_rules: Optional[Dict[str, Any]] = None, search_priority=None,
) -> List[Dict[str, Any]]:
    country_filter = {"UK": "gb"}.get(country_code.upper(), country_code.lower())
    url = f"https://api.smartrecruiters.com/v1/companies/{company_slug}/postings?country={country_filter}&limit=100"
    data, _, error = fetch_json(url)
    if error or not isinstance(data, dict) or not data.get("content"):
        # Retry without country filter and filter client-side
        url = f"https://api.smartrecruiters.com/v1/companies/{company_slug}/postings?limit=100"
        data, _, error = fetch_json(url)
        if error or not isinstance(data, dict) or not isinstance(data.get("content"), list):
            raise RuntimeError(f"SmartRecruiters board {company_slug} unavailable: {error or 'unexpected response'}")

    results = []
    target_detail_count = 0
    jobs = data["content"]
    if search_priority:
        jobs = sorted(jobs, key=lambda job: search_priority.rank(job.get("name")), reverse=True)
    for job in jobs:
        title = job.get("name", "")
        location = job.get("location")
        location = location if isinstance(location, dict) else {}
        city = location.get("city", "")
        country = location.get("country", "")
        code = str(country).upper()
        market = COUNTRY_MARKETS.get("UK" if code == "GB" else code, {})
        loc_str = f"{city}, {market.get('name', country)}".strip(", ")

        if not job.get("id"):
            continue
        req_id = str(job["id"])
        posting_url = f"https://jobs.smartrecruiters.com/{company_slug}/{req_id}"
        desc = ""
        is_target_country = classify_location_country(loc_str, country_code, visa_rules) == "MATCH"
        if is_target_country and target_detail_count < maximum:
            target_detail_count += 1
            detail_url = f"https://api.smartrecruiters.com/v1/companies/{company_slug}/postings/{req_id}"
            detail, _, det_err = fetch_json(detail_url)
            if detail and not det_err:
                ad = detail.get("jobAd") or {}
                sections = ad.get("sections") or {} if isinstance(ad, dict) else {}
                desc = ad if isinstance(ad, str) else " ".join(str(section.get("text") or "") for section in sections.values() if isinstance(section, dict))
                desc += " " + " ".join(str(detail.get(f) or "") for f in ("description", "qualifications", "additionalInformation"))
                posting_url = detail.get("postingUrl") or posting_url
        desc = strip_html(desc)

        results.append({
            "company": company,
            "legal_employer_name": legal_name,
            "requisition_id": req_id,
            "title": title,
            "location": loc_str or None,
            "apply_url": posting_url,
            "description": desc,
            "posted_at": job.get("releasedDate"),
            "source_name": f"{company} Careers",
        })
    return results


def fetch_lever_roles(
    slug: str, company: str, legal_name: str
) -> List[Dict[str, Any]]:
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    data, _, error = fetch_json(url, max_bytes=BOARD_MAX_BYTES)
    if error or not isinstance(data, list):
        raise RuntimeError(f"Lever board {slug} unavailable: {error or 'unexpected response'}")

    results = []
    for job in data:
        title = job.get("text", "")
        categories = job.get("categories")
        loc_str = _location_value_text([categories.get("location"), categories.get("allLocations")]) if isinstance(categories, dict) else ""

        desc = strip_html(job.get("descriptionPlain") or job.get("description") or "")
        results.append({
            "company": company,
            "legal_employer_name": legal_name,
            "requisition_id": str(job.get("id")),
            "title": title,
            "location": loc_str or None,
            "apply_url": job.get("hostedUrl"),
            "description": desc,
            "posted_at": None,
            "source_name": f"{company} Careers",
        })
    return results


def fetch_amazon_roles(country_iso3: str, country_code: str, maximum: int, search_priority=None) -> List[Dict[str, Any]]:
    results = []
    for offset in range(0, 80, 20):
        url = (
            f"https://www.amazon.jobs/en/search.json?category%5B%5D=software-development&country={country_iso3}"
            f"&result_limit=20&offset={offset}"
        )
        data, _, error = fetch_json(url)
        if error or not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            if results:
                break
            raise RuntimeError(f"Amazon Jobs unavailable: {error or 'unexpected response'}")
        for job in data.get("jobs", []):
            title = job.get("title", "")
            req_id = str(job.get("id_icims") or "")
            if not req_id:
                continue
            loc = job.get("location") or None
            results.append({
                "company": f"Amazon {country_code.upper()}",
                "legal_employer_name": job.get("legal_employer_name") or None,
                "requisition_id": req_id,
                "title": title,
                "location": loc,
                "apply_url": f"https://www.amazon.jobs/en/jobs/{req_id}",
                "description": strip_html(job.get("description") or job.get("basic_qualifications") or ""),
                "posted_at": job.get("posted_date"),
                "source_name": f"Amazon Jobs {country_code.upper()}",
            })
            if search_priority is None and len(results) >= maximum:
                return results
        if len(data["jobs"]) < 20:
            break
    if search_priority:
        results.sort(key=lambda job: search_priority.rank(job["title"], job.get("description")), reverse=True)
    return results[:maximum]


BOOKING_CAREERS_URL = "https://jobs.booking.com/booking/jobs"


def fetch_booking_roles(country_code: str) -> List[Dict[str, Any]]:
    """Collect the public results used by Booking.com's official job search."""
    results = {}
    page_size = 50
    country = COUNTRY_MARKETS[country_code]["name"]
    for page in range(1, 11):
        params = urlencode({"country": country, "page": page, "limit": page_size})
        payload, _, error = fetch_json(f"https://jobs.booking.com/api/jobs?{params}", max_bytes=BOARD_MAX_BYTES)
        if error or not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise RuntimeError(f"Booking.com job search unavailable: {error or 'unexpected response'}")
        for entry in payload["jobs"]:
            job = entry.get("data") if isinstance(entry, dict) else None
            if not isinstance(job, dict) or job.get("searchable") is False or job.get("applyable") is False:
                continue
            slug = str(job.get("slug") or "")
            title = job.get("title")
            if not slug.isascii() or not slug.isdigit() or not isinstance(title, str) or not title.strip():
                continue
            language = job.get("language")
            query = "?" + urlencode({"lang": language.lower()}) if isinstance(language, str) and language else ""
            location = _location_value_text([job.get("full_location") or job, job.get("additional_locations")])
            results.setdefault(slug, {
                "company": "Booking.com",
                "requisition_id": str(job.get("req_id") or slug),
                "title": title,
                "location": location or None,
                "apply_url": f"{BOOKING_CAREERS_URL}/{slug}{query}",
                "description": strip_html(job.get("description") or ""),
                "posted_at": job.get("posted_date"),
                "source_name": "Booking.com Careers",
            })
        total = payload.get("totalCount")
        if not payload["jobs"] or (isinstance(total, int) and page_size * page >= total):
            return list(results.values())
        if total is None and len(payload["jobs"]) < page_size:
            return list(results.values())
    raise BrowserRequired("Booking.com job search exceeded the HTTP pagination budget")


def parse_workday_postings(base_url: str, payload: Any, company: str, country_code: str) -> List[Dict[str, Any]]:
    """Pure parser: Workday CXS jobs payload -> raw leads (no network)."""
    leads: List[Dict[str, Any]] = []
    postings = payload.get("jobPostings") if isinstance(payload, dict) else None
    if not isinstance(postings, list):
        return leads
    for job in postings:
        if not isinstance(job, dict):
            continue
        title = job.get("title")
        path = job.get("externalPath")
        if not title or not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
            continue
        bullets = job.get("bulletFields") or []
        desc = " ".join(str(b) for b in bullets if isinstance(b, str) and str(b).strip())
        locations = job.get("locationsText") or job.get("locations") or ""
        leads.append({
            "company": company,
            "legal_employer_name": None,
            "requisition_id": str(job.get("jobReqId") or job.get("id") or ""),
            "title": str(title),
            "location": str(locations) if locations else None,
            "apply_url": (
                base_url.rstrip("/") + str(path) if str(path).startswith("/job/")
                else f"https://{urlsplit(base_url).netloc}{path}"
            ),
            "description": strip_html(desc) if desc else None,
            "posted_at": job.get("postedOn"),
            "salary": None,
            "source_name": f"{company} Careers (Workday)",
        })
    return leads


def fetch_workday_roles(
    tenant_url: str, company: str, country_code: str, maximum: int, search_priority=None,
) -> List[Dict[str, Any]]:
    """Collect leads from a Workday tenant (read-only POST, public CXS API).

    tenant_url looks like https://{co}.wd{N}.myworkdayjobs.com/{site}.
    Raises on failure so collect_isolated records an explicit FAILED source.
    """
    import json as _json
    import urllib.request as _request
    from urllib.error import HTTPError

    bits = tenant_url.rstrip("/").rsplit("/", 1)
    if len(bits) != 2:
        raise RuntimeError(f"Bad Workday tenant URL: {tenant_url}")
    base, site = bits
    host_bits = base.split("//", 1)[-1].split(".", 1)[0]
    endpoint = f"{base}/wday/cxs/{host_bits}/{site}/jobs"
    results: List[Dict[str, Any]] = []
    offset = 0
    facets = {}
    has_unknown_location = False
    for _ in range(11):
        body = _json.dumps({"appliedFacets": facets, "limit": 20, "offset": offset, "searchText": ""}).encode("utf-8")
        req = _request.Request(endpoint, data=body, headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        })
        try:
            with open_url(req, timeout=25) as resp:
                payload = _json.loads(resp.read().decode("utf-8", errors="replace"))
        except HTTPError as exc:
            if exc.code in {403, 429}:
                raise BrowserRequired(f"Workday refused HTTP access ({exc.code}); verify the official career board") from exc
            raise RuntimeError(f"Workday tenant unreachable: {str(exc)[:150]}") from exc
        except Exception as exc:
            raise RuntimeError(f"Workday tenant unreachable: {str(exc)[:150]}")
        if not isinstance(payload, dict) or not isinstance(payload.get("jobPostings"), list):
            raise RuntimeError("Workday tenant returned an unexpected jobs response")
        if offset == 0 and not facets:
            for facet in payload.get("facets", []):
                if facet.get("facetParameter") != "locationCountry":
                    continue
                country_name = COUNTRY_MARKETS[country_code]["name"]
                country_names = {country_name.casefold()}
                if country_code == "NL":
                    country_names.update({"the netherlands", "nederland"})
                values = [option["id"] for option in facet.get("values", []) if option.get("id")
                          and str(option.get("descriptor") or "").strip().casefold() in country_names]
                if values:
                    facets = {"locationCountry": values}
                    break
            if facets:
                continue  # Reload page zero with the tenant's country filter.
        batch = parse_workday_postings(tenant_url, payload, company, country_code)
        for lead in batch:
            status = classify_location_country(lead["location"], country_code)
            if status == "MATCH":
                results.append(lead)
            has_unknown_location |= status == "UNKNOWN"
        total = payload.get("total", payload.get("totalCount"))
        offset += 20
        if len(payload["jobPostings"]) < 20 or (isinstance(total, int) and offset >= total):
            break
        if len(results) >= maximum and not search_priority:
            break
    else:
        if not results:
            raise BrowserRequired("Workday pagination budget exhausted before country coverage could be established")
    if not results and has_unknown_location:
        raise BrowserRequired("Workday listing locations need review to establish country coverage")
    if search_priority:
        results.sort(key=lambda lead: search_priority.rank(lead["title"], lead.get("description")), reverse=True)
    return results[:maximum]


# -----------------------------------------------------------------------------
# Main Discovery Pipeline Runner
# -----------------------------------------------------------------------------

def _name_only_target(company):
    raise BrowserRequired(f"Find the official recruiting site for {company}.")


def international_emitters(country, country_meta, maximum, visa_rules, existing, search_priority=None):
    from scrapers.international_portals import fetch_career_site
    from scrapers.workable import fetch_workable_roles

    configured_boards = {ats_board(source["url"]) for source in existing}
    output = []
    for target in employer_targets(country):
        company = target["company"]
        url = target.get("careers_url") or ""
        if company.casefold() in {"meta", "microsoft"}:
            continue  # Dedicated country-scoped collectors already cover both.
        if company == "Amazon" and country_meta.get("amazon_code"):
            continue
        board = ats_board(url)
        if board and board in configured_boards:
            continue
        source_type = "international_career_site"
        if board:
            configured_boards.add(board)
            provider, tenant = board
            source_type = "direct_ats"
            if provider == "workday":
                fetch = partial(fetch_workday_roles, tenant, company, country, maximum, search_priority)
            elif provider == "smartrecruiters":
                fetch = partial(fetch_smartrecruiters_roles, tenant, company, None, country, maximum, visa_rules, search_priority)
            else:
                fetch_board = {
                    "greenhouse": fetch_greenhouse_roles, "lever": fetch_lever_roles,
                    "ashby": fetch_ashby_roles, "workable": fetch_workable_roles,
                }[provider]
                fetch = partial(fetch_board, tenant, company, None)
        elif url == BOOKING_CAREERS_URL and company == "Booking.com":
            source_type = "direct_career_portal"
            fetch = partial(fetch_booking_roles, country)
        elif url:
            fetch = partial(fetch_career_site, target, country, maximum, search_priority=search_priority)
        else:
            fetch = partial(_name_only_target, company)
        output.append({"name": company, "url": url, "type": source_type, "fetch": fetch})
    return output


def run_discovery(
    country_code: str,
    max_per_source: int = 50,
    guidance_prompt: Optional[str] = None,
    level: Optional[str] = "SENIOR",
    dry_run: bool = False,
    funded_count: int = 0,
    audit_rejections: bool = False,
    audit_id: Optional[str] = None,
) -> Dict[str, Any]:
    country_code = country_code.strip().upper()
    market = COUNTRY_MARKETS.get(country_code)
    if market is None:
        print(f"[ERROR] Unsupported country {country_code!r}. Choose from {', '.join(COUNTRY_MARKETS)}.")
        return {"status": "FAILED", "error": "Unsupported country"}
    country_slug = country_code.lower()
    country_meta = COUNTRY_CONFIG.get(country_code, {})
    country_name = market["name"]

    print(f"🚀 [DISCOVERY_ENGINE] Initializing Discovery for {country_name} ({country_code})...")
    print(f"🎯 Seniority Level: {level or 'SENIOR'} | Retaining all eligible roles")
    print(f"🛂 {market['visa_type']}: {market['description']}")
    if guidance_prompt:
        print(f"\U0001f4dd Guidance: {guidance_prompt}")
    print("\u2550" * 70)

    audit_path = role_audit_path(country_code, audit_id) if audit_rejections and not dry_run else None
    if audit_path is not None:
        initialize_role_audit(audit_path)
        print(f"[ROLE_AUDIT] Recording every Stage 1 role decision: {audit_path}", flush=True)

    # Load shared configurations (candidate via AIHawk-style split loader;
    # work_preferences.json + secrets.local.json are optional overlays).
    candidate_profile = load_candidate_profile(PIPELINE_ROOT / "config")
    search_priority = SearchPriority.from_profile(candidate_profile, level)
    search_policy = read_json(PIPELINE_ROOT / "config" / "search_policy.json")
    visa_rules = read_json(PIPELINE_ROOT / "config" / "visa_rules.json")

    # The UK register feeds the capability gate. Curated country evidence is
    # attached separately by make_record for review.
    sponsor_lookup: set[str] = set()
    sponsor_source: Optional[str] = None
    if country_code == "UK":
        sponsor_lookup, sponsor_source = load_uk_sponsors(PIPELINE_ROOT / "jobs" / "evidence")
        if not sponsor_lookup:
            print("⚠ No UK sponsor-register snapshot found; UK employer capability will remain unverified.", flush=True)

    inspected_leads: List[Dict[str, Any]] = []
    source_coverage: List[Dict[str, Any]] = []

    # Accurate staged progress: PLAN announces the true collect total upfront
    # so the bar + ETA are exact from the first second (no estimates).
    # Unified collection: every portal is an emitter; one dead source can
    # never kill the run (ingest.collect_isolated records CHECKED/FAILED).
    def _mk(fetch, *args, **kwargs):
        return lambda: fetch(*args, **kwargs)

    gh_boards = country_meta.get("greenhouse", {})
    ashby_boards = country_meta.get("ashby", {})
    sr_boards = country_meta.get("smartrecruiters", {})
    lever_boards = country_meta.get("lever", {})
    target_names = {target["company"].casefold() for target in employer_targets(country_code)}
    amazon_code = country_meta.get("amazon_code")
    if not amazon_code and "amazon" in target_names:
        amazon_code = {"DE": "DEU", "ES": "ESP", "IE": "IRL", "IT": "ITA", "LU": "LUX", "ZA": "ZAF"}.get(country_code)
    emitters = []
    for _board, (_co, _legal) in gh_boards.items():
        emitters.append({
            "name": f"{_co} (Greenhouse)",
            "url": f"https://job-boards.greenhouse.io/{_board}",
            "type": "direct_ats",
            "fetch": _mk(fetch_greenhouse_roles, _board, _co, _legal),
        })
    for _key, (_co, _legal, _slug) in ashby_boards.items():
        emitters.append({
            "name": f"{_co} (Ashby)",
            "url": f"https://jobs.ashbyhq.com/{_slug}",
            "type": "direct_ats",
            "fetch": _mk(fetch_ashby_roles, _slug, _co, _legal),
        })
    for _slug, (_co, _legal) in sr_boards.items():
        emitters.append({
            "name": f"{_co} (SmartRecruiters)",
            "url": f"https://jobs.smartrecruiters.com/{_slug}",
            "type": "direct_ats",
            "fetch": _mk(fetch_smartrecruiters_roles, _slug, _co, _legal, country_code, max_per_source, visa_rules, search_priority),
        })
    for _slug, (_co, _legal) in lever_boards.items():
        emitters.append({
            "name": f"{_co} (Lever)",
            "url": f"https://jobs.lever.co/{_slug}",
            "type": "direct_ats",
            "fetch": _mk(fetch_lever_roles, _slug, _co, _legal),
        })
    if amazon_code:
        emitters.append({
            "name": f"Amazon Jobs {country_code}",
            "url": f"https://www.amazon.jobs/en/search?country={amazon_code}",
            "type": "direct_career_portal",
            "fetch": _mk(fetch_amazon_roles, amazon_code, country_code, max_per_source, search_priority),
        })
    # Proprietary company portals (no public ATS API). Description-less leads
    # become NEEDS_RESOLUTION for Stage-2; bot-screened portals record FAILED.
    if country_meta or "microsoft" in target_names:
        emitters.append({
            "name": "Microsoft Careers (PCSX)",
            "url": "https://jobs.careers.microsoft.com/",
            "type": "company_portal",
            "fetch": _mk(fetch_microsoft_roles, "software engineer", country_name, max_per_source),
        })
    if country_meta or "meta" in target_names:
        emitters.append({
            "name": "Meta Careers (__NEXT_DATA__)",
            "url": "https://www.metacareers.com/jobs",
            "type": "company_portal",
            "fetch": _mk(fetch_meta_roles, "software engineer", country_name, max_per_source),
        })
    _funded_targets: list = []
    if funded_count and funded_count > 0:
        # Funded-company discovery (zero-token): recently-funded startups
        # resolved to catalog ATS boards become ordinary emitters.
        try:
            from funded_discovery import funded_employer_targets
            _funded = funded_employer_targets(funded_count)
            _funded_targets = _funded.get("targets", [])
            _funded_total = len(_funded_targets) + len(_funded.get("unresolved", []))
            print(f"💰 [FUNDED] {len(_funded_targets)} boards resolved from "
                  f"{_funded_total} funded companies "
                  f"({_funded.get('skipped_posts', 0)} feed posts skipped).")
        except Exception as _ferr:
            print(f"   ⚠ Funded discovery failed in isolation: {str(_ferr)[:150]}")
        for _t in _funded_targets:
            _ats, _slug, _co = _t["ats"], _t["slug"], _t["company"]
            if _ats == "greenhouse":
                emitters.append({"name": f"{_co} (Greenhouse, funded)", "url": f"https://job-boards.greenhouse.io/{_slug}",
                                 "type": "funded_discovery", "fetch": _mk(fetch_greenhouse_roles, _slug, _co, _co)})
            elif _ats == "ashby":
                emitters.append({"name": f"{_co} (Ashby, funded)", "url": f"https://jobs.ashbyhq.com/{_slug}",
                                 "type": "funded_discovery", "fetch": _mk(fetch_ashby_roles, _slug, _co, _co)})
            elif _ats == "lever":
                emitters.append({"name": f"{_co} (Lever, funded)", "url": f"https://jobs.lever.co/{_slug}",
                                 "type": "funded_discovery", "fetch": _mk(fetch_lever_roles, _slug, _co, _co)})
            elif _ats == "workday":
                _extra = _t.get("extra", {})
                _tenant_url = f"https://{_slug}.{_extra.get('tenant', 'wd1')}.myworkdayjobs.com/{_extra.get('site', '')}"
                emitters.append({"name": f"{_co} (Workday, funded)", "url": _tenant_url,
                                 "type": "funded_discovery", "fetch": _mk(fetch_workday_roles, _tenant_url, _co, country_code, max_per_source)})

    emitters.extend(international_emitters(country_code, {**country_meta, "amazon_code": amazon_code},
                                          max_per_source, visa_rules, emitters, search_priority))
    _collect_total = len(emitters)
    print(f"[PLAN] COLLECT total={_collect_total}", flush=True)
    print(f"[PROGRESS] COLLECT 0% (0/{_collect_total})", flush=True)

    def _collect_progress(done, total_count):
        print(f"[PROGRESS] COLLECT {int(done*100/max(1,total_count))}% ({done}/{total_count})", flush=True)

    _collected = collect_isolated(
        emitters,
        progress=_collect_progress,
        country_code=country_code,
        visa_rules=visa_rules,
        max_per_source=max_per_source,
        search_priority=search_priority,
        audit_path=audit_path,
        audit_run_id=audit_id,
    )
    inspected_leads = _collected["leads"]
    source_coverage = _collected["coverage"]
    failed_sources = sum(entry.get("status") == "FAILED" for entry in source_coverage)
    checked_sources = sum(entry.get("status") == "CHECKED" for entry in source_coverage)
    browser_required = sum(entry.get("status") == "BROWSER_REQUIRED" for entry in source_coverage)
    if not checked_sources and not browser_required:
        discovery_status = "FAILED"
    elif failed_sources or browser_required:
        discovery_status = "PARTIAL"
    else:
        discovery_status = "COMPLETED"
    for _entry in source_coverage:
        if _entry["status"] == "CHECKED":
            print(
                f"   \u21b3 {_entry['name']}: fetched={_entry.get('fetched', 0)}, "
                f"{country_code}={_entry['forwarded']}, "
                f"foreign_excluded={_entry.get('country_dropped', 0)}, "
                f"unknown_location={_entry.get('country_unknown', 0)}, "
                f"source_limit={_entry.get('source_limit_skipped', 0)}, "
                f"audit_write_failures={_entry.get('audit_failures', 0)}"
            )
        elif _entry["status"] == "BROWSER_REQUIRED":
            browser_company = _entry["name"]
            if "[META_BROWSER_REQUIRED]" in _entry["notes"]:
                print(_entry["notes"], flush=True)
                browser_company = "Meta"
            print(f"[EMPLOYER_BROWSER_REQUIRED] {browser_company}", flush=True)
        else:
            print(f"   \u26a0 {_entry['name']}: {_entry['notes']}")
    print("\u2550" * 70)
    print(f"[PROGRESS] COLLECT 100% ({_collect_total}/{_collect_total})", flush=True)
    print(f"[SOURCE_COVERAGE] checked={checked_sources} failed={failed_sources} total={_collect_total} browser_required={browser_required}", flush=True)
    if discovery_status == "FAILED":
        print("[STAGE1_FAILED] No source was successfully checked; this is not a zero-results search.", flush=True)
        return {"status": "FAILED", "country": country_code, "source_coverage": source_coverage,
                "checked_sources": checked_sources, "failed_sources": failed_sources, "saved": 0}

    _scope_totals = {
        key: sum(int(entry.get(key, 0) or 0) for entry in source_coverage)
        for key in ("fetched", "country_dropped", "country_unknown", "source_limit_skipped", "audit_failures")
    }
    print(
        f"[COUNTRY_SCOPE] fetched={_scope_totals['fetched']} "
        f"{country_code}_matched={len(inspected_leads)} "
        f"foreign_excluded={_scope_totals['country_dropped']} "
        f"unknown_deferred={_scope_totals['country_unknown']} "
        f"source_limit_deferred={_scope_totals['source_limit_skipped']} "
        f"audit_write_failures={_scope_totals['audit_failures']}",
        flush=True,
    )
    print(f"📊 Target-country candidates collected: {len(inspected_leads)}")
    print(f"[PLAN] GATES total={len(inspected_leads)}", flush=True)
    print("\U0001f50d Evaluating hard gates, visa sponsorship, and fit scores...")

    # Single gating pass (ingest.gate_leads): one Jev warm, one eval loop,
    # every rejection logged with machine-readable reasons.
    def _gate_progress(done, total_count):
        print(f"[PROGRESS] STAGE1_GATES {int(done*100/max(1,total_count))}% ({done}/{total_count})", flush=True)

    def _analysis_progress(done, total_count):
        print(f"[PROGRESS] STAGE1_ANALYSIS {int(done*100/max(1,total_count))}% ({done}/{total_count})", flush=True)

    _gated = gate_leads(
        inspected_leads,
        country_code=country_code,
        profile=candidate_profile,
        policy=search_policy,
        visa_rules=visa_rules,
        sponsor_lookup=sponsor_lookup,
        sponsor_source=sponsor_source,
        default_location=country_name,
        guidance=guidance_prompt,
        requested_level=level,
        progress=_gate_progress,
        analysis_progress=_analysis_progress,
        audit_path=audit_path,
        audit_run_id=audit_id,
    )
    _gated["audit_count"] += _collected.get("audit_count", 0)
    stage1_audit_rows = _gated.get("audit_count", 0)
    evaluated_records = _gated["evaluated"]
    for _rec in _gated["eligible"]:
        print(f"\u2713 [ELIGIBLE] {_rec['title']} at {_rec['company']} | Score: {_rec['fit']['score']} | Location: {_rec['location']}")
    if _gated["quarantined"]:
        print(f"\U0001f6a7 Quarantined {len(_gated['quarantined'])} malformed leads (see manifest).")
    if _gated["resolution_queue"]:
        print(
            f"\U0001f4dd Deferred for evidence resolution: {len(_gated['resolution_queue'])} "
            f"(missing descriptions={_gated['missing_description_count']}, "
            f"unknown locations={_gated['country_unresolved_count']})."
        )
    if _gated["seen_dupes"]:
        print(f"\U0001f501 Deduplicated {_gated['seen_dupes']} repeat leads.")
    print(f"[COUNTRY_GATE] matched={_gated['country_matched_count']} unresolved={_gated['country_unresolved_count']}", flush=True)

    eligible_records = [r for r in evaluated_records if r.get("application_eligible")]
    # Sort eligible by fit score descending
    eligible_records.sort(key=lambda x: x.get("fit", {}).get("score", 0), reverse=True)

    # Bounded liveness verification (zero-token HTTP): re-open only NEW
    # eligible requisitions (absent from registry), capped at 40. Closed
    # signals mark records CLOSED; any other outcome leaves them untouched.
    from ingest import verify_liveness
    _known_keys: set = set()
    try:
        _known_keys = set(load_registry(PIPELINE_ROOT / "jobs" / "registry" / "jobs.json").get("records", {}).keys())
    except Exception:
        _known_keys = set()
    _fresh = [r for r in eligible_records if r.get("canonical_key") not in _known_keys][:40]
    print(f"[PLAN] AUDIT total={len(_fresh)}", flush=True)

    def _audit_progress(done, total_count):
        print(f"[PROGRESS] STAGE1_AUDIT {int(done*100/max(1,total_count))}% ({done}/{total_count})", flush=True)

    _live = verify_liveness(_fresh, limit=40, progress=_audit_progress)
    print(f"🔍 [LIVENESS] {_live['verified']} open, {_live['closed']} closed, {_live['check_failed']} checks failed (records preserved).")
    if audit_path is not None and _live["closed"]:
        from ingest import append_role_audit
        for _rec in evaluated_records:
            _live_reasons = [reason for reason in (_rec.get("hard_disqualifiers") or []) if reason.startswith("AUDIT_")]
            if _live_reasons:
                _gated["audit_count"] += int(append_role_audit(
                    audit_path, run_id=audit_id, country_code=country_code,
                    lead={
                        "company": _rec.get("company"), "title": _rec.get("title"),
                        "location": _rec.get("location"), "source": _rec.get("source"),
                        "requisition_id": _rec.get("requisition_id"),
                        "apply_url": _rec.get("exact_apply_url"),
                    },
                    decision="DROPPED", stage="live_url_audit", reasons=_live_reasons, record=_rec,
                ))
    liveness_audit_rows = _gated.get("audit_count", 0) - stage1_audit_rows
    eligible_records = [r for r in evaluated_records if r.get("application_eligible")]
    eligible_records.sort(key=lambda x: x.get("fit", {}).get("score", 0), reverse=True)
    print(f"[PLAN] FINALIZE total=3", flush=True)
    review_records = [
        record for record in evaluated_records
        if "POSTING_ANALYSIS_UNVERIFIED" in (record.get("hard_disqualifiers") or [])
    ]
    shortlist_batch = eligible_records + review_records

    print("\u2550" * 70)
    print(f"Discovery {discovery_status.lower()} for {country_name} (sources checked={checked_sources}, failed={failed_sources}).")
    print(f"   • Raw roles collected: {_gated['input_count']}")
    print(f"   • Roles evaluated after country/guidance gates: {len(evaluated_records)}")
    print(f"   • Application Eligible: {len(eligible_records)}")
    if review_records:
        print(f"   • Retained for analysis review: {len(review_records)}")
    print(f"   • Postings in batch: {len(shortlist_batch)}")

    if dry_run:
        emit_discovery_preview(shortlist_batch)
        print("⚡ [DRY_RUN] Skipping file persistence.")
        return {
            "status": discovery_status,
            "country": country_code,
            "inspected": _gated["input_count"],
            "evaluated": len(evaluated_records),
            "eligible": len(eligible_records),
            "analysis_review_count": len(review_records),
            "shortlisted": len(shortlist_batch),
            "role_audit_file": str(audit_path) if audit_path else None,
            "role_audit_rows": _gated.get("audit_count", 0),
            "role_audit_stage1_rows": stage1_audit_rows,
            "role_audit_liveness_rows": liveness_audit_rows,
            "role_audit_input_roles": _scope_totals["fetched"],
            "role_audit_gate_input_roles": _gated.get("input_count", len(inspected_leads)),
            "source_country_scope": _scope_totals,
        }

    # Persist files with coordinated multi-run isolation
    jobs_dir = PIPELINE_ROOT / "jobs"
    runs_dir = PIPELINE_ROOT / "searches" / "runs"
    reports_dir = PIPELINE_ROOT / "reports" / country_slug
    run_paths = resolve_run_paths(
        jobs_dir=jobs_dir,
        country_slug=country_slug,
        date_str=TODAY,
        reports_dir=reports_dir,
        runs_dir=runs_dir,
    )
    today_jobs_path = run_paths["jobs_path"]
    run_manifest_path = run_paths["manifest_path"]
    report_path = run_paths["report_path"]
    run_number = run_paths["run_number"]
    date_run_str = run_paths["date_run_str"]

    # Merge registry, run batch and manifest through one replayable commit.
    registry_path = PIPELINE_ROOT / "jobs" / "registry" / "jobs.json"

    # Write run manifest
    manifest_data = build_manifest(
        country_code=country_code,
        run_number=run_number,
        date_run_str=date_run_str,
        inspected=_gated["input_count"],
        eligible_count=len(eligible_records),
        saved_count=len(shortlist_batch),
        source_coverage=source_coverage,
        quarantine=_gated["quarantined"],
        resolution_queue=_gated["resolution_queue"],
        reject_histogram=reject_histogram(_gated["rejected"]),
        seen_dupes=_gated["seen_dupes"],
        guidance=guidance_prompt or "",
        status=discovery_status,
        completed=discovery_status == "COMPLETED",
        extra={
            "stage1_normalized_count": _gated["normalized_count"],
            "stage1_country_matched_count": _gated["country_matched_count"],
            "stage1_evaluated_count": len(evaluated_records),
            "analysis_review_count": len(review_records),
            "stage1_deferred_count": len(_gated["resolution_queue"]),
            "stage1_completed_count": _gated["completed_count"],
            "stage1_source_country_scope": _scope_totals,
            "stage1_sponsorship_mode": "ROLE_CONFIRMED_ONLY" if _gated["strict_sponsorship_only"] else "POLICY_DEFAULT",
            "role_audit_input_roles": _scope_totals["fetched"],
            "role_audit_gate_input_roles": _gated["input_count"],
            "rejected_count": len(_gated["rejected"]),
            "rejected_sample": _gated["rejected"][:50],
            "role_audit_file": str(audit_path) if audit_path else None,
            "role_audit_rows": _gated.get("audit_count", 0),
            "role_audit_stage1_rows": stage1_audit_rows,
            "role_audit_liveness_rows": liveness_audit_rows,
            "liveness": {"verified": _live["verified"], "closed": _live["closed"],
                         "check_failed": _live["check_failed"]},
            "funded_boards": len(_funded_targets),
        },
    )

    merged_count = 0
    def merge_discovery_files(state: dict[Path, Any]) -> dict[Path, Any]:
        nonlocal merged_count
        registry = state[registry_path]
        if not isinstance(registry, dict) or not isinstance(registry.get("records"), dict):
            raise ValueError("The job registry has an invalid structure; discovery was not committed.")
        for rec in shortlist_batch:
            merge_into_registry(registry, rec)
            merged_count += 1
        return {
            registry_path: registry,
            today_jobs_path: shortlist_batch,
            run_manifest_path: manifest_data,
        }

    transact_json_files(
        PIPELINE_ROOT,
        [registry_path],
        {registry_path: {"version": "2.0.0", "updated_at": None, "records": {}}},
        merge_discovery_files,
    )
    print(f"💾 Saved canonical job records (Run {run_number}) to: {today_jobs_path}")
    print(f"[PROGRESS] FINALIZE 33% (1/3)", flush=True)
    print(f"💾 Merged {merged_count} records into global registry: {registry_path}")
    print(f"[PROGRESS] FINALIZE 66% (2/3)", flush=True)
    print(f"📋 Generated run manifest: {run_manifest_path}")
    if audit_path is not None:
        print(
            f"[ROLE_AUDIT] Wrote {_gated.get('audit_count', 0)} events "
            f"(stage1={stage1_audit_rows}, liveness={liveness_audit_rows}) "
            f"for {_scope_totals['fetched']} fetched source roles to {audit_path}",
            flush=True,
        )

    # Write human-readable markdown report
    report_content = markdown_report(
        records=shortlist_batch,
        manifest=manifest_data,
        country_code=country_code,
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report_content, encoding="utf-8")
    print(f"\U0001f4dd Generated human markdown report: {report_path}")
    print(f"[PROGRESS] FINALIZE 100% (3/3)", flush=True)

    return {
        "status": discovery_status,
        "country": country_code,
        "run_number": run_number,
        "date_run_str": date_run_str,
        "inspected": _gated["input_count"],
        "evaluated": len(evaluated_records),
        "eligible": len(eligible_records),
        "analysis_review_count": len(review_records),
        "saved": len(shortlist_batch),
        "file": str(today_jobs_path),
        "role_audit_file": str(audit_path) if audit_path else None,
        "role_audit_rows": _gated.get("audit_count", 0),
        "role_audit_stage1_rows": stage1_audit_rows,
        "role_audit_liveness_rows": liveness_audit_rows,
        "role_audit_input_roles": _scope_totals["fetched"],
        "role_audit_gate_input_roles": _gated.get("input_count", len(inspected_leads)),
        "source_country_scope": _scope_totals,
    }


def _command(
    country: str = typer.Option('NL', '--country', help='Target country code: ' + ', '.join(COUNTRY_MARKETS), show_default=False),
    max_per_source: int = typer.Option(50, '--max-per-source', help='Max roles per direct ATS source', show_default=False),
    guidance: str | None = typer.Option(None, '--guidance', help='Natural language search guidance', show_default=False),
    level: str = typer.Option('SENIOR', '--level', help='Target seniority level: SENIOR, STAFF, ALL', show_default=False),
    dry_run: bool = typer.Option(False, '--dry-run', help='Run without persisting files', show_default=False),
    funded: int = typer.Option(0, '--funded', help='Resolve N recently-funded companies to ATS boards as extra emitters (zero-token)', show_default=False),
    audit_rejections: bool = typer.Option(False, '--audit-rejections', help='Write a JSONL decision row for every Stage 1 role', show_default=False),
    audit_id: str | None = typer.Option(None, '--audit-id', help='Unique ID used to name the role-decision audit file', show_default=False),
) -> None:
    res = run_discovery(
        country_code=country,
        max_per_source=max_per_source,
        guidance_prompt=guidance,
        level=level,
        dry_run=dry_run,
        funded_count=funded,
        audit_rejections=audit_rejections,
        audit_id=audit_id,
    )
    if res.get("status") == "PARTIAL":
        sys.exit(3)
    if res.get("status") != "COMPLETED":
        sys.exit(2)


def main():
    return run_cli(_command, 'Multi-Country International Tech Job Discovery Engine')


if __name__ == "__main__":
    main()
