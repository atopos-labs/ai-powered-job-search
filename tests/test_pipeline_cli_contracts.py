"""CLI help and typed dispatch checks; no discovery, writes, or emails run."""
import importlib
import os
import subprocess
import sys
from functools import wraps
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline" / "scripts"))
FIXTURES = ROOT / "tests" / "fixtures" / "cli_help"


@pytest.mark.parametrize("fixture", sorted(FIXTURES.glob("*.txt")), ids=lambda p: p.stem)
def test_help_matches_legacy_cli(fixture):
    result = subprocess.run([sys.executable, str(ROOT / "pipeline" / "scripts" / f"{fixture.stem}.py"), "--help"],
                            capture_output=True, encoding="utf-8", env={**os.environ, "COLUMNS": "80"})
    assert result.returncode == 0, result.stderr
    assert result.stdout == fixture.read_text(encoding="utf-8")


@pytest.mark.parametrize("module_name,argv,expected", [
    ("discover_country_jobs", [], {"country": "NL", "max_per_source": 50, "guidance": None, "level": "SENIOR",
        "dry_run": False, "funded": 0, "audit_rejections": False, "audit_id": None}),
    ("discover_country_jobs", ["--country", "DE", "--max-per-source", "7", "--funded", "2", "--dry-run"],
        {"country": "DE", "max_per_source": 7, "funded": 2, "dry_run": True}),
    ("audit_job_urls", ["--fix", "--include-held"], {"apply": True, "include_held": True, "job_file": None}),
    ("board_resolver", ["Adyen", "--limit", "3"], {"name": "Adyen", "limit": 3}),
    ("discover_remote_jobs", ["--level", "SDE_II", "--thread-id", "42"], {"level": "SDE_II", "thread_id": 42}),
    ("maintain_job_state", ["--backup"], {"backup": "", "check": False, "restore": None}),
    ("maintain_job_state", ["--backup", "-1"], {"backup": "-1", "check": False, "restore": None}),
    ("discover_country_jobs", ["--dry", "--max-per=3"], {"dry_run": True, "max_per_source": 3}),
    ("maintain_job_state", ["--restore", "snapshot", "--report", "report.json"], {"restore": "snapshot", "report": "report.json"}),
    ("ingest_verified_leads", ["--country", "CA", "--leads-file", "leads.json", "--dry-run"], {"country": "CA", "leads_file": "leads.json", "dry_run": True}),
])
def test_typed_dispatch_keeps_flags_defaults_and_exit_code(module_name, argv, expected):
    module = importlib.import_module(module_name)
    captured = {}
    @wraps(module._command)
    def record(**values):
        captured.update(values)
        return 7
    with patch.object(module, "_command", record), patch.object(sys, "argv", [module_name + ".py", *argv]):
        assert module.main() == 7
    for key, value in expected.items():
        assert captured[key] == value


@pytest.mark.parametrize("argv", [[], ["--backup", "--check"], ["--restore"]])
def test_maintenance_action_errors_exit_two(argv):
    module = importlib.import_module("maintain_job_state")
    with patch.object(sys, "argv", ["maintain_job_state.py", *argv]), pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2
