import json
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).resolve().parents[1] / "backend" / "services" / "autofill_context.py"


def write_config(directory, filename, payload):
    (directory / filename).write_text(json.dumps(payload), encoding="utf-8-sig")


def read_source(directory, source, country="uk"):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(directory), "target-1", country, source],
        cwd=directory, capture_output=True, check=True, timeout=10,
    )
    assert not result.stderr
    assert b"DO-NOT-EXPORT" not in result.stdout
    return json.loads(result.stdout.decode("utf-8"))


def test_context_preserves_work_history_and_learned_scopes_without_credentials(tmp_path):
    write_config(tmp_path, "candidate_profile.json", {
        "candidate": {
            "identity": {"first_name": "Zoë", "resume_path": "DO-NOT-EXPORT-path"},
            "employment": {"career_history": [{"title": "Engineer", "start_date": "2020-01"}]},
            "certifications": [{"name": "Fixture qualification", "loginCredentials": "DO-NOT-EXPORT-login"}],
            "technical_stack": {"apiKey": "DO-NOT-EXPORT-profile"},
            "ats_screening_assertions": {"work_auth_answers": {"UK": "fixture answer"}},
        },
    })
    write_config(tmp_path, "secrets.local.json", {
        "email": "zoe@example.test", "github": "https://example.test/zoe", "api_key": "DO-NOT-EXPORT-key",
    })
    write_config(tmp_path, "work_preferences.json", {
        "target_levels": ["Senior"], "locations": {"current_city": "Fixture City"},
        "work_modes": {"remote": True, "accessToken": "DO-NOT-EXPORT-token"},
    })
    write_config(tmp_path, "answers.json", {"answers": [
        {"scope": "global", "pattern": "Notice period", "value": 30},
        {"scope": "country:UK", "pattern": "Location", "value": "Fixture City"},
        {"scope": "job:target-1", "pattern": "Interested?", "value": True, "last_confirmed_at": "2026-01-01"},
        {"scope": "country:CA", "pattern": "Location", "value": "DO-NOT-EXPORT-country"},
        {"scope": "job:other-1", "pattern": "Interested?", "value": "DO-NOT-EXPORT-job"},
        {"scope": "country:ALL", "pattern": "Location", "value": "DO-NOT-EXPORT-all"},
        {"scope": "global", "pattern": "Your password", "value": "DO-NOT-EXPORT-password"},
        {"scope": ["global"], "pattern": "Invalid scope", "value": "DO-NOT-EXPORT-malformed"},
        None,
    ]})

    profile = read_source(tmp_path, "profile")["candidate"]
    assert profile["identity"] == {"first_name": "Zoë", "email": "zoe@example.test"}
    assert profile["links"] == {"github": "https://example.test/zoe"}
    assert profile["employment"]["career_history"] == [{"title": "Engineer", "start_date": "2020-01"}]
    assert profile["certifications"] == [{"name": "Fixture qualification"}]
    assert profile["ats_screening_assertions"]["work_auth_answers"] == {"UK": "fixture answer"}
    assert read_source(tmp_path, "preferences") == {
        "target_levels": ["Senior"], "locations": {"current_city": "Fixture City"}, "work_modes": {"remote": True},
    }
    answers = read_source(tmp_path, "answers")["answers"]
    assert [(answer["scope"], answer["value"]) for answer in answers] == [
        ("global", 30), ("country:UK", "Fixture City"), ("job:target-1", True),
    ]
    assert answers[-1]["last_confirmed_at"] == "2026-01-01"
    assert [item["scope"] for item in read_source(tmp_path, "answers", "ALL")["answers"]] == ["global", "job:target-1"]
    assert {path.name for path in tmp_path.iterdir()} == {
        "candidate_profile.json", "secrets.local.json", "work_preferences.json", "answers.json",
    }


def test_context_handles_missing_and_malformed_sources(tmp_path):
    write_config(tmp_path, "candidate_profile.json", ["DO-NOT-EXPORT-invalid"])
    write_config(tmp_path, "work_preferences.json", {"target_levels": []})
    (tmp_path / "answers.json").write_text("invalid JSON", encoding="utf-8")

    assert read_source(tmp_path, "profile") == {"candidate": {}}
    assert read_source(tmp_path, "preferences") == {}
    assert read_source(tmp_path, "answers") == {"answers": []}
    invalid_source = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path), "target-1", "UK", "secrets"],
        capture_output=True, timeout=10,
    )
    assert invalid_source.returncode == 2 and not invalid_source.stdout and not invalid_source.stderr
