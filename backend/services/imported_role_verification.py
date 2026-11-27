"""Explicit, review-before-save verification for manually imported exact postings."""

from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from backend.repositories.job_repository import JobRepository, RepositoryStateError


class ImportedRoleVerificationError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class ImportedRoleVerificationService:
    """Preview a current audit, then save only the server-held reviewed proposal."""

    PREVIEW_TTL_SECONDS = 600

    def __init__(
        self,
        repository: JobRepository,
        pipeline_api: Any,
        metadata_fetcher: Callable[[dict[str, Any]], dict[str, Any]],
        audit_builder: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]],
    ) -> None:
        self.repository = repository
        self.pipeline_api = pipeline_api
        self.metadata_fetcher = metadata_fetcher
        self.audit_builder = audit_builder
        self._lock = threading.RLock()
        self._previews: dict[str, dict[str, Any]] = {}

    def preview(self, job_id: str) -> dict[str, Any]:
        try:
            record = next((row for row in self.repository.registry().get("records", {}).values()
                           if isinstance(row, dict) and row.get("job_id") == job_id), None)
        except RepositoryStateError as exc:
            raise ImportedRoleVerificationError(503, f"The local {exc.label} file is invalid or unreadable.") from exc
        if not record:
            raise ImportedRoleVerificationError(404, "The role could not be found in the canonical registry.")
        if str(record.get("country_code") or "").upper() != "UK":
            raise ImportedRoleVerificationError(422, "On-demand verification currently supports UK relocation roles only.")
        url = str(record.get("exact_apply_url") or "")
        if not url or not self.pipeline_api.ats_url_identity(url):
            raise ImportedRoleVerificationError(422, "Verification currently requires an exact Greenhouse, Lever, Ashby, or SmartRecruiters requisition URL.")
        metadata = self.metadata_fetcher(record)
        if not isinstance(metadata, dict):
            raise ImportedRoleVerificationError(503, "The posting reader returned no verification result.")
        if metadata.get("error"):
            error = str(metadata["error"])
            outcome = "CLOSED" if error in {"HTTP_404", "HTTP_410", "CLOSED_TEXT"} else "CHECK_FAILED"
            raise ImportedRoleVerificationError(422, f"{outcome}: the exact posting could not be verified ({error}). No role data was changed.")
        if not metadata.get("title") or not metadata.get("description"):
            raise ImportedRoleVerificationError(422, "PARTIAL: the live requisition did not provide a title and full description. No role data was changed.")

        try:
            proposal = self.audit_builder(dict(record), metadata)
        except Exception as exc:
            raise ImportedRoleVerificationError(503, f"The eligibility audit could not complete ({type(exc).__name__}). No role data was changed.") from exc
        if not isinstance(proposal, dict) or not isinstance(proposal.get("record"), dict):
            raise ImportedRoleVerificationError(503, "The eligibility audit returned an invalid result. No role data was changed.")
        proposed_record = proposal["record"]
        audit = proposed_record.get("audit") or {}
        if audit.get("result") in {"CHECK_FAILED", "REACHABLE"}:
            raise ImportedRoleVerificationError(422, f"Verification could not establish eligibility. {audit.get('detail', '')}")
        if proposed_record.get("application_eligible") and proposed_record.get("link_quality") != "EXACT_REQUISITION":
            raise ImportedRoleVerificationError(503, "The audit tried to promote a non-exact posting. No role data was changed.")
        token = uuid.uuid4().hex
        now = time.monotonic()
        snapshot = {key: record.get(key) for key in ("company", "title", "exact_apply_url", "last_checked_at")}
        with self._lock:
            self._prune(now)
            self._previews[token] = {
                "job_id": job_id, "snapshot": snapshot, "proposal": proposed_record, "created": now,
            }
        return {
            "preview_token": token,
            "outcome": "ELIGIBLE" if proposed_record.get("application_eligible") else "BLOCKED",
            "checked_at": (proposed_record.get("audit") or {}).get("checked_at"),
            "application_eligible": bool(proposed_record.get("application_eligible")),
            "title": proposed_record.get("title"),
            "company": proposed_record.get("company"),
            "posting_status": proposed_record.get("posting_status"),
            "sponsorship_status": (proposed_record.get("sponsorship") or {}).get("status", "UNKNOWN"),
            "eligibility": proposed_record.get("eligibility") or {},
            "hard_disqualifiers": proposed_record.get("hard_disqualifiers") or [],
            "unresolved_questions": (proposed_record.get("sponsorship") or {}).get("unresolved_questions", []),
            "evidence": (proposed_record.get("sponsorship") or {}).get("evidence", []),
            "fit_score": (proposed_record.get("fit") or {}).get("score"),
        }

    def save(self, job_id: str, preview_token: str) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            preview = self._previews.get(preview_token)
            if not preview or preview.get("job_id") != job_id:
                raise ImportedRoleVerificationError(409, "This verification preview expired or is no longer available. Run Verify role again.")
        registry_path = self.repository.registry_path
        country_slug = "uk"
        batch_paths: list[Path] = []
        for path in self.repository.jobs_dir.glob(f"{country_slug}_jobs_*.json"):
            try:
                rows = self.pipeline_api.read_json(path)
            except Exception as exc:
                raise ImportedRoleVerificationError(503, f"A UK dated batch could not be read safely ({path.name}).") from exc
            if isinstance(rows, list) and any(isinstance(row, dict) and row.get("job_id") == job_id for row in rows):
                batch_paths.append(path)
        paths = [registry_path, *batch_paths]
        defaults = {
            registry_path: {"version": "2.0.0", "updated_at": None, "records": {}},
            **{path: [] for path in batch_paths},
        }
        saved: dict[str, Any] = {}

        def mutate(state: dict[Path, Any]) -> dict[Path, Any]:
            registry = state[registry_path]
            if not isinstance(registry, dict) or not isinstance(registry.get("records"), dict):
                raise RepositoryStateError("job registry")
            entry = next((row for row in registry["records"].values()
                          if isinstance(row, dict) and row.get("job_id") == job_id), None)
            if not entry:
                raise ImportedRoleVerificationError(404, "The role was removed before verification could be saved.")
            current = {key: entry.get(key) for key in preview["snapshot"]}
            if current != preview["snapshot"]:
                raise ImportedRoleVerificationError(409, "The role changed after this preview. Run Verify role again before saving.")
            proposed = preview["proposal"]
            fields = (
                "company", "legal_employer_name", "requisition_id", "title", "job_family", "location",
                "level", "exact_apply_url", "link_quality", "posting_status", "last_checked_at", "audit",
                "eligibility", "sponsorship", "hard_disqualifiers", "fit", "application_eligible",
                "description_text", "work_mode", "salary", "decision_history", "source",
            )
            update = {field: proposed[field] for field in fields if field in proposed}
            entry.update(update)
            registry["updated_at"] = self.pipeline_api.iso_now()
            updates: dict[Path, Any] = {registry_path: registry}
            for path in batch_paths:
                rows = state[path]
                if not isinstance(rows, list):
                    raise RepositoryStateError(f"dated batch {path.name}")
                changed = False
                output = []
                for row in rows:
                    if isinstance(row, dict) and row.get("job_id") == job_id:
                        row.update(update)
                        changed = True
                    output.append(row)
                if changed:
                    updates[path] = output
            saved["job"] = dict(entry)
            return updates

        try:
            self.pipeline_api.transact_json_files(self.repository.pipeline_root, paths, defaults, mutate)
        except ImportedRoleVerificationError:
            raise
        except RepositoryStateError as exc:
            raise ImportedRoleVerificationError(503, f"The local {exc.label} file is invalid or unreadable.") from exc
        except Exception as exc:
            raise ImportedRoleVerificationError(503, "Verification could not be saved safely. The transaction can be recovered on restart or retry.") from exc
        with self._lock:
            self._previews.pop(preview_token, None)
        return {"job": saved["job"], "application_eligible": bool(saved["job"].get("application_eligible"))}

    def _prune(self, now: float) -> None:
        expired = [token for token, item in self._previews.items()
                   if now - item["created"] > self.PREVIEW_TTL_SECONDS]
        for token in expired:
            self._previews.pop(token, None)
