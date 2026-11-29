"""Durable local metadata and sequenced events for discovery runs."""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from job_pipeline import json_file_lock, read_json, write_json

logger = logging.getLogger(__name__)

_RUN_ID = re.compile(r"^[a-zA-Z0-9_-]{1,100}$")
ANALYSIS_METADATA_FIELDS = (
    "analysis_engine", "analysis_warning", "analysis_missing", "analysis_total",
    "analysis_failure_reasons", "analysis_review_count",
    "analysis_cli", "analysis_model", "browser_cli", "browser_model", "agent_cli", "model",
)
_METADATA_FIELDS = (
    "run_id", "skill", "engine", "country", "dry_run", "guidance_prompt", "role_audit_file",
    "status", "started_at", "completed_at", "progress_snapshot", "token_usage",
    "saved_jobs", "saved_count", "eligible_count", "batch_key", "exit_code", "owner_pid", "worker_pid",
    "stage_outcomes", "failed_stages", "source_coverage", "summary", "run_metrics",
    *ANALYSIS_METADATA_FIELDS,
)


def analysis_metadata(run: dict[str, Any]) -> dict[str, Any]:
    return {key: run[key] for key in ANALYSIS_METADATA_FIELDS if key in run}


class DiscoveryRunStateStore:
    def __init__(self, pipeline_root: Path) -> None:
        self.root = pipeline_root / "searches" / "history"

    def _paths(self, run_id: str) -> tuple[Path, Path]:
        if not _RUN_ID.fullmatch(run_id):
            raise ValueError("Invalid discovery run ID")
        return self.root / f"{run_id}.json", self.root / f"{run_id}.jsonl"

    def save(self, run: dict[str, Any]) -> None:
        metadata_path, _ = self._paths(str(run.get("run_id") or ""))
        metadata = {key: run[key] for key in _METADATA_FIELDS if key in run}
        with json_file_lock(metadata_path):
            write_json(metadata_path, metadata)

    def initialize_events(self, run_id: str, events: list[dict[str, Any]]) -> None:
        _, events_path = self._paths(run_id)
        with json_file_lock(events_path):
            events_path.parent.mkdir(parents=True, exist_ok=True)
            with events_path.open("w", encoding="utf-8", newline="\n") as handle:
                for event in events:
                    handle.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
                handle.flush()
                os.fsync(handle.fileno())

    def append_event(self, run_id: str, event: dict[str, Any]) -> None:
        _, events_path = self._paths(run_id)
        with json_file_lock(events_path):
            events_path.parent.mkdir(parents=True, exist_ok=True)
            with events_path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
                handle.flush()
                os.fsync(handle.fileno())

    def load_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.root.exists():
            return []
        runs: list[dict[str, Any]] = []
        for metadata_path in self.root.glob("*.json"):
            run_id = metadata_path.stem
            try:
                metadata = read_json(metadata_path)
                if not isinstance(metadata, dict) or metadata.get("run_id") != run_id:
                    raise ValueError("Run metadata identity mismatch")
                _, events_path = self._paths(run_id)
                lines: list[dict[str, Any]] = []
                if events_path.exists():
                    with events_path.open(encoding="utf-8") as handle:
                        raw_lines = handle.readlines()
                    for index, raw_line in enumerate(raw_lines):
                        try:
                            event = json.loads(raw_line)
                        except json.JSONDecodeError:
                            if index == len(raw_lines) - 1:
                                logger.warning("Ignoring torn final event for discovery run %s", run_id)
                                break
                            raise
                        if isinstance(event, dict):
                            lines.append(event)
                metadata["lines"] = lines
                metadata["events"] = lines
                metadata["worker_pid"] = metadata.get("worker_pid")
                runs.append(metadata)
            except Exception:
                logger.exception("Could not restore discovery run state from %s", metadata_path.name)
        runs.sort(key=lambda run: str(run.get("started_at") or ""), reverse=True)
        return runs[:max(1, limit)]
