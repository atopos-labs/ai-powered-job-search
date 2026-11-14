"""Canonical market membership predicates shared by job-list endpoints."""

from __future__ import annotations

from typing import Any
from pipeline.scripts.job_pipeline import ats_url_identity, canonicalize_url


def unique_country_postings(records: list[dict[str, Any]], country_code: str) -> list[dict[str, Any]]:
    """Show multi-country requisitions once, preferring this market's record.

    Registry records and their per-market application histories remain intact.
    Similar titles and descriptions never establish requisition identity.
    """
    target = country_code.upper()
    selected: dict[str, dict[str, Any]] = {}
    output: list[dict[str, Any]] = []
    for record in records:
        url = str(record.get("exact_apply_url") or record.get("apply_url") or record.get("url") or "").strip()
        identity = ats_url_identity(url) if url else None
        if not identity and url and record.get("link_quality") == "EXACT_REQUISITION":
            identity = "URL|" + canonicalize_url(url)
        if not identity:
            output.append(record)
            continue
        current = selected.get(identity)
        if current is None or (str(record.get("country_code") or "").upper() == target and str(current.get("country_code") or "").upper() != target):
            selected[identity] = record
    return output + list(selected.values())


def is_remote_market_record(record: dict[str, Any]) -> bool:
    """Recognize explicit global-remote market data without guessing from location."""
    track = str(record.get("track") or "").strip().upper()
    country = str(record.get("country_code") or "").strip().upper()
    market = str(record.get("market") or "").strip().upper()
    return track == "GLOBAL_REMOTE" or country == "REMOTE" or market == "REMOTE"


def scope_remote_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [record for record in records if is_remote_market_record(record)]


def scope_market_records(records: list[dict[str, Any]], country_code: str) -> list[dict[str, Any]] | None:
    """Handle the two cross-market scopes; return None for country-specific matching."""
    target = (country_code or "").strip().upper()
    if target in {"", "ALL"}:
        return records
    if target == "REMOTE":
        return scope_remote_records(records)
    return None
