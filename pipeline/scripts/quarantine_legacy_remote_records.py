#!/usr/bin/env python3
"""Quarantine legacy remote records that were eligible without evidence gates.

This is intentionally a one-way safety migration: immutable decision history is
preserved, while the active decision becomes ineligible until a new exact-role
audit creates evidence-backed data.
"""

from __future__ import annotations

from workspace_runtime import runtime_pipeline

import typer
try:
    from .cli_support import run_cli, cli_error, Seniority
except ImportError:
    from cli_support import run_cli, cli_error, Seniority

import datetime as dt
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import job_pipeline as jp
from generate_remote_report import format_markdown_report
from remote_pipeline import normalize_posted_at


ROOT = SCRIPT_DIR.parent.parent
JOBS_DIR = runtime_pipeline() / "data" / "jobs"
REGISTRY_PATH = runtime_pipeline() / "data" / "registry" / "jobs.json"
REPORTS_DIR = runtime_pipeline() / "reports" / "remote"


def is_legacy_remote(record: dict[str, Any]) -> bool:
    return (
        record.get("track") == "GLOBAL_REMOTE"
        or str(record.get("job_id", "")).startswith("rem-")
    ) and "geo_eligibility" not in record


def quarantine(record: dict[str, Any], checked_at: str) -> bool:
    legacy = is_legacy_remote(record)
    already_quarantined = (
        record.get("track") == "GLOBAL_REMOTE"
        and "REMOTE_REVALIDATION_REQUIRED" in set(record.get("hard_disqualifiers") or [])
    )
    if not legacy and not already_quarantined:
        return False
    if already_quarantined:
        normalized = normalize_posted_at(record.get("posted_at"))
        if record.get("posted_at") != normalized:
            record["posted_at"] = normalized
            return True
        return False
    reasons = set(record.get("hard_disqualifiers") or [])
    reasons.update({"REMOTE_REVALIDATION_REQUIRED", "REMOTE_SCOPE_UNKNOWN", "URL_REVALIDATION_REQUIRED", "ENGAGEMENT_MODEL_UNVERIFIED"})
    record["track"] = "GLOBAL_REMOTE"
    record["application_eligible"] = False
    record["posting_status"] = "UNVERIFIED"
    record["last_checked_at"] = checked_at
    record["audit"] = {
        "checked_at": checked_at,
        "result": "UNVERIFIED",
        "source": "legacy_remote_quarantine",
        "final_url": record.get("exact_apply_url", ""),
        "detail": "Legacy remote record was not evidence-verified under the current global-eligibility, engagement, and live-URL gates.",
    }
    eligibility = record.setdefault("eligibility", {})
    eligibility.update({
        "overall": "FAIL", "live_requisition": "FAIL", "candidate_location": "FAIL",
        "reasons": sorted(reasons), "unresolved_questions": ["Revalidate exact URL, configured-residence eligibility, and engagement model."],
    })
    record["geo_eligibility"] = {"status": "UNKNOWN", "confidence": "LOW", "allowed_countries": [], "excluded_countries": [], "allowed_regions": [], "timezone_requirements": [], "evidence": []}
    record["engagement"] = {"status": "UNKNOWN", "confidence": "LOW", "invoicing_confirmed": False, "payment_currency_confirmed": False, "evidence": []}
    details = record.setdefault("remote_details", {})
    details.update({"remote_type": "UNKNOWN", "engagement_model": "UNKNOWN", "india_eligible": False})
    sponsorship = record.setdefault("sponsorship", {})
    sponsorship.setdefault("status", "NOT_APPLICABLE_REMOTE")
    sponsorship["offshore_hiring"] = {"status": "UNKNOWN"}
    record["hard_disqualifiers"] = sorted(reasons)
    record.setdefault("decision_history", []).append({
        "at": checked_at, "application_eligible": False, "posting_status": "UNVERIFIED",
        "sponsorship_status": "NOT_APPLICABLE_REMOTE", "fit_score": (record.get("fit") or {}).get("score", 0),
        "annualized_usd": (record.get("compensation_details") or {}).get("annualized_usd_estimate"),
        "reasons": sorted(reasons), "source": "legacy_remote_quarantine",
    })
    return True


@jp.with_json_locks(lambda *args, **kwargs: [REGISTRY_PATH])
def _command(
    apply: bool = typer.Option(False, '--apply', help='Persist quarantine changes. Default is a dry run.', show_default=False),
) -> None:
    checked_at = dt.datetime.now(dt.timezone.utc).isoformat()
    changed_files: list[Path] = []
    changed_records = 0
    for path in sorted(JOBS_DIR.glob("remote_jobs_*.json")):
        data = jp.read_json(path)
        if not isinstance(data, list):
            continue
        count = sum(quarantine(record, checked_at) for record in data if isinstance(record, dict))
        if count:
            changed_records += count
            changed_files.append(path)
            if apply:
                jp.write_json(path, data)
                run_date = path.stem.removeprefix("remote_jobs_")
                REPORTS_DIR.mkdir(parents=True, exist_ok=True)
                (REPORTS_DIR / f"{run_date}_jobs.md").write_text(format_markdown_report(data, run_date), encoding="utf-8")
    if REGISTRY_PATH.exists():
        registry = jp.read_json(REGISTRY_PATH)
        records = registry.get("records", {})
        count = sum(quarantine(record, checked_at) for record in records.values() if isinstance(record, dict))
        if count:
            changed_records += count
            if apply:
                registry["updated_at"] = checked_at
                jp.write_json(REGISTRY_PATH, registry)
    mode = "APPLIED" if apply else "DRY RUN"
    print(f"[{mode}] Quarantined {changed_records} legacy remote records across {len(changed_files)} dated batches.")


def main():
    return run_cli(_command, 'Quarantine legacy global-remote records pending evidence revalidation.')


if __name__ == "__main__":
    main()
