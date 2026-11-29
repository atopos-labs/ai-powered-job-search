"""Truthful terminal status and coverage summaries for discovery runs."""

from __future__ import annotations

import re
from typing import Any


_STAGE_LABELS = {
    "stage1": "Deterministic discovery",
    "stage2": "Browser discovery",
    "fallback": "Recovery discovery",
}


def discovery_report(run, snapshot):
    """Report terminal observations, including runs saved by older app versions."""
    metrics = dict(run.get("run_metrics") or {})
    if run.get("status") not in {"COMPLETED", "PARTIAL", "FAILED", "INTERRUPTED", "STOPPED"}:
        return snapshot, metrics

    outcomes = run.get("stage_outcomes") or {}
    direct = (outcomes.get("stage1") or {}).get("status")
    browser = (outcomes.get("stage2") or {}).get("status")
    total_sources = None
    browser_required = 0
    checked = failed = gate_done = audit_count = None
    unavailable_sources = []
    persisted = False
    browser_leads = 0
    for event in run.get("lines", []):
        if not isinstance(event, dict):
            continue
        line = event.get("text")
        if not isinstance(line, str):
            continue
        if event.get("type") == "log":
            if match := re.match(r"\[SOURCE_COVERAGE\] checked=(\d+) failed=(\d+)(?: total=(\d+))?(?: browser_required=(\d+))?", line):
                checked, failed = int(match[1]), int(match[2])
                total_sources = int(match[3]) if match[3] else checked + failed
                browser_required = int(match[4] or 0)
            elif match := re.match(r"\s*⚠\s*(.{1,100}?): Emitter failed in isolation:", line):
                unavailable_sources.append(match[1].split(" (")[0])
            elif match := re.match(r"\[PROGRESS\] (?:STAGE1_)?GATES? \d+% \((\d+)/", line):
                gate_done = int(match[1])
            elif match := re.match(r"\[PROGRESS\] (?:STAGE1_)?AUDIT \d+% \(\d+/(\d+)\)", line):
                audit_count = int(match[1])
        elif event.get("type") == "system":
            if match := re.match(r"\[BROWSER_LEADS\] Evaluated \d+ records from (\d+) observed leads", line):
                browser_leads = int(match[1])
            elif "[PERSISTENCE_VERIFIED]" in line:
                persisted = True

    if gate_done is not None:
        metrics["inspected_count"] = gate_done + browser_leads
    if not snapshot:
        return snapshot, metrics
    stages = [dict(stage) for stage in snapshot.get("stages", [])]
    for stage in stages:
        key = stage["key"]
        if key == "collect" and checked is not None:
            note = None
            if failed:
                note = f"{failed} {'source' if failed == 1 else 'sources'} unavailable"
                if unavailable_sources:
                    note = f"Unavailable: {', '.join(unavailable_sources)}"
            if browser_required:
                pending = f"{browser_required} require browser discovery"
                note = f"{note}. {pending}" if note else pending
            stage.update(done=checked, total=total_sources, status="partial" if checked < total_sources else "complete", note=note)
        elif key == "collect" and direct in {"FAILED", "PARTIAL"}:
            stage["status"] = direct.lower()
        elif key == "gate" and gate_done is not None:
            stage["done"] = gate_done
            if stage.get("total") is not None:
                stage["status"] = "complete" if gate_done == stage["total"] else "partial"
        elif key == "audit" and (audit_count == 0 or stage.get("note") == "skipped (0 new)"):
            stage.update(status="skipped", note="No links queued for checking", done=0, total=0)
        elif key == "agent" and browser in {"FAILED", "SKIPPED", "COMPLETED"}:
            stage["status"] = {"FAILED": "failed", "SKIPPED": "skipped", "COMPLETED": "complete"}[browser]
            analysis = stage.get("analysis")
            if analysis and analysis.get("active"):
                stage["analysis"] = {**analysis, "active": False}
                stage["note"] = None
        elif key == "finalize" and "Finalization" in (run.get("failed_stages") or []):
            stage["status"] = "failed"
        elif key == "finalize" and persisted:
            stage["status"] = "complete"
        if stage["status"] == "running":
            stage["status"] = "incomplete"

    overall = dict(snapshot.get("overall") or {})
    overall.update(pct=100 if run["status"] == "COMPLETED" else None, eta_seconds=None)
    return {**snapshot, "stages": stages, "overall": overall}, metrics


def summarize_discovery_outcome(
    stage_outcomes: dict[str, dict[str, Any]],
    saved_jobs: int,
    *,
    saved_count: int | None = None,
    analysis_incomplete: bool = False,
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
        retained = saved_jobs if saved_count is None else saved_count
        if country_scope_failed or ((failed or analysis_incomplete) and retained <= 0):
            status = "FAILED"
        elif failed or analysis_incomplete:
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
            coverage_parts.append(f"{label} incomplete (see source coverage)")
        else:
            coverage_parts.append(f"{label} completed")
    if country_scope_failed:
        coverage_parts.append("Country scope validation failed")
    if analysis_incomplete:
        coverage_parts.append("Posting analysis incomplete")

    saved_summary = (f"{saved_jobs} eligible role(s) saved." if saved_count is None
                     else f"{saved_count} posting(s) saved, {saved_jobs} eligible.")
    return {
        "status": status,
        "stage_outcomes": stage_outcomes,
        "failed_stages": [
            _STAGE_LABELS.get(key, key.replace("_", " ").title())
            for key, outcome in stage_outcomes.items()
            if outcome.get("status") in {"FAILED", "PARTIAL"}
        ] + (["Posting analysis"] if analysis_incomplete else []) + (["Country scope validation"] if country_scope_failed else []),
        "source_coverage": (
            f"{'; '.join(coverage_parts) or 'No source stages reported'}. "
            "Provider-level source outcomes are listed in the run log."
        ),
        "summary": (
            f"{saved_summary} "
            f"Coverage: {'; '.join(coverage_parts) or 'no source stages reported.'}"
        ),
    }
