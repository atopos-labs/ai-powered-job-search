"""Local pairing and resumable Chrome-extension preparation operations."""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable
from urllib.parse import urlsplit, urlunsplit

from backend.services.application_autofill import ApplicationAutofillError
from backend.services.manual_job_import import ManualJobImportError

LOGGER = logging.getLogger(__name__)
CODE_LIFETIME = dt.timedelta(minutes=5)
CONNECTION_REQUEST_SECONDS = 300
MAX_PENDING_CONNECTIONS = 32
OPERATION_RETENTION = dt.timedelta(days=7)
ACTIVE_OPERATION_STATES = {"ACCEPTED", "RESOLVING", "IMPORTING", "STARTING"}
CURRENT_TAB_ENGINES = ("gemini", "opencode")
PREVIOUS_PREPARATION_FIELDS = {
    "browser_mode",
    "chrome_profile_key",
    "chrome_tab_id",
    "chrome_window_id",
    "chrome_profile_dir_name",
    "page_title",
}


@dataclass(frozen=True)
class PendingExtensionConnection:
    app_origin: str
    token_hash: str
    expires_at: float


class ChromeExtensionService:
    """Own extension credentials and metadata-only operation state.

    Job-page text is passed directly to the importer and is never written to
    this service's state files. Accepted operation work remains in memory; a
    backend restart marks unfinished work interrupted instead of replaying a
    launch whose acknowledgement may have been lost.
    """

    def __init__(
        self,
        pipeline_root: Path,
        pipeline_api: Any,
        extension_id: str,
        manual_import: Any,
        autofill: Any,
        job_lookup: Callable[[str], dict[str, Any]],
        launch_application: Callable[..., Any],
    ) -> None:
        self.pipeline_root = Path(pipeline_root)
        self.pipeline_api = pipeline_api
        self.extension_id = extension_id
        self.manual_import = manual_import
        self.autofill = autofill
        self.job_lookup = job_lookup
        self.launch_application = launch_application
        self.pairings_path = self.pipeline_root / "applications" / "chrome_extension_pairings.json"
        self.operations_path = self.pipeline_root / "applications" / "chrome_extension_operations.json"
        self._lock = threading.RLock()
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._pair_attempts: dict[str, tuple[float, int]] = {}
        self._pending_connections: dict[str, PendingExtensionConnection] = {}

    @staticmethod
    def _now() -> dt.datetime:
        return dt.datetime.now(dt.timezone.utc)

    @classmethod
    def _stamp(cls) -> str:
        return cls._now().isoformat()

    @staticmethod
    def _mutate_json(root: Path, api: Any, path: Path, default: dict[str, Any], callback: Callable[[dict[str, Any]], Any]) -> Any:
        result: dict[str, Any] = {}

        def mutate(state: dict[Path, Any]) -> dict[Path, Any]:
            value = state[path]
            if not isinstance(value, dict):
                raise ValueError(f"Invalid extension state in {path.name}")
            result["value"] = callback(value)
            value["updated_at"] = ChromeExtensionService._stamp()
            return {path: value}

        api.transact_json_files(root, [path], {path: default}, mutate)
        return result.get("value")

    def create_pairing_code(self, app_origin: str) -> dict[str, Any]:
        code = f"{secrets.randbelow(100_000_000):08d}"
        code_hash = hashlib.sha256(code.encode("ascii")).hexdigest()
        pairing_code_id = uuid.uuid4().hex
        now = self._now()
        expires_at = (now + CODE_LIFETIME).isoformat()

        def change(value: dict[str, Any]) -> None:
            codes = value.setdefault("codes", {})
            codes.clear()
            codes[pairing_code_id] = {
                "code_hash": code_hash,
                "app_origin": app_origin,
                "created_at": now.isoformat(),
                "expires_at": expires_at,
                "attempts": 0,
            }

        with self._lock:
            self._mutate_json(self.pipeline_root, self.pipeline_api, self.pairings_path, {"version": 1, "codes": {}, "pairings": {}}, change)
        return {"code": code, "expires_at": expires_at}

    def exchange_pairing_code(self, code: str, attempt_key: str = "local") -> dict[str, Any]:
        now_monotonic = time.monotonic()
        with self._lock:
            started, attempts = self._pair_attempts.get(attempt_key, (now_monotonic, 0))
            if now_monotonic - started > 300:
                started, attempts = now_monotonic, 0
            if attempts >= 10:
                raise ValueError("Too many pairing attempts. Generate a new code and wait five minutes.")
            self._pair_attempts[attempt_key] = (started, attempts + 1)
        supplied_hash = hashlib.sha256(code.encode("ascii", errors="ignore")).hexdigest()
        token = secrets.token_urlsafe(32)
        pairing_id = uuid.uuid4().hex
        now = self._now()
        result: dict[str, Any] = {}

        def change(value: dict[str, Any]) -> None:
            codes = value.setdefault("codes", {})
            matched_id = None
            matched = None
            for candidate_id, candidate in codes.items():
                if isinstance(candidate, dict) and hmac.compare_digest(str(candidate.get("code_hash") or ""), supplied_hash):
                    matched_id, matched = candidate_id, candidate
                    break
            if not matched:
                return
            try:
                expired = dt.datetime.fromisoformat(str(matched.get("expires_at"))) <= now
            except (TypeError, ValueError):
                expired = True
            matched["attempts"] = int(matched.get("attempts") or 0) + 1
            if expired or matched["attempts"] > 5:
                codes.pop(matched_id, None)
                return
            self._record_pairing(value, pairing_id, hashlib.sha256(token.encode("ascii")).hexdigest(), str(matched.get("app_origin") or ""))
            codes.pop(matched_id, None)
            result.update(pairing_id=pairing_id, token=token, app_origin=matched.get("app_origin"))

        with self._lock:
            self._mutate_json(self.pipeline_root, self.pipeline_api, self.pairings_path, {"version": 1, "codes": {}, "pairings": {}}, change)
        if not result:
            raise ValueError("Pairing code is invalid, expired, or already used.")
        return result

    def _record_pairing(self, value: dict[str, Any], pairing_id: str, token_hash: str, app_origin: str) -> None:
        stamp = self._stamp()
        value.setdefault("pairings", {})[pairing_id] = {
            "token_hash": token_hash,
            "app_origin": app_origin,
            "created_at": stamp,
            "last_used_at": stamp,
            "revoked_at": None,
        }

    def _get_pending_connection(self, request_id: str) -> PendingExtensionConnection | None:
        pending = self._pending_connections.get(request_id)
        if pending and pending.expires_at <= time.monotonic():
            del self._pending_connections[request_id]
            return None
        return pending

    def request_connection(self, app_origin: str) -> dict[str, str]:
        token = secrets.token_urlsafe(32)
        request_id = uuid.uuid4().hex
        now = time.monotonic()
        with self._lock:
            self._pending_connections = {
                key: pending for key, pending in self._pending_connections.items() if pending.expires_at > now
            }
            if len(self._pending_connections) >= MAX_PENDING_CONNECTIONS:
                raise ValueError("Too many pending connections. Wait a few minutes and try again.")
            self._pending_connections[request_id] = PendingExtensionConnection(
                app_origin, hashlib.sha256(token.encode("ascii")).hexdigest(), now + CONNECTION_REQUEST_SECONDS,
            )
        return {"request_id": request_id, "token": token, "approval_origin": app_origin}

    def has_pending_connection(self, request_id: str, app_origin: str) -> bool:
        with self._lock:
            pending = self._get_pending_connection(request_id)
            return pending is not None and pending.app_origin == app_origin

    def decide_connection(self, request_id: str, app_origin: str, allow: bool) -> bool:
        with self._lock:
            pending = self._get_pending_connection(request_id)
            if not pending or pending.app_origin != app_origin:
                return False
            if allow:
                self._mutate_json(
                    self.pipeline_root, self.pipeline_api, self.pairings_path, {"version": 1, "codes": {}, "pairings": {}},
                    lambda value: self._record_pairing(value, request_id, pending.token_hash, app_origin),
                )
            del self._pending_connections[request_id]
            return True

    def connection_status(self, request_id: str, token: str) -> dict[str, str]:
        with self._lock:
            pending = self._get_pending_connection(request_id)
            if pending and hmac.compare_digest(
                pending.token_hash, hashlib.sha256(token.encode("ascii")).hexdigest(),
            ):
                return {"status": "pending"}
            pairing = self.authenticate(token)
            if pairing and pairing["pairing_id"] == request_id:
                return {"status": "approved", "app_origin": pairing["app_origin"]}
            return {"status": "ended"}

    def authenticate(self, token: str) -> dict[str, Any] | None:
        if not token or len(token) > 160:
            return None
        try:
            from job_pipeline import json_file_lock
            with json_file_lock(self.pairings_path):
                value = self.pipeline_api.read_json(self.pairings_path)
        except FileNotFoundError:
            return None
        except Exception:
            LOGGER.exception("Could not read Chrome extension pairing state")
            return None
        pairings = value.get("pairings") if isinstance(value, dict) else None
        if not isinstance(pairings, dict):
            return None
        token_hash = hashlib.sha256(token.encode("ascii", errors="ignore")).hexdigest()
        for pairing_id, pairing in pairings.items():
            if not isinstance(pairing, dict) or pairing.get("revoked_at"):
                continue
            if hmac.compare_digest(str(pairing.get("token_hash") or ""), token_hash):
                return {"pairing_id": pairing_id, "app_origin": str(pairing.get("app_origin") or "")}
        return None

    def list_pairings(self) -> list[dict[str, Any]]:
        try:
            value = self.pipeline_api.read_json(self.pairings_path)
        except FileNotFoundError:
            return []
        pairings = value.get("pairings", {}) if isinstance(value, dict) else {}
        if not isinstance(pairings, dict):
            return []
        return [
            {"id": pairing_id, "created_at": item.get("created_at"), "last_used_at": item.get("last_used_at")}
            for pairing_id, item in pairings.items()
            if isinstance(item, dict) and not item.get("revoked_at")
        ]

    def revoke_pairing(self, pairing_id: str) -> bool:
        changed = False

        def change(value: dict[str, Any]) -> None:
            nonlocal changed
            item = value.setdefault("pairings", {}).get(pairing_id)
            if isinstance(item, dict) and not item.get("revoked_at"):
                item["revoked_at"] = self._stamp()
                changed = True

        with self._lock:
            self._mutate_json(self.pipeline_root, self.pipeline_api, self.pairings_path, {"version": 1, "codes": {}, "pairings": {}}, change)
        return changed

    def context(self, pairing: dict[str, Any]) -> dict[str, Any]:
        settings = self.autofill._load_settings()
        resume_path = self.autofill._resume_path()
        resume_ref = self.autofill._file_sha256(resume_path) if resume_path else None
        default_engine = str(settings.get("default_autofill_engine") or "gemini").lower()
        if default_engine not in {"gemini", "codex", "opencode"}:
            default_engine = "gemini"
        return {
            "default_country": str(settings.get("default_country") or "UK").upper(),
            "default_engine": default_engine,
            "engines": ["gemini", "codex", "opencode"],
            "browser_modes": ["managed", "current_tab"],
            "browser_mode_engines": {"managed": ["gemini", "codex", "opencode"], "current_tab": list(CURRENT_TAB_ENGINES)},
            "companion_extension_required": False,
            "browser_backend": "chrome_devtools",
            "current_tab_setup": "In Chrome 144+, enable remote debugging at chrome://inspect/#remote-debugging and approve the agent connection.",
            "resume_available": bool(resume_path),
            "resume_filename": resume_path.name if resume_path else None,
            "resume_confirmation_ref": resume_ref,
            "pipeline_origin": pairing.get("app_origin"),
        }

    def preview(self, request: Any) -> dict[str, Any]:
        country = request.country_code.strip().upper()
        preview = self.manual_import.preview_link(country, request.url)
        if request.captured_text and not preview.get("description"):
            captured = self.manual_import.preview_captured_text(country, request.captured_text, request.url)
            for key in ("company", "title", "description", "location", "requisition_id"):
                if not preview.get(key) and captured.get(key):
                    preview[key] = captured[key]
            preview["capture_method"] = "visible_text"
            preview["captured_provenance"] = captured.get("provenance", {})
        if request.page_title and not preview.get("title"):
            preview["title"] = request.page_title.strip()
        preview["review_required"] = bool(
            preview.get("company_inferred")
            or preview.get("extraction_status") != "complete"
            or not preview.get("company")
            or not preview.get("title")
            or not preview.get("description")
        )
        return preview

    def applied_target(self, country: str, url: str) -> tuple[str, dict[str, Any] | None]:
        """Resolve a posting or an exact Greenhouse confirmation to one saved role."""
        country = country.strip().upper()
        if country not in self.manual_import.COUNTRIES:
            raise ManualJobImportError(400, "Choose one supported job country.")
        try:
            self.manual_import._validate_url(url, "url")
        except ValueError as exc:
            raise ManualJobImportError(400, str(exc)) from exc
        parts = urlsplit(url)
        path = parts.path.rstrip("/")
        query = parts.query
        if parts.hostname in {"job-boards.greenhouse.io", "boards.greenhouse.io"}:
            match = re.fullmatch(r"/([^/]+)/jobs/(\d+)/confirmation", path)
            if match:
                path = f"/{match[1]}/jobs/{match[2]}"
                query = ""
        posting_url = urlunsplit((parts.scheme, parts.netloc, path, query, ""))
        try:
            records = self.manual_import.repository.registry()["records"].values()
        except Exception as exc:
            raise ManualJobImportError(503, "Could not safely read saved jobs. No application was changed.") from exc
        identity = self.pipeline_api.ats_url_identity(posting_url)
        key = self.pipeline_api.canonical_key(country, None, None, posting_url)
        matches = {}
        for record in records:
            saved_url = str(record.get("exact_apply_url") or "")
            same_ats = identity and self.pipeline_api.ats_url_identity(saved_url) == identity
            same_url = str(record.get("country_code", "")).upper() == country and saved_url and self.pipeline_api.canonical_key(country, None, None, saved_url) == key
            if same_ats or same_url:
                matches[record["job_id"]] = record
        if len(matches) > 1:
            raise ManualJobImportError(409, "Multiple saved jobs match this page. Select the correct job in My Jobs.")
        if not matches and re.search(r"/(confirmation|success|thank[-_]?you)$", path, re.I):
            raise ManualJobImportError(400, "This confirmation page does not identify a saved job. Open the original job posting and choose Mark as applied.")
        return posting_url, next(iter(matches.values()), None)

    def applied_preview(self, request: Any) -> dict[str, Any]:
        url, record = self.applied_target(request.country_code, request.url)
        if record:
            return {
                "job_id": record["job_id"], "company": record.get("company"),
                "title": record.get("title"), "location": record.get("location"),
                "country_code": record.get("country_code"), "apply_url": record.get("exact_apply_url"),
            }
        preview = self.manual_import.preview_link(request.country_code, url)
        preview["review_required"] = True
        return preview

    @staticmethod
    def _payload_fingerprint(payload: dict[str, Any]) -> str:
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def accept_operation(self, pairing_id: str, request: Any) -> tuple[dict[str, Any], bool]:
        payload = request.model_dump(mode="json")
        if not request.metadata_reviewed:
            raise ValueError("Review the extracted company, title, and description before starting preparation.")
        for field in ("company", "title", "description"):
            if not str(payload.get(field) or "").strip():
                raise ValueError(f"{field.title()} is required before preparation can start.")
        try:
            request_id = str(uuid.UUID(payload["client_request_id"]))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("client_request_id must be a UUID.") from None
        payload["client_request_id"] = request_id
        payload["engine"] = self.autofill._resolve_engine(payload.get("engine"))[0]
        browser_target_key = None
        if payload.get("browser_mode") == "current_tab":
            if payload["engine"] not in CURRENT_TAB_ENGINES:
                raise ValueError("Choose AGY or OpenCode to fill the current Chrome tab.")
            if not payload.get("chrome_profile_key") or payload.get("chrome_tab_id") is None or payload.get("chrome_window_id") is None:
                raise ValueError("Current-tab mode needs an active Chrome tab. Close and reopen the extension popup on the job tab, then retry.")
            if payload.get("chrome_profile_dir_name"):
                raise ValueError("Chrome DevTools auto-connect uses Chrome's default running profile. Reload the extension to remove its old profile selector, then retry.")
            payload["chrome_profile_dir_name"] = None
            browser_target_key = hashlib.sha256(
                f"{payload['chrome_profile_key']}:{payload['chrome_window_id']}:{payload['chrome_tab_id']}".encode("utf-8")
            ).hexdigest()
        elif payload.get("chrome_profile_dir_name"):
            raise ValueError("A Chrome profile directory can only be set for current-tab mode.")
        fingerprint = self._payload_fingerprint(payload)
        now = self._now()
        operation_id = uuid.uuid4().hex
        created = False

        def change(value: dict[str, Any]) -> None:
            nonlocal operation_id, created
            operations = value.setdefault("operations", {})
            cutoff = now - OPERATION_RETENTION
            for old_id, old in list(operations.items()):
                if not isinstance(old, dict) or old.get("state") in ACTIVE_OPERATION_STATES | {"OUTCOME_UNKNOWN"}:
                    continue
                if old.get("state") == "LAUNCHED" and self.autofill.has_live_launch(str(old.get("job_id") or "")):
                    continue
                try:
                    if dt.datetime.fromisoformat(str(old.get("updated_at"))) < cutoff:
                        operations.pop(old_id, None)
                except (TypeError, ValueError):
                    operations.pop(old_id, None)
            for old_id, old in operations.items():
                if not isinstance(old, dict) or old.get("pairing_id") != pairing_id or old.get("client_request_id") != request_id:
                    continue
                old_fingerprint = str(old.get("payload_fingerprint") or "")
                legacy_fingerprint = self._payload_fingerprint({
                    key: value for key, value in payload.items() if key not in PREVIOUS_PREPARATION_FIELDS
                })
                fingerprint_matches = hmac.compare_digest(old_fingerprint, fingerprint)
                if old.get("browser_mode") is None:
                    fingerprint_matches = fingerprint_matches or hmac.compare_digest(old_fingerprint, legacy_fingerprint)
                if not fingerprint_matches:
                    raise ValueError("This request ID was already used for different preparation details.")
                operation_id = old_id
                return
            if browser_target_key:
                for old in operations.values():
                    if not isinstance(old, dict) or old.get("browser_target_key") != browser_target_key:
                        continue
                    state = old.get("state")
                    if state in {"ACCEPTED", "RESOLVING", "IMPORTING", "STARTING", "OUTCOME_UNKNOWN"}:
                        raise ValueError("This Chrome tab is already reserved by another preparation. Finish or resolve that session before starting another.")
                    if state == "LAUNCHED" and self.autofill.has_live_launch(str(old.get("job_id") or "")):
                        raise ValueError("This Chrome tab is owned by a running agent. Close its terminal before starting another.")
            operations[operation_id] = {
                "pairing_id": pairing_id,
                "client_request_id": request_id,
                "payload_fingerprint": fingerprint,
                "state": "ACCEPTED",
                "message": "Preparation request accepted.",
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
                "job_id": None,
                "preparation_session_id": None,
                "company": request.company.strip(),
                "title": request.title.strip(),
                "engine": payload["engine"],
                "browser_mode": payload["browser_mode"],
                "browser_target_key": browser_target_key,
                "error_code": None,
                "warnings": [],
            }
            created = True

        with self._lock:
            self._mutate_json(self.pipeline_root, self.pipeline_api, self.operations_path, {"version": 1, "operations": {}}, change)
        operation = self._read_operation(operation_id)
        if not operation:
            raise RuntimeError("Accepted operation could not be read back.")
        operation["operation_id"] = operation_id
        if created:
            task = asyncio.create_task(self._run_operation(operation_id, payload))
            self._tasks[operation_id] = task
            task.add_done_callback(lambda _task, key=operation_id: self._tasks.pop(key, None))
        return operation, created

    async def _run_operation(self, operation_id: str, payload: dict[str, Any]) -> None:
        try:
            self._update_operation(operation_id, state="RESOLVING", message="Checking the posting and saved role.")
            preview = await asyncio.to_thread(
                self.manual_import.preview_link,
                payload["country_code"].strip().upper(),
                payload["url"],
            )
            if not preview.get("apply_url"):
                raise ManualJobImportError(400, "The posting reader did not return a usable application URL.")
            if str(preview.get("apply_url")) != str(payload.get("reviewed_apply_url")):
                raise ApplicationAutofillError(409, "preview_changed", "The posting URL changed after review. Read the job details again before preparing it.")

            self._update_operation(operation_id, state="IMPORTING", message="Saving or reusing the role.")
            import_request = SimpleNamespace(
                country_code=payload["country_code"].strip().upper(),
                apply_url=str(payload["reviewed_apply_url"]),
                original_apply_url=payload["url"],
                company=payload["company"],
                title=payload["title"],
                description=payload["description"],
                location=payload.get("location"),
                requisition_id=payload.get("requisition_id"),
                metadata_source="chrome_extension_review",
                capture_method="browser_extension",
                already_applied=False,
                applied_at=None,
            )
            imported = await asyncio.to_thread(self.manual_import.import_link, import_request)
            job_id = str(imported.get("job_id") or "")
            if not job_id:
                raise RuntimeError("The role import completed without a job ID.")
            self._update_operation(
                operation_id,
                state="STARTING",
                message="Role saved. Starting the selected application agent.",
                job_id=job_id,
                duplicate=bool(imported.get("duplicate")),
                country_code=str(imported.get("country_code") or payload["country_code"]).upper(),
            )

            job = await asyncio.to_thread(self.job_lookup, job_id)
            if self._read_operation(operation_id).get("cancel_requested"):
                self._mark_cancelled(operation_id)
                return
            # accept_operation requires metadata_reviewed and rechecks its URL.
            # This permits drafting; it does not upgrade posting eligibility.
            job = {**job, "_preparation_reviewed": True}
            resume_path = self.autofill._resume_path()
            resume_ref = self.autofill._file_sha256(resume_path) if resume_path else None
            attach_resume = bool(payload.get("attach_resume_confirmed"))
            if attach_resume and (not resume_ref or not hmac.compare_digest(str(payload.get("resume_confirmation_ref") or ""), resume_ref)):
                raise ApplicationAutofillError(409, "resume_confirmation_stale", "The configured resume changed after confirmation. Reopen the extension and confirm the current resume before retrying.")

            result = await self.launch_application(
                job,
                str(payload["engine"]),
                attach_resume,
                browser_mode=str(payload["browser_mode"]),
                chrome_profile_dir_name=payload.get("chrome_profile_dir_name"),
                target_url=str(payload["url"]),
                target_page_title=str(payload.get("page_title") or ""),
            )
            cancellation = self._read_operation(operation_id).get("cancel_requested")
            self._update_operation(
                operation_id,
                state="LAUNCHED",
                launched_at=self._stamp(),
                cancel_requested=False,
                message=(
                    "Agent launched. Enable remote debugging at chrome://inspect/#remote-debugging in Chrome 144+ and approve the connection. Check the agent's terminal for tab verification and filling progress."
                    if payload.get("browser_mode") == "current_tab"
                    else "The interactive agent launched. Review its progress in the application window."
                ),
                preparation_session_id=result.preparation_session_id,
                terminal_pid=result.terminal_pid,
                tracker_updated=bool(result.tracker_updated),
                warnings=list(result.warnings or []),
            )
            if cancellation:
                try:
                    await asyncio.to_thread(self._cancel_launched, operation_id)
                except Exception as exc:
                    LOGGER.warning("Could not cancel an extension agent after launch (%s)", type(exc).__name__)
                    warning = exc.message if isinstance(exc, ApplicationAutofillError) else "Could not stop the agent. Try Back again."
                    self._update_operation(operation_id, warnings=[*(result.warnings or []), warning])
        except ManualJobImportError as exc:
            self._fail_operation(operation_id, "import_failed", exc.detail)
        except ApplicationAutofillError as exc:
            self._fail_operation(operation_id, exc.code, exc.message)
        except asyncio.CancelledError:
            operation = self._read_operation(operation_id)
            if operation and operation.get("state") in ACTIVE_OPERATION_STATES:
                self._update_operation(operation_id, **self._interrupted_operation(operation["state"]))
            raise
        except Exception as exc:
            LOGGER.exception("Chrome extension preparation failed (%s)", type(exc).__name__)
            self._fail_operation(operation_id, "launch_failed", "The role may have been saved, but preparation did not finish. Check Pipeline before retrying.")

    def _fail_operation(self, operation_id: str, error_code: str, message: str) -> None:
        state = "OUTCOME_UNKNOWN" if error_code == "autofill_job_outcome_unknown" else "FAILED"
        action = (
            "track" if error_code == "already_applied"
            else "review" if error_code in {"role_not_eligible", "invalid_posting", "preview_changed"}
            else "check" if error_code in {"autofill_job_outcome_unknown", "autofill_job_busy"}
            else "retry"
        )
        self._update_operation(
            operation_id,
            state=state,
            cancel_requested=False,
            message=message,
            error_code=error_code,
            available_action=action,
        )

    def _update_operation(self, operation_id: str, **changes: Any) -> None:
        now = self._stamp()

        def change(value: dict[str, Any]) -> None:
            operation = value.setdefault("operations", {}).get(operation_id)
            if not isinstance(operation, dict):
                return
            operation.update(changes)
            operation["updated_at"] = now

        with self._lock:
            self._mutate_json(self.pipeline_root, self.pipeline_api, self.operations_path, {"version": 1, "operations": {}}, change)

    def _read_operation(self, operation_id: str) -> dict[str, Any] | None:
        try:
            from job_pipeline import json_file_lock
            with json_file_lock(self.operations_path):
                value = self.pipeline_api.read_json(self.operations_path)
        except FileNotFoundError:
            return None
        operations = value.get("operations", {}) if isinstance(value, dict) else {}
        operation = operations.get(operation_id) if isinstance(operations, dict) else None
        return dict(operation) if isinstance(operation, dict) else None

    def operation_response(self, operation_id: str, pairing: dict[str, Any]) -> dict[str, Any] | None:
        operation = self._read_operation(operation_id)
        if not operation or operation.get("pairing_id") != pairing.get("pairing_id"):
            return None
        response = {
            "operation_id": operation_id,
            "client_request_id": operation.get("client_request_id"),
            "state": operation.get("state"),
            "message": operation.get("message"),
            "error_code": operation.get("error_code"),
            "available_action": operation.get("available_action"),
            "job_id": operation.get("job_id"),
            "preparation_session_id": operation.get("preparation_session_id"),
            "company": operation.get("company"),
            "title": operation.get("title"),
            "engine": operation.get("engine"),
            "browser_mode": operation.get("browser_mode", "managed"),
            "duplicate": operation.get("duplicate", False),
            "tracker_updated": operation.get("tracker_updated", False),
            "warnings": operation.get("warnings", []),
            "updated_at": operation.get("updated_at"),
            "cancel_requested": operation.get("cancel_requested", False),
        }
        job_id = operation.get("job_id")
        if job_id and operation.get("state") == "LAUNCHED":
            if self.autofill.has_submitted_application(job_id):
                response["available_action"] = "track"
                response["message"] = "This job already has a submitted application."
            elif self.autofill.has_live_launch(job_id):
                response["available_action"] = "check"
                response["message"] = "Select Back to stop the fill and return to the job review."
            else:
                response["available_action"] = "refill"
                response["message"] = "Review the job and confirm to fill it again."
            if response["available_action"] != "track" and (session_id := operation.get("preparation_session_id")):
                try:
                    session = self.autofill.preparation_state.get(session_id)
                except (OSError, ValueError):
                    LOGGER.warning("Could not read this extension operation's preparation status.")
                else:
                    if session and session.get("job_id") == job_id:
                        response["preparation_state"] = session.get("state")
                        if session.get("review_counts") is not None:
                            response["review_counts"] = session["review_counts"]
        if job_id and pairing.get("app_origin"):
            from urllib.parse import urlencode
            response["pipeline_url"] = f"{pairing['app_origin']}/?" + urlencode({"view": "jobs", "job_id": str(job_id)})
        return response

    def operation_for_client_request(self, client_request_id: str, pairing: dict[str, Any]) -> dict[str, Any] | None:
        try:
            request_id = str(uuid.UUID(client_request_id))
        except (ValueError, TypeError, AttributeError):
            return None
        try:
            from job_pipeline import json_file_lock
            with json_file_lock(self.operations_path):
                value = self.pipeline_api.read_json(self.operations_path)
        except FileNotFoundError:
            return None
        operations = value.get("operations", {}) if isinstance(value, dict) else {}
        if not isinstance(operations, dict):
            return None
        for operation_id, operation in operations.items():
            if (
                isinstance(operation, dict)
                and operation.get("pairing_id") == pairing.get("pairing_id")
                and operation.get("client_request_id") == request_id
            ):
                return self.operation_response(operation_id, pairing)
        return None

    def resolve_unknown_operation(self, operation_id: str, pairing: dict[str, Any], confirmed: bool) -> dict[str, Any] | None:
        operation = self._read_operation(operation_id)
        if (
            not operation
            or operation.get("pairing_id") != pairing.get("pairing_id")
            or operation.get("state") != "OUTCOME_UNKNOWN"
        ):
            return None
        if not confirmed:
            raise ValueError("Confirm that you checked for an open AGY or Codex preparation window.")
        job_id = str(operation.get("job_id") or "")
        if not job_id:
            raise ValueError("This operation has no saved role to resolve.")
        self.autofill.resolve_unknown_launch(job_id)
        self._update_operation(
            operation_id,
            state="FAILED",
            message="Previous launch ownership was cleared after your confirmation. Review the posting details again before retrying.",
            error_code="launch_resolved",
            available_action="retry",
        )
        return self.operation_response(operation_id, pairing)

    def _mark_cancelled(self, operation_id: str) -> None:
        self._update_operation(
            operation_id, state="CANCELLED", cancel_requested=False,
            message="Review the job when you’re ready to fill again.", available_action=None,
            error_code=None, warnings=[],
        )

    def _cancel_launched(self, operation_id: str) -> None:
        with self._lock:
            operation = self._read_operation(operation_id)
            if not operation or operation["state"] != "LAUNCHED":
                return
            self.autofill.stop_owned_launch(
                operation["job_id"], operation.get("terminal_pid"),
                operation.get("launched_at") or operation["updated_at"],
            )
            if session_id := operation.get("preparation_session_id"):
                try:
                    self.autofill.preparation_state.update(session_id, "CLOSED")
                except (OSError, ValueError):
                    LOGGER.warning("Could not close the agent's preparation record.", exc_info=True)
            self._mark_cancelled(operation_id)

    async def cancel_operation(self, operation_id: str, pairing: dict[str, Any]) -> dict[str, Any] | None:
        operation = self._read_operation(operation_id)
        if not operation or operation.get("pairing_id") != pairing.get("pairing_id"):
            return None
        state = operation["state"]
        if state == "LAUNCHED":
            await asyncio.to_thread(self._cancel_launched, operation_id)
        elif state in ACTIVE_OPERATION_STATES:
            task = self._tasks.get(operation_id)
            if task is None:
                raise ApplicationAutofillError(409, "cancel_unavailable", "Check the launch status before trying again.")
            if state == "STARTING":
                self._update_operation(operation_id, cancel_requested=True, message="Stopping the preparation…")
            else:
                self._mark_cancelled(operation_id)
                task.cancel()
        elif state != "CANCELLED":
            raise ApplicationAutofillError(409, "cancel_unavailable", "There is no running fill to cancel.")
        return self.operation_response(operation_id, pairing)

    @staticmethod
    def _interrupted_operation(previous_state: str) -> dict[str, str]:
        if previous_state == "STARTING":
            return {
                "state": "OUTCOME_UNKNOWN",
                "error_code": "launch_outcome_unknown",
                "message": "The backend stopped while starting the agent. Check for an open terminal and review Pipeline before retrying.",
                "available_action": "check",
            }
        return {
            "state": "INTERRUPTED",
            "error_code": "interrupted",
            "message": "The backend stopped before preparation completed. The role may already be saved. Check Pipeline before retrying.",
            "available_action": "check",
        }

    def recover_operations(self) -> int:
        changed = 0
        now = self._stamp()

        def change(value: dict[str, Any]) -> None:
            nonlocal changed
            for operation in value.setdefault("operations", {}).values():
                if not isinstance(operation, dict) or operation.get("state") not in ACTIVE_OPERATION_STATES:
                    continue
                operation.update(self._interrupted_operation(operation["state"]), cancel_requested=False)
                operation["updated_at"] = now
                changed += 1

        with self._lock:
            self._mutate_json(self.pipeline_root, self.pipeline_api, self.operations_path, {"version": 1, "operations": {}}, change)
        return changed
