import json

from backend import main


def test_provider_model_options_expose_only_selectable_codex_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(main, "is_demo", lambda: False)
    cache = {
        "models": [
            {
                "slug": "gpt-test",
                "display_name": "GPT Test",
                "visibility": "list",
                "base_instructions": "Private cache content",
            },
            {"slug": "gpt-test", "display_name": "Duplicate", "visibility": "list"},
            {"slug": "internal-model", "display_name": "Internal", "visibility": "hide"},
            {"slug": "bad/model", "display_name": "Invalid", "visibility": "list"},
        ]
    }
    (tmp_path / "models_cache.json").write_text(json.dumps(cache), encoding="utf-8")

    assert "get" in main.app.openapi()["paths"]["/api/settings/model-options"]
    options = main.get_model_options()
    assert set(options) == {"codex", "gemini", "antigravity", "jev"}
    assert options["codex"] == [{"id": "gpt-test", "label": "GPT Test"}]
    assert {"gemini-2.5-flash", "gemini-3.5-flash"} <= {model["id"] for model in options["gemini"]}
    assert {"gemini-4-hydrogen", "gemini-3.8-flash"} <= {model["id"] for model in options["antigravity"]}
    assert {"jev-latest", "jev-preview"} == {model["id"] for model in options["jev"]}


def test_provider_model_options_fall_back_with_an_unreadable_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(main, "is_demo", lambda: False)
    (tmp_path / "models_cache.json").write_text("{", encoding="utf-8")

    assert "gpt-6-luna" in {model["id"] for model in main.get_model_options()["codex"]}


def test_provider_model_options_keep_the_demo_catalog_separate(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(main, "is_demo", lambda: True)
    cache = {"models": [{"slug": "local-model", "visibility": "list"}]}
    (tmp_path / "models_cache.json").write_text(json.dumps(cache), encoding="utf-8")

    assert "local-model" not in {model["id"] for model in main.get_model_options()["codex"]}
