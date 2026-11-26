"""Local backup, restore, and reconciliation for file-backed job state.

The maintenance operations are explicit CLI actions. Reconciliation is read-only;
it reports differences and proposed repairs but never rewrites application data.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any


MANIFEST_NAME = "manifest.json"


def _pipeline_api():
    scripts = Path(__file__).resolve().parents[2] / "pipeline" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    import job_pipeline
    return job_pipeline


def _managed_files(pipeline_root: Path) -> list[Path]:
    root = pipeline_root.resolve()
    candidates = [
        root / "jobs" / "registry" / "jobs.json",
        root / "applications" / "application_checkpoints.json",
        *sorted((root / "jobs").glob("*.json")),
    ]
    return [path for path in candidates if path.is_file()]


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_backup(pipeline_root: Path, destination: Path) -> dict[str, Any]:
    """Copy managed JSON state into a hash-verified, self-describing snapshot."""
    root = pipeline_root.resolve()
    destination = destination.resolve()
    if destination == root or destination.is_relative_to(root / "jobs") or destination.is_relative_to(root / "searches") or destination.is_relative_to(root / "applications"):
        raise ValueError("Backup destination must not be inside live state directories")
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError(f"Backup destination is not empty: {destination}")
    destination.mkdir(parents=True, exist_ok=True)
    job_pipeline = _pipeline_api()

    gate = root / ".internal" / "transactions" / "transaction-gate"
    with job_pipeline.json_file_lock(gate):
        files = _managed_files(root)
        with job_pipeline.json_file_locks(files):
            entries = []
            for source in files:
                relative = source.relative_to(root).as_posix()
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                entries.append({"path": relative, "sha256": _hash(target), "size": target.stat().st_size})
    manifest = {
        "format": "job-search-state-backup-v1",
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "files": entries,
    }
    (destination / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def _read_manifest(snapshot: Path) -> dict[str, Any]:
    manifest_path = snapshot / MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("format") != "job-search-state-backup-v1" or not isinstance(manifest.get("files"), list):
        raise ValueError("Unsupported or invalid backup manifest")
    seen: set[str] = set()
    for entry in manifest["files"]:
        relative = Path(entry["path"])
        allowed = relative.as_posix() == "applications/application_checkpoints.json" or (
            relative.parts[:1] == ("jobs",) and relative.suffix == ".json"
        ) or relative.as_posix() == "jobs/registry/jobs.json"
        if relative.is_absolute() or ".." in relative.parts or not allowed or relative.as_posix() in seen:
            raise ValueError("Backup manifest contains an unsafe or duplicate path")
        seen.add(relative.as_posix())
        source = snapshot / relative
        if not source.is_file() or _hash(source) != entry.get("sha256"):
            raise ValueError(f"Backup file is missing or failed its hash check: {relative.as_posix()}")
        json.loads(source.read_text(encoding="utf-8-sig"))
    return manifest


def restore_backup(pipeline_root: Path, snapshot: Path, safety_backup: Path) -> dict[str, Any]:
    """Restore a verified snapshot after first backing up the current state."""
    root = pipeline_root.resolve()
    snapshot = snapshot.resolve()
    manifest = _read_manifest(snapshot)
    create_backup(root, safety_backup)

    job_pipeline = _pipeline_api()

    gate = root / ".internal" / "transactions" / "transaction-gate"
    with job_pipeline.json_file_lock(gate):
        restored_paths = {root / entry["path"] for entry in manifest["files"]}
        current_paths = set(_managed_files(root))
        targets = sorted(current_paths | restored_paths)
        with job_pipeline.json_file_locks(targets):
            # Replayable writes protect the restored contents; deletes are performed
            # only after a complete safety backup exists and are reported explicitly.
            updates = {}
            for entry in manifest["files"]:
                relative = Path(entry["path"])
                updates[root / relative] = json.loads((snapshot / relative).read_text(encoding="utf-8-sig"))
            job_pipeline.commit_json_transaction_locked(root, updates)
            removed = []
            for path in sorted(current_paths - restored_paths):
                path.unlink()
                removed.append(path.relative_to(root).as_posix())
    return {"restored_files": len(restored_paths), "removed_from_live_state": removed, "safety_backup": str(safety_backup)}


def _ids_from_records(records: Any) -> set[str]:
    if not isinstance(records, list):
        return set()
    return {str(record["job_id"]) for record in records if isinstance(record, dict) and record.get("job_id")}


def reconcile_state(pipeline_root: Path) -> dict[str, Any]:
    """Compare registry, application ledger and dated batches without modifying them."""
    root = pipeline_root.resolve()
    job_pipeline = _pipeline_api()

    gate = root / ".internal" / "transactions" / "transaction-gate"
    with job_pipeline.json_file_lock(gate):
        files = _managed_files(root)
        with job_pipeline.json_file_locks(files):
            registry_path = root / "jobs" / "registry" / "jobs.json"
            checkpoint_path = root / "applications" / "application_checkpoints.json"
            registry_data = job_pipeline.read_json(registry_path) if registry_path.exists() else {"records": {}}
            checkpoints = job_pipeline.read_json(checkpoint_path) if checkpoint_path.exists() else {"applications": {}}
            if not isinstance(registry_data, dict) or not isinstance(registry_data.get("records"), dict):
                raise ValueError("Registry has an invalid structure; no report was produced")
            if not isinstance(checkpoints, dict) or not isinstance(checkpoints.get("applications", {}), dict):
                raise ValueError("Application history has an invalid structure; no report was produced")

            registry_ids = {
                str(record["job_id"]): str(key)
                for key, record in registry_data["records"].items()
                if isinstance(record, dict) and record.get("job_id")
            }
            ledger_ids = {str(job_id) for job_id in checkpoints.get("applications", {})}
            batch_locations: dict[str, list[str]] = {}
            for path in sorted((root / "jobs").glob("*.json")):
                records = job_pipeline.read_json(path)
                if not isinstance(records, list):
                    continue
                for job_id in _ids_from_records(records):
                    batch_locations.setdefault(job_id, []).append(path.relative_to(root).as_posix())

    all_ids = set(registry_ids) | ledger_ids | set(batch_locations)
    issues = []
    for job_id in sorted(all_ids):
        present = []
        if job_id in registry_ids:
            present.append("registry")
        if job_id in batch_locations:
            present.append("dated_batches")
        if job_id in ledger_ids:
            present.append("application_history")
        # Most discovered roles never enter the application ledger. Compare
        # registry and batch coverage for all jobs, and require registry
        # presence only for IDs that actually have application history.
        missing = set()
        if job_id in registry_ids and job_id not in batch_locations:
            missing.add("dated_batches")
        if job_id in batch_locations and job_id not in registry_ids:
            missing.add("registry")
        if job_id in ledger_ids and job_id not in registry_ids:
            missing.add("registry")
        if missing:
            missing = sorted(missing)
            issues.append({
                "job_id": job_id,
                "canonical_key": registry_ids.get(job_id),
                "present_in": present,
                "missing_from": missing,
                "batch_files": batch_locations.get(job_id, []),
                "proposed_action": "Review source evidence and application history; no automatic repair is safe.",
            })
    return {
        "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "counts": {"registry": len(registry_ids), "application_history": len(ledger_ids), "dated_batch_job_ids": len(batch_locations)},
        "issue_count": len(issues),
        "issues": issues,
        "read_only": True,
    }
