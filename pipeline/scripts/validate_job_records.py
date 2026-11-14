"""Preserve the existing relocation batch checks; validation never changes data."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import typer

from pipeline.schemas import JobRecord
from .cli_support import run_cli
from .maintenance_support import ROOT, equal, integer, nonempty, property_value as get, read_json, run, text, timestamp, values

COMPONENTS = ("role_and_domain_fit", "sponsorship_evidence", "seniority_fit", "candidate_channel_advantage", "compensation_confidence", "freshness")
POSTING = ("OPEN", "CLOSED", "EXPIRED", "RESTRICTED", "CHECK_FAILED", "UNVERIFIED")
FAMILIES = ("SOFTWARE_ENGINEERING", "PLATFORM_RELIABILITY", "DATA_ENGINEERING", "ML_ENGINEERING", "ML_RESEARCH", "NON_ENGINEERING", "UNKNOWN")
LEVELS = ("SDE_I", "SDE_II", "SENIOR", "STAFF", "PRINCIPAL", "LEAD", "MID_OR_JUNIOR", "UNKNOWN")


def record_key(record) -> str:
    canonical = get(record, "canonical_key")
    if nonempty(canonical):
        return canonical.lower()
    parts = [get(record, field) for field in ("country_code", "canonical_employer_key", "requisition_id")]
    return ("|".join(parts) if all(map(nonempty, parts)) else "URL|" + text(get(record, "exact_apply_url"))).lower()


def validate_records(records: list, policy: dict, *, now: dt.datetime | None = None) -> list[str]:
    errors = []
    add = errors.append
    now = now or dt.datetime.now(dt.timezone.utc)
    if not records:
        add("No job records found.")
    ids = [text(get(record, "job_id")).casefold() for record in records]
    if len(set(ids)) != len(ids):
        add("Duplicate job_id values found.")
    if len({record_key(record) for record in records}) != len(records):
        add("Duplicate canonical employer/requisition or URL keys found.")
    limits = {name: integer(policy.get("ranking_weights", {}).get(name)) for name in COMPONENTS}
    required = [name for name, field in JobRecord.model_fields.items() if field.is_required() and name != "job_id"]
    for record in records:
        job_id = get(record, "job_id")
        if not nonempty(job_id):
            add("Record has no job_id.")
            continue
        for field in required:
            if get(record, field) is None:
                add(f"Job {job_id} is missing required field {field}.")
        if not equal(get(record, "schema_version"), "2.0.0"):
            add(f"Job {job_id} must use schema_version 2.0.0.")
        if not text(get(record, "exact_apply_url")).lower().startswith("https://"):
            add(f"Job {job_id} has an invalid apply URL.")
        for field, allowed, label in (("posting_status", POSTING, "posting status"), ("link_quality", ("EXACT_REQUISITION", "GENERIC_CAREER_PAGE", "UNKNOWN"), "link quality"), ("job_family", FAMILIES, "job family"), ("level", LEVELS, "level")):
            if not any(equal(get(record, field), option) for option in allowed):
                add(f"Job {job_id} has invalid {label}.")
        fit = get(record, "fit")
        score = get(fit, "score")
        if score is None or not 0 <= float(score) <= 100:
            add(f"Job {job_id} has a fit score outside 0-100.")
        total = 0
        for name, maximum in limits.items():
            component = get(get(fit, "components"), name)
            if component is None:
                add(f"Job {job_id} is missing fit component {name}.")
                continue
            component_score = get(component, "score")
            if component_score is None or not 0 <= integer(component_score) <= maximum:
                add(f"Job {job_id} component {name} is outside 0-{maximum}.")
            total += integer(component_score)
        if score is not None and total != integer(score):
            add(f"Job {job_id} component scores total {total}, not {score}.")
        if not get(record, "application_eligible"):
            continue
        for field, expected, message in (
            ("posting_status", "OPEN", "is not OPEN"), ("link_quality", "EXACT_REQUISITION", "is not an exact requisition"),
        ):
            if not equal(get(record, field), expected):
                add(f"Eligible job {job_id} {message}.")
        if not nonempty(get(record, "requisition_id")):
            add(f"Eligible job {job_id} has no stable requisition_id.")
        if not any(equal(get(record, "job_family"), family) for family in FAMILIES[:3]):
            add(f"Eligible job {job_id} is not an engineering target family.")
        if not any(equal(get(record, "level"), level) for level in LEVELS[:6]):
            add(f"Eligible job {job_id} has a non-target seniority classification.")
        if values(get(record, "hard_disqualifiers")):
            add(f"Eligible job {job_id} has a hard disqualifier.")
        if not nonempty(get(record, "description_text")):
            add(f"Eligible job {job_id} has no exact posting description.")
        try:
            age = (now - timestamp(get(record, "last_checked_at"))).total_seconds() / 3600
            if age < -1 or age > float(policy["hard_gates"]["maximum_last_checked_age_hours"]):
                add(f"Eligible job {job_id} has stale or future last_checked_at ({round(age, 1):g}h).")
        except (ValueError, TypeError):
            add(f"Eligible job {job_id} has an invalid last_checked_at timestamp.")
        if not equal(get(get(record, "audit"), "result"), "OPEN"):
            add(f"Eligible job {job_id} does not have an OPEN audit result.")
        for gate in ("overall", "role_family", "seniority", "live_requisition", "visa_sponsorship", "work_authorization", "clearance_or_nationality", "candidate_location"):
            if not equal(get(get(record, "eligibility"), gate), "PASS"):
                add(f"Eligible job {job_id} fails eligibility gate {gate}.")
        requirements = get(record, "candidate_requirements") or {}
        sponsorship_needed = requirements.get("requires_sponsorship") is True or requirements.get("work_authorized") is not True
        sponsorship = get(record, "sponsorship")
        status = get(sponsorship, "status")
        if sponsorship_needed and not any(equal(status, allowed) for allowed in policy["application_thresholds"]["allowed_sponsorship_statuses"]):
            add(f"Eligible job {job_id} has ineligible sponsorship status {text(status)}.")
        if sponsorship_needed and not equal(get(get(sponsorship, "employer_capability"), "status"), "CONFIRMED"):
            add(f"Eligible job {job_id} lacks verified legal-employer sponsor capability.")
        evidence = values(get(sponsorship, "evidence"))
        if sponsorship_needed and not any(equal(get(item, "evidence_type"), "employer_capability") and any(equal(get(item, "source_type"), source) for source in ("official_sponsor_register", "official_employer_capability")) for item in evidence):
            add(f"Eligible job {job_id} lacks official legal-employer capability evidence.")
        if equal(status, "ROLE_CONFIRMED"):
            if not equal(get(get(sponsorship, "visa_sponsorship"), "status"), "CONFIRMED"):
                add(f"ROLE_CONFIRMED job {job_id} lacks confirmed visa sponsorship.")
            if not any(equal(get(item, "evidence_type"), "visa_sponsorship") and equal(get(item, "source_url"), get(record, "exact_apply_url")) and nonempty(get(item, "excerpt")) for item in evidence):
                add(f"ROLE_CONFIRMED job {job_id} lacks an exact-posting sponsorship excerpt.")
        if float(score or 0) < float(policy["application_thresholds"]["minimum_fit_score"]):
            add(f"Eligible job {job_id} is below the minimum score.")
    return errors


def validate_file(workspace_root: Path, job_file: str) -> dict:
    path = Path(job_file)
    path = path if path.is_absolute() else workspace_root / path
    if not path.exists():
        raise ValueError(f"Job file does not exist: {path}")
    records = values(read_json(path))
    errors = validate_records(records, read_json(workspace_root / "config/search_policy.json"))
    if errors:
        # Write-Error with ErrorActionPreference=Stop also reports only the first.
        raise ValueError(errors[0])
    eligible = [record for record in records if get(record, "application_eligible")]
    countries = {}
    for record in eligible:
        country = text(get(record, "country_code"))
        label, count = countries.get(country.casefold(), (country, 0))
        countries[country.casefold()] = (label, count + 1)
    return {"Status": "PASS", "Records": len(records), "Eligible": len(eligible), "RejectedOrHeld": len(records) - len(eligible),
            "EligibleByCountry": ", ".join(f"{name}:{count}" for name, count in (countries[key] for key in sorted(countries)))}


def _command(workspace_root: str = typer.Option(str(ROOT)), job_file: str = typer.Option("data/jobs/active_jobs_2026-09-19.json")) -> int:
    return run(lambda: validate_file(Path(workspace_root), job_file))


def main():
    return run_cli(_command, "Validate canonical relocation job records without modifying them.")


if __name__ == "__main__":
    sys.exit(main())
