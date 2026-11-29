#!/usr/bin/env python3
"""Shared candidate config loader — AIHawk-style split, backward compatible.

Single source of truth stays ``pipeline/config/candidate_profile.json``.
Two optional overlays (never required, never break existing runs):

* ``pipeline/config/work_preferences.json`` — search/locations/work-mode
  preferences (target levels, domains, channels, notice period).
* ``pipeline/config/secrets.local.json`` — local-only contact fields + API
  keys (gitignored). Values override only in-memory contact fields.
* ``pipeline/config/answers.json`` — learned answers memory for ATS screening.

``load_candidate_profile()`` returns the merged profile dict every other
module already expects, so all call sites keep working unchanged.
``load_work_preferences()`` exposes the split preferences with a fallback
that derives them from the merged profile when the file is absent.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from job_pipeline import read_json, write_json


def _config_dir(config_dir: Path | None) -> Path:
    if config_dir is not None:
        return config_dir
    from workspace_runtime import initialize_workspace
    return initialize_workspace() / "config"


def _read_work_preferences(directory: Path) -> dict[str, Any]:
    try:
        preferences = read_json(directory / "work_preferences.json")
    except (OSError, ValueError):
        return {}
    return preferences if isinstance(preferences, dict) else {}


def _merge_work_modes(base: Any, override: Any) -> dict[str, Any]:
    return {**(base if isinstance(base, dict) else {}), **(override if isinstance(override, dict) else {})}


def load_candidate_profile(config_dir: Path | None = None) -> dict[str, Any]:
    """Load the candidate profile and its optional work-mode and contact overlays."""
    directory = _config_dir(config_dir)
    profile = read_json(directory / "candidate_profile.json")
    candidate = profile.get("candidate")
    if not isinstance(candidate, dict):
        return profile
    work_modes = _read_work_preferences(directory).get("work_modes")
    if isinstance(work_modes, dict) and work_modes:
        candidate["work_modes"] = _merge_work_modes(candidate.get("work_modes"), work_modes)
    secrets_path = directory / "secrets.local.json"
    if not secrets_path.exists():
        return profile
    try:
        secrets = read_json(secrets_path)
    except Exception:
        return profile
    if not isinstance(secrets, dict):
        return profile
    identity = candidate.setdefault("identity", {})
    links = candidate.setdefault("links", {})
    if isinstance(identity, dict):
        for field in ("email", "phone"):
            value = secrets.get(field)
            if isinstance(value, str):
                identity[field] = value.strip()
    if isinstance(links, dict):
        for field in ("linkedin", "github"):
            value = secrets.get(field)
            if isinstance(value, str):
                links[field] = value.strip()
    return profile


def load_work_preferences(
    config_dir: Path | None = None,
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Load work_preferences.json, falling back to candidate_profile.json.

    The fallback derives the same shape from
    ``candidate.employment`` / ``candidate.search_preferences`` /
    ``candidate.ats_screening_assertions`` so validators and runners behave
    identically whether or not the split file exists.
    """
    directory = _config_dir(config_dir)
    prefs = _read_work_preferences(directory)
    if prefs.get("target_levels"):
        return prefs
    merged = profile if isinstance(profile, dict) else load_candidate_profile(directory)
    candidate = merged.get("candidate", {}) if isinstance(merged, dict) else {}
    employment = candidate.get("employment", {}) if isinstance(candidate, dict) else {}
    search_prefs = candidate.get("search_preferences", {}) if isinstance(candidate, dict) else {}
    assertions = candidate.get("ats_screening_assertions", {}) if isinstance(candidate, dict) else {}
    identity = candidate.get("identity", {}) if isinstance(candidate, dict) else {}
    availability = employment.get("availability", {}) if isinstance(employment, dict) else {}
    return {
        "version": "1.0.0-fallback",
        "source": "derived from candidate_profile.json (work_preferences.json absent)",
        "target_levels": list(employment.get("target_levels", []) or []),
        "primary_levels": list(search_prefs.get("primary_levels", []) or []),
        "secondary_volume_levels": list(search_prefs.get("secondary_volume_levels", []) or []),
        "selective_stretch_levels": list(search_prefs.get("selective_stretch_levels", []) or []),
        "deprioritized_levels": list(search_prefs.get("deprioritized_levels", []) or []),
        "priority_domains": list(search_prefs.get("priority_domains", []) or []),
        "priority_languages": list(search_prefs.get("priority_languages", []) or []),
        "exclude_unless_explicitly_transferable": list(
            search_prefs.get("exclude_unless_explicitly_transferable", []) or []
        ),
        "priority_channels": list(search_prefs.get("priority_channels", []) or []),
        "locations": {
            "current_city": identity.get("current_city", ""),
            "current_country": identity.get("current_country", ""),
            "citizenship": identity.get("citizenship", ""),
            "willing_to_relocate": identity.get("willing_to_relocate"),
            "notice_period_days": employment.get("notice_period_days"),
            "available_after_notice_period": availability.get("available_after_notice_period"),
            "willing_to_relocate_immediately": assertions.get("willing_to_relocate_immediately"),
            "willing_to_relocate_after_notice_period": assertions.get("willing_to_relocate_after_notice_period"),
        },
        "work_modes": _merge_work_modes(candidate.get("work_modes"), prefs.get("work_modes")),
        "ats_screening_defaults": {
            "requires_visa_sponsorship": assertions.get("requires_visa_sponsorship"),
            "has_domestic_work_authorization_without_sponsorship": assertions.get("has_domestic_work_authorization_without_sponsorship"),
            "former_amazon_employee": assertions.get("former_amazon_employee"),
            "eeo_demographic_preference": assertions.get("eeo_demographic_preference", ""),
        },
    }


def normalize_screening_label(text: str) -> str:
    """Normalize a question or form label for deterministic matching."""
    cleaned = "".join(ch if ch.isalnum() else " " for ch in text.lower())
    return " ".join(cleaned.split())


def load_answers(config_dir: Path | None = None) -> dict[str, Any]:
    """Load learned screening answers from answers.json."""
    directory = _config_dir(config_dir)
    answers_path = directory / "answers.json"
    if not answers_path.exists():
        return {"version": "1.0.0", "answers": []}
    try:
        data = read_json(answers_path)
        if isinstance(data, dict) and isinstance(data.get("answers"), list):
            return data
    except Exception:
        pass
    return {"version": "1.0.0", "answers": []}


def save_answer(
    label_or_pattern: str,
    value: Any,
    scope: str = "global",
    category: str = "screening",
    config_dir: Path | None = None,
) -> None:
    """Save or update an answer in answers.json with scoping."""
    directory = _config_dir(config_dir)
    data = load_answers(directory)
    norm = normalize_screening_label(label_or_pattern)
    if not norm:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    answers = data.setdefault("answers", [])
    updated = False
    for entry in answers:
        if isinstance(entry, dict) and entry.get("scope") == scope and entry.get("normalized_pattern") == norm:
            entry["value"] = value
            entry["last_confirmed_at"] = now_iso
            if category:
                entry["category"] = category
            updated = True
            break
    if not updated:
        answers.append({
            "pattern": label_or_pattern,
            "normalized_pattern": norm,
            "value": value,
            "scope": scope,
            "category": category,
            "last_confirmed_at": now_iso,
        })
    data["last_updated"] = now_iso
    write_json(directory / "answers.json", data)


def resolve_answer_from_memory(
    label: str,
    country: str | None = None,
    job_id: str | None = None,
    config_dir: Path | None = None,
    include_updated_at: bool = False,
) -> tuple[Any, str] | tuple[Any, str, str | None] | None:
    """Resolve a learned answer without matching unrelated short labels."""
    directory = _config_dir(config_dir)
    data = load_answers(directory)
    norm = normalize_screening_label(label)
    if not norm:
        return None
    answers = data.get("answers", [])
    if not isinstance(answers, list):
        return None

    target_scopes: list[str] = []
    if job_id:
        target_scopes.append(f"job:{job_id}")
    if country:
        target_scopes.append(f"country:{country.upper()}")
    target_scopes.append("global")

    generic_singletons = {
        "name", "first", "last", "phone", "email", "country", "city",
        "location", "address", "salary", "text", "textbox",
    }
    target_tokens = frozenset(norm.split())

    def match_rank(entry_norm: str) -> int | None:
        if not entry_norm:
            return None
        if entry_norm == norm:
            return 0
        entry_tokens = frozenset(entry_norm.split())
        if entry_tokens == target_tokens:
            return 1
        shorter, longer = (
            (entry_tokens, target_tokens)
            if len(entry_tokens) <= len(target_tokens)
            else (target_tokens, entry_tokens)
        )
        shorter_norm, longer_norm = (
            (entry_norm, norm)
            if len(entry_tokens) <= len(target_tokens)
            else (norm, entry_norm)
        )
        if (
            len(shorter) >= 2
            and shorter_norm not in generic_singletons
            and longer_norm not in generic_singletons
            and shorter.issubset(longer)
        ):
            return 2
        return None

    def confirmed_at(entry: dict[str, Any]) -> float:
        raw_timestamp = entry.get("last_confirmed_at")
        try:
            parsed = datetime.fromisoformat(str(raw_timestamp).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except (TypeError, ValueError, OverflowError):
            return 0.0

    for target_scope in target_scopes:
        matches: list[tuple[int, float, dict[str, Any]]] = []
        for entry in answers:
            if not isinstance(entry, dict) or entry.get("scope") != target_scope:
                continue
            entry_norm = entry.get("normalized_pattern") or normalize_screening_label(str(entry.get("pattern") or ""))
            rank = match_rank(entry_norm)
            if rank is not None:
                matches.append((rank, confirmed_at(entry), entry))
        if matches:
            best_rank = min(match[0] for match in matches)
            best_time = max(match[1] for match in matches if match[0] == best_rank)
            best = [entry for rank, timestamp, entry in matches if rank == best_rank and timestamp == best_time]
            best_values = [entry.get("value") for entry in best]
            if any(value != best_values[0] for value in best_values[1:]):
                return None
            if include_updated_at:
                return best_values[0], target_scope, best[0].get("last_confirmed_at")
            return best_values[0], target_scope
    return None
