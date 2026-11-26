"""Copy an old runtime layout into the new layout with verified backups.

No source files are deleted. Existing destination files are never overwritten.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import uuid

MAPPINGS = (
    ("state/transactions", ".internal/transactions"),
    ("state/discovery_runs", "searches/history"),
    ("state/jev_cache.json", "searches/cache/jev_cache.json"),
    ("state/source_health_events.json", "searches/source_health_events.json"),
    ("state/saved_search_presets.json", "searches/saved_search_presets.json"),
    ("state/search_review_cursors.json", "searches/search_review_cursors.json"),
    ("state/explicit_preference_feedback.json", "searches/preference_feedback.json"),
    ("state/backups", "backups/previous-state"),
    ("data/autofill_browser_profiles", "browser-profiles/autofill"),
    ("data/gemini_browser_profile", "browser-profiles/gemini"),
    ("data/browser_profile", "browser-profiles/browser"),
    ("data/registry", "jobs/registry"),
    ("data/jobs", "jobs"),
    ("data/runs", "searches/runs"),
    ("data/audits", "searches/audits"),
    ("data/evidence", "jobs/evidence"),
    ("state", "applications"),
    ("resume", "resumes"),
    ("data", ".internal/previous-data"),
)


def mapped_relative(value: str) -> str:
    normalized = value.replace("\\", "/")
    for old, new in MAPPINGS:
        if normalized == old or normalized.startswith(old + "/"):
            return new + normalized[len(old):]
    return normalized


def digest(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def _rewrite(value, source: Path, destination: Path):
    if isinstance(value, dict):
        result = {key: _rewrite(item, source, destination) for key, item in value.items()}
        resume = value.get("resume_path")
        if isinstance(resume, str) and resume.strip():
            filename = Path(resume.replace("\\", "/")).name
            if (source / "resume" / filename).is_file():
                result["resume_path"] = str(destination / "resumes" / filename)
        return result
    if isinstance(value, list):
        return [_rewrite(item, source, destination) for item in value]
    if not isinstance(value, str):
        return value
    normalized = value.replace("\\", "/")
    prefix = source.as_posix().rstrip("/") + "/"
    if normalized.casefold().startswith(prefix.casefold()):
        return str(destination / mapped_relative(normalized[len(prefix):]))
    # Copied workspaces may still refer to the original machine's pipeline.
    # Remap only an absolute reference whose relative file actually exists here.
    pivot = normalized.casefold().find("/pipeline/")
    if pivot >= 0 and Path(normalized).is_absolute():
        suffix = normalized[pivot + len("/pipeline/"):]
        if (source / suffix).exists():
            return str(destination / mapped_relative(suffix))
    relative = normalized.removeprefix("pipeline/")
    converted = mapped_relative(relative)
    if "/" in relative and relative != converted and not Path(relative).is_absolute():
        return converted
    return value


def migrate_workspace(source: Path, destination: Path) -> dict:
    source = source.absolute()
    destination = destination.absolute()
    if source.resolve() != source or destination.resolve() != destination:
        raise ValueError("Migration roots must not be filesystem links.")
    nested_old_layout = source.parent == destination and source.name == "pipeline"
    if not source.is_dir() or source == destination or destination.is_relative_to(source) or (source.is_relative_to(destination) and not nested_old_layout):
        raise ValueError("Migration requires separate source and destination data directories.")
    if not (source / "config/candidate_profile.json").is_file():
        raise ValueError("Source is not a candidate workspace.")
    if list((source / "state/transactions").glob("*.json")):
        raise ValueError("Recover pending transactions with the old app before migration.")
    candidates = []
    for name in ("config", "data", "state", "resume", "reports"):
        directory = source / name
        if not directory.exists():
            continue
        for path in [directory, *directory.rglob("*")]:
            if path.is_symlink() or path.is_junction():
                raise ValueError("Migration refuses linked files or directories.")
            if path.is_file():
                relative = path.relative_to(source).as_posix()
                target = destination / mapped_relative(relative)
                if target.exists():
                    raise FileExistsError(f"Destination already contains {target.relative_to(destination)}; refusing to overwrite it.")
                candidates.append((path, relative, target))
    if destination.exists() and any(p.is_symlink() or p.is_junction() for p in [destination, *destination.rglob("*")]):
        raise ValueError("Migration destination contains filesystem links.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    backup = destination / "backups" / ("migration-" + stamp)
    backup.mkdir(parents=True)
    progress = destination / ".internal/migration-in-progress.json"
    progress.parent.mkdir(parents=True, exist_ok=True)
    with progress.open("x", encoding="utf-8") as stream:
        json.dump({"source": str(source), "backup": str(backup)}, stream)
    manifest = {"format": "job-search-layout-migration-v1", "source": str(source), "files": [], "complete": False}
    for original, relative, target in candidates:
        saved = backup / "source" / relative
        saved.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, saved)
        checksum = digest(saved)
        if checksum != digest(original):
            raise RuntimeError("A source file changed during backup. Stop the app and retry into an empty destination.")
        manifest["files"].append({"source": relative, "destination": target.relative_to(destination).as_posix(), "sha256": checksum})
    manifest_path = backup / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    for entry in manifest["files"]:
        saved = backup / "source" / entry["source"]
        target = destination / entry["destination"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise FileExistsError("Destination changed during migration; refusing to overwrite it.")
        shutil.copy2(saved, target)
        if target.suffix == ".json" and entry["destination"].split("/")[0] in {"config", "jobs", "applications", "searches"}:
            try:
                value = json.loads(saved.read_text(encoding="utf-8-sig"))
            except (UnicodeError, ValueError):
                pass  # Preserve corrupt/foreign files exactly; normal services fail closed on corrupt state.
            else:
                rewritten = _rewrite(value, source, destination)
                if rewritten != value:
                    target.write_text(json.dumps(rewritten, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        entry["destination_sha256"] = digest(target)
    marker = source.parent / "fictional-demo.json"
    if marker.is_file() and json.loads(marker.read_text(encoding="utf-8")) == {"fictional": True, "version": 1}:
        shutil.copy2(marker, destination / "fictional-demo.json")
    manifest["complete"] = True
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    progress.unlink()
    return {"files": len(candidates), "backup": str(backup), "destination": str(destination)}
