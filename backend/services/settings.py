"""Typed Mission Control defaults and the existing runtime environment paths."""
from __future__ import annotations
from typing import Any, Literal, get_args
from pydantic import ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from pipeline.schemas.markets import MARKETS
from pipeline.scripts.opencode_cli import valid_model as valid_opencode_model

class ConfigurationError(ValueError):
    """A saved configuration is invalid or cannot be loaded."""

ALLOWED_COUNTRIES = frozenset(MARKETS)
ALLOWED_ENGINES = {"gemini", "codex", "opencode", "direct"}
PREPARATION_ENGINES = ("gemini", "codex", "opencode")
PostingAnalysisEngine = Literal["jev", "gemini", "codex", "opencode", "off"]
ALLOWED_LEVELS = {"SDE_I", "SDE_II", "SENIOR", "STAFF", "PRINCIPAL", "ALL"}
LEGACY_LEVEL_ALIASES = {
    "MID_OR_JUNIOR": "SDE_I",
    "MID": "SDE_II",
    "LEAD": "STAFF",
}
class AppSettings(BaseSettings):
    # JSON configuration is authoritative; unrelated environment variables must
    # not introduce new overrides during this migration.
    model_config = SettingsConfigDict(extra="forbid")

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings):
        return (init_settings,)

    default_country: str = 'UK'
    default_engine: str = 'direct'
    default_analysis_engine: PostingAnalysisEngine = 'jev'
    default_url_audit_engine: PostingAnalysisEngine = 'jev'
    repost_matching_engine: PostingAnalysisEngine = 'jev'
    default_autofill_engine: str = 'gemini'
    default_level: str = 'ALL'
    default_guidance: str = ''
    max_per_source: int = 50
    use_jev_browser: bool = False
    dry_run: bool = False
    audit_rejections: bool = False
    # Retain the retired autofill setting so existing saved configuration loads.
    capture_application_autofill_stderr: bool = False
    jev_model: str = 'jev-latest'
    gemini_model: str = 'gemini-3.8-flash'
    gemini_effort: str = 'medium'
    codex_model: str = 'gpt-6-luna'
    gemini_cli_path: str = ''
    gemini_analysis_cli_path: str = ''
    gemini_analysis_model: str = ''
    codex_cli_path: str = ''
    opencode_cli_path: str = ''
    opencode_model: str = ''

    @model_validator(mode="before")
    @classmethod
    def validate_contract(cls, settings: dict[str, Any]) -> dict[str, Any]:
        settings = {**DEFAULT_APP_SETTINGS, **settings}
        unknown = set(settings) - set(DEFAULT_APP_SETTINGS)
        if unknown:
            raise ConfigurationError(f"Unknown app settings: {', '.join(sorted(unknown))}")
        if settings.get("default_country") not in ALLOWED_COUNTRIES:
            raise ConfigurationError("Default country must be one of " + ", ".join(MARKETS) + ".")
        if settings.get("default_engine") not in ALLOWED_ENGINES:
            raise ConfigurationError("Default discovery must use Gemini, Codex, OpenCode, or direct ATS.")
        if settings.get("default_analysis_engine") not in get_args(PostingAnalysisEngine):
            raise ConfigurationError("Default posting analysis must use JEV, Gemini, Codex, OpenCode, or off.")
        if settings.get("default_url_audit_engine") not in get_args(PostingAnalysisEngine):
            raise ConfigurationError("Default saved posting checks must use JEV, Gemini, Codex, OpenCode, or no AI.")
        if settings.get("repost_matching_engine") not in get_args(PostingAnalysisEngine):
            raise ConfigurationError("Repost matching must use JEV, Gemini, Codex, OpenCode, or no AI.")
        if settings.get("default_autofill_engine") not in PREPARATION_ENGINES:
            raise ConfigurationError("Default auto-fill engine must be Gemini, Codex, or OpenCode.")
        if settings.get("default_level") not in ALLOWED_LEVELS:
            raise ConfigurationError("Default seniority is not supported.")
        maximum = settings.get("max_per_source")
        if isinstance(maximum, bool) or not isinstance(maximum, int) or not 1 <= maximum <= 100:
            raise ConfigurationError("Max roles per source must be a whole number from 1 to 100.")
        for key in (
            "use_jev_browser",
            "dry_run",
            "audit_rejections",
            "capture_application_autofill_stderr",
        ):
            if not isinstance(settings.get(key), bool):
                raise ConfigurationError(f"{key} must be true or false.")
        for key in ("jev_model", "gemini_model", "codex_model"):
            if not isinstance(settings.get(key), str) or not settings[key].strip():
                raise ConfigurationError(f"{key} cannot be empty.")
        gemini_effort = settings.get("gemini_effort")
        if not isinstance(gemini_effort, str) or gemini_effort not in {"low", "medium", "high"}:
            raise ConfigurationError("Gemini effort must be low, medium, or high.")
        guidance = settings.get("default_guidance")
        if not isinstance(guidance, str) or len(guidance) > 4000:
            raise ConfigurationError("Default guidance must be text no longer than 4000 characters.")
        for key in ("gemini_cli_path", "gemini_analysis_cli_path", "codex_cli_path", "opencode_cli_path"):
            if not isinstance(settings.get(key), str):
                raise ConfigurationError(f"{key} must be a path or blank for automatic detection.")
        if not isinstance(settings.get("gemini_analysis_model"), str):
            raise ConfigurationError("Google Gemini analysis model must be text or blank for the CLI default.")
        opencode_model = settings.get("opencode_model")
        if not isinstance(opencode_model, str) or (opencode_model.strip() and not valid_opencode_model(opencode_model.strip())):
            raise ConfigurationError("OpenCode model must be a provider/model ID or blank for the CLI default.")

        return settings

DEFAULT_APP_SETTINGS: dict[str, Any] = {key: field.default for key, field in AppSettings.model_fields.items()}

def validate_app_settings(settings: dict[str, Any]) -> None:
    try:
        AppSettings.model_validate(settings)
    except ValidationError as exc:
        error = exc.errors()[0]
        original = error.get("ctx", {}).get("error")
        raise ConfigurationError(str(original) if original else error["msg"]) from exc

class RuntimePaths(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore")
    LOCALAPPDATA: str | None = None
