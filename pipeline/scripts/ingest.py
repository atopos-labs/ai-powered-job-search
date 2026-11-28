#!/usr/bin/env python3
"""Unified ingestion layer — the single front door for every job source.

Every record enters through here, no matter which path discovered it:

  direct ATS emitters -> normalize_lead -> collect_isolated -> gate_leads
  Stage-2 agent appends -> repair_batch_records -> (re-gate or registry)
  verified lead files  -> normalize_lead -> gate_leads

Previously each path produced differently-shaped records (apply_url vs
exact_apply_url vs url, missing descriptions, missing locations), which caused
blank CSV export links, silent filter drops, country leakage, and crashes in
untested manifest-assembly code. This module enforces one contract:

  * normalize_lead: heterogeneous raw dicts in, canonical leads out.
    Repairs are logged, never silent; unrepairable leads are quarantined
    with explicit reasons.
  * collect_isolated: one dead source can never kill a run (CHECKED/FAILED
    coverage per emitter).
  * gate_leads: one eval loop; every rejection carries machine-readable
    reasons so over-filtering is diagnosable instead of mysterious.
  * repair_batch_records: fixes partial Stage-2 appends in place (backfills
    structural keys, never fabricates verdicts or scores).
  * build_manifest: the single manifest assembler (pure function, unit tested).

Jev decides; deterministic code here does plumbing only (no regex decisions).
"""

from __future__ import annotations

from workspace_runtime import runtime_pipeline

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
import uuid

from job_pipeline import (
    CLI_ANALYSIS_PROVIDERS,
    analysis_provider,
    canonical_key,
    canonicalize_url,
    cli_posting_verdicts,
    explicit_visa_sponsorship_excerpt,
    flag_uk_sponsor_affiliate,
    iso_now,
    jev_enabled,
    make_record,
    normalize_level,
    preclassify_roles_jev,
    jev_verdicts,
    strip_html,
)

from pipeline.schemas.normalization import (
    URL_KEYS, DESC_KEYS, REQ_KEYS, COMPANY_KEYS, TITLE_KEYS, LOCATION_KEYS,
    POSTED_KEYS, SOURCE_KEYS, LEGAL_KEYS, STRUCTURAL_DEFAULTS,
    _first_text, _first_location, _derive_requisition_id, _location_key, _location_value_text,
    normalize_lead as _normalize_lead, repair_batch_records as _repair_batch_records,
)


GATE_JEV_WANT = (
    "seniority", "blocks", "family", "country", "guidance",
    "visa_signal", "offshore_signal", "relocation_signal", "fit",
)


def _missing_gate_evidence(verdicts: dict, guidance: str | None) -> list[str]:
    checks = (
        (verdicts.get("seniority") in (None, "UNKNOWN"),
         "The posting's seniority could not be verified from required experience or an explicit level in the title."),
        (verdicts.get("family") in (None, "UNKNOWN"), "The role's job family could not be verified."),
        ("blocks" not in verdicts,
         "The posting's visa, work rights, clearance, or location requirements could not be verified."),
        ("fit" not in verdicts, "Fit against the configured skills could not be verified."),
        (guidance and verdicts.get("guidance") not in {"FITS_GUIDANCE", "OFF_GUIDANCE"},
         "Match against the additional search guidance could not be verified."),
    )
    return [message for missing, message in checks if missing]


def is_general_application(title: str, description: str) -> bool:
    if title.strip().casefold() not in {"general application", "open application"}:
        return False
    return any(phrase in description.casefold() for phrase in ("future opportunities", "talent network", "talent pool"))


def normalize_lead(raw: Any, default_location: Optional[str] = None) -> Dict[str, Any]:
    """Compatibility entry point for the shared raw-lead contract."""
    return _normalize_lead(raw, default_location=default_location)


def repair_batch_records(records: List[Any]) -> Dict[str, Any]:
    """Compatibility entry point for non-fabricating partial-record repair."""
    return _repair_batch_records(records)


def role_audit_path(country_code: str, audit_id: Optional[str] = None) -> Path:
    """Return a unique, workspace-local JSONL path for per-role decisions."""
    safe_id = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in (audit_id or ""))
    safe_id = safe_id.strip("._-") or uuid.uuid4().hex[:10]
    country = "".join(ch for ch in (country_code or "UNK").upper() if ch.isalnum()) or "UNK"
    return runtime_pipeline() / "searches" / "audits" / f"{country}_{safe_id}_role_decisions.jsonl"


def initialize_role_audit(path: Path) -> None:
    """Create a fresh audit file without overwriting any previous run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8"):
        pass


def append_role_audit(
    path: Optional[Path],
    *,
    run_id: Optional[str],
    country_code: str,
    lead: Any,
    decision: str,
    stage: str,
    reasons: Optional[List[str]] = None,
    verdicts: Optional[Dict[str, Any]] = None,
    record: Optional[Dict[str, Any]] = None,
) -> bool:
    """Append one compact, per-role decision row; never writes descriptions."""
    if path is None:
        return False
    item = lead if isinstance(lead, dict) else {}
    source = item.get("source_name") or item.get("sourceName") or item.get("_emitter")
    if not source and isinstance(item.get("source"), dict):
        source = item["source"].get("name")

    signal_summary: Dict[str, Any] = {}
    for key, value in (verdicts or {}).items():
        if isinstance(value, dict):
            signal_summary[key] = value.get("verdict", value.get("status", value.get("score", value.get("choice"))))
        elif isinstance(value, (str, int, float, bool)) or value is None:
            signal_summary[key] = value

    record_summary = None
    if isinstance(record, dict):
        sponsorship = record.get("sponsorship") if isinstance(record.get("sponsorship"), dict) else {}
        eligibility = record.get("eligibility") if isinstance(record.get("eligibility"), dict) else {}
        fit = record.get("fit") if isinstance(record.get("fit"), dict) else {}
        record_summary = {
            "level": record.get("level"),
            "job_family": record.get("job_family"),
            "sponsorship_status": sponsorship.get("status"),
            "eligibility": eligibility.get("overall"),
            "fit_score": fit.get("score"),
            "posting_status": record.get("posting_status"),
        }

    row = {
        "logged_at": iso_now(),
        "run_id": run_id,
        "country": country_code,
        "company": item.get("company") or item.get("companyName"),
        "title": item.get("title"),
        "location": item.get("location") or item.get("locationName"),
        "source": source,
        "requisition_id": item.get("requisition_id") or item.get("requisitionId") or item.get("ats_id"),
        "apply_url": item.get("apply_url") or item.get("exact_apply_url") or item.get("url") or item.get("job_url"),
        "decision": decision,
        "stage": stage,
        "reasons": reasons or [],
        "signals": signal_summary,
        "record": record_summary,
    }
    with path.open("a", encoding="utf-8") as audit_file:
        audit_file.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    return True

_LOCATION_COUNTRY_ALIASES = {
    "UK": ("united kingdom", "united kingdom of great britain and northern ireland", "great britain", "britain", "uk", "gb", "gbr"),
    "NL": ("netherlands", "the netherlands", "holland", "nld"),
    "DE": ("germany", "deutschland", "deu"),
    "CA": ("canada", "can"),
    "IE": ("ireland", "republic of ireland", "eire", "irl"),
    "AU": ("australia", "aus"),
    "SG": ("singapore", "sgp"),
    "AE": ("united arab emirates", "uae", "emirates"),
    "US": ("united states", "united states of america", "usa", "us", "u s"),
    "CY": ("cyprus",),
    "FR": ("france",),
    "ES": ("spain", "espana"),
    "IT": ("italy", "italia"),
    "JP": ("japan",),
    "IN": ("india",),
    "NZ": ("new zealand",),
    "CH": ("switzerland", "schweiz", "suisse"),
    "SE": ("sweden",),
    "NO": ("norway",),
    "DK": ("denmark",),
    "FI": ("finland",),
    "BE": ("belgium",),
    "LU": ("luxembourg",),
    "PL": ("poland",),
    "AT": ("austria",),
    "PT": ("portugal",),
    "CZ": ("czechia", "czech republic"),
    "BR": ("brazil",),
    "MX": ("mexico",),
    "ZA": ("south africa",),
    "HK": ("hong kong",),
    "KR": ("south korea", "republic of korea"),
    "TW": ("taiwan",),
    "CN": ("china",),
    "BG": ("bulgaria",),
    "CO": ("colombia",),
    "EE": ("estonia",),
    "HU": ("hungary",),
    "IL": ("israel",),
    "KW": ("kuwait",),
    "LV": ("latvia",),
    "LT": ("lithuania",),
    "MU": ("mauritius",),
    "SA": ("saudi arabia",),
    "RS": ("serbia",),
    "SI": ("slovenia",),
    "CR": ("costa rica",),
    "PH": ("philippines",),
}
_LOCATION_REGION_ALIASES = {
    "UK": ("england", "scotland", "wales", "northern ireland"),
}
_LOCATION_CITY_ALIASES = {
    "UK": ("london", "manchester", "birmingham", "cambridge", "bristol", "leeds", "edinburgh", "glasgow", "cardiff", "oxford", "belfast", "newcastle", "liverpool", "nottingham", "sheffield", "brighton", "reading", "swansea", "coventry", "exeter"),
    "NL": ("amsterdam", "rotterdam", "utrecht", "eindhoven", "the hague", "den haag", "delft", "groningen"),
    "DE": ("berlin", "munich", "munchen", "hamburg", "frankfurt", "cologne", "koln", "stuttgart", "leipzig", "dresden", "dusseldorf", "bonn"),
    "CA": ("toronto", "vancouver", "montreal", "ottawa", "calgary", "waterloo", "edmonton"),
    "IE": ("dublin", "cork", "galway", "limerick"),
    "AU": ("sydney", "melbourne", "brisbane", "perth", "adelaide", "canberra"),
    "SG": ("singapore",),
    "AE": ("dubai", "abu dhabi", "sharjah"),
    "US": (
        "new york", "new york city", "nyc", "san francisco", "sf", "sunnyvale",
        "menlo park", "palo alto", "los angeles", "miami", "fayetteville",
        "chicago", "chi", "washington dc", "washington d c", "district of columbia", "denver",
        "westlake tx", "lake mary fl", "arlington va", "austin", "detroit",
        "seattle", "sea", "boston", "atlanta", "baltimore", "dallas", "houston",
        "minneapolis", "pittsburgh", "conshohocken",
    ),
    "ES": ("barcelona", "madrid"),
    "FR": ("paris",),
    "IT": ("milan", "rome", "campobasso"),
    "IN": ("gurugram", "bengaluru", "mumbai"),
    "CN": ("shanghai",),
    "JP": ("tokyo",),
    "MY": ("kuala lumpur",),
    "IL": ("tel aviv", "tel aviv yafo"),
    "LT": ("vilnius",),
    "LV": ("riga",),
    "BG": ("sofia",),
    "RS": ("belgrade",),
    "HU": ("budapest",),
    "KW": ("kuwait city",),
    "SI": ("ljubljana",),
    "EE": ("tallinn",),
    "SA": ("riyadh",),
    "MU": ("ebene",),
    "CR": ("san jose",),
    "CH": ("zurich",),
    "KR": ("seoul",),
}


def _contains_location_alias(location_key: str, alias: str) -> bool:
    alias_key = _location_key(alias)
    return bool(alias_key and f" {alias_key} " in f" {location_key} ")


def classify_location_country(location: Any, country_code: str, visa_rules: Optional[Dict[str, Any]] = None) -> str:
    """Return MATCH/NO_MATCH only from explicit country or known-city evidence."""
    text = _location_value_text(location)
    if not text:
        return "UNKNOWN"
    location_key = _location_key(text)
    target = (country_code or "").upper()

    # Two-letter ISO codes collide with ordinary location text (e.g. "in London"
    # contains the India code IN). Only recognize codes explicitly listed above.
    country_aliases = {code: set(aliases) for code, aliases in _LOCATION_COUNTRY_ALIASES.items()}
    jurisdictions = (visa_rules or {}).get("jurisdictions", {})
    if isinstance(jurisdictions, dict):
        for code, jurisdiction in jurisdictions.items():
            name = jurisdiction.get("country") if isinstance(jurisdiction, dict) else None
            if name:
                country_aliases.setdefault(str(code).upper(), set()).add(str(name))
    for code, aliases in country_aliases.items():
        country_aliases[code] = {_location_key(alias) for alias in aliases if alias}

    explicit_countries = {
        code
        for code, aliases in country_aliases.items()
        if any(_contains_location_alias(location_key, alias) for alias in aliases)
    }
    if target in explicit_countries:
        return "MATCH"
    if explicit_countries:
        return "NO_MATCH"

    for region in _LOCATION_REGION_ALIASES.get(target, ()):
        region_key = _location_key(region)
        # "New South Wales" is an Australian region, not Wales in the UK.
        if region == "wales" and _contains_location_alias(location_key, "new south wales"):
            continue
        if _contains_location_alias(location_key, region_key):
            return "MATCH"
    if any(_contains_location_alias(location_key, _location_key(city)) for city in _LOCATION_CITY_ALIASES.get(target, ())):
        return "MATCH"
    if any(
        code != target
        and any(_contains_location_alias(location_key, _location_key(city)) for city in cities)
        for code, cities in _LOCATION_CITY_ALIASES.items()
    ):
        return "NO_MATCH"
    return "UNKNOWN"


# -----------------------------------------------------------------------------
# Isolated collection: one dead source never kills a run
# -----------------------------------------------------------------------------

Emitter = Dict[str, Any]  # {name, url, type, fetch: Callable[[], List[dict]]}


def scope_leads_to_country(
    raw_leads: List[Any],
    *,
    country_code: Optional[str],
    visa_rules: Optional[Dict[str, Any]] = None,
    max_matches: Optional[int] = None,
    audit_path: Optional[Path] = None,
    audit_run_id: Optional[str] = None,
    stage: str = "source_country_gate",
) -> Dict[str, Any]:
    """Keep only explicit country matches; audit foreign, unknown, and capped roles."""
    matched: List[Dict[str, Any]] = []
    dropped = unknown = limit_skipped = audit_count = audit_failures = fetched = 0

    def _audit(**kwargs: Any) -> int:
        nonlocal audit_failures
        try:
            return int(append_role_audit(audit_path, **kwargs))
        except Exception:
            # Audit I/O must not bypass the deterministic country filter.
            audit_failures += 1
            return 0

    for item in raw_leads:
        if not isinstance(item, dict):
            continue
        fetched += 1
        location = item.get("location") or item.get("locationName")
        status = classify_location_country(location, country_code, visa_rules) if country_code else "MATCH"
        location_text = _location_value_text(location)
        if status == "NO_MATCH":
            dropped += 1
            audit_count += _audit(
                run_id=audit_run_id, country_code=country_code or "",
                lead=item, decision="DROPPED", stage=stage,
                reasons=[f"country:NO_MATCH:{location_text or 'unresolved'}"],
                verdicts={"country": "NO_MATCH", "country_source": "location_normalizer"},
            )
            continue
        if status == "UNKNOWN":
            unknown += 1
            audit_count += _audit(
                run_id=audit_run_id, country_code=country_code or "",
                lead=item, decision="DEFERRED", stage=stage,
                reasons=[f"country:UNKNOWN_LOCATION:{location_text or 'missing'}"],
                verdicts={"country": "UNKNOWN", "country_source": "location_normalizer"},
            )
            continue
        if max_matches is not None and len(matched) >= max_matches:
            limit_skipped += 1
            audit_count += _audit(
                run_id=audit_run_id, country_code=country_code or "",
                lead=item, decision="DEFERRED", stage="source_limit",
                reasons=[f"source_limit:matched_role_cap:{max_matches}"],
                verdicts={"country": "MATCH"} if country_code else None,
            )
            continue
        matched.append(item)
    return {
        "leads": matched,
        "fetched": fetched,
        "country_dropped": dropped,
        "country_unknown": unknown,
        "source_limit_skipped": limit_skipped,
        "audit_count": audit_count,
        "audit_failures": audit_failures,
    }


def collect_isolated(
    emitters: List[Emitter],
    progress: Optional[Callable[[int, int], None]] = None,
    *,
    country_code: Optional[str] = None,
    visa_rules: Optional[Dict[str, Any]] = None,
    max_per_source: Optional[int] = None,
    audit_path: Optional[Path] = None,
    audit_run_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Run every emitter with per-source isolation.

    Returns {"leads": [...], "coverage": [...], "audit_count": n}. Raw leads
    are tagged with `_emitter` for traceability. When a country is requested,
    only explicit location matches are forwarded; mismatches are dropped and
    unknown locations deferred before normalization or model calls. The
    per-source limit applies to matching roles, not the first N global roles.
    Never raises for emitter failures.
    """
    leads: List[Dict[str, Any]] = []
    coverage: List[Dict[str, Any]] = []
    audit_count = 0
    total = len(emitters)
    for index, emitter in enumerate(emitters):
        name = emitter.get("name", "unknown")
        try:
            fetched = emitter.get("fetch", lambda: [])() or []
            if not isinstance(fetched, list):
                fetched = []
            raw_items = [item for item in fetched if isinstance(item, dict)]
            for item in raw_items:
                item.setdefault("_emitter", name)
            scoped = scope_leads_to_country(
                raw_items,
                country_code=country_code,
                visa_rules=visa_rules,
                max_matches=max_per_source,
                audit_path=audit_path,
                audit_run_id=audit_run_id,
            )
            source_leads = scoped["leads"]
            audit_count += scoped["audit_count"]
            leads.extend(source_leads)
            notes = (
                f"Fetched {scoped['fetched']}; forwarded {len(source_leads)}"
                + (f"; foreign excluded {scoped['country_dropped']}; location unknown {scoped['country_unknown']}"
                   if country_code else "")
                + (f"; target-country source-limit deferred {scoped['source_limit_skipped']}"
                   if scoped["source_limit_skipped"] else "")
                + (f"; audit write failures {scoped['audit_failures']}"
                   if scoped["audit_failures"] else "")
            )
            coverage.append({
                "name": name,
                "url": emitter.get("url", ""),
                "type": emitter.get("type", "direct_ats"),
                "status": "CHECKED",
                "fetched": scoped["fetched"],
                "forwarded": len(source_leads),
                "country_dropped": scoped["country_dropped"],
                "country_unknown": scoped["country_unknown"],
                "source_limit_skipped": scoped["source_limit_skipped"],
                "audit_failures": scoped["audit_failures"],
                "notes": notes,
            })
        except Exception as exc:
            coverage.append({
                "name": name,
                "url": emitter.get("url", ""),
                "type": emitter.get("type", "direct_ats"),
                "status": "FAILED",
                "fetched": 0,
                "forwarded": 0,
                "notes": f"Emitter failed in isolation: {str(exc)[:200]}",
            })
        if progress is not None:
            try:
                progress(index + 1, total)
            except Exception:
                pass
    return {"leads": leads, "coverage": coverage, "audit_count": audit_count}


# -----------------------------------------------------------------------------
# Single gating pass with reject-reason logging
# -----------------------------------------------------------------------------

def reject_histogram(rejected: List[Dict[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for entry in rejected:
        for reason in entry.get("reasons", []):
            counts[reason] = counts.get(reason, 0) + 1
    return counts


def _guidance_requires_confirmed_sponsorship(guidance: Optional[str]) -> bool:
    text = _location_key(guidance or "")
    sponsorship_topic = "sponsor" in text or "visa" in text
    confirmation = "confirmed" in text or "role confirmed" in text
    strictness = "only" in text or ("exclude" in text and "capable" in text)
    return sponsorship_topic and confirmation and strictness


def gate_leads(
    raw_leads: List[Dict[str, Any]],
    *,
    country_code: str,
    profile: Dict[str, Any],
    policy: Dict[str, Any],
    visa_rules: Dict[str, Any],
    sponsor_lookup: Any,
    sponsor_source: Optional[str],
    capability_source_type: str = "official_sponsor_register",
    default_location: Optional[str] = None,
    guidance: Optional[str] = None,
    requested_level: Optional[str] = None,
    progress: Optional[Callable[[int, int], None]] = None,
    analysis_progress: Optional[Callable[[int, int], None]] = None,
    audit_path: Optional[Path] = None,
    audit_run_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Normalize, dedupe, Jev-warm once, then evaluate every lead in one loop.

    sponsor_lookup is a set of normalized legal names or a callable(name)->bool.
    Only explicit target-country locations enter the model gate. Unknown locations
    and textless roles are deferred; model country guesses cannot overrule clear
    location evidence. Progress counts each raw input exactly once.
    """
    from job_pipeline import normalize_entity_name

    if requested_level:
        candidate = profile.get("candidate", {})
        employment = {**candidate.get("employment", {}), "target_levels": [normalize_level(requested_level)]}
        profile = {**profile, "candidate": {**candidate, "employment": employment}}

    if callable(sponsor_lookup):
        is_capable = sponsor_lookup
    else:
        capable_set = set(sponsor_lookup or set())
        is_capable = lambda name: normalize_entity_name(name) in capable_set

    normalized: List[Dict[str, Any]] = []
    quarantined: List[Dict[str, Any]] = []
    resolution_queue: List[Dict[str, Any]] = []
    audit_count = 0
    raw_total = len(raw_leads)
    if progress is not None:
        try:
            progress(0, raw_total)
        except Exception:
            pass
    for raw in raw_leads:
        result = normalize_lead(raw, default_location=default_location)
        if result["status"] == "OK":
            normalized.append(result["lead"])
        elif result["status"] == "NEEDS_RESOLUTION":
            item = dict(result["lead"])
            item["resolution_reasons"] = result["reasons"]
            resolution_queue.append(item)
            audit_count += int(append_role_audit(
                audit_path, run_id=audit_run_id, country_code=country_code, lead=item,
                decision="DEFERRED", stage="normalize", reasons=result["reasons"],
            ))
        else:
            quarantine_entry = {
                "title": (raw.get("title") if isinstance(raw, dict) else None),
                "company": (raw.get("company") if isinstance(raw, dict) else None),
                "url": _first_text(raw, URL_KEYS) if isinstance(raw, dict) else None,
                "reasons": [f"contract:{r}" for r in result["reasons"]],
            }
            quarantined.append(quarantine_entry)
            audit_count += int(append_role_audit(
                audit_path, run_id=audit_run_id, country_code=country_code, lead=raw,
                decision="QUARANTINED", stage="normalize", reasons=quarantine_entry["reasons"],
            ))

    eligible: List[Dict[str, Any]] = []
    evaluated: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    seen_keys: set = set()
    seen_dupes = 0
    completed_count = len(quarantined) + len(resolution_queue)

    def _mark_completed() -> None:
        nonlocal completed_count
        completed_count += 1
        if progress is not None:
            try:
                progress(completed_count, raw_total)
            except Exception:
                pass

    if completed_count and progress is not None:
        try:
            progress(completed_count, raw_total)
        except Exception:
            pass

    # Resolve dedupe and clear country outcomes before spending model calls.
    # The target-country matcher is conservative: unknown is deferred, never
    # guessed into (or out of) the requested market.
    country_matched: List[Dict[str, Any]] = []
    for lead in normalized:
        title = lead["title"]
        company = lead["company"]
        legal_name = lead["legal_employer_name"]
        apply_url = lead["apply_url"]
        location = lead.get("location")
        ckey = canonical_key(country_code, legal_name, lead["requisition_id"], apply_url)
        if ckey in seen_keys:
            seen_dupes += 1
            duplicate_entry = {
                "title": title, "company": company, "location": location, "url": apply_url,
                "reasons": ["duplicate_lead"],
            }
            rejected.append(duplicate_entry)
            audit_count += int(append_role_audit(
                audit_path, run_id=audit_run_id, country_code=country_code, lead=lead,
                decision="DROPPED", stage="deduplication", reasons=duplicate_entry["reasons"],
            ))
            _mark_completed()
            continue
        seen_keys.add(ckey)

        if is_general_application(title, lead["description"]):
            reasons = ["GENERAL_APPLICATION_NO_REQUISITION"]
            rejected.append({"title": title, "company": company, "location": location, "url": apply_url, "reasons": reasons})
            audit_count += int(append_role_audit(
                audit_path, run_id=audit_run_id, country_code=country_code, lead=lead,
                decision="DROPPED", stage="eligibility_gate", reasons=reasons,
            ))
            _mark_completed()
            continue

        country_status = classify_location_country(location, country_code, visa_rules)
        if country_status == "NO_MATCH":
            reason = f"country:NO_MATCH:{location} (location_normalizer)"
            rejection = {"title": title, "company": company, "location": location,
                         "url": apply_url, "reasons": [reason]}
            rejected.append(rejection)
            audit_count += int(append_role_audit(
                audit_path, run_id=audit_run_id, country_code=country_code, lead=lead,
                decision="DROPPED", stage="country_gate", reasons=[reason],
                verdicts={"country": "NO_MATCH", "country_source": "location_normalizer"},
            ))
            _mark_completed()
            continue
        if country_status == "UNKNOWN":
            item = dict(lead)
            item["resolution_reasons"] = ["country_location_unresolved"]
            resolution_queue.append(item)
            audit_count += int(append_role_audit(
                audit_path, run_id=audit_run_id, country_code=country_code, lead=lead,
                decision="DEFERRED", stage="country_gate",
                reasons=[f"country:UNKNOWN_LOCATION:{location or 'missing'}"],
                verdicts={"country": "UNKNOWN", "country_source": "location_normalizer"},
            ))
            _mark_completed()
            continue
        country_matched.append(lead)

    selected_provider = analysis_provider()
    cli_verdicts = None
    if selected_provider in CLI_ANALYSIS_PROVIDERS:
        wants = tuple(kind for kind in GATE_JEV_WANT if kind != "guidance" or guidance)
        cli_verdicts = cli_posting_verdicts([
            {
                "title": lead["title"], "description": lead["description"], "location": lead["location"],
                "company": lead["company"], "apply_url": lead["apply_url"], "country_code": country_code,
                "guidance": guidance,
            }
            for lead in country_matched
        ], profile=profile, want=wants, bulk=True, progress=analysis_progress)
    elif jev_enabled() and country_matched:
        try:
            preclassify_roles_jev(
                [(lead.get("title", ""), lead.get("description", ""), lead.get("location", "")) for lead in country_matched],
                profile=profile, max_workers=8, timeout_seconds=30.0,
                want=GATE_JEV_WANT,
                country_code=country_code, guidance=guidance,
            )
        except Exception:
            pass

    strict_sponsorship_only = _guidance_requires_confirmed_sponsorship(guidance)
    record_policy = policy
    if strict_sponsorship_only:
        record_policy = dict(policy)
        record_thresholds = dict(policy.get("application_thresholds", {}))
        record_thresholds["allowed_sponsorship_statuses"] = ["ROLE_CONFIRMED"]
        record_policy["application_thresholds"] = record_thresholds
    min_score = record_policy.get("application_thresholds", {}).get("minimum_fit_score", 0)
    allowed_sponsorship = set(record_policy.get("application_thresholds", {}).get("allowed_sponsorship_statuses", []))

    for index, lead in enumerate(country_matched):
        title = lead["title"]
        desc = lead["description"]
        company = lead["company"]
        legal_name = lead["legal_employer_name"]
        req_id = lead["requisition_id"]
        apply_url = lead["apply_url"]
        location = lead["location"]

        # The batch prewarm above asks all Stage-1 verdicts in one request per
        # role. Read those exact cache keys here so successful warmups don't
        # turn into serial one-question Jev requests inside the gate loop.
        if cli_verdicts is not None:
            verdicts = cli_verdicts[index]
        else:
            try:
                verdicts = jev_verdicts(
                    title, desc, location=location, profile=profile,
                    country_code=country_code, guidance=guidance,
                    want=GATE_JEV_WANT,
                )
            except Exception:
                verdicts = {}

        audit_verdicts = dict(verdicts)
        missing_analysis_evidence = []
        if selected_provider == "off":
            missing_analysis_evidence = ["Posting analysis was turned off for this search."]
        elif cli_verdicts is not None:
            missing_analysis_evidence = _missing_gate_evidence(verdicts, guidance)
        if selected_provider != "jev":
            audit_verdicts["analysis_provider"] = selected_provider
            audit_verdicts["analysis_status"] = "UNVERIFIED" if missing_analysis_evidence else "COMPLETE"
        audit_verdicts["country_model"] = verdicts.get("country")
        audit_verdicts["country"] = "MATCH"
        audit_verdicts["country_source"] = "location_normalizer"
        if verdicts.get("country") == "NO_MATCH":
            audit_verdicts["country_model_conflict"] = True
        if guidance and verdicts.get("guidance") == "OFF_GUIDANCE":
            explicit_sponsor_text = explicit_visa_sponsorship_excerpt(desc)
            sponsor_capable = bool(lead.get("legal_employer_name_provided") and is_capable(legal_name))
            offshore = (verdicts.get("offshore_signal") or {}).get("verdict", "UNKNOWN")
            contradiction_is_proven = bool(
                strict_sponsorship_only and explicit_sponsor_text and sponsor_capable
                and offshore != "DENIED"
            )
            if not contradiction_is_proven:
                rejection = {
                    "title": title, "company": company, "location": location, "url": apply_url,
                    "reasons": ["guidance:OFF_GUIDANCE"],
                }
                rejected.append(rejection)
                audit_count += int(append_role_audit(
                    audit_path, run_id=audit_run_id, country_code=country_code, lead=lead,
                    decision="DROPPED", stage="guidance_gate", reasons=rejection["reasons"], verdicts=audit_verdicts,
                ))
                _mark_completed()
                continue
            audit_verdicts["guidance_conflict_reviewed_by_evidence"] = True

        rec = make_record(
            company=company,
            legal_employer_name=legal_name,
            requisition_id=req_id,
            title=title,
            country_code=country_code,
            location=location,
            apply_url=apply_url,
            description=desc,
            profile=profile,
            policy=record_policy,
            visa_rules=visa_rules,
            is_sponsor_capable=bool(lead.get("legal_employer_name_provided") and is_capable(legal_name)),
            sponsor_source=sponsor_source,
            capability_source_type=capability_source_type,
            source_name=lead.get("source_name", company),
            posted_at=lead.get("posted_at"),
            salary=lead.get("salary"),
            original_url=lead.get("original_apply_url"),
            precomputed_verdicts=verdicts,
            missing_analysis_evidence=missing_analysis_evidence,
        )
        flag_uk_sponsor_affiliate(rec, is_capable, sponsor_source)
        analysis_unverified = "POSTING_ANALYSIS_UNVERIFIED" in rec["hard_disqualifiers"]
        if analysis_unverified:
            item = dict(lead)
            item["resolution_reasons"] = ["posting_analysis_unverified"]
            resolution_queue.append(item)
        evaluated.append(rec)
        if rec.get("application_eligible"):
            eligible.append(rec)
            audit_count += int(append_role_audit(
                audit_path, run_id=audit_run_id, country_code=country_code, lead=lead,
                decision="ELIGIBLE", stage="eligibility_gate", verdicts=audit_verdicts, record=rec,
            ))
        else:
            reasons: List[str] = []
            elig = rec.get("eligibility") or {}
            if elig.get("overall") != "PASS":
                for sub in elig.get("reasons", []) or ["eligibility:FAIL"]:
                    reasons.append(f"eligibility:{sub}")
            spons = (rec.get("sponsorship") or {}).get("status", "")
            if allowed_sponsorship and spons not in allowed_sponsorship:
                reasons.append(f"sponsorship:{spons}")
            for hard in rec.get("hard_disqualifiers", []) or []:
                reasons.append(f"hard:{hard}")
            score = (rec.get("fit") or {}).get("score", 0)
            if score < min_score:
                reasons.append(f"fit:{score}<{min_score}")
            if not reasons:
                reasons.append("ineligible:unknown")
            rejection = {
                "title": title, "company": company, "location": location, "url": apply_url,
                "level": rec.get("level"), "family": rec.get("job_family"),
                "reasons": reasons,
            }
            if not analysis_unverified:
                rejected.append(rejection)
            audit_count += int(append_role_audit(
                audit_path, run_id=audit_run_id, country_code=country_code, lead=lead,
                decision="DEFERRED" if analysis_unverified else "DROPPED", stage="eligibility_gate", reasons=reasons,
                verdicts=audit_verdicts, record=rec,
            ))
        _mark_completed()

    if completed_count != raw_total:
        raise RuntimeError(f"Stage-1 accounting mismatch: completed {completed_count} of {raw_total} input roles")
    if progress is not None:
        try:
            progress(raw_total, raw_total)
        except Exception:
            pass
    return {
        "eligible": eligible,
        "evaluated": evaluated,
        "rejected": rejected,
        "quarantined": quarantined,
        "resolution_queue": resolution_queue,
        "seen_dupes": seen_dupes,
        "audit_count": audit_count,
        "input_count": raw_total,
        "normalized_count": len(normalized),
        "country_matched_count": len(country_matched),
        "completed_count": completed_count,
        "country_unresolved_count": sum("country_location_unresolved" in (item.get("resolution_reasons") or []) for item in resolution_queue),
        "missing_description_count": sum("missing_description" in (item.get("resolution_reasons") or []) for item in resolution_queue),
        "strict_sponsorship_only": strict_sponsorship_only,
    }


# -----------------------------------------------------------------------------
# Bounded liveness verification (zero-token HTTP; never corrupts verdicts)
# -----------------------------------------------------------------------------

LIVENESS_CLOSED_SIGNALS = {"HTTP_404", "HTTP_410", "CLOSED_TEXT", "GENERIC_REDIRECT"}


def verify_liveness(
    records: List[Dict[str, Any]],
    limit: int = 40,
    progress: Optional[Callable[[int, int], None]] = None,
) -> Dict[str, Any]:
    """Re-open exact requisitions for liveness only (career-ops --verify pattern).

    Only records already built are checked, capped at `limit`. A closed signal
    marks the record CLOSED/ineligible with an AUDIT_ disqualifier; any other
    outcome (including network failure) leaves the record untouched — a failed
    check never corrupts prior evidence. Returns
    {"records": [...], "verified": int, "closed": int, "check_failed": int}.
    """
    from audit_job_urls import fetch_details

    checked = records[:max(0, limit)]
    verified = closed = check_failed = 0
    batch_pages = analysis_provider() != "jev"
    queued = []

    def apply_audit(rec: Dict[str, Any], error: str | None, *, missing_evidence: tuple[str, ...] = ()) -> None:
        nonlocal verified, closed, check_failed
        if error in LIVENESS_CLOSED_SIGNALS or error == "POSTING_ANALYSIS_UNVERIFIED":
            is_closed = error in LIVENESS_CLOSED_SIGNALS
            reason = f"AUDIT_{error}" if is_closed else error
            status = "CLOSED" if is_closed else "UNVERIFIED"
            rec["posting_status"] = status
            rec["application_eligible"] = False
            rec["hard_disqualifiers"] = sorted(set([*(rec.get("hard_disqualifiers") or []), reason]))
            if missing_evidence and isinstance(eligibility := rec.get("eligibility"), dict):
                existing = eligibility.get("unresolved_questions") or []
                eligibility["unresolved_questions"] = list(dict.fromkeys([*existing, *missing_evidence]))
            history = rec.get("decision_history")
            if isinstance(history, list):
                history.append({"at": iso_now(), "application_eligible": False,
                                "posting_status": status, "reasons": [reason],
                                "source": "ingest.verify_liveness"})
            closed += int(is_closed)
            check_failed += int(not is_closed)
        elif error:
            check_failed += 1
        else:
            verified += 1

    for index, rec in enumerate(checked):
        if progress is not None:
            try:
                progress(index, len(checked))
            except Exception:
                pass
        if not isinstance(rec, dict) or not rec.get("exact_apply_url"):
            check_failed += 1
            continue
        try:
            queue_length = len(queued)

            def observe(final_url: str, text: str) -> None:
                queued.append((rec, {"apply_url": rec["exact_apply_url"], "final_url": final_url, "page_text": text}))

            if batch_pages:
                _, _, _, error = fetch_details(rec, page_observer=observe)
            else:
                _, _, _, error = fetch_details(rec)
        except Exception:
            check_failed += 1
            continue
        if len(queued) == queue_length:
            apply_audit(rec, error)

    verdicts = cli_posting_verdicts([posting for _, posting in queued], profile=None, want=("link", "page_status"))
    for (rec, _), verdict in zip(queued, verdicts):
        missing_evidence = ()
        if verdict.get("page_status") == "CLOSED":
            error = "CLOSED_TEXT"
        elif verdict.get("link") == "GENERIC_CAREER_PAGE":
            error = "GENERIC_REDIRECT"
        else:
            missing_evidence = tuple(message for verified, message in (
                (verdict.get("link") == "EXACT_REQUISITION", "The application link could not be verified as a specific requisition."),
                (verdict.get("page_status") == "OPEN", "The posting page could not be verified as open."),
            ) if not verified)
            error = "POSTING_ANALYSIS_UNVERIFIED" if missing_evidence else None
        apply_audit(rec, error, missing_evidence=missing_evidence)
    if progress is not None:
        try:
            progress(len(checked), len(checked))
        except Exception:
            pass
    return {"records": records, "verified": verified, "closed": closed, "check_failed": check_failed}


# -----------------------------------------------------------------------------
# Single manifest assembler (pure except default run_at -> unit tested)
# -----------------------------------------------------------------------------

def build_manifest(
    *,
    country_code: str,
    run_number: int,
    date_run_str: str,
    inspected: int,
    eligible_count: int,
    saved_count: int,
    source_coverage: Optional[List[Dict[str, Any]]] = None,
    quarantine: Optional[List[Dict[str, Any]]] = None,
    resolution_queue: Optional[List[Dict[str, Any]]] = None,
    reject_histogram: Optional[Dict[str, int]] = None,
    repairs: int = 0,
    seen_dupes: int = 0,
    guidance: str = "",
    status: str = "COMPLETED",
    completed: bool = True,
    run_at: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assemble a run manifest. One function, all runners, covered by tests."""
    manifest: Dict[str, Any] = {
        "version": "2.0.0",
        "country_code": country_code,
        "run_at": run_at or iso_now(),
        "run_number": run_number,
        "date_run_str": date_run_str,
        "exact_requisitions_inspected": inspected,
        "eligible_count": eligible_count,
        "saved_count": saved_count,
        "source_coverage": source_coverage or [],
        "quarantine": quarantine or [],
        "quarantine_count": len(quarantine or []),
        "resolution_queue": resolution_queue or [],
        "resolution_count": len(resolution_queue or []),
        "reject_histogram": reject_histogram or {},
        "repairs": repairs,
        "seen_dupes": seen_dupes,
        "guidance_prompt": guidance,
        "status": status,
        "completed": completed,
    }
    if extra:
        manifest.update(extra)
    return manifest


def manifest_for_paths() -> Path:
    return Path(__file__).resolve().parent
