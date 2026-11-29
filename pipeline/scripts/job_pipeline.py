#!/usr/bin/env python3
"""Shared evidence, eligibility, scoring, registry, and reporting primitives.

Record shape and identity live in pipeline.schemas. A job cannot be
application-eligible merely because it appeared in an ATS feed: the exact posting
text, every hard gate, the legal employer's sponsor capability, and the score are
kept in the same record and evaluated by the same code.
"""

from __future__ import annotations

# Standalone pipeline CLIs start with only scripts/ on sys.path.
import sys
from pathlib import Path
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipeline.schemas.record_ops import _dedupe_evidence, merge_record
from pipeline.schemas.job_record import JobRecord
from pipeline.schemas.location import classify_location_country
from pipeline.schemas.markets import COUNTRY_MARKETS
from pipeline.schemas.sponsor_evidence import CATALOG_COUNTRIES, SPONSORSHIP_DENIAL_PATTERNS, with_implicit_sponsor
from pipeline.schemas.identity import (
    _LEVEL_ALIASES, _ENTITY_SUFFIXES, _ats_url_identity, ats_url_identity,
    strip_html, canonicalize_url, normalize_entity_name, canonical_key,
    make_job_id, evidence, normalize_level, level_matches_requested, relocation_identity,
)

try:
    from .http_client import open_url
except ImportError:
    from http_client import open_url

import datetime as dt
import json
import os
import re
import tempfile
import threading
import time
import uuid
from contextlib import ExitStack
from functools import wraps
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterable

from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from collections.abc import Callable, Iterator


USER_AGENT = "JobSearch/2.0 (+local evidence-driven job research)"
UTC = dt.timezone.utc
VALID_POSTING_STATUSES = {"OPEN", "CLOSED", "EXPIRED", "RESTRICTED", "CHECK_FAILED", "UNVERIFIED"}
VALID_SPONSORSHIP_STATUSES = {
    "ROLE_CONFIRMED", "EMPLOYER_CAPABLE", "HISTORICAL_PRECEDENT", "UNKNOWN", "NO_SPONSORSHIP"
}
TARGET_FAMILIES = {"SOFTWARE_ENGINEERING", "PLATFORM_RELIABILITY", "DATA_ENGINEERING"}
TARGET_LEVELS = {"SDE_I", "SDE_II", "SENIOR", "STAFF", "PRINCIPAL"}

def utc_now() -> dt.datetime:
    return dt.datetime.now(UTC)


def iso_now() -> str:
    return utc_now().isoformat()


def date_today() -> str:
    return utc_now().date().isoformat()


def read_json(path: Path) -> Any:
    if path.parent.name == "config" and path.name in {"search_policy.json", "visa_rules.json", "remote_search_policy.json"}:
        local = path.with_name(f"{path.stem}.local.json")
        if local.exists():
            path = local
    # Earlier PowerShell-generated JSON files contain a UTF-8 BOM.
    with path.open(encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        # A short-lived reader can deny atomic replacement on Windows.
        for attempt in range(6):
            try:
                temporary.replace(path)
                break
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in {5, 32, 33} or attempt == 5:
                    raise
                time.sleep(0.01 * 2**attempt)
    finally:
        temporary.unlink(missing_ok=True)


_JSON_LOCKS_GUARD = threading.Lock()
_JSON_THREAD_LOCKS: dict[str, threading.RLock] = {}


@contextmanager
def json_file_lock(path: Path) -> Iterator[None]:
    """Serialize JSON read-modify-write operations across threads and processes."""
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    key = str(lock_path.resolve()).casefold() if os.name == "nt" else str(lock_path.resolve())
    with _JSON_LOCKS_GUARD:
        thread_lock = _JSON_THREAD_LOCKS.setdefault(key, threading.RLock())
    with thread_lock:
        with lock_path.open("a+b") as handle:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                while True:
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        time.sleep(0.05)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                if os.fstat(handle.fileno()).st_size == 0:
                    handle.seek(0)
                    handle.write(b"0")
                    handle.flush()
                yield
            finally:
                handle.seek(0)
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def edit_json(path: Path, default: Callable[[], Any] | Any) -> Iterator[Any]:
    """Lock, read and atomically save one JSON document as a single transaction."""
    with json_file_lock(path):
        if path.exists():
            value = read_json(path)
        else:
            value = default() if callable(default) else default
        yield value
        write_json(path, value)


@contextmanager
def json_file_locks(paths: Iterable[Path]) -> Iterator[None]:
    resolved = sorted(
        {Path(path).resolve() for path in paths},
        key=lambda path: (0 if path.name == "transaction-gate" else 1, str(path)),
    )
    with ExitStack() as stack:
        for path in resolved:
            stack.enter_context(json_file_lock(path))
        yield


def with_json_locks(paths: Callable[..., Iterable[Path]]):
    """Decorate a synchronous operation that updates one or more JSON files."""
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            with json_file_locks(paths(*args, **kwargs)):
                return function(*args, **kwargs)
        return wrapped
    return decorate


def recover_json_transactions(pipeline_root: Path) -> int:
    """Replay durable pending JSON transactions before serving local state."""
    journal_dir = pipeline_root / ".internal" / "transactions"
    journal_dir.mkdir(parents=True, exist_ok=True)
    gate = journal_dir / "transaction-gate"
    with json_file_lock(gate):
        return _recover_json_transactions_locked(pipeline_root, journal_dir)


def _recover_json_transactions_locked(pipeline_root: Path, journal_dir: Path) -> int:
    recovered = 0
    root = pipeline_root.resolve()
    for journal_path in sorted(journal_dir.glob("*.pending.json")):
        journal = read_json(journal_path)
        if not isinstance(journal, dict) or not isinstance(journal.get("writes"), list):
            raise ValueError(f"Pending local transaction is invalid: {journal_path.name}")
        writes: dict[Path, Any] = {}
        for entry in journal["writes"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or "value" not in entry:
                raise ValueError(f"Pending local transaction is invalid: {journal_path.name}")
            target = Path(entry["path"]).resolve()
            try:
                target.relative_to(root)
            except ValueError as exc:
                raise ValueError(f"Pending transaction target escapes the pipeline directory: {journal_path.name}") from exc
            writes[target] = entry["value"]
        with json_file_locks(writes):
            for target, value in writes.items():
                write_json(target, value)
            journal_path.unlink()
        recovered += 1
    return recovered


def commit_json_transaction_locked(pipeline_root: Path, updates: dict[Path, Any]) -> Path:
    """Write a durable replay journal and apply updates while caller holds locks."""
    journal_dir = pipeline_root / ".internal" / "transactions"
    journal_dir.mkdir(parents=True, exist_ok=True)
    root = pipeline_root.resolve()
    normalized = {Path(path).resolve(): value for path, value in updates.items()}
    for path in normalized:
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise ValueError("Transaction target must stay inside the pipeline directory") from exc
    journal_path = journal_dir / f"{uuid.uuid4().hex}.pending.json"
    journal = {
        "version": 1,
        "created_at": iso_now(),
        "writes": [{"path": str(path), "value": value} for path, value in normalized.items()],
    }
    write_json(journal_path, journal)
    for path, value in normalized.items():
        write_json(path, value)
    journal_path.unlink()
    return journal_path


def transact_json_files(
    pipeline_root: Path,
    base_paths: Iterable[Path],
    defaults: dict[Path, Any],
    mutate: Callable[[dict[Path, Any]], dict[Path, Any]],
) -> dict[Path, Any]:
    """Apply a read-modify-write across JSON files with a durable replay journal.

    `base_paths` are locked before reading. The mutation may return additional
    paths (for example a newly allocated batch), which are then locked before
    the journal is committed. A failed write leaves the journal for startup or
    the next transaction to replay idempotently.
    """
    journal_dir = pipeline_root / ".internal" / "transactions"
    journal_dir.mkdir(parents=True, exist_ok=True)
    gate = journal_dir / "transaction-gate"
    with json_file_lock(gate):
        _recover_json_transactions_locked(pipeline_root, journal_dir)
        normalized_defaults = {Path(path).resolve(): value for path, value in defaults.items()}
        normalized_base = {Path(path).resolve() for path in base_paths}
        with json_file_locks(normalized_base):
            state: dict[Path, Any] = {}
            for path in normalized_base:
                if path.exists():
                    state[path] = read_json(path)
                else:
                    state[path] = normalized_defaults.get(path)
            updates = mutate(state)
            normalized_updates = {Path(path).resolve(): value for path, value in updates.items()}
            if not normalized_updates:
                return {}
            for path in normalized_updates:
                try:
                    path.relative_to(pipeline_root.resolve())
                except ValueError as exc:
                    raise ValueError("Transaction target must stay inside the pipeline directory") from exc
            with json_file_locks(set(normalized_updates) - normalized_base):
                commit_json_transaction_locked(pipeline_root, normalized_updates)
            return normalized_updates


def fetch_url(url: str, accept: str = "application/json, text/html;q=0.9, */*;q=0.8", retries: int = 2, timeout_seconds: int = 20, *, max_bytes: int | None = None) -> tuple[bytes | None, str | None, str | None]:
    """Fetch bounded public HTTP(S) content; failures never prove a job is closed."""
    if __package__:
        from .safe_job_fetch import fetch_public_url
    else:
        from safe_job_fetch import fetch_public_url

    limits = {"max_bytes": max_bytes} if max_bytes is not None else {}
    return fetch_public_url(url, accept=accept, retries=retries, timeout_seconds=timeout_seconds, **limits)


def fetch_json(url: str, retries: int = 2, *, max_bytes: int | None = None) -> tuple[Any | None, str | None, str | None]:
    limits = {"max_bytes": max_bytes} if max_bytes is not None else {}
    body, final_url, error = fetch_url(url, retries=retries, **limits)
    if body is None:
        return None, final_url, error
    try:
        return json.loads(body.decode("utf-8")), final_url, None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, final_url, f"INVALID_JSON:{type(exc).__name__}"


_ANALYSIS_SETTINGS: ContextVar[dict[str, str] | None] = ContextVar("analysis_settings", default=None)
_ANALYSIS_NOTIFY: ContextVar[Callable[[str], None] | None] = ContextVar("analysis_notify", default=None)
_ANALYSIS_CACHE: ContextVar[dict[str, dict[str, Any]] | None] = ContextVar("analysis_cache", default=None)
_ANALYSIS_CANCELLED: ContextVar[Callable[[], bool] | None] = ContextVar("analysis_cancelled", default=None)
_ANALYSIS_FAILURE: ContextVar[tuple[str, str | None, str | None] | None] = ContextVar("analysis_failure", default=None)
CLI_ANALYSIS_PROVIDERS = {"gemini", "codex", "opencode"}


@contextmanager
def analysis_settings(
    settings: dict[str, str], *, notify: Callable[[str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> Iterator[None]:
    token = _ANALYSIS_SETTINGS.set(settings.copy())
    notify_token = _ANALYSIS_NOTIFY.set(notify)
    cache_token = _ANALYSIS_CACHE.set({})
    cancelled_token = _ANALYSIS_CANCELLED.set(cancelled)
    failure_token = _ANALYSIS_FAILURE.set(None)
    try:
        yield
    finally:
        _ANALYSIS_FAILURE.reset(failure_token)
        _ANALYSIS_CANCELLED.reset(cancelled_token)
        _ANALYSIS_CACHE.reset(cache_token)
        _ANALYSIS_NOTIFY.reset(notify_token)
        _ANALYSIS_SETTINGS.reset(token)


def analysis_provider() -> str:
    settings = _ANALYSIS_SETTINGS.get()
    value = (settings if settings is not None else os.environ).get("JOB_SEARCH_ANALYSIS_PROVIDER", "")
    provider = (value or "jev").strip().lower()
    return provider if provider in CLI_ANALYSIS_PROVIDERS | {"jev", "off"} else "off"


def jev_enabled() -> bool:
    return analysis_provider() == "jev" and bool(os.environ.get("TYPESAFE_API_KEY"))


def cli_posting_verdicts(
    postings: list[dict[str, Any]], *, profile: dict | None, want: tuple[str, ...],
    bulk: bool = False, progress: Callable[[int, int], None] | None = None,
) -> list[dict[str, Any]]:
    if not postings:
        return []
    provider = analysis_provider()
    if provider not in CLI_ANALYSIS_PROVIDERS:
        return [{} for _ in postings]
    settings = _ANALYSIS_SETTINGS.get()
    settings = os.environ if settings is None else settings
    cancelled = _ANALYSIS_CANCELLED.get()
    if cancelled is not None and cancelled():
        return [{} for _ in postings]
    cache = _ANALYSIS_CACHE.get()
    if cache is None:
        cache = {}
        _ANALYSIS_CACHE.set(cache)
    import hashlib
    connection = (provider, settings.get("JOB_SEARCH_ANALYSIS_MODEL"), settings.get("JOB_SEARCH_ANALYSIS_EXECUTABLE"))
    scope = [*connection, profile, want]
    scope_key = json.dumps(scope, sort_keys=True, default=str).encode()
    keys = [
        hashlib.sha256(scope_key + json.dumps(posting, sort_keys=True, default=str).encode()).hexdigest()
        for posting in postings
    ]
    pending = {key: posting for key, posting in zip(keys, postings) if key not in cache}
    if not pending:
        if progress and provider == "opencode":
            progress(len(keys), len(keys))
        return [cache[key] for key in keys]
    if _ANALYSIS_FAILURE.get() == connection:
        return [cache.get(key, {}) for key in keys]
    failure = None
    try:
        try:
            from . import cli_job_analysis
        except ImportError:
            import cli_job_analysis
        options = {"cancelled": cancelled} if cancelled is not None else {}
        bulk_opencode = bulk and provider == "opencode"
        if bulk_opencode:
            options.update(bulk=True, progress=progress)
        verdicts = cli_job_analysis.analyze_postings(
            list(pending.values()), provider=provider, profile=profile, want=want,
            model=settings.get("JOB_SEARCH_ANALYSIS_MODEL") or None,
            executable=settings.get("JOB_SEARCH_ANALYSIS_EXECUTABLE") or None,
            timeout_seconds=float(settings.get("JOB_SEARCH_ANALYSIS_TIMEOUT_SECONDS") or (150 if bulk_opencode else 90)),
            **options,
        )
        failure = cli_job_analysis.analysis_failure()
        if len(verdicts) != len(pending) or not all(isinstance(row, dict) for row in verdicts):
            raise ValueError("Analysis response does not align with the posting batch")
    except Exception:
        verdicts = [{} for _ in pending]
        failure = "cli_failed"
    missing = sum(any(kind not in row for kind in want) for row in verdicts)
    if failure and missing:
        _ANALYSIS_FAILURE.set(connection)
    status = "DEGRADED" if missing else "COMPLETE"
    marker = f"[ANALYSIS] provider={provider} status={status} missing={missing} total={len(pending)}"
    if failure and missing:
        marker += f" reason={failure}"
    notify = _ANALYSIS_NOTIFY.get()
    if notify is None:
        print(marker, flush=True)
    else:
        notify(marker)
    results = dict(zip(pending, verdicts))
    resolved = [cache[key] if key in cache else results[key] for key in keys]
    cache.update(results)
    return resolved


def classify_job_family(title: str, description: str, *, precomputed_verdicts: dict[str, Any] | None = None) -> str:
    """Jev-decided job family. Without Jev the family is UNKNOWN (fail-closed)."""
    if precomputed_verdicts is not None:
        return precomputed_verdicts.get("family") or "UNKNOWN"
    if jev_enabled() or analysis_provider() in CLI_ANALYSIS_PROVIDERS:
        family = classify_family_jev(title, description)
        if family:
            return family
    return "UNKNOWN"


_JEV_SENIORITY_CACHE: dict[str, str] = {}
_JEV_FIT_CACHE: dict[str, tuple[int, str]] = {}
_JEV_ENGAGEMENT_CACHE: dict[str, tuple[str, str, str]] = {}
_JEV_BLOCKS_CACHE: dict[str, dict[str, str]] = {}
_JEV_FAMILY_CACHE: dict[str, str] = {}
_JEV_GEO_CACHE: dict[str, dict[str, str]] = {}
_JEV_SIGNALS_CACHE: dict[str, dict[str, str]] = {}
_JEV_LINK_CACHE: dict[str, str] = {}
_JEV_COMP_CACHE: dict[str, dict[str, str]] = {}
_JEV_MISC_CACHE: dict[str, str] = {}

# Disk-persisted Jev verdicts: repeat runs reuse verdicts for 48h instead of
# re-paying for identical titles+descriptions. Disabled with JEV_DISK_CACHE=0.
from workspace_runtime import runtime_pipeline
_JEV_DISK_PATH = runtime_pipeline() / "searches" / "cache" / "jev_cache.json"
_JEV_DISK_TTL_SECONDS = 48 * 3600
_JEV_DISK_MAX_PER_KIND = 2000
_jev_disk_loaded = False
_jev_last_save = 0.0


def _jev_cache_load() -> None:
    """Load persisted Jev verdicts (48h TTL) into the in-memory caches."""
    global _jev_disk_loaded
    if _jev_disk_loaded:
        return
    _jev_disk_loaded = True
    if os.environ.get("JEV_DISK_CACHE", "1") == "0":
        return
    try:
        if not _JEV_DISK_PATH.exists():
            return
        raw = json.loads(_JEV_DISK_PATH.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            return
        now = time.time()
        for kind, store, as_tuple in (
            ("seniority", _JEV_SENIORITY_CACHE, False),
            ("fit", _JEV_FIT_CACHE, True),
            ("engagement", _JEV_ENGAGEMENT_CACHE, True),
            ("blocks", _JEV_BLOCKS_CACHE, False),
            ("family", _JEV_FAMILY_CACHE, False),
            ("geo", _JEV_GEO_CACHE, False),
            ("signals", _JEV_SIGNALS_CACHE, False),
            ("link", _JEV_LINK_CACHE, False),
            ("comp", _JEV_COMP_CACHE, False),
            ("misc", _JEV_MISC_CACHE, False),
        ):
            entries = raw.get(kind)
            if not isinstance(entries, dict):
                continue
            for key, item in entries.items():
                if not isinstance(item, dict):
                    continue
                try:
                    if now - float(item.get("at", 0)) >= _JEV_DISK_TTL_SECONDS:
                        continue
                except (TypeError, ValueError):
                    continue
                value = item.get("value")
                if value is None:
                    continue
                try:
                    store[key] = tuple(value) if as_tuple else value
                except TypeError:
                    continue
    except Exception:
        pass


def jev_cache_save() -> None:
    """Persist Jev verdict caches to disk (best-effort, size-capped)."""
    if os.environ.get("JEV_DISK_CACHE", "1") == "0":
        return
    try:
        _JEV_DISK_PATH.parent.mkdir(parents=True, exist_ok=True)
        now = time.time()

        def _pack(store: dict, as_tuple: bool) -> dict:
            items = list(store.items())[-_JEV_DISK_MAX_PER_KIND:]
            return {key: {"value": list(value) if as_tuple else value, "at": now} for key, value in items}

        payload = {
            "saved_at": now,
            "seniority": _pack(_JEV_SENIORITY_CACHE, False),
            "fit": _pack(_JEV_FIT_CACHE, True),
            "engagement": _pack(_JEV_ENGAGEMENT_CACHE, True),
            "blocks": _pack(_JEV_BLOCKS_CACHE, False),
            "family": _pack(_JEV_FAMILY_CACHE, False),
            "geo": _pack(_JEV_GEO_CACHE, False),
            "signals": _pack(_JEV_SIGNALS_CACHE, False),
            "link": _pack(_JEV_LINK_CACHE, False),
            "comp": _pack(_JEV_COMP_CACHE, False),
            "misc": _pack(_JEV_MISC_CACHE, False),
        }
        temporary = _JEV_DISK_PATH.with_suffix(_JEV_DISK_PATH.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(_JEV_DISK_PATH)
    except Exception:
        pass


def _jev_cache_touch() -> None:
    """Throttled disk write for per-record paths (batch warm saves explicitly)."""
    global _jev_last_save
    now = time.time()
    if now - _jev_last_save > 30:
        _jev_last_save = now
        jev_cache_save()


_JEV_API_URL = "https://api.typesafe.ai/v1/systemone"
_DEFAULT_JEV_MODEL = "jev-latest"


def _jev_model(override: str | None = None) -> str:
    settings = _ANALYSIS_SETTINGS.get()
    settings = os.environ if settings is None else settings
    configured = settings.get("JOB_SEARCH_ANALYSIS_MODEL") if analysis_provider() == "jev" else None
    return (override or configured or "").strip() or _DEFAULT_JEV_MODEL


def _jev_model_cache_key(key: str, model: str) -> str:
    # Earlier cache entries were always produced with jev-latest.
    if model == _DEFAULT_JEV_MODEL:
        return key
    import hashlib
    return "model:" + hashlib.sha256(json.dumps([model, key]).encode("utf-8")).hexdigest()


def _jev_candidate_profile(profile: dict | None) -> dict:
    if profile is not None:
        return profile
    from candidate_config import load_candidate_profile
    try:
        return load_candidate_profile()
    except (OSError, ValueError):
        return {"candidate": {}}

_SENIORITY_CRITERIA = {
    "SDE_I": "Requires less than 2 years of experience; if years are unstated, use explicit SDE I / Engineer I, junior, graduate, or entry-level titles.",
    "SDE_II": "Requires at least 2 but less than 5 years of experience; if years are unstated, use explicit SDE II / Engineer II, intermediate, or mid-level titles.",
    "SENIOR": "Requires at least 5 but less than 8 years of relevant experience, regardless of title. Without required years, use an explicit Senior level, an employer-defined equivalent, or clearly senior individual-contributor scope combining independent technical design, delivery ownership and guiding other engineers. Engineer III, Systems Engineer and Member of Technical Staff are leads; do not infer an employer-specific level from a neutral title alone.",
    "STAFF": "Requires at least 8 but less than 12 years of experience; if years are unstated, use explicit Lead or Staff Engineer titles.",
    "PRINCIPAL": "Requires at least 12 years of experience; if years are unstated, use explicit Principal or Distinguished Engineer titles.",
}
_FIT_CRITERIA = {
    "EXCELLENT_BACKEND_MATCH": "Strong direct overlap with explicitly supplied candidate skills, experience and desired role.",
    "STRONG_MATCH": "Clear overlap with several explicitly supplied candidate skills and desired responsibilities.",
    "PARTIAL_MATCH": "Some supported skill overlap; important requirements remain unmatched or unknown.",
    "WEAK_MATCH": "Minimal supported overlap with the configured candidate; do not assume unstated skills.",
}
_FIT_SCORE_MAP = {
    "EXCELLENT_BACKEND_MATCH": (28, "Jev: excellent match to configured skills."),
    "STRONG_MATCH": (22, "Jev: strong configured skill overlap."),
    "PARTIAL_MATCH": (14, "Jev: partial engineering overlap."),
    "WEAK_MATCH": (7, "Jev: weak configured skill overlap."),
}
_ENGAGEMENT_CRITERIA = {
    "B2B_CONFIRMED": "Independent contractor, B2B contract, freelance engagement, consultant agreement, monthly invoicing, contractor of record.",
    "EOR_CONFIRMED": "Employer of Record, EOR, via Deel, Remote.com, Oyster, Multiplier, Papaya, global payroll.",
    "PLATFORM_CONTRACT_CONFIRMED": "Contract via talent platform like Toptal, Arc, Contra, A.Team, Braintrust with platform terms.",
    "DIRECT_EMPLOYMENT_CONFIRMED": "Full-time employee, employment agreement, salaried employee, W-2, direct payroll.",
    "ENGAGEMENT_FLEXIBLE": "Explicitly offers contract or employment choice, flexible engagement.",
    "UNKNOWN": "No clear engagement model stated.",
}
_ENGAGEMENT_MAP = {
    "B2B_CONFIRMED": ("B2B_CONFIRMED", "HIGH", "Jev: independent contractor or B2B inferred."),
    "EOR_CONFIRMED": ("EOR_CONFIRMED", "HIGH", "Jev: Employer of Record inferred."),
    "PLATFORM_CONTRACT_CONFIRMED": ("PLATFORM_CONTRACT_CONFIRMED", "MODERATE", "Jev: platform contract inferred."),
    "DIRECT_EMPLOYMENT_CONFIRMED": ("DIRECT_EMPLOYMENT_CONFIRMED", "HIGH", "Jev: direct employment inferred."),
    "ENGAGEMENT_FLEXIBLE": ("ENGAGEMENT_FLEXIBLE", "MODERATE", "Jev: flexible engagement inferred."),
    "UNKNOWN": ("UNKNOWN", "LOW", "Jev: no engagement model found."),
}
_FAMILY_CRITERIA = {
    "SOFTWARE_ENGINEERING": "Core software engineering: backend, platform, systems, full-stack, distributed systems development.",
    "PLATFORM_RELIABILITY": "Reliability/infrastructure operations: SRE, DevOps, production or platform infrastructure engineering.",
    "DATA_ENGINEERING": "Data or analytics engineering.",
    "ML_ENGINEERING": "Machine learning engineering (not pure research science).",
    "ML_RESEARCH": "Research science without engineering delivery.",
    "NON_ENGINEERING": "Not engineering: recruiting, sales, marketing, design, product management, management, support, legal.",
    "UNKNOWN": "Cannot determine the job family.",
}
_GEO_CRITERIA = {
    "RESIDENCE_CONFIRMED": "The role explicitly includes the configured candidate residence country.",
    "INDIA_CONFIRMED": "The role explicitly includes India; use only for an IN resident.",
    "GLOBAL_CONFIRMED": "The role explicitly supports worldwide/global/anywhere remote work.",
    "GLOBAL_POLICY_CONFIRMED": "No role-level restriction, and the hiring context supports global hiring.",
    "APAC_ELIGIBLE": "The role supports APAC/Asia-Pacific with no conflicting restriction.",
    "REGION_RESTRICTED": "The role restricts hiring to specific countries/regions, requires presence/relocation, or mandates time zones excluding the configured residence.",
    "UNKNOWN": "Geography eligibility cannot be determined.",
}
_VISA_CRITERIA = {
    "DENIED": "Posting states it will not sponsor visas or immigration.",
    "CONFIRMED": "Posting explicitly offers visa or work-permit sponsorship/support.",
    "UNKNOWN": "No clear visa sponsorship statement.",
}
_OFFSHORE_CRITERIA = {
    "DENIED": "Posting limits the role to locally authorised or local candidates.",
    "ACCEPTS": "Posting accepts offshore/relocating/international candidates.",
    "UNKNOWN": "No clear offshore hiring statement.",
}
_RELOCATION_CRITERIA = {
    "PROVIDED": "Posting explicitly offers relocation support, package, or assistance.",
    "NOT_PROVIDED": "Posting states relocation support is not provided.",
    "UNKNOWN": "No clear relocation statement.",
}
_BARRIER_QUESTIONS = {
    "visa_barrier": "Does this posting state it will not sponsor visas or immigration?",
    "work_barrier": "Does this posting require the candidate to already hold work authorization?",
    "clearance_barrier": "Does this posting require security clearance or a specific citizenship/nationality?",
    "location_barrier": "Does this posting limit the role to candidates already located in a specific place?",
}
_LINK_CRITERIA = {    "EXACT_REQUISITION": "URL points to one stable, individual job requisition (job ID, requisition path, single-job slug).",
    "GENERIC_CAREER_PAGE": "URL points to a job list, search page, company careers index, or thread.",
    "UNKNOWN": "Cannot determine URL type.",
}
_PAGE_CRITERIA = {
    "OPEN": "The requisition page shows an open, applyable role.",
    "CLOSED": "The page states the role is closed, filled, expired, or no longer accepting applications.",
    "UNKNOWN": "Page state cannot be determined.",
}
_CURRENCY_CHOICES = ("USD", "EUR", "GBP", "CHF", "SGD", "CAD", "AUD", "INR", "UNSTATED")
_INTERVAL_CHOICES = ("HOURLY", "MONTHLY", "ANNUAL", "UNSTATED")
_COUNTRY_CRITERIA = {
    "MATCH": "The posting is located in or hiring in the target country.",
    "NO_MATCH": "The posting is not in the target country.",
}
_GUIDANCE_CRITERIA = {
    "FITS_GUIDANCE": "The role fits the search guidance.",
    "OFF_GUIDANCE": "The role does not fit the search guidance.",
}


def _jev_state_text(title: str, description: str = "", location: str | None = None, source_name: str = "", profile: dict | None = None, for_fit: bool = False, company: str | None = None, country_code: str | None = None, guidance: str | None = None, comp_text: str | None = None) -> str:
    """Shared snippet builder: requirements-section slice keeps every Jev question on the same evidence."""
    state_text = f"Job Title: {title.strip()}\n"
    if company:
        state_text += f"Company: {company.strip()}\n"
    if location:
        state_text += f"Location: {location.strip()}\n"
    if source_name:
        state_text += f"Source: {source_name}\n"
    if country_code:
        state_text += f"Target country context: {country_code.strip()}\n"
    if guidance:
        state_text += f"Search guidance: {guidance.strip()[:600]}\n"
    if comp_text:
        state_text += f"Stated compensation text: {comp_text.strip()[:400]}\n"
    if for_fit:
        try:
            cand_terms = _candidate_terms(profile or {})
        except Exception:
            cand_terms = []
        summary = ", ".join(cand_terms[:20]) if cand_terms else "Unknown; no skills provided"
        state_text += f"Candidate strengths: {summary}\n"
    if profile:
        candidate = profile.get("candidate", {})
        state_text += "Candidate preferences: " + json.dumps({"residence": candidate.get("identity", {}).get("current_country"), "search": candidate.get("search_preferences", {}), "authorization": candidate.get("ats_screening_assertions", {})}) + "\n"
    if description:
        clean_desc = strip_html(description)
        lowered = clean_desc.lower()
        req_start = -1
        for marker in ("requirements", "qualifications", "what you'll need", "what you will need", "what you bring", "who you are", "about you", "experience required", "minimum qualifications", "basic qualifications"):
            idx = lowered.find(marker)
            if idx != -1 and (req_start == -1 or idx < req_start):
                req_start = idx
        if req_start > 150:
            snippet = clean_desc[req_start:req_start + 1500].strip()
        else:
            snippet = clean_desc[:1500].strip()
        state_text += f"Description Snippet:\n{snippet}\n"
    return state_text


def _jev_post(payload: dict[str, Any], api_key: str, timeout_seconds: float) -> dict[str, Any] | None:
    req = urllib.request.Request(
        _JEV_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    try:
        with open_url(req, timeout=timeout_seconds) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("answers", {}) if isinstance(data, dict) else None
    except Exception:
        return None


def _jev_cache_keys(title: str, description: str = "", location: str | None = None, guidance: str | None = None, country_code: str | None = None, comp_text: str | None = None, apply_url: str | None = None, page_text: str | None = None, policy_text: str | None = None, *, model: str, profile: dict) -> dict[str, tuple[dict, str]]:
    """Map each verdict kind to its (store, key). Single source of truth for cache lookups."""
    import hashlib as _hl
    _t = title.strip().lower()
    _d400 = (description or "")[:400].strip().lower()
    _d600 = (description or "")[:600].strip().lower()
    _loc = (location or "").strip().lower()
    skey = f"{_t}|{_d400}"
    fkey = f"{_t}|{_d600}"
    ekey = f"{_t}|{_d600}|{_loc}"
    gkey = f"{_t}|{_d400}|{_loc}"
    ckey = f"{skey}|{_hl.sha256(((guidance or '') + (country_code or '')).encode('utf-8')).hexdigest()[:12]}"
    _pkey = f"{gkey}|{_hl.sha256(((policy_text or '')[:300]).encode('utf-8')).hexdigest()[:12]}"
    _urlkey = (_hl.sha256(f"{(apply_url or '').strip().lower()}|{(page_text or '')[:400].strip().lower()}".encode("utf-8")).hexdigest()[:24])
    _ckey = f"{skey}|{_hl.sha256(((comp_text or '')[:300]).encode('utf-8')).hexdigest()[:12]}"
    keys = {
        "seniority": (_JEV_SENIORITY_CACHE, f"yoe-bands-v2|{skey}"), "fit": (_JEV_FIT_CACHE, fkey),
        "engagement": (_JEV_ENGAGEMENT_CACHE, ekey), "blocks": (_JEV_BLOCKS_CACHE, skey),
        "family": (_JEV_FAMILY_CACHE, skey), "geo": (_JEV_GEO_CACHE, _pkey),
        "visa_signal": (_JEV_SIGNALS_CACHE, skey + "|visa"),
        "offshore_signal": (_JEV_SIGNALS_CACHE, skey + "|offshore"),
        "relocation_signal": (_JEV_SIGNALS_CACHE, skey + "|relocation"),
        "link": (_JEV_LINK_CACHE, _urlkey + "|link"),
        "page_status": (_JEV_LINK_CACHE, _urlkey + "|page"),
        "comp": (_JEV_COMP_CACHE, _ckey),
        "country": (_JEV_MISC_CACHE, ckey + "|country"), "guidance": (_JEV_MISC_CACHE, ckey + "|guidance"),
    }
    candidate_context = json.dumps(profile.get("candidate", {}), sort_keys=True)
    context_key = _hl.sha256(candidate_context.encode()).hexdigest()[:16]
    return {
        kind: (store, _jev_model_cache_key(f"{key}|candidate:{context_key}", model))
        for kind, (store, key) in keys.items()
    }


def jev_verdicts(
    title: str,
    description: str = "",
    *,
    location: str | None = None,
    source_name: str = "",
    profile: dict | None = None,
    company: str | None = None,
    country_code: str | None = None,
    guidance: str | None = None,
    comp_text: str | None = None,
    apply_url: str | None = None,
    page_text: str | None = None,
    policy_text: str | None = None,
    want: tuple[str, ...] = ("seniority", "fit", "engagement", "blocks"),
    timeout_seconds: float = 8.0,
) -> dict[str, Any]:
    """ONE SystemOne call fetching every missing semantic verdict for a lead.

    Populates all verdict caches at once, so the per-lead cost is a single
    HTTP call no matter how many verdicts are needed. Returns the verdicts
    that are available (cached or freshly answered).
    """
    provider = analysis_provider()
    if provider == "off":
        return {}
    if provider in CLI_ANALYSIS_PROVIDERS:
        return cli_posting_verdicts([{
            "title": title, "description": description, "location": location,
            "source_name": source_name, "company": company, "country_code": country_code,
            "guidance": guidance, "comp_text": comp_text or description, "apply_url": apply_url,
            "page_text": page_text, "policy_text": policy_text,
        }], profile=profile, want=want)[0]
    _jev_cache_load()
    profile = _jev_candidate_profile(profile)
    model = _jev_model()
    api_key = os.environ.get("TYPESAFE_API_KEY")
    out: dict[str, Any] = {}
    if not api_key:
        return out
    if not (comp_text or "").strip():
        comp_text = description
    _cache_of = _jev_cache_keys(title, description, location, guidance, country_code, comp_text, apply_url, page_text, model=model, profile=profile)
    for kind in want:
        store, key = _cache_of[kind]
        if key in store:
            out[kind] = store[key]
    missing = [kind for kind in want if kind not in out]
    if not missing:
        return out

    questions: dict[str, Any] = {}
    residence = profile.get("candidate", {}).get("identity", {}).get("current_country") or "UNKNOWN"
    if "seniority" in missing:
        questions["seniority"] = {
            "type": "choice",
            "instructions": "Classify this software engineering role into exactly one experience band. Use the posting's explicit minimum required years as the primary signal, even when the title suggests another level. For a stated years range, use its minimum. Ignore years describing the existing team or optional/preferred experience. Bands are SDE_I <2; SDE_II 2 to <5; SENIOR 5 to <8; STAFF 8 to <12; PRINCIPAL 12+. When required years are unstated, use the title/scope signals in the criteria. Never invent years of experience.",
            "criteria": _SENIORITY_CRITERIA,
        }
    if "fit" in missing:
        questions["backend_fit"] = {
            "type": "choice",
            "instructions": "How well does this role match the explicitly configured candidate skills and desired roles? Missing facts are unknown.",
            "criteria": _FIT_CRITERIA,
        }
    if "engagement" in missing:
        questions["engagement"] = {
            "type": "choice",
            "instructions": "What engagement model does this remote posting offer for the configured candidate residence? Prefer explicit statements, but infer from invoice, payroll, EOR vendors, contract wording.",
            "criteria": _ENGAGEMENT_CRITERIA,
        }
    if "blocks" in missing:
        for barrier_key, barrier_ask in (
            ("visa_barrier", "visa"), ("work_barrier", "work"),
            ("clearance_barrier", "clearance"), ("location_barrier", "location"),
        ):
            questions[barrier_key] = {
                "type": "choice",
                "instructions": _BARRIER_QUESTIONS[barrier_key] + " Answer YES only if explicitly stated; otherwise NO.",
                "criteria": {"YES": "Explicitly stated.", "NO": "Not stated."},
            }
    if "family" in missing:
        questions["job_family"] = {
            "type": "choice",
            "instructions": "What job family is this role? Judge by the actual work described; generic description words must not convert non-coding roles into engineering.",
            "criteria": _FAMILY_CRITERIA,
        }
    if "geo" in missing:
        questions["geo_eligibility"] = {
            "type": "choice",
            "instructions": f"Can this role be performed from {residence}? Use RESIDENCE_CONFIRMED only with exact country evidence. Prefer explicit statements; a restriction written on the role itself always wins over company policy or board reputation.",
            "criteria": _GEO_CRITERIA,
        }
    if "visa_signal" in missing:
        questions["visa_signal"] = {
            "type": "choice",
            "instructions": "What does this posting state about visa or immigration sponsorship?",
            "criteria": _VISA_CRITERIA,
        }
    if "offshore_signal" in missing:
        questions["offshore_hiring"] = {
            "type": "choice",
            "instructions": "Does this posting accept offshore, relocating, or international candidates, or limit itself to local ones?",
            "criteria": _OFFSHORE_CRITERIA,
        }
    if "relocation_signal" in missing:
        questions["relocation_signal"] = {
            "type": "choice",
            "instructions": "What does this posting state about relocation support?",
            "criteria": _RELOCATION_CRITERIA,
        }
    if "link" in missing:
        questions["link_shape"] = {
            "type": "choice",
            "instructions": "Is the given application URL one stable individual job requisition, or a generic listing/careers/thread page?",
            "criteria": _LINK_CRITERIA,
        }
    if "page_status" in missing:
        questions["page_state"] = {
            "type": "choice",
            "instructions": "Does the fetched requisition page text show an open applyable role, or a closed/filled/expired one?",
            "criteria": _PAGE_CRITERIA,
        }
    if "comp" in missing:
        questions["comp_currency"] = {
            "type": "choice",
            "instructions": "In what currency is the stated pay? Choose the currency code, or UNSTATED if no pay is stated.",
            "criteria": {code: code for code in _CURRENCY_CHOICES},
        }
        questions["comp_interval"] = {
            "type": "choice",
            "instructions": "Over what interval is the stated pay quoted?",
            "criteria": {code: code for code in _INTERVAL_CHOICES},
        }
    if "country" in missing:
        questions["country_match"] = {
            "type": "choice",
            "instructions": f"Is this posting located in or hiring in {country_code or 'the target country'}?",
            "criteria": _COUNTRY_CRITERIA,
        }
    if "guidance" in missing:
        questions["guidance_fit"] = {
            "type": "choice",
            "instructions": "Does this role fit the given search guidance?",
            "criteria": _GUIDANCE_CRITERIA,
        }
    state_text = _jev_state_text(
        title, (page_text or description), location, source_name, profile,
        for_fit=("fit" in missing), company=company, country_code=country_code,
        guidance=guidance, comp_text=comp_text,
    )
    if policy_text and str(policy_text).strip():
        state_text += f"Company hiring policy:\n{str(policy_text).strip()[:800]}\n"
    if ("link" in missing or "page_status" in missing) and apply_url:
        state_text += f"Application URL: {apply_url.strip()}\n"
    answers = _jev_post({"model": model, "state": state_text, "questions": questions}, api_key, timeout_seconds)
    if not answers:
        return out

    def _store(kind: str, value: Any) -> None:
        store, key = _cache_of[kind]
        store[key] = value
        out[kind] = value

    if "seniority" in missing:
        choice = normalize_level(answers.get("seniority", {}).get("choice"))
        if choice in ("SDE_I", "SDE_II", "SENIOR", "STAFF", "PRINCIPAL"):
            _store("seniority", choice)
    if "fit" in missing:
        choice = answers.get("backend_fit", {}).get("choice")
        if choice in _FIT_SCORE_MAP:
            _store("fit", _FIT_SCORE_MAP[choice])
    if "engagement" in missing:
        choice = answers.get("engagement", {}).get("choice")
        if choice in _ENGAGEMENT_MAP:
            _store("engagement", _ENGAGEMENT_MAP[choice])
    if "blocks" in missing:
        present = {}
        for barrier_key, short in (
            ("visa_barrier", "visa"), ("work_barrier", "work"),
            ("clearance_barrier", "clearance"), ("location_barrier", "location"),
        ):
            choice = answers.get(barrier_key, {}).get("choice")
            if choice in ("YES", "NO"):
                present[short] = (choice == "YES")
        if len(present) == 4:
            present["reason"] = "Jev: posting-barrier verdicts (visa/work/clearance/location)."
            _store("blocks", present)
    if "family" in missing:
        choice = answers.get("job_family", {}).get("choice")
        if choice in _FAMILY_CRITERIA:
            _store("family", choice)
    if "geo" in missing:
        choice = answers.get("geo_eligibility", {}).get("choice")
        if choice in _GEO_CRITERIA:
            _store("geo", {"status": choice, "reason": f"Jev: geography verdict is {choice}."})
    _signals = [("visa_signal", "visa_signal", _VISA_CRITERIA), ("offshore_signal", "offshore_hiring", _OFFSHORE_CRITERIA), ("relocation_signal", "relocation_signal", _RELOCATION_CRITERIA)]
    for kind, answer_key, criteria in _signals:
        if kind in missing:
            choice = answers.get(answer_key, {}).get("choice")
            if choice in criteria:
                _store(kind, {"verdict": choice, "reason": f"Jev: {kind} is {choice}."})
    if "link" in missing:
        choice = answers.get("link_shape", {}).get("choice")
        if choice in _LINK_CRITERIA:
            _store("link", choice)
    if "page_status" in missing:
        choice = answers.get("page_state", {}).get("choice")
        if choice in _PAGE_CRITERIA:
            _store("page_status", choice)
    if "comp" in missing:
        currency = answers.get("comp_currency", {}).get("choice")
        interval = answers.get("comp_interval", {}).get("choice")
        if currency in _CURRENCY_CHOICES and interval in _INTERVAL_CHOICES:
            _store("comp", {"currency": None if currency == "UNSTATED" else currency,
                            "interval": interval,
                            "reason": f"Jev: pay in {currency}, quoted {interval}."})
    if "country" in missing:
        choice = answers.get("country_match", {}).get("choice")
        if choice in _COUNTRY_CRITERIA:
            _store("country", choice)
    if "guidance" in missing:
        choice = answers.get("guidance_fit", {}).get("choice")
        if choice in _GUIDANCE_CRITERIA:
            _store("guidance", choice)
    _jev_cache_touch()
    return out


def classify_level_jev(title: str, description: str = "", timeout_seconds: float = 8.0) -> str | None:
    """Seniority verdict via the unified Jev call (shared cache, one call per lead)."""
    return jev_verdicts(title, description, timeout_seconds=timeout_seconds, want=("seniority",)).get("seniority")


def score_role_fit_jev(title: str, description: str = "", profile: dict | None = None, timeout_seconds: float = 8.0) -> tuple[int, str] | None:
    """Backend-fit verdict via the unified Jev call (shared cache, one call per lead)."""
    return jev_verdicts(title, description, profile=profile, timeout_seconds=timeout_seconds, want=("fit",)).get("fit")


def classify_engagement_jev(title: str, description: str = "", location: str | None = None, source_name: str = "", timeout_seconds: float = 8.0) -> tuple[str, str, str] | None:
    """Engagement verdict via the unified Jev call (shared cache, one call per lead)."""
    return jev_verdicts(
        title, description, location=location, source_name=source_name,
        timeout_seconds=timeout_seconds, want=("engagement",),
    ).get("engagement")


def posting_blocks_jev(title: str, description: str = "", timeout_seconds: float = 8.0) -> dict[str, Any] | None:
    """Independent posting-barrier verdicts (visa/work/clearance/location) via the unified Jev call."""
    return jev_verdicts(title, description, timeout_seconds=timeout_seconds, want=("blocks",)).get("blocks")


def classify_family_jev(title: str, description: str = "", timeout_seconds: float = 8.0) -> str | None:
    """Job-family verdict via the unified Jev call."""
    return jev_verdicts(title, description, timeout_seconds=timeout_seconds, want=("family",)).get("family")


def geo_verdict_jev(title: str, description: str = "", location: str | None = None, policy_text: str | None = None, timeout_seconds: float = 8.0, profile: dict | None = None) -> dict[str, str] | None:
    """Geography verdict (India/global/APAC/restricted) via the unified Jev call."""
    return jev_verdicts(title, description, location=location, policy_text=policy_text, profile=profile, timeout_seconds=timeout_seconds, want=("geo",)).get("geo")


def sponsorship_signals_jev(title: str, description: str = "", timeout_seconds: float = 8.0) -> dict[str, dict[str, str]]:
    """Visa/offshore/relocation signal verdicts via the unified Jev call."""
    out = jev_verdicts(title, description, timeout_seconds=timeout_seconds, want=("visa_signal", "offshore_signal", "relocation_signal"))
    return {key: out[key] for key in ("visa_signal", "offshore_signal", "relocation_signal") if key in out}


def link_quality_jev(url: str, final_url: str | None = None, timeout_seconds: float = 8.0) -> str | None:
    """Exact-requisition vs generic-page verdict for URLs via the unified Jev call."""
    return jev_verdicts("", "", apply_url=url, page_text=final_url or "", timeout_seconds=timeout_seconds, want=("link",)).get("link")


def page_status_jev(page_text: str, url: str = "", timeout_seconds: float = 8.0) -> str | None:
    """Open vs closed verdict for a fetched requisition page via the unified Jev call."""
    if not (page_text or "").strip():
        return None
    return jev_verdicts("", page_text, apply_url=url, page_text=page_text, timeout_seconds=timeout_seconds, want=("page_status",)).get("page_status")


def comp_verdict_jev(text: str, timeout_seconds: float = 8.0) -> dict[str, str] | None:
    """Currency/interval verdict for compensation text via the unified Jev call."""
    return jev_verdicts("", text, comp_text=text, timeout_seconds=timeout_seconds, want=("comp",)).get("comp")


def country_verdict_jev(title: str, description: str = "", location: str | None = None, country_code: str | None = None, timeout_seconds: float = 8.0) -> str | None:
    """Target-country match verdict via the unified Jev call."""
    return jev_verdicts(title, description, location=location, country_code=country_code, timeout_seconds=timeout_seconds, want=("country",)).get("country")


def guidance_verdict_jev(title: str, description: str = "", guidance: str | None = None, timeout_seconds: float = 8.0) -> str | None:
    """Search-guidance fit verdict via the unified Jev call."""
    if not (guidance or "").strip():
        return None
    return jev_verdicts(title, description, guidance=guidance, timeout_seconds=timeout_seconds, want=("guidance",)).get("guidance")


def preclassify_roles_jev(
    items: list[tuple],
    *,
    profile: dict | None = None,
    source_name: str = "",
    max_workers: int = 8,
    timeout_seconds: float = 30.0,
    want: tuple[str, ...] = ("seniority", "fit", "engagement"),
    country_code: str | None = None,
    guidance: str | None = None,
) -> None:
    """Warm the unified Jev cache with ONE thread pool and ONE HTTP call per lead.

    Items are (title, description[, location[, source[, comp_text]]]) tuples. Leads whose
    wanted verdicts are already cached (memory or 48h disk cache) are skipped.
    """
    import concurrent.futures as _cf
    if not jev_enabled() or not items:
        return
    _jev_cache_load()
    profile = _jev_candidate_profile(profile)
    model = _jev_model()
    pending: list[tuple] = []
    seen: set[tuple[str, str, str]] = set()
    for item in items:
        title = (item[0] if len(item) > 0 else "") or "Software Engineer"
        desc = (item[1] if len(item) > 1 else "") or ""
        loc = item[2] if len(item) > 2 else None
        src = item[3] if len(item) > 3 else source_name
        comp = item[4] if len(item) > 4 else None
        dedupe = (title.strip().lower(), desc[:400].strip().lower(), (loc or "").strip().lower())
        if dedupe in seen:
            continue
        seen.add(dedupe)
        _keys = _jev_cache_keys(title, desc, loc, guidance, country_code, comp or desc, model=model, profile=profile)
        if any(kind in want and _keys[kind][1] not in _keys[kind][0] for kind in want):
            pending.append((title, desc, loc, src, comp))
    if not pending:
        return
    print(f"[JEV] Unified verdicts for {len(pending)} roles (workers={max_workers}, 1 call/role)...", flush=True)
    with _cf.ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = [
            ex.submit(copy_context().run, jev_verdicts, title, desc, location=loc, source_name=src, profile=profile, want=want, timeout_seconds=timeout_seconds, country_code=country_code, guidance=guidance, comp_text=(comp or desc))
            for title, desc, loc, src, comp in pending
        ]
        done, not_done = _cf.wait(futs, timeout=min(180, timeout_seconds * 4))
        print(f"[JEV] Done {len(done)}/{len(pending)}, {len(not_done)} timed out — cached verdicts apply...", flush=True)
        for fut in not_done:
            fut.cancel()
    jev_cache_save()


def classify_level(
    title: str,
    description: str = "",
    use_jev: bool = True,
    *,
    precomputed_verdicts: dict[str, Any] | None = None,
) -> str:
    """Jev-decided seniority. Without Jev the level is UNKNOWN (fail-closed):
    keyword guessing is exactly what misclassified roles.
    """
    if precomputed_verdicts is not None:
        return precomputed_verdicts.get("seniority") or "UNKNOWN"
    if use_jev and (jev_enabled() or analysis_provider() in CLI_ANALYSIS_PROVIDERS):
        jev_choice = classify_level_jev(title, description)
        if jev_choice:
            return jev_choice
    return "UNKNOWN"


_OFFICE_REQUIREMENT = re.compile(
    r"\b(?:you(?: will|['’]ll| must| are required to| are expected to)|"
    r"(?:candidates|employees) (?:must|are required to|are expected to))\s+"
    r"(?:report to [^.!?;]{0,90}? and )?(?:regularly )?"
    r"(?:work|be|spend \w+ days?)\s+(?:on[- ]?site|in[- ]person|(?:in|from|at) (?:the|our) office)\b"
    r"|\b(?:this|the) (?:position|role|job)\s+(?:is|will be)\s+(?:an? )?(?:hybrid|on[- ]?site|in[- ]person)\b"
    r"|\b(?:work (?:mode|model|type|arrangement)|workplace type)\s*:\s*(?:hybrid|on[- ]?site|in[- ]person)\b"
    r"|\b(?:\d+|one|two|three|four|five)\s+days?\s+(?:per (?:week|month)\s+)?"
    r"(?:in|at|from) (?:the|our) office\b"
    r"|\b(?:required|mandatory) (?:office|on[- ]?site|in[- ]person) (?:attendance|presence)\b"
    r"|\bwe work (?:in|from|at) our office\b",
    re.IGNORECASE,
)
_OPTIONAL_OFFICE = re.compile(
    r"\b(?:if you (?:choose|prefer)|at your discretion)\b"
    r"|\b(?:optional|voluntary|no) (?:mandatory )?(?:office|on[- ]?site|in[- ]person)\b"
    r"|\b(?:office|on[- ]?site|in[- ]person)\b[^.!?;]{0,25}?\b(?:is|are) (?:optional|voluntary|encouraged|not required)\b",
    re.IGNORECASE,
)
_REMOTE_ALTERNATIVE = re.compile(
    r"\b(?:this|the) (?:role|position|job) (?:can|may) be (?:performed|done|worked) (?:fully )?remotely\b"
    r"|\b(?:choose|option) (?:to work )?(?:fully|100%) remot(?:ely|e)\b"
    r"|\byou (?:can|may) work (?:fully remotely|remotely full[- ]time)\b"
    r"|(?:^|\b(?:work (?:mode|model|type|arrangement)|workplace type)\s*:\s*|"
    r"\b(?:this|the) (?:role|position|job) (?:is|will be) )"
    r"(?:(?:hybrid|on[- ]?site|in[- ]person)\s+or\s+(?:fully |100% )?remote|"
    r"(?:fully |100% )?remote\s+or\s+(?:hybrid|on[- ]?site|in[- ]person))(?=\s*(?:[.!?]|$))",
    re.IGNORECASE,
)
_REMOTE_CONDITION = re.compile(
    r"\b(?:after|following|once|if|when|where|unless|subject to|with (?:manager|management|prior) approval|"
    r"with approval|by approval|depending on|eligible|(?:one|two|three|four|five|\d+) days? per)\b",
    re.IGNORECASE,
)
_DESCRIPTION_BLOCK = re.compile(r"</?(?:p|div|li|ul|ol|br|tr|h[1-6])\b[^>]*>", re.IGNORECASE)


def _required_office_excerpt(description: str) -> str | None:
    blocks = [strip_html(block) for block in _DESCRIPTION_BLOCK.split(description)]
    clauses = re.split(r"(?<=[.!?;])\s+|\s+(?:but|however)\s+|\n", "\n".join(blocks), flags=re.IGNORECASE)
    if any(_REMOTE_ALTERNATIVE.search(clause) and not _REMOTE_CONDITION.search(clause) for clause in clauses):
        return None
    for clause in clauses:
        if (match := _OFFICE_REQUIREMENT.search(clause)) and not _OPTIONAL_OFFICE.search(clause):
            return clause if len(clause) <= 600 else match[0]
    return None


def evaluate_eligibility(
    title: str,
    description: str,
    country_code: str,
    visa_rules: dict[str, Any],
    is_open: bool,
    *,
    precomputed_verdicts: dict[str, Any] | None = None,
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate model verdicts and explicit work-mode evidence from the exact posting."""
    role_family = classify_job_family(title, description, precomputed_verdicts=precomputed_verdicts)
    level = classify_level(title, description, precomputed_verdicts=precomputed_verdicts)
    if precomputed_verdicts is not None:
        barriers = precomputed_verdicts.get("blocks") or {}
    else:
        try:
            barriers = posting_blocks_jev(title, description) or {}
        except Exception:
            barriers = {}
    if not isinstance(barriers, dict):
        barriers = {}
    reason = str(barriers.get("reason", "Posting barriers could not be determined."))
    reasons: list[str] = []
    gate_evidence: list[dict[str, Any]] = []

    def _fail(gate_name: str, code: str) -> str:
        reasons.append(code)
        gate_evidence.append({"gate": gate_name, "code": code, "excerpt": reason})
        return "FAIL"

    from workspace_runtime import authorization_context
    authorized, requires_sponsor = authorization_context(profile or {}, country_code)
    visa = _fail("visa_sponsorship", "EXPLICIT_NO_SPONSORSHIP") if barriers.get("visa") is True and authorized is not True else "PASS"
    if profile is not None and authorized is not True and requires_sponsor is None:
        visa = _fail("visa_sponsorship", "AUTHORIZATION_OR_SPONSORSHIP_UNKNOWN")
    work = _fail("work_authorization", "EXISTING_WORK_RIGHTS_REQUIRED") if barriers.get("work") is True and authorized is not True else "PASS"
    clearance = _fail("clearance_or_nationality", "CLEARANCE_OR_NATIONALITY_RESTRICTION") if barriers.get("clearance") is True else "PASS"
    residence = (profile or {}).get("candidate", {}).get("identity", {}).get("current_country", "")
    aliases = {market["name"].casefold(): code for code, market in COUNTRY_MARKETS.items()}
    aliases.update({"gb": "UK", "india": "IN"})
    residence = str(residence).strip()
    residence = aliases.get(residence.casefold(), residence.upper())
    country = country_code.upper()
    residence_match = "MATCH" if residence == country else classify_location_country(residence, country, visa_rules)
    location = _fail("candidate_location", "LOCAL_CANDIDATE_REQUIRED") if barriers.get("location") is True and residence_match != "MATCH" else "PASS"
    if analysis_provider() != "jev":
        if not isinstance(barriers.get("work"), bool) and authorized is not True:
            work = _fail("work_authorization", "WORK_RIGHTS_REQUIREMENTS_UNVERIFIED")
        if not isinstance(barriers.get("visa"), bool) and authorized is not True and visa == "PASS":
            visa = _fail("visa_sponsorship", "VISA_RESTRICTIONS_UNVERIFIED")
        if not isinstance(barriers.get("clearance"), bool):
            clearance = _fail("clearance_or_nationality", "CLEARANCE_REQUIREMENTS_UNVERIFIED")
        if not isinstance(barriers.get("location"), bool) and residence_match != "MATCH":
            location = _fail("candidate_location", "LOCATION_REQUIREMENTS_UNVERIFIED")
    work_modes = (profile or {}).get("candidate", {}).get("work_modes")
    known_foreign_residence = residence_match == "NO_MATCH" or (
        residence_match == "UNKNOWN" and residence in (COUNTRY_MARKETS.keys() | {"IN", "US"})
    )
    if (
        isinstance(work_modes, dict)
        and work_modes.get("reject_hybrid_or_in_person_relocation_roles") is True
        and country in COUNTRY_MARKETS
        and known_foreign_residence
        and (office_excerpt := _required_office_excerpt(description))
    ):
        code = "RELOCATION_WORK_MODE_CONFLICT"
        reasons.append(code)
        gate_evidence.append({"gate": "candidate_location", "code": code, "excerpt": office_excerpt})
        location = "FAIL"
    targets = (profile or {}).get("candidate", {}).get("employment", {}).get("target_levels") or list(TARGET_LEVELS)
    target_levels = {normalize_level(item) for item in targets}
    if "ALL" in targets: target_levels = TARGET_LEVELS

    result = {
        "role_family": "PASS" if role_family in TARGET_FAMILIES else "FAIL",
        "seniority": "PASS" if level in target_levels else "FAIL",
        "live_requisition": "PASS" if is_open else "FAIL",
        "visa_sponsorship": visa,
        "work_authorization": work,
        "clearance_or_nationality": clearance,
        "candidate_location": location,
        "reasons": reasons,
        "evidence": gate_evidence,
        "unresolved_questions": [],
    }
    if role_family not in TARGET_FAMILIES:
        result["reasons"].append(f"NON_TARGET_JOB_FAMILY:{role_family}")
    if level not in target_levels:
        result["reasons"].append(f"SENIORITY_NOT_TARGETED:{level}")
    if not is_open:
        result["reasons"].append("REQUISITION_NOT_OPEN")
    result["overall"] = "PASS" if all(result[name] == "PASS" for name in ("role_family", "seniority", "live_requisition", "visa_sponsorship", "work_authorization", "clearance_or_nationality", "candidate_location")) else "FAIL"
    return result


_SPONSORSHIP_POSITIVE_PATTERNS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"\bvisa sponsorship\s*(?::\s*|(?:is |will be )?)(?:available|provided|offered|supported|included)\b",
    r"\b(?:we|our company|the employer|this (?:role|position|job))\s+(?:(?:can|will)\s+)?(?:offer|provide|support|include)s?\s+visa sponsorship\b",
    r"\b(?:we|our company|the employer)\s+(?:(?:can|will)\s+)?sponsor(?:s)?\s+(?:[\w-]+\s+){0,6}visas?\b",
))
_NON_ASSERTIVE_SPONSORSHIP = re.compile(
    r"\b(?:whether|if)\s+(?:we\s+|visa sponsorship\b)|"
    r"\b(?:for|to)\s+(?:other (?:jobs|roles|positions)|(?:our )?(?:current|existing) employees)\b",
    re.IGNORECASE,
)


def explicit_visa_sponsorship_excerpt(description: str | None, *, negative: bool = False) -> str | None:
    """Return a literal exact-posting statement; model classifications are not evidence."""
    text = strip_html(description or "")
    if not text:
        return None
    if negative:
        patterns = SPONSORSHIP_DENIAL_PATTERNS
    else:
        # Contradictory posting text must be reviewed, not cherry-picked as positive.
        if any(pattern.search(text) for pattern in SPONSORSHIP_DENIAL_PATTERNS):
            return None
        patterns = _SPONSORSHIP_POSITIVE_PATTERNS
    for sentence in re.split(r"(?<=[.!?])\s+|\s*[\r\n]+\s*", text):
        sentence = sentence.strip()
        if not negative and (_NON_ASSERTIVE_SPONSORSHIP.search(sentence) or sentence.endswith("?")):
            continue
        if any(pattern.search(sentence) for pattern in patterns):
            return sentence[:600]
    return None


def assess_sponsorship(
    description: str,
    is_sponsor_capable: bool,
    posting_url: str,
    checked_at: str,
    employer_name: str | None,
    sponsor_source: str | None,
    capability_source_type: str = "official_sponsor_register",
    *,
    title: str = "",
    precomputed_verdicts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compose status from literal role evidence and verified legal-employer capability."""
    if precomputed_verdicts is not None:
        signals = {
            key: precomputed_verdicts[key]
            for key in ("visa_signal", "offshore_signal", "relocation_signal")
            if key in precomputed_verdicts
        }
    else:
        try:
            signals = sponsorship_signals_jev(title, description or "")
        except Exception:
            signals = {}
    # Jev-first: signals carry (verdict, reason); unknown/absent means no evidence either way.
    visa_signal = signals.get("visa_signal") or {}
    visa_choice = visa_signal.get("verdict", "UNKNOWN") if isinstance(visa_signal, dict) else str(visa_signal)
    offshore_choice = (signals.get("offshore_signal") or {}).get("verdict", "UNKNOWN")
    relocation_choice = (signals.get("relocation_signal") or {}).get("verdict", "UNKNOWN")
    evidence_items: list[dict[str, Any]] = []
    positive_excerpt = explicit_visa_sponsorship_excerpt(description)
    negative_excerpt = explicit_visa_sponsorship_excerpt(description, negative=True)
    if negative_excerpt:
        visa_status = "DENIED"
        evidence_items.append(evidence("exact_job_posting", posting_url, checked_at, "Exact posting explicitly excludes visa sponsorship.", negative_excerpt, "visa_sponsorship"))
    elif positive_excerpt:
        visa_status = "CONFIRMED"
        evidence_items.append(evidence("exact_job_posting", posting_url, checked_at, "Exact posting explicitly offers visa sponsorship.", positive_excerpt, "visa_sponsorship"))
    else:
        visa_status = "UNKNOWN"

    if offshore_choice == "DENIED":
        offshore_status = "DENIED"
        offshore_reason = (signals.get("offshore_signal") or {}).get("reason", "")
        if offshore_reason:
            evidence_items.append(evidence("exact_job_posting", posting_url, checked_at, "Posting analysis flags a local-candidate restriction.", offshore_reason, "offshore_hiring"))
    elif offshore_choice == "ACCEPTS":
        offshore_status = "ACCEPTS"
    else:
        offshore_status = "UNKNOWN"

    if relocation_choice == "NOT_PROVIDED":
        relocation_status = "NOT_PROVIDED"
        evidence_items.append(evidence("exact_job_posting", posting_url, checked_at, "Posting states that relocation assistance is unavailable.", (signals.get("relocation_signal") or {}).get("reason", ""), "relocation_assistance"))
    elif relocation_choice == "PROVIDED":
        relocation_status = "PROVIDED"
        evidence_items.append(evidence("exact_job_posting", posting_url, checked_at, "Posting offers relocation assistance.", (signals.get("relocation_signal") or {}).get("reason", ""), "relocation_assistance"))
    else:
        relocation_status = "UNKNOWN"

    capability = "CONFIRMED" if is_sponsor_capable and employer_name else "UNKNOWN"
    if is_sponsor_capable and sponsor_source and employer_name:
        evidence_items.append(evidence(capability_source_type, sponsor_source, checked_at, f"Exact legal employer '{employer_name}' has current employer-capability evidence.", evidence_type="employer_capability"))

    if visa_status == "DENIED" or offshore_status == "DENIED":
        status = "NO_SPONSORSHIP"
    elif visa_status == "CONFIRMED" and capability == "CONFIRMED":
        status = "ROLE_CONFIRMED"
    elif capability == "CONFIRMED":
        status = "EMPLOYER_CAPABLE"
    else:
        status = "UNKNOWN"

    unresolved = []
    if status == "EMPLOYER_CAPABLE":
        unresolved.append("Confirm whether this exact requisition will sponsor a candidate from their configured residence.")
    if visa_status == "CONFIRMED" and capability != "CONFIRMED":
        unresolved.append("Confirm the legal employing entity and its current sponsor capability.")
    if visa_choice == "CONFIRMED" and visa_status != "CONFIRMED":
        unresolved.append("The model marked sponsorship confirmed, but the exact posting has no explicit positive sponsorship statement.")
    if visa_choice == "DENIED" and visa_status != "DENIED":
        unresolved.append("The model marked sponsorship denied, but the exact posting has no explicit negative sponsorship statement.")
    return {
        "status": status,
        "visa_sponsorship": {"status": visa_status},
        "offshore_hiring": {"status": offshore_status},
        "relocation_assistance": {"status": relocation_status},
        "employer_capability": {"status": capability, "legal_employer_verified": bool(is_sponsor_capable)},
        "evidence": evidence_items,
        "unresolved_questions": unresolved,
    }


def _candidate_terms(profile: dict[str, Any]) -> list[str]:
    candidate = profile["candidate"]
    terms: set[str] = set()
    for values in candidate["technical_stack"].values():
        if isinstance(values, list):
            terms.update(str(value).lower() for value in values)
    terms.update({"distributed systems", "backend", "platform", "reliability", "fintech", "event-driven", "high availability", "microservices", "java", "golang", "go", "kafka", "aws", "kubernetes", "spring boot"})
    return sorted(term for term in terms if len(term) >= 3)


def score_record(
    record: dict[str, Any],
    profile: dict[str, Any],
    policy: dict[str, Any],
    *,
    precomputed_verdicts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Score a record. The role-fit component is Jev-decided; keyword overlap is
    display-only evidence (matched terms/claims) and never changes the score.

    ``fit.resume_similarity`` (Resume-Matcher-style TF-IDF cosine, stdlib only)
    is attached as additional display evidence. It never changes eligibility,
    gates, or ``fit.score`` so ``validate_job_records.ps1`` (components sum to
    score, weights total 100) keeps passing unchanged.
    """
    text = f"{record['title']} {record.get('description_text', '')}".lower()
    matched_terms = [term for term in _candidate_terms(profile) if term in text]
    claim_ids: list[str] = []
    for claim in profile["candidate"]["verified_claims"]:
        if any(term in text for term in claim.get("technologies", []) if len(term) >= 3) or any(token in text for token in ("latency", "availability", "cost", "throughput", "automation", "distributed")):
            claim_ids.append(claim["claim_id"])
    if precomputed_verdicts is not None:
        jev_fit = precomputed_verdicts.get("fit")
    else:
        try:
            jev_fit = score_role_fit_jev(record.get("title", ""), record.get("description_text", ""), profile)
        except Exception:
            jev_fit = None
    if jev_fit is not None:
        role_score, jev_reason = jev_fit
    else:
        role_score, jev_reason = 0, "Role-fit analysis unavailable."
    family = record["job_family"]
    if family not in TARGET_FAMILIES:
        role_score = 0
    status = record["sponsorship"]["status"]
    from workspace_runtime import authorization_context
    authorized, needs_sponsor = authorization_context(profile, record["country_code"])
    authorization_route = authorized is True and needs_sponsor is not True
    sponsorship_score = 25 if authorization_route or status == "ROLE_CONFIRMED" else 15 if status == "EMPLOYER_CAPABLE" else 0
    level = normalize_level(record["level"])
    target_levels = profile["candidate"].get("employment", {}).get("target_levels") or list(TARGET_LEVELS)
    seniority_score = 15 if level in {normalize_level(x) for x in target_levels} or "ALL" in target_levels else 0
    record_company = (record.get("company") or "").lower()
    history_companies = [str(item.get("company", "")).lower() for item in profile["candidate"].get("employment", {}).get("career_history", []) if isinstance(item, dict)]
    channels = profile["candidate"].get("search_preferences", {}).get("employer_channels", {})
    channel_match = next((name for name in channels if name.lower() == record_company), "")
    channel_score = 10 if channel_match else 4
    channel_reason = f"Alumni advantage: {channel_match}." if channel_match else "Direct application; no relationship evidence is assumed."
    salary = record.get("salary")
    compensation_score = 10 if isinstance(salary, dict) and salary.get("minimum") is not None and salary.get("maximum") is not None else 2
    freshness_score = 10
    components = {
        "role_and_domain_fit": {"score": role_score, "reason": f"{jev_reason} Matched verified terms: {', '.join(matched_terms[:8]) or 'none'}; related claims: {', '.join(claim_ids[:5]) or 'none'}."},
        "sponsorship_evidence": {"score": sponsorship_score, "reason": "Explicit country authorization; sponsorship evidence is not required for this route." if authorization_route else f"Status is {status}, based on stored posting and sponsor-register evidence."},
        "seniority_fit": {"score": seniority_score, "reason": f"Classified experience band is {level}; target bands are SDE 1, SDE 2, Senior Engineer, Lead / Staff, and Principal."},
        "candidate_channel_advantage": {"score": channel_score, "reason": channel_reason},
        "compensation_confidence": {"score": compensation_score, "reason": "Posting states a base range." if compensation_score == 10 else "No stated numeric base range was captured."},
        "freshness": {"score": freshness_score, "reason": "Exact requisition content was checked in this run."},
    }
    total = sum(component["score"] for component in components.values())
    try:
        from resume_similarity import resume_similarity as _resume_similarity
        similarity = _resume_similarity(record.get("title", ""), record.get("description_text", ""), profile)
    except Exception:
        similarity = {"score": 0.0, "cosine": 0.0, "overlap_terms": [], "method": "unavailable"}
    return {"score": total, "components": components, "matched_claim_ids": sorted(set(claim_ids)), "matched_terms": matched_terms, "resume_similarity": similarity}


def has_decisive_relocation_disqualifier(reasons: list[str]) -> bool:
    for reason in reasons:
        if reason in {
            "EXPLICIT_NO_SPONSORSHIP", "EXISTING_WORK_RIGHTS_REQUIRED",
            "CLEARANCE_OR_NATIONALITY_RESTRICTION", "LOCAL_CANDIDATE_REQUIRED",
            "SPONSORSHIP_OR_OFFSHORE_HIRING_DENIED",
            "RELOCATION_WORK_MODE_CONFLICT",
        }:
            return True
        gate, _, verdict = reason.partition(":")
        if gate == "NON_TARGET_JOB_FAMILY" and verdict in _FAMILY_CRITERIA and verdict != "UNKNOWN":
            return True
        if gate == "SENIORITY_NOT_TARGETED" and verdict in TARGET_LEVELS:
            return True
    return False


def make_record(
    *,
    company: str,
    legal_employer_name: str | None,
    requisition_id: str | None,
    title: str,
    country_code: str,
    location: str | None,
    apply_url: str,
    description: str,
    profile: dict[str, Any],
    policy: dict[str, Any],
    visa_rules: dict[str, Any],
    is_sponsor_capable: bool,
    sponsor_source: str | None,
    capability_source_type: str = "official_sponsor_register",
    source_name: str,
    original_url: str | None = None,
    posted_at: str | None = None,
    salary: dict[str, Any] | None = None,
    precomputed_verdicts: dict[str, Any] | None = None,
    analysis_unverified: bool = False,
    missing_analysis_evidence: list[str] | None = None,
    legal_employer_name_provided: bool | None = None,
) -> dict[str, Any]:
    checked_at = iso_now()
    # One unified Jev call warms every verdict the construction below needs;
    # classify/evaluate/score then hit cache. Jev decides, keywords don't.
    if precomputed_verdicts is None and analysis_provider() in CLI_ANALYSIS_PROVIDERS:
        precomputed_verdicts = cli_posting_verdicts([{
            "title": title, "description": description, "location": location, "company": company,
            "country_code": country_code, "apply_url": apply_url, "source_name": source_name,
        }], profile=profile, want=("seniority", "blocks", "family", "visa_signal", "offshore_signal", "relocation_signal", "fit"))[0]
        analysis_unverified = not {"seniority", "blocks", "family", "fit"}.issubset(precomputed_verdicts)
    elif precomputed_verdicts is None and jev_enabled():
        try:
            jev_verdicts(title, description, want=("seniority", "blocks", "family", "visa_signal", "offshore_signal", "relocation_signal", "fit"))
        except Exception:
            pass
    job_family = classify_job_family(title, description, precomputed_verdicts=precomputed_verdicts)
    level = classify_level(title, description, precomputed_verdicts=precomputed_verdicts)
    eligibility = evaluate_eligibility(
        title, description, country_code, visa_rules, True,
        precomputed_verdicts=precomputed_verdicts, profile=profile,
    )
    sponsorship = assess_sponsorship(
        description, is_sponsor_capable, apply_url, checked_at, legal_employer_name,
        sponsor_source, capability_source_type, title=title,
        precomputed_verdicts=precomputed_verdicts,
    )
    hard_disqualifiers = list(eligibility["reasons"])
    from workspace_runtime import authorization_context
    authorized, needs_sponsor = authorization_context(profile, country_code)
    sponsorship_needed = needs_sponsor is True or authorized is not True
    if sponsorship_needed and sponsorship["status"] == "NO_SPONSORSHIP" and "EXPLICIT_NO_SPONSORSHIP" not in hard_disqualifiers:
        hard_disqualifiers.append("SPONSORSHIP_OR_OFFSHORE_HIRING_DENIED")
    if analysis_unverified or (missing_analysis_evidence and not has_decisive_relocation_disqualifier(hard_disqualifiers)):
        eligibility["overall"] = "FAIL"
        eligibility["reasons"].append("POSTING_ANALYSIS_UNVERIFIED")
        eligibility["unresolved_questions"].extend(missing_analysis_evidence or [])
        hard_disqualifiers.append("POSTING_ANALYSIS_UNVERIFIED")
    record = JobRecord.observation(
        identity=relocation_identity(country_code, legal_employer_name, requisition_id, apply_url),
        company=company, legal_employer_name=legal_employer_name, requisition_id=requisition_id,
        title=title, job_family=job_family, location=location, level=level,
        channel=profile.get("candidate", {}).get("search_preferences", {}).get("employer_channels", {}).get(company, "Direct Application"),
        exact_apply_url=canonicalize_url(apply_url), link_quality="EXACT_REQUISITION",
        posting_status="OPEN", posted_at=posted_at, checked_at=checked_at,
        audit={"checked_at": checked_at, "result": "OPEN", "source": source_name, "final_url": canonicalize_url(apply_url)},
        eligibility=eligibility, sponsorship=sponsorship, hard_disqualifiers=sorted(set(hard_disqualifiers)),
        salary=salary, description=description,
        source={"name": source_name, "checked_at": checked_at, "original_url": original_url or apply_url},
    )
    record["candidate_requirements"] = {"work_authorized": authorized, "requires_sponsorship": needs_sponsor}
    if country_code in CATALOG_COUNTRIES:
        if legal_employer_name:
            record["source"]["legal_employer_name_provided"] = legal_employer_name_provided is not False
        record = with_implicit_sponsor(record)
    fit = score_record(record, profile, policy, precomputed_verdicts=precomputed_verdicts)
    allowed_statuses = set(policy["application_thresholds"]["allowed_sponsorship_statuses"])
    eligible = bool(
        eligibility["overall"] == "PASS"
        and (not sponsorship_needed or sponsorship["status"] in allowed_statuses)
        and not record["hard_disqualifiers"]
        and fit["score"] >= policy["application_thresholds"]["minimum_fit_score"]
    )
    return JobRecord.finalize(
        record, fit=fit, eligible=eligible, source=source_name,
        reasons=record["hard_disqualifiers"] + sponsorship["unresolved_questions"],
    )


def _split_trading_aliases(raw: str) -> list[str]:
    """Split 'X t/a Y' / 'X trading as Y' names without regex (sponsor alias plumbing)."""
    lowered = (raw or "").lower()
    for marker in (" t/a ", " trading as "):
        if marker in lowered:
            idx = lowered.find(marker)
            return [raw[:idx], raw[idx + len(marker):]]
    return []


def load_uk_sponsors(evidence_dir: Path) -> tuple[set[str], str | None]:
    import csv

    files = sorted(evidence_dir.glob("uk_sponsors_*.csv"), reverse=True)
    if not files:
        return set(), None
    sponsors: set[str] = set()
    with files[0].open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if "skilled worker" in (row.get("Route") or "").lower() and "a rating" in (row.get("Type & Rating") or "").lower():
                raw = row.get("Organisation Name", "")
                normalized = normalize_entity_name(raw)
                if normalized:
                    sponsors.add(normalized)
                for alias in _split_trading_aliases(raw):
                    part_norm = normalize_entity_name(alias)
                    if part_norm:
                        sponsors.add(part_norm)
    return sponsors, "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers"


def flag_uk_sponsor_affiliate(record: dict[str, Any], sponsor_lookup: Callable[[str], bool], sponsor_source: str | None) -> bool:
    """Annotate verified group-level evidence while preserving the role's eligibility verdict."""
    sponsorship = record["sponsorship"]
    url = urllib.parse.urlsplit(record.get("exact_apply_url") or "")
    if (
        record.get("country_code") != "UK" or normalize_entity_name(record.get("company")) != "meta"
        or url.scheme != "https" or url.hostname not in {"metacareers.com", "www.metacareers.com"}
        or normalize_entity_name(record.get("legal_employer_name")) not in {"", "meta"}
        or sponsorship.get("status") != "UNKNOWN" or not sponsor_source
        or {
            "EXPLICIT_NO_SPONSORSHIP", "EXISTING_WORK_RIGHTS_REQUIRED", "SPONSORSHIP_OR_OFFSHORE_HIRING_DENIED",
        }.intersection(record.get("hard_disqualifiers") or [])
        or not sponsor_lookup("Facebook UK") or sponsorship.get("sponsor_affiliate")
    ):
        return False

    sponsorship["sponsor_affiliate"] = {
        "licence_holder": "Facebook UK",
        "relationship_url": "https://find-and-update.company-information.service.gov.uk/company/06331310/persons-with-significant-control",
    }
    sponsorship["evidence"].append(evidence(
        "official_sponsor_register", sponsor_source, iso_now(),
        "Facebook UK, a Meta group company, is listed for Skilled Worker sponsorship. Confirm which entity employs this role.",
        evidence_type="employer_capability",
    ))
    return True


def load_registry(path: Path) -> dict[str, Any]:
    if path.exists():
        registry = read_json(path)
        if isinstance(registry, dict) and isinstance(registry.get("records"), dict):
            return registry
        raise ValueError(f"Existing job registry has an invalid structure: {path.name}")
    return {"version": "2.0.0", "updated_at": None, "records": {}}


def merge_into_registry(registry: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    existing = (registry.get("records") or {}).get(record["canonical_key"])
    if (
        existing and existing.get("application_eligible") is True
        and "POSTING_ANALYSIS_UNVERIFIED" in (record.get("hard_disqualifiers") or [])
        and record.get("posting_status") not in {"CLOSED", "EXPIRED", "RESTRICTED"}
    ):
        return existing
    return merge_record(registry, record, updated_at=iso_now())


def _parse_batch_key(name: str) -> tuple[str, int] | None:
    """Extract (raw_date, run_num) from dated batch filenames like xx_jobs_2026-09-20_run2.json."""
    date_part = ""
    for i in range(len(name) - 9):
        chunk = name[i:i + 10]
        if chunk[:4].isdigit() and chunk[4] == "-" and chunk[5:7].isdigit() and chunk[7] == "-" and chunk[8:].isdigit():
            date_part = chunk
            break
    if not date_part:
        return None
    run_num = 1
    lowered = name.lower()
    marker = date_part + "_run"
    idx = lowered.find(marker)
    if idx != -1:
        digits = ""
        for char in lowered[idx + len(marker):]:
            if char.isdigit():
                digits += char
            else:
                break
        if digits:
            run_num = int(digits)
    return (date_part, run_num)


_SAME_ROLE_CRITERIA = {
    "SAME_ROLE": "Same role/team/responsibilities, allowing reposts with reworded titles or new requisition IDs.",
    "DIFFERENT_ROLE": "Different roles, teams, locations, or seniority bands.",
}


def _pair_key(key_a: str, key_b: str) -> str:
    import hashlib as _hl
    first, second = sorted((key_a or "", key_b or ""))
    return "pair|" + _hl.sha256(f"{first}||{second}".encode("utf-8")).hexdigest()[:24]


class _RepostProviderUnavailable(Exception):
    pass


def same_role_jev(rec_a: dict[str, Any], rec_b: dict[str, Any], timeout_seconds: float = 8.0, *,
                  model: str | None = None, raise_on_unavailable: bool = False) -> str | None:
    """Pair verdict SAME_ROLE/DIFFERENT_ROLE, cached order-independently (disk-persisted)."""

    def _brief(rec: dict[str, Any]) -> str:
        return (
            f"Company: {rec.get('company', '')} | Title: {rec.get('title', '')} | "
            f"Location: {rec.get('location', '')} | Level: {rec.get('level', '')} | "
            f"Req: {rec.get('requisition_id', '')}\n{(rec.get('description_text') or '')[:800]}"
        )

    api_key = os.environ.get("TYPESAFE_API_KEY")
    if not api_key:
        return None
    model = _jev_model(model)
    _jev_cache_load()
    pkey = _pair_key(rec_a.get("canonical_key") or rec_a.get("job_id", ""), rec_b.get("canonical_key") or rec_b.get("job_id", ""))
    pkey = _jev_model_cache_key(pkey, model)
    if pkey in _JEV_MISC_CACHE:
        return _JEV_MISC_CACHE[pkey]
    state = f"Posting A:\n{_brief(rec_a)}\n\nPosting B:\n{_brief(rec_b)}\n"
    answers = _jev_post({"model": model, "state": state, "questions": {"same_role": {"type": "choice", "instructions": "Are these two postings the same role, allowing for reposts with reworded titles or new requisition IDs?", "criteria": _SAME_ROLE_CRITERIA}}}, api_key, timeout_seconds)
    if answers is None and raise_on_unavailable:
        raise _RepostProviderUnavailable
    choice = (answers or {}).get("same_role", {}).get("choice")
    if choice in _SAME_ROLE_CRITERIA:
        _JEV_MISC_CACHE[pkey] = choice
        _jev_cache_touch()
        return choice
    return None


_SKIP_FUZZY_EMPLOYERS = {"?", "unknown", "unknowncompany"}
_REPOST_FAILURE_MESSAGES = {
    "cli_not_found": "The selected CLI could not be found.",
    "unsupported_client": "The selected CLI cannot compare postings.",
    "authentication_failed": "Sign in to the selected CLI before comparing reposts.",
    "rate_limited": "The selected provider hit its usage limit.",
    "model_unavailable": "The selected model is unavailable to your CLI account.",
    "timeout": "The provider timed out.",
    "invalid_response": "The provider returned an unusable comparison.",
}


def cluster_repost_keys(entries: dict[str, dict[str, Any]], *, max_calls: int = 200,
                        timeout_seconds: float | None = None, repost_provider: str | None = None,
                        repost_model: str | None = None, repost_executable: str | None = None,
                        on_warning: Callable[[str], None] | None = None) -> dict[str, list[str]]:
    """Greedy single-pass clustering of canonical keys by employer.

    Each key is compared only against existing cluster representatives
    (newest-first), capped at max_calls comparisons. Past the cap, keys stay
    separate. Pair verdicts are disk-cached. Returns {rep_key: [member_keys]}.
    """
    provider = repost_provider if repost_provider is not None else ("jev" if jev_enabled() else "off")
    if provider not in CLI_ANALYSIS_PROVIDERS | {"jev"}:
        return {key: [key] for key in entries}
    groups: dict[str, list[str]] = {}
    for key, entry in entries.items():
        record = entry.get("record", {}) if isinstance(entry, dict) else {}
        employer = (record.get("canonical_employer_key") or normalize_entity_name(record.get("company")) or "?").lower()
        groups.setdefault(employer, []).append(key)
    if not any(len(keys) > 1 for employer, keys in groups.items() if employer not in _SKIP_FUZZY_EMPLOYERS):
        return {key: [key] for key in entries}
    use_cli = provider in CLI_ANALYSIS_PROVIDERS
    if use_cli:
        try:
            from . import cli_job_analysis
        except ImportError:
            import cli_job_analysis
    elif not os.environ.get("TYPESAFE_API_KEY"):
        if on_warning:
            on_warning("Repost matching needs a Typesafe API key. Only exact matches are shown.")
        return {key: [key] for key in entries}

    deadline = time.monotonic() + 45
    if timeout_seconds is None:
        timeout_seconds = 20.0 if use_cli else 8.0
    clusters: dict[str, list[str]] = {}
    calls = 0
    stop_reason = ""
    for employer, keys in groups.items():
        if employer in _SKIP_FUZZY_EMPLOYERS or len(keys) < 2:
            for key in keys:
                clusters[key] = [key]
            continue
        keys.sort(key=lambda k: entries[k].get("last_seen", ""), reverse=True)
        reps: list[str] = []
        for key in keys:
            placed = None
            for rep in reps:
                if stop_reason:
                    break
                if calls >= max_calls:
                    stop_reason = "Repost matching reached the comparison limit."
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    stop_reason = "Repost matching reached the time limit."
                    break
                calls += 1
                try:
                    first, second = entries[key]["record"], entries[rep]["record"]
                    if use_cli:
                        verdict = cli_job_analysis.compare_repost_pair(
                            first, second, provider=provider, model=repost_model, executable=repost_executable,
                            timeout_seconds=min(timeout_seconds, remaining),
                        )
                        failure = cli_job_analysis.analysis_failure()
                        if failure:
                            stop_reason = _REPOST_FAILURE_MESSAGES.get(failure, "The selected provider could not compare postings.")
                    else:
                        verdict = same_role_jev(first, second, min(timeout_seconds, remaining), model=repost_model, raise_on_unavailable=True)
                except Exception:
                    verdict = None
                    stop_reason = "The selected provider could not compare postings."
                if verdict == "SAME_ROLE":
                    placed = rep
                    break
            if placed is None:
                if not stop_reason:
                    reps.append(key)
                clusters[key] = [key]
            else:
                clusters[placed].append(key)
    if not use_cli:
        jev_cache_save()
    if stop_reason and on_warning:
        on_warning(f"{stop_reason} Some reposts may still appear separately.")
    return clusters


def _merge_repost_clusters(merged: dict[str, dict], newest_key: str, max_calls: int = 200, *,
                           repost_provider: str | None = None, repost_model: str | None = None,
                           repost_executable: str | None = None,
                           on_warning: Callable[[str], None] | None = None) -> dict[str, dict]:
    """Collapse fuzzy repost clusters: newest record wins, histories concatenate,
    runs_seen unions, merged member keys are preserved. Nothing is deleted —
    every member key stays listed on its representative."""
    clusters = cluster_repost_keys(
        merged, max_calls=max_calls, repost_provider=repost_provider, repost_model=repost_model,
        repost_executable=repost_executable, on_warning=on_warning,
    )
    collapsed: dict[str, dict] = {}
    for rep_key, members in clusters.items():
        if len(members) == 1:
            collapsed[rep_key] = merged[rep_key]
            continue
        rep = merged[rep_key]
        history: list[dict] = []
        runs: list[str] = []
        for member in members:
            entry = merged.get(member)
            if not entry:
                continue
            history.extend(entry.get("history", []))
            for run in entry.get("runs_seen", []):
                if run not in runs:
                    runs.append(run)
        runs.sort()
        history.sort(key=lambda h: (h.get("run", "") if isinstance(h, dict) else ""))
        collapsed[rep_key] = {
            "record": rep["record"],
            "first_seen": min([rep.get("first_seen", newest_key)] + [merged[m].get("first_seen", newest_key) for m in members if m in merged]),
            "last_seen": max([rep.get("last_seen", "")] + [merged[m].get("last_seen", "") for m in members if m in merged]),
            "runs_seen": runs,
            "history": history,
            "merged_keys": sorted(set(members)),
            "repost_count": len(set(members)),
        }
    return collapsed


def build_deduped_view(country_slug: str, jobs_dir: Path, *, fuzzy: bool = False, max_fuzzy_calls: int = 200,
                       repost_provider: str | None = None, repost_model: str | None = None,
                       repost_executable: str | None = None) -> dict:
    """Merge ALL dated batches for a country slug, newest record wins per canonical_key.

    Returns {"batches": [batch_keys oldest->newest], "newest": key, "records": {key: merged_entry}}.
    Each merged entry holds record (newest version), first_seen, last_seen, runs_seen,
    history [(run, posting_status, sponsorship_status, fit_score, eligible)], and delta label.
    Delta labels: NEW, CARRIED, RESCORED, REOPENED, REPOSTED, CLOSED, DROPPED_FROM_LATEST.

    With fuzzy=True, a provider pair-verdict pass additionally collapses reposts
    (same role, new requisition ID) within one employer. Merged clusters keep
    the newest record, concatenate histories, union runs_seen, and list
    merged_keys; their delta becomes REPOSTED when the newest sighting is in
    the latest batch. Pair verdicts are disk-cached. A partial comparison may
    include a repost_warning alongside the records.
    """
    slug = country_slug.lower()
    files = sorted(jobs_dir.glob(f"{slug}_jobs_*.json"))
    ordered: list[tuple[tuple[str, int], Path]] = []
    for f in files:
        parsed = _parse_batch_key(f.name)
        if parsed:
            ordered.append((parsed, f))
    ordered.sort(key=lambda x: (x[0][0], x[0][1]))
    batch_keys: list[str] = []
    for (raw, num), f in ordered:
        bk = f"{raw}_run{num}" if (num > 1 or any(n > 1 for (rr, n), _f in ordered if rr == raw)) else raw
        # Normalize: run1 without suffix stays raw for backward compat
        if num == 1 and not f.name.endswith(f"_run1.json"):
            bk = raw
        batch_keys.append(bk)
    merged: dict[str, dict] = {}
    newest_key = batch_keys[-1] if batch_keys else ""
    for bk, ((raw, num), f) in zip(batch_keys, ordered):
        try:
            data = read_json(f)
        except Exception:
            continue
        if not isinstance(data, list):
            continue
        for r in data:
            if not isinstance(r, dict):
                continue
            key = JobRecord.dedupe_key(r)
            if not key:
                continue
            entry = merged.get(key)
            hist_item = JobRecord.observation_summary(r, bk)
            if entry is None:
                merged[key] = {"record": r, "first_seen": bk, "last_seen": bk, "runs_seen": [bk], "history": [hist_item]}
            else:
                entry["record"] = r
                entry["last_seen"] = bk
                if bk not in entry["runs_seen"]:
                    entry["runs_seen"].append(bk)
                entry["history"].append(hist_item)
    # Delta classification against newest run
    newest_keys = set()
    if ordered:
        try:
            _nd = read_json(ordered[-1][1])
            if isinstance(_nd, list):
                for r in _nd:
                    if isinstance(r, dict):
                        k = JobRecord.dedupe_key(r)
                        if k:
                            newest_keys.add(k)
        except Exception:
            pass
    repost_warnings: list[str] = []
    if fuzzy and len(merged) > 1:
        merged = _merge_repost_clusters(
            merged, newest_key, max_calls=max_fuzzy_calls, repost_provider=repost_provider,
            repost_model=repost_model, repost_executable=repost_executable, on_warning=repost_warnings.append,
        )
    for key, e in merged.items():
        hist = e["history"]
        last = hist[-1]
        in_newest = key in newest_keys or any(
            isinstance(h, dict) and h.get("run") == newest_key for h in hist
        )
        if not in_newest:
            e["delta"] = "DROPPED_FROM_LATEST"
        elif len(e["runs_seen"]) == 1 and e["first_seen"] == newest_key and len(e.get("merged_keys", [key])) == 1:
            e["delta"] = "NEW"
        elif last["posting_status"] in ("CLOSED", "EXPIRED"):
            e["delta"] = "CLOSED"
        elif len(e.get("merged_keys", [key])) > 1 and e["last_seen"] == newest_key:
            e["delta"] = "REPOSTED"
        elif len(hist) >= 2 and hist[-2]["posting_status"] in ("CLOSED", "EXPIRED") and last["posting_status"] == "OPEN":
            e["delta"] = "REOPENED"
        elif len(hist) >= 2 and (abs((last["fit"] or 0) - (hist[-2]["fit"] or 0)) >= 5 or last["sponsorship"] != hist[-2]["sponsorship"]):
            e["delta"] = "RESCORED"
        else:
            e["delta"] = "CARRIED"
    result = {"batches": batch_keys, "newest": newest_key, "records": merged, "fuzzy": fuzzy}
    if repost_warnings:
        result["repost_warning"] = repost_warnings[0]
    return result


def registry_records(registry: dict[str, Any], country_code: str | None = None) -> list[dict[str, Any]]:
    records = list(registry.get("records", {}).values())
    if country_code:
        records = [record for record in records if record.get("country_code") == country_code.upper()]
    return records


def markdown_report(records: list[dict[str, Any]], manifest: dict[str, Any], country_code: str) -> str:
    eligible = [record for record in records if record.get("application_eligible")]
    eligible.sort(key=lambda item: item["fit"]["score"], reverse=True)
    held = [record for record in records if not record.get("application_eligible")]
    status_counts: dict[str, int] = {}
    for record in records:
        status = record["sponsorship"]["status"]
        status_counts[status] = status_counts.get(status, 0) + 1
    completed = manifest.get("completed", False)
    outcome = "complete" if completed else "partial"
    lines = [
        f"# {country_code} Evidence-Based Job Search ({date_today()})",
        "",
        f"**Run status:** {outcome}",
        f"**Exact requisitions inspected:** {manifest.get('exact_requisitions_inspected', 0)}",
        f"**Application-eligible:** {len(eligible)}",
        f"**Stopping reason:** {manifest.get('stopping_reason', 'not recorded')}",
        "",
        "## Sponsorship distribution",
        "",
        "| Status | Count |",
        "|---|---:|",
        *[f"| {status} | {count} |" for status, count in sorted(status_counts.items())],
        "",
        f"## Application-eligible roles ({len(eligible)})",
        "",
        "| Company | Role | Level | Sponsorship | Score | Evidence | Apply |",
        "|---|---|---|---|---:|---|---|",
    ]
    for record in eligible:
        sponsor_evidence = next((item for item in record["sponsorship"]["evidence"] if item.get("evidence_type") == "visa_sponsorship"), None)
        evidence_summary = sponsor_evidence.get("excerpt", sponsor_evidence["summary"]) if sponsor_evidence else "Employer capability only; confirmation required."
        lines.append(f"| {record['company']} | {record['title']} | {record['level']} | `{record['sponsorship']['status']}` | {record['fit']['score']} | {evidence_summary[:120]} | [Posting]({record['exact_apply_url']}) |")
    lines.extend(["", f"## Held or rejected roles ({len(held)})", "", "| Company | Role | Status | Reason |", "|---|---|---|---|"])
    for record in sorted(held, key=lambda item: (item["company"], item["title"])):
        reason = "; ".join(record.get("hard_disqualifiers", []) or record["sponsorship"].get("unresolved_questions", []) or ["Below threshold or incomplete evidence"])
        lines.append(f"| {record['company']} | {record['title']} | `{record['posting_status']}` / `{record['sponsorship']['status']}` | {reason[:180]} |")
    lines.extend(["", "## Source coverage", "", "| Source | URL | Type | Coverage status | Exact roles forwarded | Notes |", "|---|---|---|---|---:|---|"])
    for source in manifest.get("source_coverage", []):
        lines.append(f"| {source['name']} | {source['url']} | {source['type']} | {source['status']} | {source.get('forwarded', 0)} | {source.get('notes', '')} |")
    return "\n".join(lines) + "\n"


def get_next_run_number(base_dir: Path, prefix: str, date_str: str, ext: str = ".json") -> int:
    """Determine the next sequential run number for a date.

    If a legacy unnumbered file exists ({prefix}_{date_str}{ext}), it is counted as run 1.
    If run files exist ({prefix}_{date_str}_run{N}{ext}), the next number is max(N) + 1.
    If no files exist, returns 1.
    """
    base_dir.mkdir(parents=True, exist_ok=True)
    want_prefix = f"{prefix}_{date_str}".lower()
    want_plain = f"{want_prefix}{ext}".lower()
    want_reval = f"{want_prefix}_revalidated{ext}".lower()
    want_run = f"{want_prefix}_run".lower()
    existing_runs: list[int] = []
    for p in base_dir.iterdir():
        if not p.is_file():
            continue
        lowered = p.name.lower()
        if lowered == want_plain or lowered == want_reval:
            existing_runs.append(1)
        elif lowered.startswith(want_run) and lowered.endswith(ext.lower()):
            digits = ""
            for char in lowered[len(want_run):]:
                if char.isdigit():
                    digits += char
                else:
                    break
            if digits:
                existing_runs.append(int(digits))
    return max(existing_runs) + 1 if existing_runs else 1


def resolve_run_paths(
    jobs_dir: Path,
    country_slug: str,
    date_str: str,
    run_number: int | None = None,
    reports_dir: Path | None = None,
    runs_dir: Path | None = None,
) -> dict[str, Any]:
    """Resolve coordinated run file paths for jobs data, run manifest, and markdown/html reports.

    Returns:
        dict with keys:
            - run_number: int (e.g. 1, 2)
            - run_suffix: str ('run1', 'run2')
            - date_run_str: str ('2026-09-20_run1')
            - jobs_path: Path
            - manifest_path: Path
            - report_path: Path
            - html_path: Path
    """
    jobs_dir.mkdir(parents=True, exist_ok=True)
    if run_number is None:
        allocation_lock = jobs_dir / f".{country_slug}_jobs_{date_str}_allocation"
        with json_file_lock(allocation_lock):
            run_number = get_next_run_number(jobs_dir, f"{country_slug}_jobs", date_str, ".json")
            run_suffix = f"run{run_number}"
            date_run_str = f"{date_str}_{run_suffix}"
            jobs_path = jobs_dir / f"{country_slug}_jobs_{date_run_str}.json"
            # Reserve the path so two concurrent discovery workers never select
            # the same sequence number. An interrupted reservation is a valid
            # empty batch and can be replaced by a later retry or skipped run.
            write_json(jobs_path, [])
    else:
        run_suffix = f"run{run_number}"
        date_run_str = f"{date_str}_{run_suffix}"
        jobs_path = jobs_dir / f"{country_slug}_jobs_{date_run_str}.json"

    manifest_dir = runs_dir or (jobs_dir.parent / "runs")
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / f"{country_slug}_{date_run_str}_discovery.json"

    rep_dir = reports_dir or (jobs_dir.parent.parent / "reports" / country_slug)
    rep_dir.mkdir(parents=True, exist_ok=True)
    report_path = rep_dir / f"{date_run_str}_jobs.md"
    html_path = rep_dir / f"{date_run_str}_jobs.html"

    return {
        "run_number": run_number,
        "run_suffix": run_suffix,
        "date_run_str": date_run_str,
        "jobs_path": jobs_path,
        "manifest_path": manifest_path,
        "report_path": report_path,
        "html_path": html_path,
    }
