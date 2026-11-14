"""Truthful terminal status and coverage summaries for discovery runs."""

from __future__ import annotations

from typing import Any


_STAGE_LABELS = {
    "stage1": "Deterministic discovery",
    "stage2": "Browser discovery",
    "fallback": "Recovery discovery",
}


def summarize_discovery_outcome(
    stage_outcomes: dict[str, dict[str, Any]],
    saved_jobs: int,
    *,
    country_scope_failed: bool = False,
    stopped: bool = False,
) -> dict[str, Any]:
    """Return a terminal status and a plain-language account of attempted coverage."""
    if stopped:
        status = "STOPPED"
    else:
        failed = [
            key for key, outcome in stage_outcomes.items()
            if outcome.get("status") in {"FAILED", "PARTIAL"}
        ]
        if country_scope_failed or (failed and saved_jobs <= 0):
            status = "FAILED"
        elif failed:
            status = "PARTIAL"
        else:
            # A successful run with no qualifying roles is still a completed run.
            status = "COMPLETED"

    coverage_parts = []
    for key in ("stage1", "stage2", "fallback"):
        outcome = stage_outcomes.get(key)
        if not outcome:
            continue
        phase = str(outcome.get("status", "UNKNOWN")).upper()
        label = _STAGE_LABELS.get(key, key.replace("_", " ").title())
        if phase == "SKIPPED":
            coverage_parts.append(f"{label} skipped")
        elif phase == "FAILED":
            code = outcome.get("exit_code")
            suffix = f" (exit {code})" if code is not None else ""
            coverage_parts.append(f"{label} failed{suffix}")
        elif phase == "PARTIAL":
            coverage_parts.append(f"{label} incomplete (some sources failed)")
        else:
            coverage_parts.append(f"{label} completed")
    if country_scope_failed:
        coverage_parts.append("Country scope validation failed")

    return {
        "status": status,
        "stage_outcomes": stage_outcomes,
        "failed_stages": [
            _STAGE_LABELS.get(key, key.replace("_", " ").title())
            for key, outcome in stage_outcomes.items()
            if outcome.get("status") in {"FAILED", "PARTIAL"}
        ] + (["Country scope validation"] if country_scope_failed else []),
        "source_coverage": (
            f"{'; '.join(coverage_parts) or 'No source stages reported.'} "
            "Provider-level source outcomes are listed in the run log."
        ),
        "summary": (
            f"{saved_jobs} eligible role(s) saved. "
            f"Coverage: {'; '.join(coverage_parts) or 'no source stages reported.'}"
        ),
    }
