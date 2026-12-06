"""The browser agent prepares a form and hands final submission to the user."""

from pathlib import Path

import pytest

from backend.services.application_autofill import ApplicationAutofillService


@pytest.mark.parametrize(
    ("engine", "browser_mode"),
    [
        ("gemini", "managed"),
        ("gemini", "current_tab"),
        ("codex", "managed"),
        ("opencode", "managed"),
        ("opencode", "current_tab"),
    ],
)
def test_prompt_requires_manual_submission(tmp_path: Path, engine: str, browser_mode: str):
    service = ApplicationAutofillService.__new__(ApplicationAutofillService)
    service.pipeline_root = tmp_path
    url = "https://jobs.example.test/roles/123"
    target_url = url if browser_mode == "current_tab" else None

    if engine == "gemini":
        prompt = service._gemini_interactive_prompt(
            url, None, False, "job-autofill-devtools",
            browser_mode=browser_mode, target_url=target_url,
        )
    else:
        prompt = service._codex_v2_prompt(
            url, None, target_url=target_url,
        )

    assert "Treat the same label on an open form as potentially final" in prompt
    assert "A label alone is insufficient" in prompt
    assert "If the outcome is unclear, stop" in prompt
    assert "Never click a final Submit" in prompt
    assert "Never trigger submission indirectly with Enter" in prompt
    assert "submit or requestSubmit" in prompt
    assert "a direct network request" in prompt
    assert "leave Chrome open" in prompt
    assert "press the final control themselves" in prompt
    assert "even when every field is filled" in prompt
