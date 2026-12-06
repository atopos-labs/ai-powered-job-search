"""Browser-backend discovery and extension capability regressions."""

import json
from types import SimpleNamespace

import pytest

import job_pipeline
from backend.schemas import ChromeExtensionPreparationRequest
from backend.services.application_autofill import DEVTOOLS_MCP_VERSION, _find_devtools_mcp_cli
from backend.services.chrome_extension import ChromeExtensionService


def test_devtools_discovery_requires_exact_tested_package_and_version(tmp_path, monkeypatch):
    monkeypatch.setenv("npm_config_cache", str(tmp_path))

    def package(cache_id, version, name="chrome-devtools-mcp"):
        root = tmp_path / "_npx" / cache_id / "node_modules/chrome-devtools-mcp"
        root.mkdir(parents=True)
        (root / "package.json").write_text(json.dumps({
            "name": name, "version": version, "bin": {"chrome-devtools-mcp": "cli.js"},
        }), encoding="utf-8")
        cli = root / "cli.js"
        cli.touch()
        return cli

    package("older", "1.9.0")
    expected = package("stable", DEVTOOLS_MCP_VERSION)
    package("newer", "99.0.0")
    package("prerelease", DEVTOOLS_MCP_VERSION + "-beta.1")
    package("wrong-name", DEVTOOLS_MCP_VERSION, name="unrelated-package")
    package("invalid-version", "latest")
    assert _find_devtools_mcp_cli() == (expected.resolve(), DEVTOOLS_MCP_VERSION)
    expected.unlink()
    assert _find_devtools_mcp_cli() is None


def service(tmp_path):
    autofill = SimpleNamespace(
        _load_settings=lambda: {}, _resume_path=lambda: None,
        _resolve_engine=lambda engine: (engine or "gemini", "fixture", {}),
    )
    return ChromeExtensionService(tmp_path, job_pipeline, "fixture", None, autofill, None, None)


def test_extension_advertises_devtools_without_companion(tmp_path):
    context = service(tmp_path).context({"app_origin": "http://localhost:5173"})
    assert context["browser_backend"] == "chrome_devtools"
    assert context["companion_extension_required"] is False
    assert context["browser_mode_engines"] == {"managed": ["gemini", "codex", "opencode"], "current_tab": ["gemini", "opencode"]}
    assert "chrome://inspect/#remote-debugging" in context["current_tab_setup"]


def test_stale_profile_selection_is_rejected_before_operation_creation(tmp_path):
    request = ChromeExtensionPreparationRequest(
        client_request_id="18e0b31d-2a0f-4a67-8e46-7c798cb7264f",
        country_code="UK", url="https://example.test/job/1",
        reviewed_apply_url="https://example.test/job/1",
        company="Fixture", title="Engineer", description="Disposable fixture description",
        browser_mode="current_tab", engine="gemini", metadata_reviewed=True,
        chrome_profile_key="18e0b31d-2a0f-4a67-8e46-7c798cb7264f",
        chrome_tab_id=7, chrome_window_id=1, chrome_profile_dir_name="Profile 1",
    )
    with pytest.raises(ValueError, match="Reload the extension"):
        service(tmp_path).accept_operation("fixture-pairing", request)
    assert not (tmp_path / "applications/chrome_extension_operations.json").exists()
