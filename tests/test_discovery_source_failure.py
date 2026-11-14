"""Discovery coverage failures must not masquerade as empty successful searches."""

from unittest.mock import MagicMock

import pytest
from pipeline.scripts import discover_country_jobs as discovery


@pytest.mark.parametrize("dry_run", [False, True])
def test_all_sources_failed_returns_failure_without_writing_jobs(tmp_path, monkeypatch, capsys, dry_run):
    monkeypatch.setattr(discovery, "PIPELINE_ROOT", tmp_path)
    monkeypatch.setattr(discovery, "load_candidate_profile", lambda *args: {})
    monkeypatch.setattr(discovery, "read_json", lambda *args: {})
    monkeypatch.setattr(discovery, "load_uk_sponsors", lambda *args: (set(), None))
    monkeypatch.setattr(discovery, "collect_isolated", lambda *args, **kwargs: {
        "leads": [], "coverage": [{"name": "Test board", "status": "FAILED", "notes": "TLS failure"}], "audit_count": 0,
    })
    gate = MagicMock()
    persist = MagicMock()
    monkeypatch.setattr(discovery, "gate_leads", gate)
    monkeypatch.setattr(discovery, "transact_json_files", persist)
    result = discovery.run_discovery("UK", dry_run=dry_run)
    assert result["status"] == "FAILED"
    assert result["failed_sources"] == 1
    gate.assert_not_called()
    persist.assert_not_called()
    assert not list(tmp_path.rglob("*.json"))
    output = capsys.readouterr().out
    assert "[STAGE1_FAILED]" in output
    assert "Discovery Complete" not in output
    assert "ð" not in output and "â" not in output


@pytest.mark.parametrize("status,expected", [("FAILED", 2), ("PARTIAL", 3)])
@pytest.mark.parametrize("dry_run", [False, True])
def test_cli_preserves_failed_coverage_even_for_dry_run(monkeypatch, status, expected, dry_run):
    monkeypatch.setattr(discovery, "run_discovery", lambda **kwargs: {"status": status})
    monkeypatch.setattr(discovery.sys, "argv", ["discover_country_jobs.py", "--country", "UK"] + (["--dry-run"] if dry_run else []))
    with pytest.raises(SystemExit) as exit_result:
        discovery.main()
    assert exit_result.value.code == expected
