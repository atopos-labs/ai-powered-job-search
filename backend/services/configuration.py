"""Local configuration loading, validation, and persistence for Mission Control."""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from .schema_validation import SchemaAdapter


from .settings import (
    ALLOWED_COUNTRIES, ALLOWED_ENGINES, ALLOWED_LEVELS, LEGACY_LEVEL_ALIASES,
    ConfigurationError, DEFAULT_APP_SETTINGS, RuntimePaths, validate_app_settings,
)

DOCUMENT_FILES = {
    "candidate_profile": "candidate_profile.json",
    "work_preferences": "work_preferences.json",
    "search_policy": "search_policy.json",
    "remote_search_policy": "remote_search_policy.json",
    "visa_rules": "visa_rules.json",
}
REMOTE_POLICY_LOCAL_FILE = "remote_search_policy.local.json"

SCHEMA_FILES = {
    "candidate_profile": "candidate_profile.schema.json",
    "work_preferences": "work_preferences.schema.json",
    "search_policy": "search_policy.schema.json",
    "visa_rules": "visa_rules.schema.json",
}

CONTACT_FIELDS = {
    "email": ("identity", "email"),
    "phone": ("identity", "phone"),
    "linkedin": ("links", "linkedin"),
    "github": ("links", "github"),
}
_MISSING = object()
_SYNCED_PROFILE_PREFERENCE_PATHS = (
    (("candidate", "employment", "target_levels"), ("target_levels",)),
    *(
        (("candidate", "search_preferences", key), (key,))
        for key in (
            "primary_levels",
            "secondary_volume_levels",
            "selective_stretch_levels",
            "deprioritized_levels",
            "priority_domains",
            "priority_languages",
            "preferred_tech_stack",
            "preferred_locations",
            "preferred_engagement",
            "exclude_unless_explicitly_transferable",
            "priority_channels",
        )
    ),
    *(
        (("candidate", "identity", key), ("locations", key))
        for key in ("current_city", "current_country", "citizenship", "willing_to_relocate")
    ),
    (("candidate", "employment", "notice_period_days"), ("locations", "notice_period_days")),
    (
        ("candidate", "employment", "availability", "available_after_notice_period"),
        ("locations", "available_after_notice_period"),
    ),
    *(
        (("candidate", "ats_screening_assertions", key), ("locations", key))
        for key in ("willing_to_relocate_immediately", "willing_to_relocate_after_notice_period")
    ),
    *(
        (("candidate", "ats_screening_assertions", key), ("ats_screening_defaults", key))
        for key in (
            "requires_visa_sponsorship",
            "has_domestic_work_authorization_without_sponsorship",
            "former_amazon_employee",
            "eeo_demographic_preference",
        )
    ),
)


def _get_path(value: dict[str, Any], path: tuple[str, ...], default: Any = None) -> Any:
    current: Any = value
    for part in path:
        if not isinstance(current, dict) or part not in current:
            return default
        current = current[part]
    return current


def _set_path(value: dict[str, Any], path: tuple[str, ...], item: Any) -> None:
    current = value
    for part in path[:-1]:
        child = current.get(part)
        if not isinstance(child, dict):
            child = {}
            current[part] = child
        current = child
    current[path[-1]] = copy.deepcopy(item)


def _delete_path(value: dict[str, Any], path: tuple[str, ...]) -> None:
    current: Any = value
    for part in path[:-1]:
        if not isinstance(current, dict) or part not in current:
            return
        current = current[part]
    if isinstance(current, dict):
        current.pop(path[-1], None)


def sync_preferences_from_profile(
    preferences: dict[str, Any], profile: dict[str, Any]
) -> dict[str, Any]:
    """Refresh the split preference file from its candidate-profile source."""
    result = copy.deepcopy(preferences)
    result.setdefault("version", "1.0.0")
    for key in ("priority_domains", "priority_languages", "priority_channels"):
        result.setdefault(key, [])
    candidate = profile.get("candidate", {})
    employment = candidate.get("employment", {})
    search = candidate.get("search_preferences", {})
    identity = candidate.get("identity", {})
    assertions = candidate.get("ats_screening_assertions", {})

    result["target_levels"] = copy.deepcopy(employment.get("target_levels", []))
    for key in (
        "primary_levels",
        "secondary_volume_levels",
        "selective_stretch_levels",
        "deprioritized_levels",
        "priority_domains",
        "priority_languages",
        "exclude_unless_explicitly_transferable",
        "priority_channels",
    ):
        if key in search:
            result[key] = copy.deepcopy(search[key])

    locations = result.setdefault("locations", {})
    for key, source in (
        ("current_city", identity),
        ("current_country", identity),
        ("citizenship", identity),
        ("willing_to_relocate", identity),
        ("notice_period_days", employment),
    ):
        if key in source:
            locations[key] = copy.deepcopy(source[key])
    availability = employment.get("availability", {})
    if "available_after_notice_period" in availability:
        locations["available_after_notice_period"] = copy.deepcopy(
            availability["available_after_notice_period"]
        )
    for key in (
        "willing_to_relocate_immediately",
        "willing_to_relocate_after_notice_period",
    ):
        if key in assertions:
            locations[key] = copy.deepcopy(assertions[key])

    defaults = result.setdefault("ats_screening_defaults", {})
    for key in (
        "requires_visa_sponsorship",
        "has_domestic_work_authorization_without_sponsorship",
        "former_amazon_employee",
        "eeo_demographic_preference",
    ):
        if key in assertions:
            defaults[key] = copy.deepcopy(assertions[key])
    return result


def sync_profile_from_preferences(
    profile: dict[str, Any], preferences: dict[str, Any]
) -> dict[str, Any]:
    """Apply editable split preferences back to the candidate-profile source."""
    result = copy.deepcopy(profile)
    candidate = result.setdefault("candidate", {})
    employment = candidate.setdefault("employment", {})
    search = candidate.setdefault("search_preferences", {})
    identity = candidate.setdefault("identity", {})
    assertions = candidate.setdefault("ats_screening_assertions", {})

    if "target_levels" in preferences:
        employment["target_levels"] = copy.deepcopy(preferences["target_levels"])
    for key in (
        "primary_levels",
        "secondary_volume_levels",
        "selective_stretch_levels",
        "deprioritized_levels",
        "priority_domains",
        "priority_languages",
        "exclude_unless_explicitly_transferable",
        "priority_channels",
    ):
        if key in preferences:
            search[key] = copy.deepcopy(preferences[key])

    locations = preferences.get("locations", {})
    for key in ("current_city", "current_country", "citizenship", "willing_to_relocate"):
        if key in locations:
            identity[key] = copy.deepcopy(locations[key])
    if "notice_period_days" in locations:
        employment["notice_period_days"] = copy.deepcopy(locations["notice_period_days"])
    if "available_after_notice_period" in locations:
        employment.setdefault("availability", {})["available_after_notice_period"] = copy.deepcopy(
            locations["available_after_notice_period"]
        )
    for key in (
        "willing_to_relocate_immediately",
        "willing_to_relocate_after_notice_period",
    ):
        if key in locations:
            assertions[key] = copy.deepcopy(locations[key])
    for key, item in preferences.get("ats_screening_defaults", {}).items():
        assertions[key] = copy.deepcopy(item)
    return result


class ConfigurationService:
    """Reads and atomically saves only the known Mission Control config files."""

    def __init__(self, pipeline_root: Path):
        self.pipeline_root = Path(pipeline_root)
        self.config_dir = self.pipeline_root / "config"
        self.schema_dir = Path(__file__).resolve().parents[2] / "pipeline" / "schemas"
        self.settings_path = self.config_dir / "mission_control_settings.json"
        self.secrets_path = self.config_dir / "secrets.local.json"

    def _read_json(self, path: Path, *, required: bool = True) -> dict[str, Any]:
        if path.name in {"search_policy.json", "remote_search_policy.json", "visa_rules.json"}:
            override = path.with_name(f"{path.stem}.local.json")
            if override.exists():
                path = override
        if not path.exists():
            if required:
                raise ConfigurationError(f"Configuration file is missing: {path.name}")
            return {}
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigurationError(f"Could not read {path.name}: {exc}") from exc
        if not isinstance(value, dict):
            raise ConfigurationError(f"{path.name} must contain a JSON object.")
        return value

    def _settings(self) -> dict[str, Any]:
        settings = {**DEFAULT_APP_SETTINGS, **self._read_json(self.settings_path, required=False)}
        default_level = settings.get("default_level")
        if isinstance(default_level, str):
            default_level = default_level.upper()
            settings["default_level"] = LEGACY_LEVEL_ALIASES.get(default_level, default_level)
        self._validate_settings(settings)
        return settings

    def _read_profile(self) -> dict[str, Any]:
        profile = self._validate_document(
            "candidate_profile",
            self._read_json(self.config_dir / DOCUMENT_FILES["candidate_profile"]),
        )
        secrets = self._read_json(self.secrets_path, required=False)
        candidate = profile.get("candidate", {})
        for name, (section, key) in CONTACT_FIELDS.items():
            if name not in secrets:
                continue
            target = candidate.setdefault(section, {})
            if isinstance(target, dict) and isinstance(secrets[name], str):
                target[key] = secrets[name]
        return self._validate_document("candidate_profile", profile)

    def _read_work_preferences(self, profile: dict[str, Any]) -> dict[str, Any]:
        path = self.config_dir / DOCUMENT_FILES["work_preferences"]
        if path.exists():
            return self._validate_document("work_preferences", self._read_json(path))
        return self._validate_document(
            "work_preferences", sync_preferences_from_profile({}, profile)
        )

    def defaults(self) -> dict[str, Any]:
        settings = self._settings()
        profile = self._read_profile()
        candidate = profile.get("candidate", {})
        identity = candidate.get("identity", {})
        employment = candidate.get("employment", {})
        yoe = employment.get("total_years_experience")
        summary_parts = [str(identity.get("current_country") or "").strip()]
        if yoe not in (None, ""):
            summary_parts.append(f"{yoe} YOE")
        # Binary paths are available only on the local configuration screen.
        safe_settings = {key: value for key, value in settings.items() if not key.endswith("_cli_path")}
        return {
            "settings": safe_settings,
            "candidate_summary": " · ".join(part for part in summary_parts if part),
        }

    def load(self) -> dict[str, Any]:
        profile = self._read_profile()
        documents = {
            "candidate_profile": profile,
            "work_preferences": self._read_work_preferences(profile),
            "app_settings": self._settings(),
        }
        for key in ("search_policy", "remote_search_policy", "visa_rules"):
            base = self._read_json(self.config_dir / DOCUMENT_FILES[key])
            if key == "remote_search_policy":
                override_path = self.config_dir / REMOTE_POLICY_LOCAL_FILE
                # The editor saves a complete effective document. Treat its local
                # copy as authoritative so explicitly removed keys stay removed.
                if override_path.exists():
                    base = self._read_json(override_path)
            documents[key] = self._validate_document(key, base)
        return documents

    _validate_settings = staticmethod(validate_app_settings)

    def _validate_document(self, name: str, document: Any) -> dict[str, Any]:
        if not isinstance(document, dict):
            raise ConfigurationError(f"{name.replace('_', ' ').title()} must be a JSON object.")
        if name == "remote_search_policy":
            required_sections = (
                "compensation_rules",
                "hard_gates",
                "ranking_weights",
                "application_thresholds",
            )
            for section in required_sections:
                if not isinstance(document.get(section), dict):
                    raise ConfigurationError(
                        f"Remote search policy {section} must be a JSON object."
                    )
        if name == "candidate_profile":
            candidate = document.get("candidate")
            if not isinstance(candidate, dict):
                raise ConfigurationError("Candidate profile candidate section must be a JSON object.")
            object_sections = (
                "identity",
                "employment",
                "technical_stack",
                "search_preferences",
                "ats_screening_assertions",
                "links",
                "education",
            )
            for section in object_sections:
                if section in candidate and not isinstance(candidate[section], dict):
                    raise ConfigurationError(f"Candidate profile candidate.{section} must be a JSON object.")
            employment = candidate.get("employment", {})
            if "availability" in employment and not isinstance(employment["availability"], dict):
                raise ConfigurationError("Candidate profile candidate.employment.availability must be a JSON object.")
            for key in ("target_levels",):
                if key in employment and not isinstance(employment[key], list):
                    raise ConfigurationError(f"Candidate profile candidate.employment.{key} must be a JSON array.")
            search = candidate.get("search_preferences", {})
            for key in (
                "primary_levels",
                "secondary_volume_levels",
                "selective_stretch_levels",
                "deprioritized_levels",
                "priority_domains",
                "priority_languages",
                "exclude_unless_explicitly_transferable",
                "priority_channels",
            ):
                if key in search and not isinstance(search[key], list):
                    raise ConfigurationError(f"Candidate profile candidate.search_preferences.{key} must be a JSON array.")
        schema_file = SCHEMA_FILES.get(name)
        if schema_file:
            schema = self._read_json(self.schema_dir / schema_file)
            errors = SchemaAdapter(schema, formats=True).errors(document)
            if errors:
                error = errors[0]
                location = ".".join(map(str, error.absolute_path)) or "document root"
                raise ConfigurationError(f"{name.replace('_', ' ').title()} invalid at {location}: {error.message}")
        return copy.deepcopy(document)

    @staticmethod
    def _atomic_write(path: Path, value: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
            ) as stream:
                temp_path = Path(stream.name)
                json.dump(value, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, path)
        finally:
            if temp_path is not None and temp_path.exists():
                temp_path.unlink()

    @staticmethod
    def _needs_write(path: Path, value: dict[str, Any]) -> bool:
        if not path.exists():
            return True
        try:
            return json.loads(path.read_text(encoding="utf-8")) != value
        except (OSError, json.JSONDecodeError):
            return True

    def save(self, payload: dict[str, Any]) -> dict[str, Any]:
        allowed = {*DOCUMENT_FILES, "app_settings"}
        unknown = set(payload) - allowed
        if unknown:
            raise ConfigurationError(f"Unknown configuration documents: {', '.join(sorted(unknown))}")

        current = self.load()
        updated = copy.deepcopy(current)
        for name, value in payload.items():
            if name == "app_settings":
                if not isinstance(value, dict):
                    raise ConfigurationError("Scout defaults must be a JSON object.")
                settings = {**DEFAULT_APP_SETTINGS, **value}
                self._validate_settings(settings)
                updated[name] = settings
            else:
                updated[name] = self._validate_document(name, value)

        profile_changed = updated["candidate_profile"] != current["candidate_profile"]
        preferences_changed = updated["work_preferences"] != current["work_preferences"]
        if profile_changed and preferences_changed:
            # Profile wins only for fields both sources changed. Preserve independent
            # edits from each tab instead of dropping the entire preferences document.
            profile = updated["candidate_profile"]
            preferences = updated["work_preferences"]
            for profile_path, preferences_path in _SYNCED_PROFILE_PREFERENCE_PATHS:
                current_profile_value = _get_path(current["candidate_profile"], profile_path, _MISSING)
                new_profile_value = _get_path(profile, profile_path, _MISSING)
                current_preferences_value = _get_path(current["work_preferences"], preferences_path, _MISSING)
                new_preferences_value = _get_path(preferences, preferences_path, _MISSING)
                if (
                    new_preferences_value != current_preferences_value
                    and new_profile_value == current_profile_value
                ):
                    if new_preferences_value is _MISSING:
                        _delete_path(profile, profile_path)
                    else:
                        _set_path(profile, profile_path, new_preferences_value)
            updated["work_preferences"] = sync_preferences_from_profile(preferences, profile)
        elif preferences_changed:
            updated["candidate_profile"] = sync_profile_from_preferences(
                updated["candidate_profile"], updated["work_preferences"]
            )
        else:
            updated["work_preferences"] = sync_preferences_from_profile(
                updated["work_preferences"], updated["candidate_profile"]
            )

        # Keep personal contact details in the gitignored local secrets overlay.
        profile_to_save = copy.deepcopy(updated["candidate_profile"])
        secrets = self._read_json(self.secrets_path, required=False)
        candidate = profile_to_save.get("candidate", {})
        for name, (section, key) in CONTACT_FIELDS.items():
            value = _get_path(candidate, (section, key), "")
            if not isinstance(value, str):
                raise ConfigurationError(f"Candidate contact field {name} must be text.")
            secrets[name] = value
            _set_path(candidate, (section, key), "")
        # Recheck after sync and contact-field split; paths and contacts stay local.
        self._validate_document("candidate_profile", profile_to_save)
        self._validate_document("work_preferences", updated["work_preferences"])

        to_write: list[tuple[Path, dict[str, Any]]] = [
            (self.config_dir / DOCUMENT_FILES["candidate_profile"], profile_to_save),
            (self.config_dir / DOCUMENT_FILES["work_preferences"], updated["work_preferences"]),
            (self.settings_path, updated["app_settings"]),
            (self.secrets_path, secrets),
        ]
        for key in ("search_policy", "remote_search_policy", "visa_rules"):
            if key not in payload or updated[key] == current[key]:
                continue
            path = (
                self.config_dir / REMOTE_POLICY_LOCAL_FILE
                if key == "remote_search_policy"
                else self.config_dir / f"{Path(DOCUMENT_FILES[key]).stem}.local.json"
            )
            to_write.append((path, updated[key]))
        # Every document is validated before the first file is replaced.
        for path, document in to_write:
            if self._needs_write(path, document):
                self._atomic_write(path, document)
        return self.load()

    def resolve_cli(self, engine: str, settings: dict[str, Any]) -> str:
        """Honor an explicit path, otherwise autodetect without a user-specific path."""
        if engine == "opencode":
            from pipeline.scripts.opencode_cli import resolve_opencode
            configured = str(settings.get("opencode_cli_path") or "").strip()
            return resolve_opencode(configured) or configured or "opencode"
        key = "codex_cli_path" if engine == "codex" else "gemini_cli_path"
        configured = str(settings.get(key, "")).strip()
        if configured:
            return configured

        executable = "codex.exe" if engine == "codex" else "agy.exe"
        local_app_data = RuntimePaths().LOCALAPPDATA
        candidates: list[Path] = []
        if local_app_data and engine == "codex":
            candidates.append(Path(local_app_data) / "Programs" / "OpenAI" / "Codex" / "bin" / executable)
        if local_app_data and engine != "codex":
            candidates.append(Path(local_app_data) / "agy" / "bin" / executable)
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
        return shutil.which(executable) or shutil.which(executable.removesuffix(".exe")) or executable
