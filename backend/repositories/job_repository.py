"""Read/write access to the pipeline's file-backed job records and checkpoints."""

from pathlib import Path
from typing import Any

from pipeline.schemas.sponsor_evidence import with_implicit_sponsor


class RepositoryStateError(RuntimeError):
    """An existing local state file could not be read without risking data loss."""

    def __init__(self, label: str) -> None:
        self.label = label
        super().__init__(label)


class JobRepository:
    """Repository adapter around the pipeline's canonical JSON storage helpers."""

    def __init__(self, pipeline_root: Path, pipeline_api: Any) -> None:
        self.pipeline_root = pipeline_root
        self.pipeline_api = pipeline_api
        self.jobs_dir = pipeline_root / "jobs"
        self.registry_path = pipeline_root / "jobs" / "registry" / "jobs.json"
        self.checkpoints_path = pipeline_root / "applications" / "application_checkpoints.json"

    def latest_records(self, country: str = "UK", date: str | None = None) -> list[dict[str, Any]]:
        """Load the most relevant dated batch, falling back to the canonical registry."""
        return [with_implicit_sponsor(record) for record in self._stored_records(country, date)]

    def _stored_records(self, country: str, date: str | None) -> list[dict[str, Any]]:
        if country.upper() == "ALL":
            registry = self.registry()
            return list(registry.get("records", {}).values())

        country_slug = country.lower()
        if date:
            specific_files = [
                self.jobs_dir / f"{country_slug}_jobs_{date}_revalidated.json",
                self.jobs_dir / f"{country_slug}_jobs_{date}.json",
            ]
            for path in specific_files:
                if path.exists():
                    try:
                        records = self.pipeline_api.read_json(path)
                        if isinstance(records, list) and records:
                            return records
                    except Exception:
                        pass

            if "_run" not in date:
                run_candidates = sorted(
                    self.jobs_dir.glob(f"{country_slug}_jobs_{date}_run*.json"),
                    reverse=True,
                )
                for path in run_candidates:
                    try:
                        records = self.pipeline_api.read_json(path)
                        if isinstance(records, list) and records:
                            return records
                    except Exception:
                        pass

        candidates = sorted(self.jobs_dir.glob(f"{country_slug}_jobs_*.json"), reverse=True)
        if candidates:
            for path in candidates:
                try:
                    records = self.pipeline_api.read_json(path)
                    if isinstance(records, list) and records and any(
                        record.get("application_eligible")
                        or (record.get("eligibility") or {}).get("remote_from_india") == "ELIGIBLE"
                        for record in records
                    ):
                        return records
                except Exception:
                    continue

            registry = self.registry()
            registry_records = self.pipeline_api.registry_records(registry, country)
            if any(
                record.get("application_eligible")
                or (record.get("eligibility") or {}).get("remote_from_india") == "ELIGIBLE"
                for record in registry_records
            ):
                return registry_records

            for path in candidates:
                try:
                    records = self.pipeline_api.read_json(path)
                    if isinstance(records, list) and records:
                        return records
                except Exception:
                    continue

        registry = self.registry()
        return self.pipeline_api.registry_records(registry, country)

    def registry(self) -> dict[str, Any]:
        """Read the canonical registry and reject an invalid existing file."""
        try:
            registry = self.pipeline_api.load_registry(self.registry_path)
        except Exception as exc:
            if self.registry_path.exists():
                raise RepositoryStateError("job registry") from exc
            raise
        if (
            not isinstance(registry, dict)
            or not isinstance(registry.get("records"), dict)
            or any(not isinstance(record, dict) for record in registry["records"].values())
        ):
            raise RepositoryStateError("job registry")
        return registry

    def checkpoints(self) -> dict[str, Any]:
        if self.checkpoints_path.exists():
            try:
                value = self.pipeline_api.read_json(self.checkpoints_path)
            except Exception as exc:
                raise RepositoryStateError("application history") from exc
            if not isinstance(value, dict) or not isinstance(value.get("applications", {}), dict):
                raise RepositoryStateError("application history")
            return value
        return {
            "version": "2.0.0",
            "updated_at": self.pipeline_api.iso_now(),
            "applications": {},
        }

    def save_checkpoints(self, value: dict[str, Any]) -> None:
        if not isinstance(value, dict) or not isinstance(value.get("applications", {}), dict):
            raise RepositoryStateError("application history")
        # Validate an existing file before any caller can overwrite it. This
        # protects against unreadable JSON and malformed top-level structures.
        if self.checkpoints_path.exists():
            self.checkpoints()
        self.pipeline_api.write_json(self.checkpoints_path, value)
