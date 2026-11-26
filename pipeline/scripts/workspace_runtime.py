"""Source-independent local state. Never falls back to a copied candidate workspace."""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
import shutil

SOURCE_PIPELINE = Path(__file__).resolve().parents[1]
SOURCE_ROOT = SOURCE_PIPELINE.parent


def runtime_pipeline() -> Path:
    root = Path(os.environ.get("JOB_SEARCH_DATA_ROOT", str(SOURCE_ROOT / "workspace"))).expanduser().resolve()
    if root == SOURCE_ROOT or root == SOURCE_PIPELINE or root in SOURCE_PIPELINE.parents:
        raise ValueError("JOB_SEARCH_DATA_ROOT must be a dedicated data directory, not the source tree.")
    return root


def blank_profile() -> dict:
    return {"version": "3.0.0", "last_updated": date.today().isoformat(), "candidate": {
        "identity": {"full_name": "", "email": "", "phone": "", "citizenship": "", "resume_path": "",
                     "current_city": "", "current_country": "", "willing_to_relocate": None},
        "employment": {"current_role": "", "current_company": "", "total_years_experience": None,
                       "career_history": [], "target_levels": [], "notice_period_days": None},
        "technical_stack": {"coding_languages": [], "cloud_infrastructure": [], "architecture": [], "leadership": []},
        "verified_claims": [], "search_preferences": {"desired_roles": [], "target_markets": [],
            "work_modes": [], "priority_channels": [], "preferred_locations": [], "compensation": {}},
        "ats_screening_assertions": {"requires_visa_sponsorship": None,
            "has_domestic_work_authorization_without_sponsorship": None, "work_authorization_by_country": {}},
        "links": {}, "education": {}}}


def initialize_workspace(pipeline: Path | None = None) -> Path:
    pipeline = Path(pipeline) if pipeline is not None else runtime_pipeline()
    if (pipeline / ".internal/migration-in-progress.json").exists():
        raise RuntimeError("An incomplete layout migration was found. Restore its verified backup before starting the app.")
    if not (pipeline / "config/candidate_profile.json").exists() and (pipeline / "pipeline/config/candidate_profile.json").exists():
        from workspace_migration import migrate_workspace
        migrate_workspace(pipeline / "pipeline", pipeline)
    if not (pipeline / "config/candidate_profile.json").exists() and pipeline in {SOURCE_ROOT / "workspace", SOURCE_ROOT / "demo-workspace"}:
        old_name = ".demo-workspace" if pipeline.name == "demo-workspace" else ".workspace"
        old = SOURCE_ROOT / old_name / "pipeline"
        if (old / "config/candidate_profile.json").exists():
            from workspace_migration import migrate_workspace
            migrate_workspace(old, pipeline)
    for name in ("config", "resumes", "jobs/registry", "searches/runs", "jobs/evidence", "applications", "reports", "browser-profiles", "logs", "backups", ".internal/transactions"):
        (pipeline / name).mkdir(parents=True, exist_ok=True)
    for source in (SOURCE_PIPELINE / "defaults").glob("*.json"):
        target = pipeline / "config" / source.name
        if not target.exists():
            with target.open("x", encoding="utf-8") as stream:
                stream.write(source.read_text(encoding="utf-8"))
    profile = pipeline / "config/candidate_profile.json"
    if not profile.exists():
        with profile.open("x", encoding="utf-8") as stream:
            json.dump(blank_profile(), stream, indent=2)
    return pipeline


def is_demo() -> bool:
    return os.environ.get("JOB_SEARCH_DEMO") == "1"


def authorization_context(profile: dict, country: str) -> tuple[bool | None, bool | None]:
    assertions = profile.get("candidate", {}).get("ats_screening_assertions", {})
    local = assertions.get("work_authorization_by_country", {}).get(country.upper(), {})
    return local.get("authorized"), local.get("requires_sponsorship", assertions.get("requires_visa_sponsorship"))
