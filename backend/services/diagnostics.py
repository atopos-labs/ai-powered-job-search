"""Local diagnostics, redaction, and privacy controls (E08).

Provides structured, readable error classes with correlation IDs, PII and secret
redaction, explicit retention cleanup for local audits/screenshots, and an
opt-in sanitized diagnostic bundle generator.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
import re
import sys
import uuid
from pathlib import Path
from typing import Any, Optional


# ---------------------------------------------------------------------------
# Readable diagnostic error hierarchy
# ---------------------------------------------------------------------------

class DiagnosticError(Exception):
    """Base error with user-facing message, internal code, and correlation ID."""

    def __init__(
        self,
        message: str,
        code: str = "diagnostic_error",
        correlation_id: Optional[str] = None,
        status_code: int = 500,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.correlation_id = correlation_id or uuid.uuid4().hex
        self.status_code = status_code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "error": self.code,
            "message": self.message,
            "correlation_id": self.correlation_id,
            "details": sanitize_diagnostics_dict(self.details),
        }


class ConfigurationDiagnosticError(DiagnosticError):
    """Configuration missing or invalid."""
    def __init__(self, message: str, correlation_id: Optional[str] = None, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message, code="configuration_error", correlation_id=correlation_id, status_code=503, details=details)


class ProviderConnectionError(DiagnosticError):
    """Connection failure to external provider, ATS, or local CLI."""
    def __init__(self, message: str, correlation_id: Optional[str] = None, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message, code="provider_connection_error", correlation_id=correlation_id, status_code=502, details=details)


class ExtractionDiagnosticError(DiagnosticError):
    """Job extraction or parsing failure."""
    def __init__(self, message: str, correlation_id: Optional[str] = None, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message, code="extraction_error", correlation_id=correlation_id, status_code=502, details=details)


class BrowserSessionDiagnosticError(DiagnosticError):
    """Managed browser or Chrome DevTools interaction failure."""
    def __init__(self, message: str, correlation_id: Optional[str] = None, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message, code="browser_session_error", correlation_id=correlation_id, status_code=502, details=details)


class EligibilityDiagnosticError(DiagnosticError):
    """Eligibility check or gate evaluation error."""
    def __init__(self, message: str, correlation_id: Optional[str] = None, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message, code="eligibility_error", correlation_id=correlation_id, status_code=409, details=details)


class StorageTransactionError(DiagnosticError):
    """State storage or multi-file transaction commit error."""
    def __init__(self, message: str, correlation_id: Optional[str] = None, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message, code="storage_transaction_error", correlation_id=correlation_id, status_code=503, details=details)


# ---------------------------------------------------------------------------
# Redaction and privacy helpers
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}")
_TOKEN_RE = re.compile(r"(?:bearer\s+[a-zA-Z0-9_\-\.]{16,}|(?:api[_-]?key|secret|token|password|auth)['\"\s:=]+['\"]?([a-zA-Z0-9_\-\.]{8,})['\"]?)", re.IGNORECASE)
_WINDOWS_USER_PATH_RE = re.compile(r"([A-Za-z]:\\[Uu]sers\\[^\\]+)", re.IGNORECASE)
_UNIX_USER_PATH_RE = re.compile(r"(/home/[^/]+|/Users/[^/]+)")

FORBIDDEN_DIAGNOSTIC_KEYS = {
    "password", "secret", "token", "api_key", "authorization", "auth",
    "cookie", "session", "answers", "candidate_answers", "form_fields",
    "prompt", "request_prompt", "response_raw", "raw_stderr", "resume_bytes",
    "verified_claims", "identity",
}


def redact_candidate_data(text: str, candidate_terms: Optional[list[str]] = None) -> str:
    """Redact emails, phone numbers, tokens, secret values, user directories, and known candidate terms."""
    if not text or not isinstance(text, str):
        return ""

    redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    redacted = _PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    redacted = _TOKEN_RE.sub("[REDACTED_SECRET]", redacted)
    redacted = _WINDOWS_USER_PATH_RE.sub(lambda _: r"C:\Users\[USER]", redacted)
    redacted = _UNIX_USER_PATH_RE.sub(r"/home/[USER]", redacted)

    if candidate_terms:
        for term in candidate_terms:
            if term and len(term.strip()) > 2:
                pattern = re.compile(re.escape(term.strip()), re.IGNORECASE)
                redacted = pattern.sub("[REDACTED_CANDIDATE]", redacted)

    return redacted


def sanitize_diagnostics_dict(data: Any, depth: int = 0) -> Any:
    """Recursively scrub forbidden keys and redact text values."""
    if depth > 8:
        return "[TRUNCATED_DEPTH]"

    if isinstance(data, dict):
        sanitized = {}
        for key, value in data.items():
            str_key = str(key)
            if any(forbidden in str_key.lower() for forbidden in FORBIDDEN_DIAGNOSTIC_KEYS):
                sanitized[str_key] = "[REDACTED]"
            else:
                sanitized[str_key] = sanitize_diagnostics_dict(value, depth + 1)
        return sanitized
    elif isinstance(data, list):
        return [sanitize_diagnostics_dict(item, depth + 1) for item in data[:100]]
    elif isinstance(data, str):
        return redact_candidate_data(data)
    elif isinstance(data, (int, float, bool)) or data is None:
        return data
    else:
        return redact_candidate_data(str(data))


# ---------------------------------------------------------------------------
# Opt-in diagnostic bundle generation
# ---------------------------------------------------------------------------

def create_diagnostic_bundle(
    pipeline_root: Path,
    correlation_id: Optional[str] = None,
    max_audit_records: int = 25,
) -> dict[str, Any]:
    """Generate a sanitized, privacy-safe diagnostics bundle."""
    bundle_id = correlation_id or uuid.uuid4().hex
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    pipeline_root = Path(pipeline_root)

    # 1. Platform & Environment (no usernames or raw machine identities)
    environment = {
        "os_system": platform.system(),
        "os_release": platform.release(),
        "python_version": sys.version.split()[0],
        "backend_dir": str(pipeline_root.resolve()).replace(os.environ.get("USERNAME", "user"), "[USER]"),
    }

    # 2. Configuration state overview (keys present, never secrets or personal data)
    config_overview: dict[str, Any] = {}
    config_dir = pipeline_root / "config"
    if config_dir.is_dir():
        for config_file in config_dir.glob("*.json"):
            if "secrets" in config_file.name.lower():
                config_overview[config_file.name] = {"present": True, "keys": "[PROTECTED_LOCAL_SECRETS]"}
                continue
            try:
                parsed = json.loads(config_file.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    config_overview[config_file.name] = {
                        "present": True,
                        "keys": sorted(list(parsed.keys()))[:30],
                    }
                else:
                    config_overview[config_file.name] = {"present": True, "type": type(parsed).__name__}
            except Exception:
                config_overview[config_file.name] = {"present": True, "unreadable": True}

    # 3. Recent sanitized audit records
    recent_audits = []
    audits_dir = pipeline_root / "searches" / "audits"
    if audits_dir.is_dir():
        for audit_file in sorted(audits_dir.glob("*.jsonl"), reverse=True)[:3]:
            try:
                lines = audit_file.read_text(encoding="utf-8").splitlines()
                for line in lines[-max_audit_records:]:
                    if line.strip():
                        record = json.loads(line)
                        recent_audits.append(sanitize_diagnostics_dict(record))
            except Exception:
                pass

    # 4. Preparation sessions summary
    recent_sessions = []
    prep_path = pipeline_root / "applications" / "application_preparation_sessions.json"
    if prep_path.is_file():
        try:
            prep_data = json.loads(prep_path.read_text(encoding="utf-8"))
            for s in prep_data.get("sessions", {}).values():
                recent_sessions.append(sanitize_diagnostics_dict(s))
        except Exception:
            pass

    return {
        "bundle_id": bundle_id,
        "created_at": now,
        "environment": environment,
        "config_overview": config_overview,
        "recent_audits": recent_audits[:max_audit_records],
        "recent_sessions_count": len(recent_sessions),
        "retention_policy": "Explicit local retention (default 14 days). Logs and screenshots stay in gitignored local directories.",
    }


# ---------------------------------------------------------------------------
# Explicit retention cleanup
# ---------------------------------------------------------------------------

def prune_diagnostic_artifacts(
    pipeline_root: Path,
    max_age_days: int = 14,
) -> dict[str, int]:
    """Clean up local audit files, stderr captures, and screenshot artifacts older than max_age_days."""
    pipeline_root = Path(pipeline_root)
    audits_dir = pipeline_root / "searches" / "audits"
    if not audits_dir.is_dir():
        return {"pruned_files": 0, "freed_bytes": 0}

    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max_age_days)
    cutoff_ts = cutoff.timestamp()

    pruned_files = 0
    freed_bytes = 0

    for file_path in audits_dir.glob("*"):
        if not file_path.is_file():
            continue
        try:
            mtime = file_path.stat().st_mtime
            if mtime < cutoff_ts:
                size = file_path.stat().st_size
                file_path.unlink(missing_ok=True)
                pruned_files += 1
                freed_bytes += size
        except OSError:
            pass

    return {
        "pruned_files": pruned_files,
        "freed_bytes": freed_bytes,
        "max_age_days": max_age_days,
    }
