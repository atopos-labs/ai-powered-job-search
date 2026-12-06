"""Build the candidate evidence available to an application preparation session."""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
import sys


_PROFILE_FIELDS = (
    "identity", "languages", "links", "education", "employment", "technical_stack",
    "certifications", "projects", "skills", "publications", "awards",
    "verified_metrics", "verified_claims", "search_preferences", "ats_screening_assertions", "work_modes",
)
_PREFERENCE_FIELDS = (
    "target_levels", "primary_levels", "secondary_volume_levels", "selective_stretch_levels",
    "deprioritized_levels", "priority_domains", "priority_languages", "exclude_unless_explicitly_transferable",
    "priority_channels", "locations", "work_modes", "ats_screening_defaults",
)
_ANSWER_FIELDS = ("pattern", "normalized_pattern", "value", "scope", "category", "last_confirmed_at")
_PRIVATE_KEYS = re.compile(
    r"password|passphrase|(?:login|api|auth|access|account)[_ -]?credentials?|api[_ -]?key|private[_ -]?key|client[_ -]?secret|"
    r"(?:access|refresh|auth|bearer|session)[_ -]?token|"
    r"(?:^|[_ -])(?:secrets?|token|resume[_ -]?path|one[_ -]?time[_ -]?code|cookie|otp|mfa|2fa)(?:$|[_ -])",
    re.IGNORECASE,
)
_IDENTITY_FIELDS = (
    "full_name", "first_name", "middle_name", "last_name", "preferred_name", "email", "phone",
    "address_line1", "address_line2", "city", "state", "province", "postal_code", "postcode",
    "country", "dob", "gender", "current_city", "current_country", "citizenship", "willing_to_relocate",
)
_LINK_FIELDS = ("linkedin", "github", "portfolio", "website")


def _dict(value):
    return value if isinstance(value, dict) else {}


def _sanitize_evidence(value):
    if isinstance(value, dict):
        return {
            key: _sanitize_evidence(item) for key, item in value.items()
            if isinstance(key, str) and key.casefold() not in {"credential", "credentials"} and not _PRIVATE_KEYS.search(key)
        }
    if isinstance(value, list):
        return [_sanitize_evidence(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value if value is None or isinstance(value, (str, int, float, bool)) else None


def _select(value, keys):
    data = _dict(value)
    return {key: _sanitize_evidence(data[key]) for key in keys if key in data}


def _scoped_answers(entries, job_id, country_code):
    scopes = {"global"}
    if job_id:
        scopes.add(f"job:{job_id}")
    if country_code and country_code.upper() != "ALL":
        scopes.add(f"country:{country_code.upper()}")
    return [
        _select(entry, _ANSWER_FIELDS) for entry in entries
        if isinstance(entry, dict) and "value" in entry
        and isinstance(entry.get("pattern"), str) and entry["pattern"].strip()
        and not _PRIVATE_KEYS.search(entry["pattern"])
        and isinstance(entry.get("scope"), str) and entry["scope"] in scopes
    ]


def read_application_context(config_dir: Path, job_id: str, country_code: str, source: str) -> dict:
    """Read one named source from the workspace's candidate configuration."""
    root = Path(__file__).resolve().parents[2]
    for path in (root, root / "pipeline" / "scripts"):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    from candidate_config import load_answers, load_candidate_profile, load_work_preferences

    if source == "answers":
        return {"answers": _scoped_answers(load_answers(config_dir)["answers"], job_id, country_code)}
    if source == "profile":
        try:
            profile = load_candidate_profile(config_dir)
        except (OSError, ValueError, AttributeError, TypeError):
            profile = {}
        candidate = _select(_dict(profile).get("candidate"), _PROFILE_FIELDS)
        for name, fields in (("identity", _IDENTITY_FIELDS), ("links", _LINK_FIELDS)):
            if name in candidate:
                candidate[name] = _select(candidate[name], fields)
        return {"candidate": candidate}
    if source == "preferences":
        try:
            preferences = load_work_preferences(config_dir)
        except (OSError, ValueError, AttributeError, TypeError):
            preferences = {}
        return _select(preferences, _PREFERENCE_FIELDS)
    raise ValueError("Unknown application context source")


def main() -> int:
    if len(sys.argv) != 5:
        return 2
    directory, job_id, country_code, source = sys.argv[1:]
    config_dir = Path(directory)
    if not config_dir.is_absolute() or source not in {"profile", "preferences", "answers"}:
        return 2
    data = read_application_context(config_dir, job_id, country_code, source)
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    sys.stdout.buffer.write(payload.encode("utf-8", errors="replace") + b"\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
