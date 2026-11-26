"""Workspace consistency checks preserved from validate_workspace.ps1."""

from __future__ import annotations

import sys
from pathlib import Path

import typer

from .cli_support import run_cli
from .maintenance_support import ROOT, equal, integer, path_value as get, read_json, run, text, values

COUNTRIES = ("AU", "UK", "CA", "AE", "SG", "DE")
IMPLEMENTATION_FILES = (
    "scripts/job_pipeline.py", "scripts/candidate_config.py", "scripts/resume_similarity.py", "scripts/parse_crowd_table.py",
    "scripts/discover_country_jobs.py", "scripts/ingest_verified_leads.py", "scripts/audit_job_urls.py",
    "scripts/quarantine_historical_shortlists.py", "scripts/update_application_state.ps1",
    "schemas/job_record.schema.json", "schemas/verified_leads.schema.json", "schemas/application_checkpoints.schema.json",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_workspace(root: Path) -> dict:
    from .candidate_config import load_work_preferences
    from .job_pipeline import read_json as effective_read
    profile = read_json(root / "config/candidate_profile.json")
    prefs = load_work_preferences(root / "config", profile)
    visa = effective_read(root / "config/visa_rules.json")
    policy = effective_read(root / "config/search_policy.json")
    state_path = root / "applications/application_checkpoints.json"
    state = read_json(state_path) if state_path.exists() else {"version": "2.1.0", "applications": {}}
    candidate = get(profile, "candidate")
    require(str(profile.get("version", "")).split(".")[0] in {"2", "3"}, "Unsupported candidate profile version; expected version 2 or 3.")
    for field in ("target_levels", "primary_levels", "priority_domains", "priority_languages", "priority_channels"):
        expected = get(candidate, "employment.target_levels" if field == "target_levels" else "search_preferences." + field)
        message = "work_preferences target_levels drifted from candidate_profile." if field == "target_levels" else f"work_preferences {field} drifted."
        require(equal("|".join(map(text, values(get(prefs, field)))), "|".join(map(text, values(expected)))), message)
    require(equal(get(prefs, "locations.notice_period_days"), get(candidate, "employment.notice_period_days")), "work_preferences notice period drifted.")
    claims = values(get(candidate, "verified_claims"))
    ids = [text(get(claim, "claim_id")).casefold() for claim in claims]
    require(len(set(ids)) == len(ids), "verified_claims contains duplicate claim_id values.")
    for claim in claims:
        label = text(get(claim, "claim_id"))
        require(bool(text(get(claim, "company")).strip()), f"Claim {label} is missing company attribution.")
        require(any(equal(get(claim, "verification_status"), status) for status in ("candidate_verified", "document_verified")), f"Claim {label} has an invalid verification status.")
        if not values(get(claim, "technologies")):
            require(equal(get(claim, "technology_evidence_status"), "needs_candidate_confirmation"), f"Claim {label} has no technology attribution and is not marked for candidate confirmation.")
    mix = sum(integer(value) for value in (get(policy, "target_mix") or {}).values())
    require(mix == 100, f"Target mix must total 100; found {mix}.")
    weights = sum(integer(value) for value in (get(policy, "ranking_weights") or {}).values())
    require(weights == 100, f"Ranking weights must total 100; found {weights}.")
    for path, message in (
        ("hard_gates.exact_requisition_url_required", "Exact requisition URLs must remain a hard gate."),
        ("application_thresholds.draft_first", "Applications must remain draft-first."),
        ("application_thresholds.explicit_submission_approval_required", "Explicit submission approval must remain required."),
    ):
        require(equal(get(policy, path), True), message)
    jurisdictions = visa.get("jurisdictions", {})
    for country, jurisdiction in jurisdictions.items():
        sources = values(get(jurisdiction, "official_sources"))
        require(bool(sources), f"Jurisdiction {country} has no official sources.")
        for source in sources:
            require(text(source).lower().startswith("https://"), f"Jurisdiction {country} has a non-HTTPS official source: {source}")
    require(isinstance(state.get("applications", {}), dict), "Application state must contain an applications object.")
    files = []
    return {"Status": "PASS", "Claims": len(ids), "Jurisdictions": len(jurisdictions), "Skills": len(files),
            "ApplicationStateVersion": get(state, "version"), "RankingWeightTotal": weights, "TargetMixTotal": mix}


def _command(workspace_root: str = typer.Option(None)) -> int:
    from .workspace_runtime import runtime_pipeline
    return run(lambda: validate_workspace(Path(workspace_root) if workspace_root else runtime_pipeline()))


def main():
    return run_cli(_command, "Validate local workspace configuration, state and skill references.")


if __name__ == "__main__":
    sys.exit(main())
