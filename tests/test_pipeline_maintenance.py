"""Maintenance CLI contracts captured from the original PowerShell scripts."""

import copy
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "pipeline"
FIXTURES = Path(__file__).parent / "fixtures"
NOW = dt.datetime.now(dt.timezone.utc)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8-sig")


def workspace(root):
    candidate = {
        "employment": {"career_history": [{"company": "Fixture"}], "target_levels": ["SENIOR"],
                       "notice_period_days": 30, "availability": {"available_after_notice_period": True}},
        "technical_stack": {"coding_languages": ["Python"]},
        "verified_claims": [{"claim_id": "fixture", "company": "Fixture", "verification_status": "candidate_verified",
                             "technologies": [], "technology_evidence_status": "needs_candidate_confirmation"}],
        "ats_screening_assertions": {"willing_to_relocate_immediately": False, "willing_to_relocate_after_notice_period": True},
        "search_preferences": {key: [] for key in ("primary_levels", "priority_domains", "priority_languages", "priority_channels")},
    }
    profile = {"version": "2.0.0", "candidate": candidate}
    prefs = {"version": "1.0.0", "target_levels": ["SENIOR"], **candidate["search_preferences"],
             "locations": {"notice_period_days": 30, "willing_to_relocate_immediately": False,
                           "willing_to_relocate_after_notice_period": True}}
    policy = json.loads((PIPELINE / "defaults/search_policy.json").read_text(encoding="utf-8-sig"))
    visa = {"jurisdictions": {code: {"official_sources": ["https://example.test/official"]}
                             for code in ("AU", "UK", "CA", "AE", "SG", "DE")}}
    visa["jurisdictions"]["UK"].update(statutory_occupation_codes=["SOC 2134"], salary_rules={"general_threshold": 41700})
    visa["jurisdictions"]["AU"]["primary_visa"] = "Skills in Demand"
    visa["jurisdictions"]["DE"]["salary_rules"] = {"general_annual_threshold": 50700}
    state = {"version": "2.1.0", "applications": {}, "funnel_metrics": {key: 0 for key in (
        "drafted", "approved", "submitted", "recruiter_responses", "technical_screens", "onsites", "offers", "rejected", "withdrawn")}}
    for name, value in (("candidate_profile", profile), ("work_preferences", prefs), ("search_policy", policy), ("visa_rules", visa)):
        write(root / "config" / f"{name}.json", value)
    write(root / "applications/application_checkpoints.json", state)
    for relative in (
        "scripts/job_pipeline.py", "scripts/candidate_config.py", "scripts/resume_similarity.py", "scripts/parse_crowd_table.py",
        "scripts/discover_country_jobs.py", "scripts/ingest_verified_leads.py", "scripts/audit_job_urls.py",
        "scripts/quarantine_historical_shortlists.py", "scripts/update_application_state.ps1",
        "schemas/job_record.schema.json", "schemas/verified_leads.schema.json", "schemas/application_checkpoints.schema.json",
    ):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
    skill = root / "skills/fixture/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("Synthetic maintenance fixture.", encoding="utf-8")
    return profile, prefs, policy, visa, state


def job(policy):
    url = "https://example.test/jobs/123"
    return {
        "schema_version": "2.0.0", "job_id": "fixture-job", "canonical_key": "UK|fixture|123",
        "company": "Fixture", "title": "Engineer", "job_family": "SOFTWARE_ENGINEERING", "country_code": "UK",
        "exact_apply_url": url, "link_quality": "EXACT_REQUISITION", "posting_status": "OPEN", "level": "SENIOR",
        "last_checked_at": NOW.isoformat(), "audit": {"result": "OPEN"},
        "eligibility": {gate: "PASS" for gate in ("overall", "role_family", "seniority", "live_requisition", "visa_sponsorship",
                                                 "work_authorization", "clearance_or_nationality", "candidate_location")},
        "sponsorship": {"status": "ROLE_CONFIRMED", "employer_capability": {"status": "CONFIRMED"},
                        "visa_sponsorship": {"status": "CONFIRMED"}, "evidence": [
                            {"evidence_type": "employer_capability", "source_type": "official_sponsor_register"},
                            {"evidence_type": "visa_sponsorship", "source_url": url, "excerpt": "Visa sponsorship is available."}]},
        "fit": {"score": 100, "components": {key: {"score": value} for key, value in policy["ranking_weights"].items()}},
        "application_eligible": True, "decision_history": [{"source": "fixture"}], "requisition_id": "123",
        "description_text": "Build systems.", "hard_disqualifiers": [],
    }


JOB_CHANGES = {
    "schema": ("schema_version", "old"), "url": ("exact_apply_url", "http://example.test/job"),
    "posting": ("posting_status", "CLOSED"), "quality": ("link_quality", "UNKNOWN"),
    "family": ("job_family", "NON_ENGINEERING"), "level": ("level", "UNKNOWN"),
    "requisition": ("requisition_id", ""), "description": ("description_text", ""),
    "hard": ("hard_disqualifiers", ["BLOCKED"]), "timestamp": ("last_checked_at", "invalid"),
    "audit": ("audit.result", "UNVERIFIED"), "gate": ("eligibility.visa_sponsorship", "FAIL"),
    "sponsorship": ("sponsorship.status", "UNKNOWN"), "capability": ("sponsorship.employer_capability.status", "UNKNOWN"),
    "visa": ("sponsorship.visa_sponsorship.status", "UNKNOWN"), "evidence": ("sponsorship.evidence", []),
    "components": ("fit.components", {}), "score": ("fit.score", 101),
}
WORKSPACE_CHANGES = {
    "profile_version": ("config/candidate_profile.json", "version", "old"),
    "claims": ("config/candidate_profile.json", "candidate.verified_claims", []),
    "claim_company": ("config/candidate_profile.json", "candidate.verified_claims.0.company", ""),
    "claim_status": ("config/candidate_profile.json", "candidate.verified_claims.0.verification_status", "unverified"),
    "claim_technology": ("config/candidate_profile.json", "candidate.verified_claims.0.technology_evidence_status", "unknown"),
    "notice": ("config/work_preferences.json", "locations.notice_period_days", 0),
    "prefs": ("config/work_preferences.json", "target_levels", ["STAFF"]),
    "target_mix": ("config/search_policy.json", "target_mix.SENIOR", 0),
    "weights": ("config/search_policy.json", "ranking_weights.freshness", 0),
    "exact_url_gate": ("config/search_policy.json", "hard_gates.exact_requisition_url_required", False),
    "approval_gate": ("config/search_policy.json", "application_thresholds.explicit_submission_approval_required", False),
    "official_source": ("config/visa_rules.json", "jurisdictions.UK.official_sources", ["http://example.test"]),
    "uk_threshold": ("config/visa_rules.json", "jurisdictions.UK.salary_rules.general_threshold", 0),
    "de_threshold": ("config/visa_rules.json", "jurisdictions.DE.salary_rules.general_annual_threshold", 0),
    "soc": ("config/visa_rules.json", "jurisdictions.UK.statutory_occupation_codes", ["SOC 1"]),
    "state_version": ("applications/application_checkpoints.json", "version", "old"),
    "state_metric": ("applications/application_checkpoints.json", "funnel_metrics.offers", None),
}


def change(value, dotted, replacement):
    keys = dotted.split(".")
    for key in keys[:-1]:
        value = value[int(key)] if isinstance(value, list) else value[key]
    key = int(keys[-1]) if isinstance(value, list) else keys[-1]
    value[key] = replacement


def command(name, root, *args):
    return subprocess.run([sys.executable, "-m", f"pipeline.scripts.{name}", "--workspace-root", str(root), *args],
                          cwd=ROOT, capture_output=True, text=True, timeout=30)


def report_state():
    event = lambda status, at, **extra: {"status": status, "at": at, **extra}
    apps = {}
    for index, hours in enumerate((10, 40, 20, 30)):
        started = dt.datetime(2026, 10, 1, tzinfo=dt.timezone.utc)
        apps[str(index)] = {
            "job_id": str(index), "company": "Fixture", "title": "Engineer", "country_code": "UK" if index % 2 else "uk",
            "channel": "Direct", "level": "SENIOR", "resume_variant": "" if index % 2 else "A", "status": "REJECTED",
            "updated_at": f"2026-10-0{index + 1}", "next_action": "Review",
            "status_history": [event("DRAFTED", started.isoformat()), event("SUBMITTED", started.isoformat()),
                               event("RECRUITER_RESPONSE", (started + dt.timedelta(hours=hours)).isoformat()),
                               event("TECHNICAL_SCREEN", started.isoformat()), event("REJECTED", started.isoformat())],
        }
    apps["corrected"] = {"status": "SHORTLISTED", "status_history": [
        event("SUBMITTED", "2026-10-01", superseded_by="correction"),
        event("SUBMITTED", "2026-10-02", event_type="correction", counts_as_status_event=False),
        event("SUBMITTED", "2026-10-03", event="tracking_updated"), event("PASS", "2026-10-04")],
    }
    apps["fallback"] = {"status": "OFFER", "updated_at": "2026-10-10", "status_history": []}
    apps["no_history"] = {"status": "SUBMITTED"}
    return {"applications": apps}


@pytest.mark.parametrize("name", ["validate_workspace", "validate_job_records"])
def test_valid_maintenance_cli(name, tmp_path):
    _, _, policy, _, _ = workspace(tmp_path)
    write(tmp_path / "jobs/active_jobs_2026-09-19.json", [job(policy)])
    result = command(name, tmp_path)
    assert result.returncode == 0, result.stderr
    expected = json.loads((FIXTURES / "maintenance_contracts.json").read_text())[name]["valid"]
    for field, value in expected.items():
        assert re.search(rf"{field}\s*:\s*{re.escape(str(value))}", result.stdout), result.stdout


@pytest.mark.parametrize("label", JOB_CHANGES)
def test_job_validation_preserves_failure_checks(label, tmp_path):
    _, _, policy, _, _ = workspace(tmp_path)
    record = job(policy)
    change(record, *JOB_CHANGES[label])
    write(tmp_path / "jobs.json", [record])
    result = command("validate_job_records", tmp_path, "--job-file", "jobs.json")
    expected = json.loads((FIXTURES / "maintenance_contracts.json").read_text())["validate_job_records"][label]
    assert result.returncode == expected["exit"], result.stderr
    assert expected["message"] in result.stderr, result.stderr


@pytest.mark.parametrize("label", [key for key in WORKSPACE_CHANGES if key not in {"claims", "profile_version", "uk_threshold", "de_threshold", "au_visa", "state_version", "state_metric", "soc"}])
def test_workspace_validation_preserves_failure_checks(label, tmp_path):
    workspace(tmp_path)
    filename, key, replacement = WORKSPACE_CHANGES[label]
    path = tmp_path / filename
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    change(value, key, replacement)
    write(path, value)
    result = command("validate_workspace", tmp_path)
    expected = json.loads((FIXTURES / "maintenance_contracts.json").read_text())["validate_workspace"][label]
    assert result.returncode == expected["exit"], result.stderr
    assert expected["message"] in result.stderr, result.stderr


def test_funnel_report_matches_original_history_rates_breakdowns_and_lower_median(tmp_path):
    write(tmp_path / "applications/application_checkpoints.json", report_state())
    path = tmp_path / "out/report.md"
    result = command("generate_funnel_report", tmp_path, "--output-path", str(path))
    assert result.returncode == 0, result.stderr
    actual = path.read_text(encoding="utf-8-sig")
    expected = (FIXTURES / "application_funnel_contract.md").read_text(encoding="utf-8-sig")
    def normal(text):
        lines = re.sub(r"\*\*Generated:\*\* .*", "**Generated:** <time>", text).splitlines()
        # Legacy Sort-Object has no stable ordering for tied/missing update dates.
        # Every row is compared, while dated rows retain their descending order.
        start = lines.index("## Applications")
        indices = [index for index in range(start, len(lines))
                   if lines[index].startswith("| ") and not lines[index].split("|")[-2].strip()]
        ordered = sorted(lines[index] for index in indices)
        for index, row in zip(indices, ordered):
            lines[index] = row
        return "\n".join(lines)
    assert normal(actual) == normal(expected)


@pytest.mark.parametrize("shell", ["powershell", "pwsh"])
@pytest.mark.parametrize("name", ["validate_workspace", "validate_job_records", "generate_funnel_report"])
def test_powershell_shims_work_outside_checkout_with_relative_paths(shell, name, tmp_path):
    executable = shutil.which(shell)
    if not executable:
        pytest.skip(f"{shell} unavailable")
    root = tmp_path / "workspace with spaces"
    _, _, policy, _, _ = workspace(root)
    write(root / "jobs/active_jobs_2026-09-19.json", [job(policy)])
    args = [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
            str(PIPELINE / "scripts" / f"{name}.ps1"), "-WorkspaceRoot", root.name]
    if name == "generate_funnel_report":
        args.extend(["-OutputPath", "caller output/report.md"])
    result = subprocess.run(args, cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    if name == "generate_funnel_report":
        assert (tmp_path / "caller output/report.md").is_file()
    else:
        assert "PASS" in result.stdout
        write(root / "config/search_policy.json", {})
        failed = subprocess.run(args, cwd=tmp_path, capture_output=True, text=True, timeout=30)
        assert failed.returncode == 1, failed.stderr


@pytest.mark.parametrize("case,message", [
    ("empty", "No job records found."), ("missing_id", "Record has no job_id."),
    ("duplicate_id", "Duplicate job_id values found."),
    ("duplicate_key", "Duplicate canonical employer/requisition or URL keys found."),
    ("invalid_posting", "has invalid posting status."), ("invalid_quality", "has invalid link quality."),
    ("invalid_family", "has invalid job family."), ("invalid_level", "has invalid level."),
    ("negative_score", "has a fit score outside 0-100."), ("component_limit", "component freshness is outside 0-10."),
    ("total", "component scores total 99, not 100."), ("stale", "has stale or future last_checked_at (73h)."),
    ("future", "has stale or future last_checked_at (-2h)."), ("missing_history", "is missing required field decision_history."),
    ("role_evidence", "lacks an exact-posting sponsorship excerpt."), ("low_score", "is below the minimum score."),
])
def test_remaining_record_validation_checks(case, message, tmp_path):
    from pipeline.scripts.validate_job_records import validate_records
    _, _, policy, _, _ = workspace(tmp_path)
    record = job(policy)
    records = [record]
    mutations = {
        "invalid_posting": ("posting_status", "INVALID"), "invalid_quality": ("link_quality", "INVALID"),
        "invalid_family": ("job_family", "INVALID"), "invalid_level": ("level", "INVALID"),
        "negative_score": ("fit.score", -1), "component_limit": ("fit.components.freshness.score", 11),
        "total": ("fit.components.freshness.score", 9), "missing_history": ("decision_history", []),
        "role_evidence": ("sponsorship.evidence.1.excerpt", ""), "missing_id": ("job_id", ""),
        "stale": ("last_checked_at", (NOW - dt.timedelta(hours=73)).isoformat()),
        "future": ("last_checked_at", (NOW + dt.timedelta(hours=2)).isoformat()),
    }
    if case in mutations:
        change(record, *mutations[case])
    elif case == "empty":
        records = []
    elif case.startswith("duplicate"):
        other = copy.deepcopy(record)
        other["canonical_key" if case == "duplicate_id" else "job_id"] = "other"
        records.append(other)
    elif case == "low_score":
        record["fit"]["score"] = 60
    errors = validate_records(records, policy, now=NOW)
    assert any(message in error for error in errors), errors


def test_ineligible_records_skip_submission_gates_but_keep_shape_and_score_checks(tmp_path):
    from pipeline.scripts.validate_job_records import validate_records
    _, _, policy, _, _ = workspace(tmp_path)
    record = job(policy)
    record.update(application_eligible=False, last_checked_at="invalid", description_text="", requisition_id=None,
                  posting_status="UNVERIFIED", eligibility={}, sponsorship={"status": "UNKNOWN"})
    assert validate_records([record], policy) == []


def test_funnel_empty_sample_large_sample_and_invalid_response_dates():
    from pipeline.scripts.generate_funnel_report import render_report
    assert "Tracked applications:** 0" in render_report({"applications": {}})
    apps = {str(index): {"status_history": [{"status": "SUBMITTED", "at": "bad"},
                                           {"status": "RECRUITER_RESPONSE", "at": "2026-10-01"}]}
            for index in range(10)}
    report = render_report({"applications": apps})
    assert "Median submitted-to-recruiter-response time:** n/a" in report
    assert "Interpret segment differences only with adequate volume" in report


def test_backend_refresh_uses_python_and_generates_report_in_isolated_workspace(tmp_path, monkeypatch):
    from backend import main
    write(tmp_path / "applications/application_checkpoints.json", report_state())
    monkeypatch.setattr(main, "PIPELINE_ROOT", tmp_path)
    main._run_funnel_report()
    report = (tmp_path / "reports/_operations/application_funnel.md").read_text(encoding="utf-8-sig")
    assert "| SUBMITTED | 4 |" in report
    assert "Median submitted-to-recruiter-response time:** 20 hours" in report


def test_backend_refresh_does_not_log_report_details_on_failure(monkeypatch, caplog):
    from backend import main
    def failed(args, **kwargs):
        assert args[:3] == [sys.executable, "-m", "pipeline.scripts.generate_funnel_report"]
        assert kwargs["cwd"] == ROOT
        return subprocess.CompletedProcess(args, 1, stdout="private role details", stderr="private candidate details")
    monkeypatch.setattr(subprocess, "run", failed)
    main._run_funnel_report()
    assert "exited with code 1" in caplog.text
    assert "private" not in caplog.text


def test_workspace_accepts_unknown_biography_and_empty_claims(tmp_path):
    from pipeline.scripts.validate_workspace import validate_workspace
    profile, prefs, _, _, _ = workspace(tmp_path)
    profile["candidate"]["verified_claims"] = []
    profile["candidate"]["employment"]["career_history"] = []
    profile["candidate"]["technical_stack"]["coding_languages"] = []
    profile["candidate"]["ats_screening_assertions"] = {}
    write(tmp_path / "config/candidate_profile.json", profile)
    assert validate_workspace(tmp_path)["Status"] == "PASS"


def test_workspace_rejects_duplicate_claims(tmp_path):
    from pipeline.scripts.validate_workspace import validate_workspace
    profile, _, _, _, _ = workspace(tmp_path)
    profile["candidate"]["verified_claims"] *= 2
    write(tmp_path / "config/candidate_profile.json", profile)
    with pytest.raises(ValueError, match="duplicate claim_id"):
        validate_workspace(tmp_path)


def test_powershell_compatibility_case_insensitive_groups_and_integer_rounding(tmp_path):
    from pipeline.scripts.validate_job_records import validate_file
    from pipeline.scripts.maintenance_support import integer
    _, _, policy, _, _ = workspace(tmp_path)
    first = job(policy)
    second = {**copy.deepcopy(first), "job_id": "second", "canonical_key": "UK|fixture|456", "country_code": "uk"}
    write(tmp_path / "jobs.json", [first, second])
    assert validate_file(tmp_path, "jobs.json")["EligibleByCountry"] == "UK:2"
    assert integer(2.5) == 2 and integer(3.5) == 4
