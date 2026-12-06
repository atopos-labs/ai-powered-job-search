"""Durable metadata-only ledger for application preparation attempts.

The ledger intentionally excludes candidate answers, field values, prompts,
page text, screenshots, and resume bytes.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import uuid
from pathlib import Path
from typing import Any


ACTIVE_STATES = {"STARTING", "INSPECTING", "READY_FOR_REVIEW", "FILLING", "NEEDS_USER", "REVIEW_REQUIRED"}
TERMINAL_STATES = {"CLOSED", "ERROR", "INTERRUPTED"}
ALLOWED_STATES = ACTIVE_STATES | TERMINAL_STATES


class ApplicationPreparationStateStore:
    """Persist session lifecycle metadata through journaled JSON transactions."""

    def __init__(self, pipeline_root: Path, pipeline_api: Any, *, recover_on_init: bool = True) -> None:
        self.pipeline_root = Path(pipeline_root)
        self.pipeline_api = pipeline_api
        self.path = self.pipeline_root / "applications" / "application_preparation_sessions.json"
        if recover_on_init:
            self.recover_interrupted()

    @staticmethod
    def _now() -> str:
        return dt.datetime.now(dt.timezone.utc).isoformat()

    def _mutate(self, callback):
        result: dict[str, Any] = {}

        def mutate(state):
            value = state[self.path]
            if not isinstance(value, dict) or not isinstance(value.get("sessions"), dict):
                raise ValueError("Application preparation session state has an invalid structure")
            updates = callback(value["sessions"], result)
            value["updated_at"] = self._now()
            return {self.path: value} if updates else {}

        self.pipeline_api.transact_json_files(
            self.pipeline_root,
            [self.path],
            {self.path: {"version": 1, "updated_at": None, "sessions": {}}},
            mutate,
        )
        return result

    def start(
        self,
        *,
        job_id: str,
        company: str,
        title: str,
        country_code: str,
        apply_url: str,
        engine: str,
        model: str,
        resume_filename: str | None,
        resume_sha256: str | None,
        resume_attachment_confirmed: bool,
        browser_mode: str = "managed",
        session_id: str | None = None,
    ) -> str:
        session_id = session_id or uuid.uuid4().hex
        now = self._now()

        def change(sessions, result):
            if session_id in sessions:
                raise ValueError("Preparation session ID already exists")
            sessions[session_id] = {
                "session_id": session_id,
                "job_id": job_id,
                "company": company[:200],
                "title": title[:300],
                "country_code": country_code,
                "apply_url": apply_url,
                "state": "STARTING",
                "created_at": now,
                "updated_at": now,
                "engine": engine[:40],
                "model": model[:100],
                "resume_filename": resume_filename,
                "resume_sha256": resume_sha256,
                "resume_attachment_confirmed": bool(resume_attachment_confirmed),
                "browser_mode": browser_mode if browser_mode in {"managed", "current_tab"} else "managed",
                "resume_uploaded": False,
                "safe_error_code": None,
            }
            self._trim(sessions)
            result["session_id"] = session_id
            return True

        self._mutate(change)
        return session_id

    def review_path(self, session_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", session_id):
            raise ValueError("Invalid preparation session ID")
        return self.path.parent / "autofill_reviews" / f"{session_id}.json"

    def _with_review(self, session: dict[str, Any]) -> dict[str, Any]:
        # A CLI may finish before the parent records its launch, or outlive the
        # server. The adapter writes one atomic, metadata-only receipt per launch.
        recovering = session.get("state") == "INTERRUPTED" and session.get("safe_error_code") == "BACKEND_RESTARTED"
        if session.get("state") != "INSPECTING" and not recovering:
            return dict(session)
        try:
            report = json.loads(self.review_path(session["session_id"]).read_text(encoding="utf-8"))
            state = report["state"]
            counts = {key: report[key] for key in ("discovered", "verified", "unresolved")}
            if (state not in {"READY_FOR_REVIEW", "NEEDS_USER"}
                or any(type(n) is not int or not 0 <= n <= 10000 for n in counts.values())
                or counts["discovered"] != counts["verified"] + counts["unresolved"]
                or (state == "READY_FOR_REVIEW" and not counts["discovered"])):
                return dict(session)
            updated_at = dt.datetime.fromisoformat(report["updated_at"]).astimezone(dt.timezone.utc).isoformat()
        except (OSError, ValueError, KeyError, TypeError):
            return dict(session)
        return {**session, "state": state, "review_counts": counts, "updated_at": updated_at, "safe_error_code": None}

    def interrupt_if_unreviewed(self, session_id: str) -> None:
        def change(sessions, _result):
            session = sessions.get(session_id)
            if not session or self._with_review(session)["state"] != "INSPECTING":
                return False
            session.update(state="INTERRUPTED", safe_error_code="AGENT_EXITED_BEFORE_REVIEW", updated_at=self._now())
            return True

        self._mutate(change)

    def update(
        self,
        session_id: str,
        state: str,
        *,
        resume_uploaded: bool | None = None,
        safe_error_code: str | None = None,
    ) -> dict[str, Any] | None:
        if state not in ALLOWED_STATES:
            raise ValueError(f"Unsupported preparation state: {state}")

        def change(sessions, result):
            session = sessions.get(session_id)
            if not isinstance(session, dict):
                result["session"] = None
                return False
            if state in TERMINAL_STATES:
                session.update(self._with_review(session))
            session["state"] = state
            session["updated_at"] = self._now()
            if resume_uploaded is not None:
                session["resume_uploaded"] = bool(resume_uploaded)
            session["safe_error_code"] = safe_error_code
            result["session"] = dict(session)
            return True

        return self._mutate(change).get("session")

    def get(self, session_id: str) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        value = self.pipeline_api.read_json(self.path)
        if not isinstance(value, dict) or not isinstance(value.get("sessions"), dict):
            raise ValueError("Application preparation session state has an invalid structure")
        session = value["sessions"].get(session_id)
        return self._with_review(session) if isinstance(session, dict) else None

    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        if self.path.exists():
            value = self.pipeline_api.read_json(self.path)
            if not isinstance(value, dict) or not isinstance(value.get("sessions"), dict):
                raise ValueError("Application preparation session state has an invalid structure")
            sessions = [self._with_review(item) for item in value["sessions"].values() if isinstance(item, dict)]
        else:
            sessions = []
        sessions.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
        return sessions[:max(1, min(200, limit))]

    def recover_interrupted(self) -> int:
        changed = 0

        def change(sessions, result):
            nonlocal changed
            for session in sessions.values():
                if isinstance(session, dict) and session.get("state") in ACTIVE_STATES:
                    session["state"] = "INTERRUPTED"
                    session["safe_error_code"] = "BACKEND_RESTARTED"
                    session["updated_at"] = self._now()
                    changed += 1
            result["changed"] = changed
            return changed > 0

        self._mutate(change)
        return changed

    @staticmethod
    def _trim(sessions: dict[str, Any], max_records: int = 100) -> None:
        if len(sessions) <= max_records:
            return
        candidates = sorted(
            ((str(item.get("updated_at") or ""), key) for key, item in sessions.items()
             if isinstance(item, dict) and item.get("state") in TERMINAL_STATES),
        )
        for _updated, key in candidates[:max(0, len(sessions) - max_records)]:
            sessions.pop(key, None)
