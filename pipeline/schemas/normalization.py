"""Shared raw-lead normalization and partial-record repair contracts."""

from __future__ import annotations

import ast
import datetime as dt
import email.utils
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from .identity import canonicalize_url, strip_html
from .job_record import JobRecord

STRUCTURAL_DEFAULTS = JobRecord.STRUCTURAL_DEFAULTS


URL_KEYS = ("apply_url", "exact_apply_url", "url", "jobUrl", "job_url", "link")
DESC_KEYS = ("description", "description_text")
REQ_KEYS = ("requisition_id", "ats_id", "displayJobId", "requisitionId", "id")
COMPANY_KEYS = ("company", "companyName")
TITLE_KEYS = ("title",)
LOCATION_KEYS = ("location", "locationName")
POSTED_KEYS = ("posted_at", "publishedAt", "date_posted", "datePosted")
SOURCE_KEYS = ("source_name", "sourceName")
LEGAL_KEYS = ("legal_employer_name", "legalEmployerName")


def _location_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).casefold()
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", normalized).strip()


def _location_value_text(value: Any) -> str:
    """Flatten ATS location strings, lists, and structured address objects safely."""
    if value is None:
        return ""
    if isinstance(value, str):
        candidate = value.strip()
        if candidate.startswith(("{", "[")) and candidate.endswith(("}", "]")):
            try:
                parsed = ast.literal_eval(candidate)
            except (ValueError, SyntaxError):
                parsed = None
            if isinstance(parsed, (dict, list, tuple)):
                return _location_value_text(parsed)
        return candidate
    if isinstance(value, (list, tuple, set)):
        parts = [_location_value_text(item) for item in value]
        return "; ".join(dict.fromkeys(part for part in parts if part))
    if not isinstance(value, dict):
        return str(value).strip()

    country_keys = ("addressCountry", "country", "countryName", "countryCode")
    region_keys = ("addressRegion", "region", "state", "administrativeArea", "province")
    city_keys = ("addressLocality", "locality", "city", "municipality", "name", "locationName")
    groups: list[str] = []
    consumed: set[str] = set()
    for keys in (city_keys, region_keys, country_keys):
        for key in keys:
            if key in value:
                part = _location_value_text(value[key])
                if part:
                    groups.extend(piece.strip() for piece in re.split(r"\s*[,;]\s*", part) if piece.strip())
                consumed.add(key)
    for key in ("postalAddress", "address", "location"):
        nested = value.get(key)
        if key not in consumed and isinstance(nested, (dict, list, tuple)):
            part = _location_value_text(nested)
            if part:
                groups.extend(piece.strip() for piece in re.split(r"\s*[,;]\s*", part) if piece.strip())
            consumed.add(key)
    unique: list[str] = []
    seen: set[str] = set()
    for part in groups:
        key = _location_key(part)
        if key and key not in seen:
            seen.add(key)
            unique.append(part)
    return ", ".join(unique)


def _first_text(raw: Dict[str, Any], keys: Tuple[str, ...]) -> Optional[str]:
    for key in keys:
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _first_location(raw: Dict[str, Any]) -> Optional[str]:
    for key in LOCATION_KEYS:
        text = _location_value_text(raw.get(key))
        if text:
            return text
    return None


def _derive_requisition_id(url: str) -> Optional[str]:
    """Best-effort requisition id from the last URL path segment (no regex)."""
    tail = (url or "").split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    cleaned = "".join(c for c in tail if c.isalnum() or c in ("-", "_"))
    if 3 <= len(cleaned) <= 64:
        return cleaned
    return None


def normalize_lead(
    raw: Any, default_location: Optional[str] = None
) -> Dict[str, Any]:
    """Normalize one heterogeneous raw lead into the canonical lead shape.

    Returns {"status": "OK", "lead": {...}, "repairs": [...]}
    or {"status": "NEEDS_RESOLUTION", ...} when identity is fine but full
    description text is missing (Jev cannot gate text-less leads; these go to
    the resolution queue for Stage-2, never silently dropped),
    or {"status": "QUARANTINED", ...} for unrepairable identity problems.
    """
    if not isinstance(raw, dict):
        return {"status": "QUARANTINED", "lead": None, "repairs": [], "reasons": ["not_a_dict"]}

    repairs: List[str] = []
    reasons: List[str] = []

    company = _first_text(raw, COMPANY_KEYS)
    if not company:
        reasons.append("missing_company")
    title = _first_text(raw, TITLE_KEYS)
    if not title:
        reasons.append("missing_title")

    url = _first_text(raw, URL_KEYS)
    original_url = url
    if not url or not url.lower().startswith("http"):
        reasons.append("missing_url" if not url else "bad_url")
        url = None
    else:
        url = canonicalize_url(url)

    description = _first_text(raw, DESC_KEYS)
    if description:
        description = strip_html(description).strip()
    needs_resolution = not description

    if reasons:
        return {"status": "QUARANTINED", "lead": None, "repairs": repairs, "reasons": reasons}

    location = _first_location(raw)
    if not location:
        # A search's target country is not evidence of a role's actual location.
        # Keep it unknown so the country gate can defer instead of inventing one.
        repairs.append("missing_location")

    requisition_id = _first_text(raw, REQ_KEYS)
    if not requisition_id:
        requisition_id = _derive_requisition_id(url or "")
        repairs.append("derived_requisition_id" if requisition_id else "missing_requisition_id")

    legal_name = _first_text(raw, LEGAL_KEYS)
    legal_name_provided = bool(legal_name)
    if not legal_name:
        legal_name = company
        repairs.append("defaulted_legal_name")

    source_name = _first_text(raw, SOURCE_KEYS)
    if not source_name:
        source_name = raw.get("_emitter") or "unknown"
        repairs.append("defaulted_source_name")

    posted_at = _first_text(raw, POSTED_KEYS)
    salary = raw.get("salary") if isinstance(raw.get("salary"), dict) else None

    lead = {
        "company": company,
        "legal_employer_name": legal_name,
        "legal_employer_name_provided": legal_name_provided,
        "requisition_id": requisition_id,
        "title": title,
        "location": location,
        "apply_url": url,
        "original_apply_url": original_url,
        "description": description,
        "posted_at": posted_at,
        "salary": salary,
        "source_name": source_name,
        "lead_repairs": repairs,
    }
    if needs_resolution:
        repairs.append("needs_description_resolution")
        return {"status": "NEEDS_RESOLUTION", "lead": lead, "repairs": repairs,
                "reasons": ["missing_description"]}
    return {"status": "OK", "lead": lead, "repairs": repairs, "reasons": []}


def repair_batch_records(records: List[Any]) -> Dict[str, Any]:
    """Repair partial agent-appended batch objects in place.

    - Backfills apply_url from exact_apply_url/url (fixes blank CSV exports).
    - Backfills absent structural keys with None (schema-shape safety).
    - Flags records missing description_text or fit with needs_verification.
    - Quarantines objects with no usable identity (title+company+any URL key).
    Never invents eligibility, sponsorship verdicts, or fit scores.
    Returns {"repaired": [...], "quarantined": [...], "repairs": int}.
    """
    repaired: List[Dict[str, Any]] = []
    quarantined: List[Dict[str, Any]] = []
    repairs = 0
    for index, rec in enumerate(records):
        if not isinstance(rec, dict):
            quarantined.append({"index": index, "title": None, "company": None, "reasons": ["not_a_dict"]})
            continue
        title = rec.get("title") if isinstance(rec.get("title"), str) else None
        company = rec.get("company") if isinstance(rec.get("company"), str) else None
        url = rec.get("apply_url") or rec.get("exact_apply_url") or rec.get("url")
        url = url.strip() if isinstance(url, str) else None
        if not (title and title.strip()) or not (company and company.strip()) or not url:
            missing = []
            if not (title and title.strip()):
                missing.append("missing_title")
            if not (company and company.strip()):
                missing.append("missing_company")
            if not url:
                missing.append("missing_url")
            quarantined.append({"index": index, "title": title, "company": company, "reasons": missing})
            continue
        repairs += JobRecord.repair_partial(rec, url)
        repaired.append(rec)
    return {"repaired": repaired, "quarantined": quarantined, "repairs": repairs}


def normalize_posted_at(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value.strip()[:10]).isoformat()
    except ValueError:
        try:
            return email.utils.parsedate_to_datetime(value).date().isoformat()
        except (TypeError, ValueError, IndexError):
            return None
