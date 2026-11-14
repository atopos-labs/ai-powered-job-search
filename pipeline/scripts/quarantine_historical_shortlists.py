#!/usr/bin/env python3
"""Move pre-evidence-pipeline job files to a safe held state.

Historical records stay in place and retain their original evidence in
`historical_snapshot`, but no older inferred score or sponsorship label can make
them application-ready. A current exact-posting audit or a new discovery run is
required to create a fresh decision.
"""

from __future__ import annotations

from workspace_runtime import runtime_pipeline

import typer
try:
    from .cli_support import run_cli, cli_error, Seniority
except ImportError:
    from cli_support import run_cli, cli_error, Seniority

import copy
import datetime as dt
from pathlib import Path
from typing import Any

from job_pipeline import TARGET_LEVELS, canonical_key, classify_job_family, classify_level, load_registry, make_job_id, merge_into_registry, normalize_entity_name, normalize_level, read_json, write_json, with_json_locks


ROOT = Path(__file__).resolve().parent.parent


def date_time(value: str | None) -> str:
    if not value:
        return dt.datetime.now(dt.timezone.utc).isoformat()
    if "T" in value:
        return value
    return f"{value}T00:00:00+00:00"


def empty_components() -> dict[str, dict[str, Any]]:
    reason = "Historical score retired pending a current exact-posting audit."
    return {name: {"score": 0, "reason": reason} for name in (
        "role_and_domain_fit", "sponsorship_evidence", "seniority_fit", "candidate_channel_advantage", "compensation_confidence", "freshness"
    )}


def migrate_record(record: dict[str, Any], source_file: str, migrated_at: str) -> dict[str, Any]:
    original = copy.deepcopy(record)
    country = str(record.get("country_code") or "UK").upper()
    title = record.get("title") or "Historical lead"
    family = classify_job_family(title, "")
    level = normalize_level(classify_level(title))
    url = str(record.get("exact_apply_url") or "")
    legal_name = record.get("legal_employer_name")
    key = canonical_key(country, legal_name, record.get("requisition_id"), url)
    old_sponsorship = record.get("sponsorship") or {}
    old_status = old_sponsorship.get("status")
    old_evidence = []
    for item in old_sponsorship.get("evidence", []):
        old_evidence.append({
            "source_type": item.get("source_type", "historical_record"),
            "source_url": item.get("source_url", url),
            "checked_at": date_time(item.get("checked_at") or record.get("last_checked_at")),
            "evidence_type": "historical_record",
            "summary": f"Historical record only: {item.get('summary', 'No verifiable excerpt retained.')}",
        })
    return {
        "schema_version": "2.0.0",
        "job_id": make_job_id(country, key),
        "canonical_key": key,
        "canonical_employer_key": normalize_entity_name(legal_name),
        "company": record.get("company") or "Unknown",
        "legal_employer_name": legal_name,
        "requisition_id": str(record["requisition_id"]) if record.get("requisition_id") is not None else None,
        "title": title,
        "job_family": family,
        "country_code": country,
        "location": record.get("location"),
        "level": level,
        "channel": record.get("channel") or "Historical lead",
        "exact_apply_url": url,
        "link_quality": record.get("link_quality") or "UNKNOWN",
        "posting_status": "UNVERIFIED",
        "posted_at": record.get("posted_at"),
        "last_checked_at": migrated_at,
        "audit": {"checked_at": migrated_at, "result": "UNVERIFIED", "source": "quarantine_historical_shortlists.py", "detail": "Historic record was quarantined pending an exact current posting audit."},
        "eligibility": {
            "overall": "FAIL", "role_family": "PASS" if family in {"SOFTWARE_ENGINEERING", "PLATFORM_RELIABILITY", "DATA_ENGINEERING"} else "FAIL",
            "seniority": "PASS" if level in TARGET_LEVELS else "FAIL",
            "live_requisition": "FAIL", "visa_sponsorship": "PASS", "work_authorization": "PASS", "clearance_or_nationality": "PASS", "candidate_location": "PASS",
            "reasons": ["HISTORICAL_PIPELINE_REQUIRES_REVALIDATION"], "evidence": [],
            "unresolved_questions": ["Re-open the exact posting, inspect the full description, and verify sponsorship before applying."],
        },
        "sponsorship": {
            "status": "NO_SPONSORSHIP" if old_status == "NO_SPONSORSHIP" else "UNKNOWN",
            "visa_sponsorship": {"status": "DENIED" if old_status == "NO_SPONSORSHIP" else "UNKNOWN"},
            "offshore_hiring": {"status": "UNKNOWN"}, "relocation_assistance": {"status": "UNKNOWN"},
            "employer_capability": {"status": "UNKNOWN", "legal_employer_verified": False},
            "evidence": old_evidence,
            "unresolved_questions": ["Historical sponsorship status must be revalidated against the exact current requisition and legal employer."],
        },
        "hard_disqualifiers": sorted(set([*record.get("hard_disqualifiers", []), "HISTORICAL_PIPELINE_REQUIRES_REVALIDATION"])),
        "salary": record.get("salary"),
        "description_text": "",
        "source": {"name": "historical_quarantine", "checked_at": migrated_at, "source_file": source_file},
        "fit": {"score": 0, "components": empty_components(), "matched_claim_ids": [], "matched_terms": []},
        "application_eligible": False,
        "decision_history": [{"at": migrated_at, "application_eligible": False, "posting_status": "UNVERIFIED", "sponsorship_status": "NO_SPONSORSHIP" if old_status == "NO_SPONSORSHIP" else "UNKNOWN", "fit_score": 0, "reasons": ["HISTORICAL_PIPELINE_REQUIRES_REVALIDATION"], "source": "quarantine_historical_shortlists.py"}],
        "historical_snapshot": original,
    }


def collapse_duplicates(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Keep one canonical record while retaining every duplicate as history."""
    unique: dict[str, dict[str, Any]] = {}
    duplicates = 0
    for record in records:
        key = record["canonical_key"]
        if key not in unique:
            unique[key] = record
            continue
        duplicates += 1
        retained = unique[key]
        retained.setdefault("historical_duplicates", []).append(record.get("historical_snapshot", record))
        retained["decision_history"].extend(record.get("decision_history", []))
        retained["hard_disqualifiers"] = sorted(set([*retained.get("hard_disqualifiers", []), "DUPLICATE_HISTORICAL_RECORD_COLLAPSED"]))
    return list(unique.values()), duplicates


@with_json_locks(lambda *args, **kwargs: [runtime_pipeline() / "data" / "registry" / "jobs.json"])
def _command(
    apply: bool = typer.Option(False, '--apply', help='Write the migrated files. Without this flag, only report the change.', show_default=False),
) -> int:
    migrated_at = dt.datetime.now(dt.timezone.utc).isoformat()
    results = []
    registry = load_registry(runtime_pipeline() / "data" / "registry" / "jobs.json")
    for path in sorted((runtime_pipeline() / "data" / "jobs").glob("*.json")):
        records = read_json(path)
        if not isinstance(records, list):
            continue
        already_migrated = all(record.get("schema_version") == "2.0.0" for record in records)
        migrated = records if already_migrated else [migrate_record(record, path.name, migrated_at) for record in records]
        migrated, newly_collapsed = collapse_duplicates(migrated)
        duplicates = newly_collapsed + sum(len(record.get("historical_duplicates", [])) for record in migrated)
        results.append({"file": path.name, "records": len(migrated), "duplicates_collapsed": duplicates})
        if apply:
            write_json(path, migrated)
            for record in migrated:
                merge_into_registry(registry, record)
    if apply:
        write_json(runtime_pipeline() / "data" / "registry" / "jobs.json", registry)
        write_json(runtime_pipeline() / "data" / "registry" / "historical_migration_manifest.json", {"migrated_at": migrated_at, "files": results})
        report_lines = [
            "# Historical Shortlist Quarantine",
            "",
            f"**Completed:** {migrated_at}",
            "",
            "All pre-upgrade records are preserved as historical snapshots but are `UNVERIFIED` and application-ineligible until a current exact-posting audit creates fresh evidence.",
            "",
            "| File | Records held | Duplicate records collapsed |",
            "|---|---:|---:|",
            *[f"| {result['file']} | {result['records']} | {result['duplicates_collapsed']} |" for result in results],
        ]
        report_path = runtime_pipeline() / "reports" / "_operations" / "historical_shortlists_quarantined.md"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8", newline="\n")
    for result in results:
        print(f"{result['file']}: {result['records']} records quarantined; {result['duplicates_collapsed']} duplicates collapsed")
    return 0


def main():
    return run_cli(_command, 'Quarantine historic job shortlists until each exact requisition is revalidated.')


if __name__ == "__main__":
    raise SystemExit(main())
