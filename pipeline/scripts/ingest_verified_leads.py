#!/usr/bin/env python3
"""Country-neutral ingestion for exact requisitions discovered outside the UK feed.

Use this for AU, CA, AE, SG, DE, or a different UK source after an agent or
researcher has opened each exact official posting. It applies the same evidence
and scoring rules as the UK collector; a lead cannot bypass the pipeline.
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

from job_pipeline import (
    load_registry,
    load_uk_sponsors,
    make_record,
    markdown_report,
    merge_into_registry,
    normalize_entity_name,
    read_json,
    registry_records,
    write_json,
    transact_json_files,
)
from candidate_config import load_candidate_profile


ROOT = Path(__file__).resolve().parent.parent


def _command(
    country: str = typer.Option(..., '--country', help='Configured two-letter country code, for example CA or DE.', show_default=False),
    leads_file: str = typer.Option(..., '--leads-file', help='JSON array of exact posting leads with company, title, URL, and full description text.', show_default=False),
    dry_run: bool = typer.Option(False, '--dry-run', help='Validate and score without writing files.', show_default=False),
) -> int:
    country = country.upper()
    profile = load_candidate_profile(runtime_pipeline() / "config")
    policy = read_json(runtime_pipeline() / "config" / "search_policy.json")
    visa_rules = read_json(runtime_pipeline() / "config" / "visa_rules.json")
    if country not in visa_rules["jurisdictions"]:
        cli_error(f"Country {country} is not configured in config/visa_rules.json")
    leads = read_json(Path(leads_file))
    if not isinstance(leads, list):
        cli_error("--leads-file must contain a JSON array")
    registry_path = runtime_pipeline() / "data" / "registry" / "jobs.json"
    registry = load_registry(registry_path)
    uk_sponsors, uk_sponsor_source = load_uk_sponsors(runtime_pipeline() / "data" / "evidence")
    rejected_input = 0
    inspected = 0
    new_records = []
    for index, lead in enumerate(leads, start=1):
        required = ("company", "title", "exact_apply_url", "description_text")
        missing = [field for field in required if not isinstance(lead.get(field), str) or not lead[field].strip()]
        if missing:
            print(f"[HELD] lead {index}: missing {', '.join(missing)}")
            rejected_input += 1
            continue
        legal_name = lead.get("legal_employer_name")
        employer_proof = lead.get("employer_capability_evidence") or {}
        if country == "UK":
            capable = normalize_entity_name(legal_name) in uk_sponsors
            capability_source = uk_sponsor_source
            capability_source_type = "official_sponsor_register"
        else:
            capable = bool(employer_proof.get("verified") and employer_proof.get("source_url"))
            capability_source = employer_proof.get("source_url")
            capability_source_type = employer_proof.get("source_type") or "official_employer_capability"
        record = make_record(
            company=lead["company"], legal_employer_name=legal_name, requisition_id=lead.get("requisition_id"),
            title=lead["title"], country_code=country, location=lead.get("location"), apply_url=lead["exact_apply_url"],
            description=lead["description_text"], profile=profile, policy=policy, visa_rules=visa_rules,
            is_sponsor_capable=capable, sponsor_source=capability_source, source_name=lead.get("source_name") or "Verified lead import",
            posted_at=lead.get("posted_at"), salary=lead.get("salary"), capability_source_type=capability_source_type,
        )
        new_records.append(record)
        merge_into_registry(registry, record)
        inspected += 1
    records = [record for record in registry_records(registry, country) if record.get("source", {}).get("name") != "historical_quarantine"]
    eligible = [record for record in records if record.get("application_eligible")]
    output_records = records
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    manifest = {
        "version": "2.0.0", "country_code": country, "run_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "input_lead_count": len(leads), "exact_requisitions_inspected": inspected,
        "eligible_count": len(eligible), "completed": True,
        "stopping_reason": "INPUT_EXHAUSTED",
        "source_coverage": [{"name": "Verified lead import", "url": str(Path(leads_file).resolve()), "type": "exact_official_postings", "status": "SEARCHED", "forwarded": inspected, "notes": f"{rejected_input} input leads held for missing mandatory data."}],
    }
    if not dry_run:
        batch_path = runtime_pipeline() / "data" / "jobs" / f"{country.lower()}_jobs_{today}_revalidated.json"
        manifest_path = runtime_pipeline() / "data" / "runs" / f"{country.lower()}_{today}_ingest.json"

        def merge_ingested_files(state: dict[Path, Any]) -> dict[Path, Any]:
            nonlocal output_records
            current_registry = state[registry_path]
            if not isinstance(current_registry, dict) or not isinstance(current_registry.get("records"), dict):
                raise ValueError("The job registry has an invalid structure; lead ingestion was not committed.")
            for record in new_records:
                merge_into_registry(current_registry, record)
            current_records = [
                record for record in registry_records(current_registry, country)
                if record.get("source", {}).get("name") != "historical_quarantine"
            ]
            output_records = current_records
            manifest["eligible_count"] = sum(1 for record in current_records if record.get("application_eligible"))
            return {
                registry_path: current_registry,
                batch_path: current_records,
                manifest_path: manifest,
            }

        transact_json_files(
            ROOT,
            [registry_path],
            {registry_path: {"version": "2.0.0", "updated_at": None, "records": {}}},
            merge_ingested_files,
        )
        report_path = runtime_pipeline() / "reports" / country.lower() / f"{today}_revalidated_jobs.md"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(markdown_report(output_records, manifest, country), encoding="utf-8", newline="\n")
    print(f"{country}: inspected {inspected} exact requisitions; eligible {len(eligible)}; {manifest['stopping_reason']}.")
    return 0


def main():
    return run_cli(_command, 'Ingest exact, opened requisitions through the shared country-neutral evidence pipeline.')


if __name__ == "__main__":
    sys.exit(main())
