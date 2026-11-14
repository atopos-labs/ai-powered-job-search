"""Pure record identity and normalization; legacy key algorithms are preserved."""

from __future__ import annotations

import html
import urllib.parse
from typing import Any


# Preserve legacy experience labels when callers normalize their stored records.
_LEVEL_ALIASES = {
    "MID": "SDE_II",
    "MID_OR_JUNIOR": "SDE_I",
    "SDE1": "SDE_I",
    "SDE I": "SDE_I",
    "SDE 1": "SDE_I",
    "SDE_1": "SDE_I",
    "ENGINEER I": "SDE_I",
    "SOFTWARE ENGINEER I": "SDE_I",
    "SDE2": "SDE_II",
    "SDE 2": "SDE_II",
    "SOFTWARE ENGINEER II": "SDE_II",
    "SENIOR ENGINEER": "SENIOR",
    "SENIOR SDE": "SENIOR",
    "SR SDE": "SENIOR",
    "STAFF / LEAD": "STAFF",
    "LEAD / STAFF": "STAFF",
    "PRINCIPAL ENGINEER": "PRINCIPAL",
    "LEAD": "STAFF",
}


def strip_html(value: str | None) -> str:
    """Strip HTML tags without regex: single-pass scanner, whitespace collapsed."""
    text = html.unescape(value or "")
    out: list[str] = []
    in_tag = False
    for char in text:
        if char == "<":
            in_tag = True
            out.append(" ")
        elif char == ">":
            in_tag = False
            out.append(" ")
        elif not in_tag:
            out.append(char)
    return " ".join("".join(out).split())


def canonicalize_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    tracking_keys = {
        "fbclid", "gclid", "gh_src", "lever-source", "ref", "referrer", "sid",
        "source", "src", "trk", "trackingid",
    }
    meaningful = []
    for key, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered.startswith("utm_") or lowered in tracking_keys:
            continue
        meaningful.append((key, value))
    meaningful.sort(key=lambda item: (item[0], item[1]))
    return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), urllib.parse.urlencode(meaningful), ""))


def _ats_url_identity(url: str) -> str | None:
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    parts = [urllib.parse.unquote(part) for part in parsed.path.split("/") if part]
    query = {key.lower(): value for key, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)}
    if host == "greenhouse.io" or host.endswith(".greenhouse.io"):
        board = parts[0] if parts else host.split(".")[0]
        req_id = query.get("gh_jid") or query.get("job_id") or ""
        for index, part in enumerate(parts[:-1]):
            if part.lower() in {"jobs", "job_app"}:
                req_id = req_id or parts[index + 1]
        if req_id:
            return f"GREENHOUSE|{board.casefold()}|{req_id}"
    elif host == "lever.co" or host.endswith(".lever.co"):
        if len(parts) >= 2:
            return f"LEVER|{parts[0].casefold()}|{parts[1].casefold()}"
    elif host == "ashbyhq.com" or host.endswith(".ashbyhq.com"):
        if len(parts) >= 2:
            return f"ASHBY|{parts[0].casefold()}|{parts[1].casefold()}"
    elif host == "smartrecruiters.com" or host.endswith(".smartrecruiters.com"):
        if len(parts) >= 5 and [part.casefold() for part in parts[:2]] == ["oneclick-ui", "company"] and parts[3].casefold() == "publication":
            return f"SMARTRECRUITERS|{parts[2].casefold()}|{parts[4]}"
        if len(parts) >= 2:
            return f"SMARTRECRUITERS|{parts[0].casefold()}|{parts[1]}"
    return None


def ats_url_identity(url: str) -> str | None:
    """Return an ATS-specific board/requisition identity, when the URL supports it."""
    return _ats_url_identity(url)


_ENTITY_SUFFIXES = {"limited", "ltd", "incorporated", "inc", "llp", "plc", "gmbh", "corp", "corporation", "company"}


def normalize_entity_name(value: str | None) -> str:
    words = (value or "").lower().replace(".", " ").replace(",", " ").split()
    kept = [word for word in words if word not in _ENTITY_SUFFIXES]
    return "".join("".join(char for char in word if char.isalnum()) for word in kept)


def canonical_key(country_code: str, legal_employer_name: str | None, requisition_id: str | None, exact_apply_url: str) -> str:
    ats_identity = _ats_url_identity(exact_apply_url)
    if ats_identity:
        return f"{country_code.upper()}|ATS|{ats_identity}"
    employer = normalize_entity_name(legal_employer_name)
    if employer and requisition_id:
        return f"{country_code.upper()}|{employer}|{str(requisition_id).strip()}"
    return f"{country_code.upper()}|URL|{canonicalize_url(exact_apply_url)}"


def make_job_id(country_code: str, key: str) -> str:
    import hashlib

    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    return f"{country_code.lower()}-{digest}"


def relocation_identity(country_code: str, legal_employer_name: str | None, requisition_id: str | None, url: str) -> dict[str, str]:
    key = canonical_key(country_code, legal_employer_name, requisition_id, url)
    return {"country_code": country_code.upper(), "canonical_key": key,
            "job_id": make_job_id(country_code, key),
            "canonical_employer_key": normalize_entity_name(legal_employer_name)}


def remote_identity(company: str, company_hq_country: str | None, url: str) -> dict[str, str]:
    # Remote IDs intentionally retain HQ-derived prefixes and case-folded URL
    # keys. Changing them would orphan existing application histories.
    country = (company_hq_country or "REMOTE").upper()[:6]
    employer = normalize_entity_name(company)
    key = f"REMOTE|{employer}|{canonicalize_url(url).lower()}"
    return {"country_code": country, "canonical_key": key,
            "job_id": f"rem-{make_job_id(country, key)}", "canonical_employer_key": employer}


def evidence(source_type: str, source_url: str, checked_at: str, summary: str, excerpt: str | None = None, evidence_type: str = "observation") -> dict[str, Any]:
    result: dict[str, Any] = {
        "source_type": source_type,
        "source_url": source_url,
        "checked_at": checked_at,
        "evidence_type": evidence_type,
        "summary": summary,
    }
    if excerpt:
        result["excerpt"] = excerpt
    return result


def normalize_level(level: str | None) -> str:
    """Map current and legacy labels onto the canonical experience-band vocabulary."""
    value = (level or "UNKNOWN").upper()
    return _LEVEL_ALIASES.get(value, value)


def level_matches_requested(record_level: str | None, requested: str | None) -> bool:
    """Match exact canonical experience bands after normalizing legacy values."""
    req = (requested or "ALL").upper()
    if req == "ALL":
        return True
    rec = normalize_level(record_level)
    req = normalize_level(req)
    return rec == req
