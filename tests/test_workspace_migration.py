"""Layout migrations preserve private data, reject conflicts and stay repeatable."""
import json
from pathlib import Path

import pytest
from pipeline.scripts.workspace_migration import digest, migrate_workspace
from workspace_runtime import blank_profile


def seed_old(root):
    profile = blank_profile()
    profile["candidate"]["identity"]["resume_path"] = "pipeline/resume/example.pdf"
    profile["candidate"]["verified_claims"] = [{"allowed_uses": ["resume", "application"]}]
    files = {
        "config/candidate_profile.json": profile,
        "data/registry/jobs.json": {"records": {"fictional": {"job_id": "fixture-job"}}},
        "state/application_checkpoints.json": {"applications": {"fixture-job": {"status": "SHORTLISTED"}}},
        "data/runs/example.json": {"status": "COMPLETED", "registry_path": str(root / "data/registry/jobs.json")},
        "state/discovery_runs/example.json": {"status": "COMPLETED"},
    }
    for name, value in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
    (root / "resume").mkdir()
    (root / "resume/example.pdf").write_bytes(b"fictional resume fixture")


def test_migration_copies_records_and_keeps_verified_source_backup(tmp_path):
    old, new = tmp_path / "old", tmp_path / "workspace"
    seed_old(old)
    before = {p.relative_to(old).as_posix(): digest(p) for p in old.rglob("*") if p.is_file()}
    result = migrate_workspace(old, new)
    assert result["files"] == len(before)
    assert json.loads((new / "jobs/registry/jobs.json").read_text())["records"]["fictional"]["job_id"] == "fixture-job"
    assert (new / "applications/application_checkpoints.json").exists()
    assert (new / "searches/runs/example.json").exists()
    assert json.loads((new / "searches/runs/example.json").read_text())["registry_path"] == str(new / "jobs/registry/jobs.json")
    assert (new / "searches/history/example.json").exists()
    profile = json.loads((new / "config/candidate_profile.json").read_text())
    assert profile["candidate"]["identity"]["resume_path"] == str(new / "resumes/example.pdf")
    assert profile["candidate"]["verified_claims"][0]["allowed_uses"] == ["resume", "application"]
    manifest = json.loads((Path(result["backup"]) / "manifest.json").read_text())
    assert manifest["complete"] is True
    for name, checksum in before.items():
        assert digest(old / name) == checksum
        assert digest(Path(result["backup"]) / "source" / name) == checksum
    for entry in manifest["files"]:
        assert digest(new / entry["destination"]) == entry["destination_sha256"]


def test_conflicting_destination_is_never_overwritten(tmp_path):
    old, new = tmp_path / "old", tmp_path / "workspace"
    seed_old(old)
    existing = new / "config/candidate_profile.json"
    existing.parent.mkdir(parents=True)
    existing.write_text('{"keep": true}')
    with pytest.raises(FileExistsError):
        migrate_workspace(old, new)
    assert existing.read_text() == '{"keep": true}'
    assert not (new / "jobs/registry/jobs.json").exists()


def test_existing_old_default_migrates_once_on_startup(tmp_path, monkeypatch):
    import workspace_runtime
    monkeypatch.setattr(workspace_runtime, "SOURCE_ROOT", tmp_path)
    old = tmp_path / ".workspace/pipeline"
    seed_old(old)
    new = workspace_runtime.initialize_workspace(tmp_path / "workspace")
    first = (new / "config/candidate_profile.json").read_bytes()
    workspace_runtime.initialize_workspace(new)
    assert (new / "config/candidate_profile.json").read_bytes() == first
    assert len(list((new / "backups").glob("migration-*"))) == 1
    assert (old / "config/candidate_profile.json").exists()


def test_pending_transaction_requires_recovery_before_migration(tmp_path):
    old, new = tmp_path / "old", tmp_path / "workspace"
    seed_old(old)
    journal = old / "state/transactions/pending.json"
    journal.parent.mkdir(parents=True)
    journal.write_text('{}')
    with pytest.raises(ValueError, match="pending transactions"):
        migrate_workspace(old, new)
    assert not new.exists()


def test_interrupted_migration_blocks_startup(tmp_path):
    from workspace_runtime import initialize_workspace
    pending = tmp_path / ".internal/migration-in-progress.json"
    pending.parent.mkdir(parents=True)
    pending.write_text('{}')
    with pytest.raises(RuntimeError, match="incomplete layout migration"):
        initialize_workspace(tmp_path)
