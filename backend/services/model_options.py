"""Model choices for provider setup without starting a CLI or using credentials."""

import json
import os
import re
from pathlib import Path


ModelOption = dict[str, str]
_CODEX_FALLBACK = (
    ("gpt-6.2-sol", "GPT-6.2 Sol"),
    ("gpt-6.2-astra", "GPT-6.2 Astra"),
    ("gpt-6-luna", "GPT-6 Luna"),
)
_GEMINI_MODELS = (
    ("gemini-3.5-flash", "Gemini 3.5 Flash"),
    ("gemini-3.1-pro-preview", "Gemini 3.1 Pro Preview"),
    ("gemini-3.1-flash-lite", "Gemini 3.1 Flash-Lite"),
    ("gemini-3-flash-preview", "Gemini 3 Flash Preview"),
    ("gemini-2.5-pro", "Gemini 2.5 Pro"),
    ("gemini-2.5-flash", "Gemini 2.5 Flash"),
)
# Use base model IDs so Antigravity's separate --effort flag selects reasoning.
# https://antigravity.google/docs/cli/headless/
# https://antigravity.google/changelog?tab=cli
_ANTIGRAVITY_MODELS = (
    ("gemini-4-hydrogen", "Gemini 4 Hydrogen"),
    ("gemini-4-neon", "Gemini 4 Neon"),
    ("gemini-4-carbon", "Gemini 4 Carbon"),
    ("gemini-3.8-flash", "Gemini 3.8 Flash"),
)
# Both aliases appear in the System One examples at https://api.typesafe.ai/redoc.
_JEV_MODELS = (
    ("jev-latest", "JEV Latest"),
    ("jev-preview", "JEV Preview"),
)


def _codex_cache_options() -> dict[str, str]:
    try:
        codex_home = os.environ.get("CODEX_HOME")
        home = Path(codex_home).expanduser() if codex_home else Path.home() / ".codex"
        with (home / "models_cache.json").open(encoding="utf-8-sig") as cache:
            payload = json.loads(cache.read(2_000_001))
    except (OSError, ValueError, RuntimeError):
        return {}

    entries = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return {}

    models = {}
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("visibility") != "list":
            continue
        slug = entry.get("slug")
        if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,99}", slug):
            continue
        name = entry.get("display_name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._()+-]{0,99}", name):
            name = slug
        models.setdefault(slug, name)
    return models


def provider_model_options(*, use_codex_cache: bool = True) -> dict[str, list[ModelOption]]:
    """Return available suggestions, leaving the provider default to the caller."""
    codex_models = _codex_cache_options() if use_codex_cache else {}
    catalogs = {
        "codex": tuple(codex_models.items()) or _CODEX_FALLBACK,
        "gemini": _GEMINI_MODELS,
        "antigravity": _ANTIGRAVITY_MODELS,
        "jev": _JEV_MODELS,
    }
    return {
        provider: [{"id": slug, "label": label} for slug, label in models]
        for provider, models in catalogs.items()
    }
