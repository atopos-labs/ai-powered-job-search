#!/usr/bin/env python3
"""Job Search Mission Control - FastAPI Backend.

Provides REST and SSE endpoints to:
1. Search, filter, and inspect canonical job records.
2. Launch and stream live background runs of discovery and audit scripts.
3. Track application checkpoints and funnel status.
4. Generate tailored recruiter outreach and screening answers.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import ipaddress
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import tempfile
import time
import uuid
from urllib.parse import urlsplit, urlencode
from types import SimpleNamespace
from pathlib import Path
from typing import Annotated, Any, AsyncGenerator, Dict, List, Optional

from fastapi import APIRouter, FastAPI, Header, HTTPException, Query, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles

# Establish the pipeline script import path before loading backend services.
# Several existing pipeline modules are also CLI entry points with bare imports.
ROOT = Path(__file__).resolve().parent.parent
PIPELINE_SCRIPTS = ROOT / "pipeline" / "scripts"
if str(PIPELINE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(PIPELINE_SCRIPTS))

from workspace_runtime import initialize_workspace, is_demo
PIPELINE_ROOT = initialize_workspace()

from backend.repositories.job_repository import JobRepository, RepositoryStateError
from backend.schemas import (
    ApplicationAutofillV2Request,
    ApplicationAutofillV2Response,
    AutofillLaunchResolutionRequest,
    BulkUpdateStatusRequest,
    CorrectRecruiterResponseRequest,
    CorrectApplicationEventRequest,
    GenerateOutreachRequest,
    ImportedRoleVerificationSaveRequest,
    ManualJobImportRequest,
    ManualJobLinkBulkPreviewRequest,
    ManualJobLinkImportRequest,
    ManualJobLinkPreviewRequest,
    CapturedJobPreviewRequest,
    CapturedJobImportRequest,
    ChromeExtensionPairRequest,
    ChromeExtensionConnectionDecision,
    ChromeExtensionAppliedRequest,
    ChromeExtensionPreparationRequest,
    ChromeExtensionPreviewRequest,
    PreferenceFeedbackRequest,
    ManualJobMetadataRefreshRequest,
    RunSkillRequest,
    SavedSearchPresetRequest,
    UpdateSavedSearchPresetRequest,
    RecordSourceHealthEventRequest,
    RecordRecruiterResponseRequest,
    MarkSearchReviewedRequest,
    SaveOutreachDraftRequest,
    UpdateApplicationTrackingRequest,
    UpdateStatusRequest,
    UpdateRoleDispositionRequest,
)
from backend.services.application_autofill import ApplicationAutofillService, DEVTOOLS_MCP_COMMON_ARGS, prepare_devtools_mcp
from backend.services.chrome_extension import ChromeExtensionService
from backend.services.extension_package import EXTENSION_ID, build_extension_zip, configured_store_id
from backend.services import discovery_results
from backend.services.agent_commands import CODEX_DISCOVERY_BROWSER_TOOLS, build_agent_command
from pipeline.scripts.opencode_cli import configure_opencode, opencode_command, resolve_opencode
from backend.services.cli_artifacts import cleanup_session_outputs
from backend.services.application_status import (
    application_status_for_ui as _application_status_for_ui,
    canonical_application_status as _canonical_application_status,
    compute_funnel_metrics as _compute_funnel_metrics,
    matches_application_status_filter as _matches_application_status_filter,
    normalize_application_status_input as _normalize_application_status_input,
)
from backend.services.configuration import ConfigurationError, ConfigurationService
from backend.services.model_options import provider_model_options
from backend.services.settings import DEFAULT_APP_SETTINGS
from backend.services.manual_job_import import ManualJobImportService, ManualJobImportError
from backend.services.imported_role_verification import ImportedRoleVerificationService
from backend.services.market_scope import scope_market_records
from pipeline.schemas.markets import MARKETS
from backend.services.preparation_eligibility import preparation_block
from backend.services.job_signals import job_signal, SIGNAL_PATTERN, SIGNAL_PRIORITY
from backend.http_errors import map_state_errors, map_value_key_errors, register_service_error_handlers
from backend.services.saved_search_presets import SavedSearchPresetsService
from backend.services.source_health import SourceHealthService
from backend.services.search_diff import SearchDiffService
from backend.services.outcome_funnel import build_outcome_funnel, is_confirmed_submission_event
from backend.services.preference_feedback import PreferenceFeedbackService

# External tooling (IDE preview panes, browser extensions) polls
# /ws?clientId=... against this origin every second. There is no WS
# service here, so drop those lines from uvicorn's access and error logs
# to keep the server log clean and readable. Real /api traffic is still logged.
class _WsAccessLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            return "/ws" not in msg and "WebSocket" not in msg
        except Exception:
            return True


logging.getLogger("uvicorn.access").addFilter(_WsAccessLogFilter())
logging.getLogger("uvicorn.error").addFilter(_WsAccessLogFilter())

import job_pipeline as pipeline_api
from audit_job_urls import audit_record, fetch_details as fetch_job_details, fetch_job_metadata
from job_pipeline import (
    date_today,
    recover_json_transactions,
    commit_json_transaction_locked,
    iso_now,
    level_matches_requested,
    load_registry,
    load_uk_sponsors,
    normalize_entity_name,
    read_json,
    registry_records,
    write_json,
    with_json_locks,
)
from backend.services.discovery_process_ownership import (
    DISCOVERY_CREATION_FLAGS,
    attach_process_tree,
    close_job_handles,
)
from backend.services.discovery_run_outcomes import discovery_report, summarize_discovery_outcome
from backend.services.discovery_run_state import DiscoveryRunStateStore, analysis_metadata

logger = logging.getLogger(__name__)

job_repository = JobRepository(PIPELINE_ROOT, pipeline_api)
preference_feedback_service = PreferenceFeedbackService(PIPELINE_ROOT, pipeline_api)
configuration_service = ConfigurationService(PIPELINE_ROOT)
application_autofill_service = ApplicationAutofillService(PIPELINE_ROOT, configuration_service)
CHROME_EXTENSION_ID = os.environ.get("MISSION_CONTROL_CHROME_EXTENSION_ID", EXTENSION_ID)
CHROME_EXTENSION_ORIGIN = f"chrome-extension://{CHROME_EXTENSION_ID}"
CHROME_EXTENSION_IDS = frozenset(filter(None, (CHROME_EXTENSION_ID, configured_store_id(ROOT))))
CHROME_EXTENSION_ORIGINS = frozenset(f"chrome-extension://{item_id}" for item_id in CHROME_EXTENSION_IDS)

def _analysis_environment(provider: str, settings: dict[str, Any]) -> dict[str, str]:
    executable = ""
    model = ""
    if provider == "gemini":
        executable = (
            str(settings.get("gemini_analysis_cli_path") or "").strip()
            or (shutil.which("gemini.cmd") if sys.platform == "win32" else None)
            or shutil.which("gemini")
            or "gemini"
        )
        model = str(settings.get("gemini_analysis_model") or "").strip()
    elif provider == "jev":
        model = settings.get("jev_model", DEFAULT_APP_SETTINGS["jev_model"]).strip()
    elif provider in {"codex", "opencode"}:
        executable = configuration_service.resolve_cli(provider, settings)
        key = f"{provider}_model"
        model = settings.get(key, DEFAULT_APP_SETTINGS[key]).strip()
    return {
        "JOB_SEARCH_ANALYSIS_PROVIDER": provider,
        "JOB_SEARCH_ANALYSIS_MODEL": model,
        "JOB_SEARCH_ANALYSIS_EXECUTABLE": executable,
    }


def _saved_posting_analysis():
    settings = configuration_service.load()["app_settings"]
    return pipeline_api.analysis_settings(_analysis_environment(settings.get("default_url_audit_engine", DEFAULT_APP_SETTINGS["default_url_audit_engine"]), settings))


def _read_job_link_metadata(record: dict[str, Any]) -> dict[str, Any]:
    with _saved_posting_analysis():
        return fetch_job_metadata(record)


def _read_job_link_details(record: dict[str, Any]):
    with _saved_posting_analysis():
        return fetch_job_details(record)


manual_job_import_service = ManualJobImportService(job_repository, pipeline_api, _read_job_link_details, _read_job_link_metadata)
chrome_extension_service = ChromeExtensionService(
    PIPELINE_ROOT,
    pipeline_api,
    CHROME_EXTENSION_ID,
    manual_job_import_service,
    application_autofill_service,
    lambda job_id: get_job(job_id),
    lambda job, engine, attach, **options: _launch_application_for_job(job, engine, attach, **options),
)
saved_search_presets_service = SavedSearchPresetsService(PIPELINE_ROOT)
source_health_service = SourceHealthService(PIPELINE_ROOT, job_repository)
search_diff_service = SearchDiffService(PIPELINE_ROOT, job_repository, lambda key, country: _search_diff_roles(key, country))


def _build_imported_role_audit(record: Dict[str, Any], metadata: Dict[str, Any]) -> Dict[str, Any]:
    """Run the canonical UK policy audit against one already-fetched posting."""
    from candidate_config import load_candidate_profile

    profile = load_candidate_profile(PIPELINE_ROOT / "config")
    policy = read_json(PIPELINE_ROOT / "config" / "search_policy.json")
    visa_rules = read_json(PIPELINE_ROOT / "config" / "visa_rules.json")
    sponsor_names, sponsor_source = load_uk_sponsors(PIPELINE_ROOT / "jobs" / "evidence")
    company = str(metadata.get("company") or record.get("company") or "").strip()
    legal_candidate = str(record.get("legal_employer_name") or (company if not metadata.get("company_inferred") else "") or "").strip()
    legal_verified = bool(legal_candidate and normalize_entity_name(legal_candidate) in sponsor_names)
    audit_input = dict(record)
    audit_input.update({
        "company": company or record.get("company"),
        "legal_employer_name": legal_candidate if legal_verified else None,
        "title": str(metadata.get("title") or "").strip(),
        "description_text": str(metadata.get("description") or "").strip(),
        "exact_apply_url": record.get("exact_apply_url"),
    })
    with _saved_posting_analysis():
        updated, _status = audit_record(
            audit_input, profile, policy, visa_rules, sponsor_names, sponsor_source,
            fetched_metadata=metadata,
        )
    if _status in {"CHECK_FAILED", "REACHABLE"}:
        return {"record": updated}
    updated["link_quality"] = "EXACT_REQUISITION"
    updated["legal_employer_name"] = legal_candidate if legal_verified else None
    updated.setdefault("source", {})
    if not isinstance(updated["source"], dict):
        updated["source"] = {}
    updated["source"]["verification"] = {
        "source": metadata.get("metadata_source") or "exact_posting",
        "company_inferred": bool(metadata.get("company_inferred")),
        "legal_employer_verified": legal_verified,
    }

    blocks: list[str] = []
    sponsorship = updated.get("sponsorship") if isinstance(updated.get("sponsorship"), dict) else {}
    unresolved = sponsorship.get("unresolved_questions")
    if not isinstance(unresolved, list):
        unresolved = []
        sponsorship["unresolved_questions"] = unresolved
    from workspace_runtime import authorization_context
    authorized, needs_sponsor = authorization_context(profile, record.get("country_code", "UK"))
    sponsorship_needed = needs_sponsor is True or authorized is not True
    if sponsorship_needed and not legal_verified:
        blocks.append("LEGAL_EMPLOYER_UNVERIFIED")
        unresolved.append("The posting's legal employer did not match a current UK sponsor-register entry.")
    visa = sponsorship.get("visa_sponsorship") if isinstance(sponsorship.get("visa_sponsorship"), dict) else {}
    if sponsorship_needed and (visa.get("status") != "CONFIRMED" or sponsorship.get("status") != "ROLE_CONFIRMED"):
        blocks.append("ROLE_SPONSORSHIP_NOT_CONFIRMED")
        unresolved.append("Role-level visa sponsorship is not explicitly confirmed by this posting and a verified sponsor employer.")
    updated["sponsorship"] = sponsorship
    disqualifiers = set(updated.get("hard_disqualifiers") or [])
    disqualifiers.update(blocks)
    updated["hard_disqualifiers"] = sorted(disqualifiers)
    eligibility = updated.get("eligibility") if isinstance(updated.get("eligibility"), dict) else {}
    if blocks:
        eligibility["overall"] = "FAIL"
        reasons = eligibility.get("reasons")
        if not isinstance(reasons, list):
            reasons = []
            eligibility["reasons"] = reasons
        reasons.extend(blocks)
    updated["eligibility"] = eligibility
    threshold = policy["application_thresholds"]
    fit_score = (updated.get("fit") or {}).get("score", 0)
    updated["application_eligible"] = bool(
        updated.get("posting_status") == "OPEN"
        and eligibility.get("overall") == "PASS"
        and (not sponsorship_needed or (sponsorship.get("status") == "ROLE_CONFIRMED"
             and visa.get("status") == "CONFIRMED" and legal_verified))
        and not updated["hard_disqualifiers"]
        and isinstance(fit_score, (int, float))
        and fit_score >= threshold["minimum_fit_score"]
    )
    history = updated.get("decision_history")
    if isinstance(history, list) and history and isinstance(history[-1], dict):
        history[-1]["application_eligible"] = updated["application_eligible"]
        history[-1]["reasons"] = sorted(set([*(history[-1].get("reasons") or []), *blocks]))
    return {"record": updated}


imported_role_verification_service = ImportedRoleVerificationService(
    job_repository, pipeline_api, _read_job_link_metadata, _build_imported_role_audit,
)

app = FastAPI(
    title="Job Search API",
    description="Single-user local job search and application tracking",
    version="1.0.0",
)


@app.on_event("startup")
async def recover_pending_local_transactions() -> None:
    try:
        recovered = recover_json_transactions(PIPELINE_ROOT)
        if recovered:
            logging.warning("Recovered %s interrupted local data transaction(s).", recovered)
        _restore_discovery_runs()
        application_autofill_service.preparation_state.recover_interrupted()
        chrome_extension_service.recover_operations()
    except Exception as exc:
        logging.exception("Mission Control cannot safely recover pending local transactions")
        raise RuntimeError("Pending local data recovery failed; refusing to start with partially written state.") from exc


@app.on_event("shutdown")
async def stop_active_discovery_runs() -> None:
    await _stop_discovery_runs_on_shutdown()


register_service_error_handlers(app)


_HIRE_TYPE_ALIASES = {
    "CONTRACT": "B2B_CONTRACT",
    "B2B": "B2B_CONTRACT",
    "B2B_CONTRACT": "B2B_CONTRACT",
    "EOR": "EOR",
    "DIRECT": "DIRECT_EMPLOYMENT",
    "DIRECT_EMPLOYMENT": "DIRECT_EMPLOYMENT",
    "PLATFORM": "AI_EVAL_CONTRACT",
    "AI_EVAL_CONTRACT": "AI_EVAL_CONTRACT",
    "UNKNOWN": "UNKNOWN",
}


def normalize_hire_type(value: Optional[str]) -> str:
    """Canonical hire-type label. B2B_CONTRACT = invoice-based contracting."""
    return _HIRE_TYPE_ALIASES.get((value or "UNKNOWN").upper(), (value or "UNKNOWN").upper())


def record_hire_type(record: Dict[str, Any]) -> str:
    """Hire type stored under remote_details.hire_type (new) or engagement_model (legacy)."""
    rd = record.get("remote_details") or {}
    return normalize_hire_type(rd.get("hire_type") or rd.get("engagement_model") or "UNKNOWN")


def _normalize_company_key(name: Any) -> str:
    """Group key for company rollups: trimmed, single-spaced, casefolded."""
    text = str(name or "").strip()
    if not text:
        return "unknown"
    text = re.sub(r"\s+", " ", text).casefold()
    return text or "unknown"

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in [*os.environ.get(
            "MISSION_CONTROL_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        ).split(","), *CHROME_EXTENSION_ORIGINS]
        if origin.strip()
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Mission-Control-Extension-Id"],
)

dashboard_router = APIRouter(prefix="/api", tags=["dashboard"])
jobs_router = APIRouter(prefix="/api", tags=["jobs"])
scout_router = APIRouter(prefix="/api/skills", tags=["scouting"])

# In-memory execution manager for background runs
RUNS: Dict[str, Dict[str, Any]] = {}
RUN_TASKS: Dict[str, asyncio.Task[Any]] = {}
MAX_RETAINED_RUNS = 20
DISCOVERY_RUN_STATE = DiscoveryRunStateStore(PIPELINE_ROOT)


class _SequencedEventQueue(asyncio.Queue[Any]):
    """Tag each event so SSE replay can resume without duplicating buffered events."""

    def __init__(self, last_event_id: int = 0, on_event: Any = None) -> None:
        super().__init__()
        self._next_event_id = last_event_id
        self._on_event = on_event
        self._subscribers: set[asyncio.Queue[Any]] = set()

    def subscribe(self) -> asyncio.Queue[Any]:
        subscriber: asyncio.Queue[Any] = asyncio.Queue()
        self._subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: asyncio.Queue[Any]) -> None:
        self._subscribers.discard(subscriber)

    def set_event_callback(self, callback: Any) -> None:
        self._on_event = callback

    def put_nowait(self, item: Any) -> None:
        if isinstance(item, dict) and "_sse_id" not in item:
            self._next_event_id += 1
            item["_sse_id"] = self._next_event_id
        for subscriber in tuple(self._subscribers):
            try:
                subscriber.put_nowait(item)
            except asyncio.QueueFull:
                logger.warning("Discovery SSE subscriber queue is full")
        if isinstance(item, dict) and self._on_event:
            try:
                self._on_event(item)
            except Exception:
                logger.exception("Could not persist discovery run event")


def _persist_discovery_run(run_info: Dict[str, Any]) -> None:
    DISCOVERY_RUN_STATE.save(run_info)


def _persist_discovery_event(run_id: str, event: Dict[str, Any]) -> None:
    run_info = RUNS.get(run_id)
    if run_info is None:
        return
    DISCOVERY_RUN_STATE.append_event(run_id, event)
    _persist_discovery_run(run_info)


def _own_discovery_process(run_id: str, process: Any) -> None:
    run_info = RUNS[run_id]
    try:
        job_handle = attach_process_tree(process)
    except Exception:
        if sys.platform == "win32":
            try:
                process.kill()
            except ProcessLookupError:
                pass
        raise
    if job_handle is not None:
        run_info.setdefault("process_job_handles", []).append(job_handle)
    run_info["process"] = process
    run_info["worker_pid"] = process.pid
    _persist_discovery_run(run_info)


def _close_discovery_process_jobs(run_info: Dict[str, Any]) -> None:
    handles = run_info.get("process_job_handles")
    if isinstance(handles, list) and handles:
        close_job_handles(handles)


def _restore_discovery_runs() -> None:
    restored = DISCOVERY_RUN_STATE.load_recent(MAX_RETAINED_RUNS)
    for run_info in reversed(restored):
        run_id = str(run_info.get("run_id") or "")
        if not run_id:
            continue
        lines = run_info.get("lines") if isinstance(run_info.get("lines"), list) else []
        last_event_id = max((int(item.get("_sse_id", 0)) for item in lines if isinstance(item, dict)), default=0)
        run_info.update({
            "lines": lines,
            "events": lines,
            "queue": _SequencedEventQueue(last_event_id, lambda event, target=run_id: _persist_discovery_event(target, event)),
            "process": None,
            "process_job_handles": [],
        })
        RUNS[run_id] = run_info
        if run_info.get("status") == "RUNNING":
            run_info["status"] = "INTERRUPTED"
            run_info["completed_at"] = iso_now()
            note = {
                "type": "system",
                "status": "interrupted",
                "text": "[RESTART_RECOVERY] Backend restarted during discovery. Already saved roles remain available in Search history and Pipeline.",
            }
            done = {
                "type": "done",
                "status": "INTERRUPTED",
                "text": "[PROCESS_TERMINATED] Discovery was interrupted by a backend restart.",
                "saved_jobs": int(run_info.get("saved_jobs") or 0),
                "batch_key": run_info.get("batch_key"),
                **analysis_metadata(run_info),
            }
            for event in (note, done):
                run_info["lines"].append(event)
                run_info["queue"].put_nowait(event)
        _persist_discovery_run(run_info)
    if restored:
        logger.info("Restored %s recent discovery run record(s).", len(restored))


async def _stop_discovery_runs_on_shutdown() -> None:
    active_runs = [run for run in RUNS.values() if run.get("status") == "RUNNING"]
    for run_info in active_runs:
        run_info["status"] = "INTERRUPTED"
        run_info["completed_at"] = iso_now()
        interrupted = {
            "type": "system", "status": "interrupted",
            "text": "[RESTART_RECOVERY] Backend is shutting down. Already saved roles remain available in Search history and Pipeline.",
        }
        done = {
            "type": "done", "status": "INTERRUPTED",
            "text": "[PROCESS_TERMINATED] Discovery was interrupted by backend shutdown.",
            "saved_jobs": int(run_info.get("saved_jobs") or 0),
            "batch_key": run_info.get("batch_key"),
            **analysis_metadata(run_info),
        }
        for event in (interrupted, done):
            run_info["lines"].append(event)
            run_info["queue"].put_nowait(event)
        proc = run_info.get("process")
        if proc is not None and proc.returncode is None:
            try:
                if sys.platform != "win32":
                    proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=5)
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                    await asyncio.wait_for(proc.wait(), timeout=5)
                except Exception:
                    logger.exception("Could not reap discovery subprocess during shutdown")
            except Exception:
                logger.exception("Could not terminate discovery subprocess during shutdown")
        _close_discovery_process_jobs(run_info)
        _persist_discovery_run(run_info)

    tasks = [RUN_TASKS.pop(run_info["run_id"], None) for run_info in active_runs]
    tasks = [task for task in tasks if task is not None and not task.done()]
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


def _prune_finished_runs() -> None:
    """Bound process-local run history; durable job batches/manifests live on disk."""
    finished = [
        run_id
        for run_id, info in RUNS.items()
        if info.get("status") != "RUNNING"
    ]
    while len(RUNS) >= MAX_RETAINED_RUNS and finished:
        RUNS.pop(finished.pop(0), None)


def _scope_records_by_country(records: List[Dict[str, Any]], country_code: str) -> List[Dict[str, Any]]:
    """Apply canonical market membership before location-based country matching."""
    target = (country_code or "").upper()
    market_records = scope_market_records(records, target)
    if market_records is not None:
        return market_records
    manual_records = [
        record for record in records
        if (record.get("source") or {}).get("manual_import") is True
        and str(record.get("country_code") or "").upper() == target
    ]
    sourced_records = [
        record for record in records
        if not (record.get("source") or {}).get("manual_import")
    ]
    if not sourced_records:
        return manual_records
    try:
        import ingest as _country_ingest
        visa_rules = read_json(PIPELINE_ROOT / "config" / "visa_rules.json")
        from backend.services.market_scope import unique_country_postings
        return unique_country_postings(manual_records + [
            record for record in sourced_records
            if _country_ingest.classify_location_country(record.get("location"), target, visa_rules) == "MATCH"
        ], target)
    except Exception as exc:
        logging.error("Country location filter failed for %s: %s", target, exc)
        return manual_records


def get_country_batches(
    country_code: str,
    *,
    checkpoints: Dict[str, Any] | None = None,
    registry: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Inspect data files and registry to group discovery runs by dates and ISO weeks."""
    country_slug = country_code.lower()
    jobs_dir = job_repository.jobs_dir
    if checkpoints is None:
        checkpoints = job_repository.checkpoints().get("applications", {})

    info = MARKETS.get(country_code.upper(), {
        "name": country_code.upper(),
        "flag": "🌍",
        "visa_type": "Work Visa",
        "description": "International tech sponsorship",
    })

    dates_dict: Dict[str, Dict[str, Any]] = {}
    pattern = f"{country_slug}_jobs_*.json"
    files = sorted(jobs_dir.glob(pattern), reverse=True)

    for file_path in files:
        m = re.search(r"(\d{4}-\d{2}-\d{2})(?:_run(\d+)|_manual(\d+))?", file_path.name)
        if not m:
            continue
        date_str = m.group(1)
        run_num = m.group(2)
        manual_num = m.group(3)
        is_manual_import = manual_num is not None
        batch_key = (
            f"{date_str}_manual{manual_num}" if is_manual_import
            else f"{date_str}_run{run_num}" if run_num
            else date_str
        )

        if batch_key in dates_dict:
            if "_revalidated" in file_path.name and "_revalidated" not in dates_dict[batch_key]["file"]:
                pass
            else:
                continue

        try:
            records = read_json(file_path)
            if not isinstance(records, list):
                continue
            if country_code.upper() != "REMOTE":
                records = _scope_records_by_country(records, country_code)
            manual_import = is_manual_import or bool(records and all((r.get("source") or {}).get("manual_import") is True for r in records))
            eligible = [r for r in records if r.get("application_eligible")]
            confirmed = [r for r in eligible if r.get("sponsorship", {}).get("status") in ("ROLE_CONFIRMED", "EMPLOYER_CONFIRMED")]
            trackable_records = records if manual_import else eligible
            unreviewed = [r for r in trackable_records if (checkpoints.get(r.get("job_id", ""), {}).get("status") or "NOT_APPLIED").upper() in ("NOT_APPLIED", "DISCOVERED", "BACKLOG")]
            shortlisted = [r for r in trackable_records if (checkpoints.get(r.get("job_id", ""), {}).get("status") or "").upper() == "SHORTLISTED"]

            prompt_used = f"High-scale backend distributed systems with {country_code.upper()} visa sponsorship"
            manifest_candidates = [
                PIPELINE_ROOT / "searches" / "runs" / f"{country_slug}_{batch_key}_discovery.json",
                PIPELINE_ROOT / "searches" / "runs" / f"{country_slug}_{date_str}_discovery.json",
            ]
            for run_manifest in manifest_candidates:
                if run_manifest.exists():
                    try:
                        man = read_json(run_manifest)
                        if man.get("guidance_prompt"):
                            prompt_used = man.get("guidance_prompt")
                            break
                    except Exception:
                        pass

            try:
                d_obj = dt.date.fromisoformat(date_str)
                formatted_date = d_obj.strftime("%b %d")
            except Exception:
                formatted_date = date_str

            display_label = (
                f"{formatted_date} · Manual import {manual_num}" if is_manual_import
                else f"{formatted_date} (Run {run_num})" if run_num
                else formatted_date
            )
            job_count = len(records) if manual_import else len(eligible)

            dates_dict[batch_key] = {
                "date": batch_key,
                "raw_date": date_str,
                "run_num": 1000 + int(manual_num) if is_manual_import else int(run_num) if run_num else 1,
                "manual_import": manual_import,
                "eligible_count": len(eligible),
                "imported_count": len(records) if manual_import else 0,
                "display_label": display_label,
                "file": file_path.name,
                "total_inspected": len(records),
                "jobs_count": job_count,
                "confirmed_sponsors": len(confirmed),
                "unreviewed_count": len(unreviewed),
                "shortlisted_count": len(shortlisted),
                "prompt": prompt_used,
            }
        except Exception:
            continue

    # Refine display labels for days with multiple runs where run 1 had no _run suffix
    date_counts: Dict[str, int] = {}
    for d in dates_dict.values():
        date_counts[d["raw_date"]] = date_counts.get(d["raw_date"], 0) + 1
    for d in dates_dict.values():
        if date_counts[d["raw_date"]] > 1 and not d.get("manual_import") and "Run " not in d["display_label"]:
            d["display_label"] = f"{d['display_label']} (Run 1)"

    if not dates_dict:
        if registry is None:
            registry = load_registry(PIPELINE_ROOT / "jobs" / "registry" / "jobs.json")
        recs = registry_records(registry, country_code)
        if country_code.upper() != "REMOTE":
            recs = _scope_records_by_country(recs, country_code)
        if recs:
            eligible = [r for r in recs if r.get("application_eligible")]
            confirmed = [r for r in eligible if r.get("sponsorship", {}).get("status") in ("ROLE_CONFIRMED", "EMPLOYER_CONFIRMED")]
            unreviewed = [r for r in eligible if (checkpoints.get(r.get("job_id", ""), {}).get("status") or "NOT_APPLIED").upper() in ("NOT_APPLIED", "DISCOVERED", "BACKLOG")]
            shortlisted = [r for r in eligible if (checkpoints.get(r.get("job_id", ""), {}).get("status") or "").upper() == "SHORTLISTED"]
            default_date = date_today()
            try:
                d_obj = dt.date.fromisoformat(default_date)
                default_label = d_obj.strftime("%b %d")
            except Exception:
                default_label = default_date
            dates_dict[default_date] = {
                "date": default_date,
                "raw_date": default_date,
                "run_num": 1,
                "display_label": default_label,
                "file": "registry",
                "total_inspected": len(recs),
                "jobs_count": len(eligible) if eligible else len(recs),
                "confirmed_sponsors": len(confirmed),
                "unreviewed_count": len(unreviewed),
                "shortlisted_count": len(shortlisted),
                "prompt": f"{info['name']} verified tech requisitions",
            }

    weeks_dict: Dict[str, Dict[str, Any]] = {}
    for batch_key, date_info in sorted(dates_dict.items(), key=lambda x: (x[1].get("raw_date", x[0]), x[1].get("run_num", 1)), reverse=True):
        try:
            raw_date = date_info.get("raw_date", batch_key.split("_run")[0])
            d = dt.date.fromisoformat(raw_date)
            iso_year, iso_week, _ = d.isocalendar()
            start_of_week = d - dt.timedelta(days=d.weekday())
            end_of_week = start_of_week + dt.timedelta(days=6)
            week_key = f"{iso_year}-W{iso_week:02d}"

            if week_key not in weeks_dict:
                weeks_dict[week_key] = {
                    "week_key": week_key,
                    "week_number": iso_week,
                    "year": iso_year,
                    "label": f"Week {iso_week} ({start_of_week.strftime('%b %d')} - {end_of_week.strftime('%b %d')}, {iso_year})",
                    "total_jobs": 0,
                    "dates": [],
                }
            weeks_dict[week_key]["total_jobs"] += date_info["jobs_count"]
            weeks_dict[week_key]["dates"].append(date_info)
        except Exception:
            pass

    sorted_dates = sorted(dates_dict.values(), key=lambda x: (x.get("raw_date", x["date"]), x.get("run_num", 1)), reverse=True)
    total_country_jobs = sum(d["jobs_count"] for d in sorted_dates)
    total_confirmed = sum(d["confirmed_sponsors"] for d in sorted_dates)
    last_run = sorted_dates[0]["date"] if sorted_dates else None

    return {
        "code": country_code.upper(),
        "name": info["name"],
        "flag": info["flag"],
        "visa_type": info["visa_type"],
        "description": info["description"],
        "total_jobs": total_country_jobs,
        "confirmed_sponsors": total_confirmed,
        "last_run": last_run,
        "weeks": list(weeks_dict.values()),
        "dates": sorted_dates,
    }


# -----------------------------------------------------------------------------
# API Endpoints
# -----------------------------------------------------------------------------

@dashboard_router.get("/health")
def health_check() -> Dict[str, str]:
    return {"status": "ok", "timestamp": iso_now(), "version": "1.0.0"}


@app.get("/api/workspace")
def workspace_information() -> Dict[str, Any]:
    profile = configuration_service.load()["candidate_profile"]
    completed = profile.get("candidate", {}).get("search_preferences", {}).get("setup_completed") is True
    return {"product": "Job Search", "demo": is_demo(), "setup_required": not completed,
            "local_first": True, "automatic_submission": False}


@app.middleware("http")
async def protect_workspace_requests(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        origin = request.headers.get("origin")
        allowed = _configured_ui_origins() | CHROME_EXTENSION_ORIGINS
        if origin and origin.rstrip("/") not in allowed:
            return JSONResponse(status_code=403, content={"detail": "Origin is not allowed for this local workspace."})
        if request.headers.get("sec-fetch-site") == "cross-site" and origin not in CHROME_EXTENSION_ORIGINS:
            return JSONResponse(status_code=403, content={"detail": "Cross-site API requests are blocked."})
        if request.url.hostname not in {"localhost", "127.0.0.1", "::1"} and not (request.url.hostname == "testserver" and request.client and request.client.host == "testclient"):
            return JSONResponse(status_code=403, content={"detail": "Loopback host required."})
        if is_demo() and request.url.path.startswith("/api/candidate/resume"):
            return JSONResponse(status_code=403, content={"detail": "Resume access is disabled in the fictional demo."})
        if is_demo() and request.method not in {"GET", "HEAD", "OPTIONS"}:
            path = request.url.path
            safe = (path == "/api/configuration" or path in {"/api/jobs/import/preview", "/api/jobs/import", "/api/jobs/bulk-status"}
                    or re.fullmatch(r"/api/jobs/[^/]+/(status|disposition)", path)
                    or re.fullmatch(r"/api/applications/[^/]+/(tracking|responses)", path))
            if not safe:
                return JSONResponse(status_code=403, content={"detail": "Fictional offline demo: discovery, preparation, outreach and external actions are disabled."})
    response = await call_next(request)
    if request.url.path == "/extension/connect":
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/settings/model-options")
def get_model_options() -> dict[str, list[dict[str, str]]]:
    """Return curated and locally cached model choices for provider setup."""
    return provider_model_options(use_codex_cache=not is_demo())


@app.get("/api/configuration/defaults")
def get_configuration_defaults() -> Dict[str, Any]:
    """Return safe launch defaults and a non-identifying candidate summary."""
    try:
        return configuration_service.defaults()
    except ConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/configuration")
def get_configuration() -> Dict[str, Any]:
    """Return editable local profile, scout settings, and search policies."""
    try:
        return configuration_service.load()
    except ConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.put("/api/configuration")
def save_configuration(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and save configuration documents to their existing source files."""
    try:
        configuration = configuration_service.save(payload)
        return {
            "configuration": configuration,
            "defaults": configuration_service.defaults(),
        }
    except ConfigurationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _format_file_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    else:
        return f"{size_bytes / (1024 * 1024):.1f} MB"


def _resolve_candidate_resume() -> tuple[Path | None, bool]:
    """Resolve candidate resume file.

    Returns (path, is_default_location).
    Checks candidate_profile identity.resume_path if set and valid,
    then falls back to resumes/Resume.pdf or any recent .pdf in resumes/.
    """
    resume_dir = (PIPELINE_ROOT / "resumes").resolve()
    try:
        docs = configuration_service.load()
        cand = docs.get("candidate_profile", {}).get("candidate", {})
        custom_path_str = (cand.get("identity", {}).get("resume_path") or "").strip()
        if custom_path_str:
            p = Path(custom_path_str)
            if not p.is_absolute():
                if p.parts and p.parts[0] == "pipeline":
                    from pipeline.scripts.workspace_migration import mapped_relative
                    p = (PIPELINE_ROOT / mapped_relative(p.as_posix().removeprefix("pipeline/"))).resolve()
                else:
                    p = (PIPELINE_ROOT / p).resolve()
            if p.is_file() and p.suffix.lower() == ".pdf":
                return p, (p.parent == resume_dir)
    except Exception:
        pass

    default_path = resume_dir / "Resume.pdf"
    if default_path.is_file():
        return default_path, True

    if resume_dir.is_dir():
        pdf_files = sorted(resume_dir.glob("*.pdf"), key=lambda f: f.stat().st_mtime, reverse=True)
        if pdf_files:
            return pdf_files[0], True

    return None, False


@dashboard_router.get("/candidate/resume")
def get_candidate_resume() -> Dict[str, Any]:
    """Get metadata about the configured or uploaded candidate resume."""
    path, is_default = _resolve_candidate_resume()
    if path is None or not path.is_file():
        return {
            "exists": False,
            "filename": None,
            "path": None,
            "absolute_path": None,
            "size_bytes": 0,
            "size_formatted": "0 B",
            "updated_at": None,
            "is_default": False,
        }
    try:
        stat = path.stat()
        mtime = dt.datetime.fromtimestamp(stat.st_mtime, tz=dt.timezone.utc).isoformat()
        rel_path = str(path.relative_to(PIPELINE_ROOT)) if path.is_relative_to(PIPELINE_ROOT) else str(path)
        return {
            "exists": True,
            "filename": path.name,
            "path": rel_path,
            "absolute_path": str(path),
            "size_bytes": stat.st_size,
            "size_formatted": _format_file_size(stat.st_size),
            "updated_at": mtime,
            "is_default": is_default,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read resume details: {exc}") from exc


def _save_resume_pdf(data: bytes, filename: Optional[str], *, source_label: Optional[str]) -> Dict[str, Any]:
    """Persist uploaded or copied PDFs while preserving each route's response contract."""
    if not data and source_label is None:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    if not data.startswith(b"%PDF-"):
        detail = (
            "Invalid file type: Resume must be a valid PDF document (must start with %PDF-)."
            if source_label is None else "File is not a valid PDF document (must start with %PDF-)"
        )
        raise HTTPException(status_code=400, detail=detail)

    resume_dir = PIPELINE_ROOT / "resumes"
    resume_dir.mkdir(parents=True, exist_ok=True)

    clean_name = re.sub(r"[^\w\-.]", "_", Path(filename).name) if filename else "Resume.pdf"
    if not clean_name.lower().endswith(".pdf"):
        clean_name += ".pdf"

    named_target = resume_dir / clean_name
    default_target = resume_dir / "Resume.pdf"

    try:
        named_target.write_bytes(data)
        if named_target != default_target:
            default_target.write_bytes(data)
    except OSError as exc:
        action = "save resume file" if source_label is None else "copy resume to application folder"
        raise HTTPException(status_code=500, detail=f"Failed to {action}: {exc}") from exc

    try:
        docs = configuration_service.load()
        cand = docs.setdefault("candidate_profile", {}).setdefault("candidate", {})
        ident = cand.setdefault("identity", {})
        ident["resume_path"] = f"resumes/{clean_name}"
        configuration_service.save(docs)
    except Exception as exc:
        logging.warning("Could not persist resume_path to candidate_profile.json: %s", exc)

    stat = named_target.stat()
    mtime = dt.datetime.fromtimestamp(stat.st_mtime, tz=dt.timezone.utc).isoformat()
    return {
        "exists": True,
        "filename": clean_name,
        "path": f"resumes/{clean_name}",
        "absolute_path": str(named_target),
        "destination_folder": "resumes/",
        "size_bytes": stat.st_size,
        "size_formatted": _format_file_size(stat.st_size),
        "updated_at": mtime,
        "is_default": True,
        "message": (
            f"Resume copied to application folder: resumes/{clean_name}"
            if source_label is None else
            f"Copied from {source_label} to application folder: resumes/{clean_name}"
        ),
    }


@dashboard_router.post("/candidate/resume")
async def upload_candidate_resume(request: Request, filename: Optional[str] = Query(None)) -> Dict[str, Any]:
    """Upload/drag-and-drop a candidate resume PDF. Copies it to resumes/ in the app workspace."""
    content_type = request.headers.get("content-type", "").lower()

    if "application/json" in content_type:
        try:
            body_json = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid JSON payload")
        import base64
        data_b64 = body_json.get("data_base64")
        if not data_b64:
            raise HTTPException(status_code=400, detail="JSON payload must contain 'data_base64'")
        try:
            data = base64.b64decode(data_b64)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid base64 data: {exc}")
        if not filename:
            filename = body_json.get("filename")
    else:
        data = await request.body()

    return _save_resume_pdf(data, filename, source_label=None)


@dashboard_router.post("/candidate/resume/copy-local")
async def copy_local_candidate_resume(request: Request) -> Dict[str, Any]:
    """Copy an external resume PDF from another folder (e.g. Downloads) into resumes/ inside the application."""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    source_path_str = (payload.get("source_path") or "").strip()
    if not source_path_str:
        raise HTTPException(status_code=400, detail="Missing 'source_path' in request payload")

    source_p = Path(source_path_str)
    if not source_p.is_file():
        raise HTTPException(status_code=404, detail=f"File not found at: {source_path_str}")
    if source_p.suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="Selected file must be a PDF (.pdf)")

    try:
        data = source_p.read_bytes()
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read file from {source_path_str}: {exc}") from exc

    return _save_resume_pdf(data, source_p.name, source_label=source_p.name)


@dashboard_router.get("/candidate/resume/download")
def download_candidate_resume() -> FileResponse:
    """Download or view the active resume PDF."""
    path, _ = _resolve_candidate_resume()
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="No resume file found.")
    return FileResponse(
        path=path,
        media_type="application/pdf",
        filename=path.name,
        headers={"Content-Disposition": f'inline; filename="{path.name}"'},
    )


@dashboard_router.delete("/candidate/resume")
def delete_candidate_resume() -> Dict[str, Any]:
    """Delete uploaded resume files from pipeline/resume and reset candidate resume_path."""
    resume_dir = PIPELINE_ROOT / "resumes"
    if resume_dir.exists():
        for f in resume_dir.glob("*.pdf"):
            try:
                f.unlink()
            except OSError:
                pass

    try:
        docs = configuration_service.load()
        cand = docs.setdefault("candidate_profile", {}).setdefault("candidate", {})
        ident = cand.setdefault("identity", {})
        ident["resume_path"] = ""
        configuration_service.save(docs)
    except Exception as exc:
        logging.warning("Could not clear resume_path in candidate_profile.json: %s", exc)

    return {
        "deleted": True,
        "message": "Resume removed successfully",
    }


@dashboard_router.get("/countries")
def list_countries() -> Dict[str, Any]:
    """List supported countries with discovery batches, dates, and week groupings."""
    checkpoints = job_repository.checkpoints().get("applications", {})
    registry = load_registry(PIPELINE_ROOT / "jobs" / "registry" / "jobs.json")
    countries = [get_country_batches(code, checkpoints=checkpoints, registry=registry) for code in MARKETS]
    return {"countries": countries}


@dashboard_router.get("/stats")
def get_stats(country: str = "UK") -> Dict[str, Any]:
    """Return registry-wide market totals, separate from discovery-run counts."""
    market = (country or "UK").strip().upper()
    records = _scope_records_by_country(job_repository.latest_records("ALL"), market)
    checkpoints = job_repository.checkpoints()
    app_states = checkpoints.get("applications", {})

    eligible = []
    for record in records:
        score = (record.get("fit") or {}).get("score") or record.get("fit_score") or 0
        try:
            has_fit_score = float(score) > 0
        except (TypeError, ValueError):
            has_fit_score = False
        if record.get("application_eligible") and has_fit_score:
            eligible.append(record)
    by_sponsorship: Dict[str, int] = {}
    by_company: Dict[str, int] = {}
    by_level: Dict[str, int] = {}

    for r in eligible:
        spons = r.get("sponsorship", {}).get("status", "UNKNOWN")
        by_sponsorship[spons] = by_sponsorship.get(spons, 0) + 1
        comp = r.get("company", "Unknown")
        by_company[comp] = by_company.get(comp, 0) + 1
        lvl = pipeline_api.normalize_level(r.get("level", "UNKNOWN"))
        by_level[lvl] = by_level.get(lvl, 0) + 1

    funnel_counts: Dict[str, int] = {
        "not_applied": 0,
        "shortlisted": 0,
        "drafted": 0,
        "applied": 0,
        "interviewing": 0,
        "offer": 0,
        "rejected": 0,
        "withdrawn": 0,
        "archived": 0,
    }

    saved_count = 0
    active_application_count = 0
    active_pipeline_count = 0
    for record in records:
        job_id = record.get("job_id", "")
        state = app_states.get(job_id, {})
        raw_st = _canonical_application_status(state.get("status") if isinstance(state, dict) else "NOT_APPLIED")
        if raw_st == "SHORTLISTED":
            saved_count += 1
        if raw_st in {"DRAFTED", "APPLIED", "SUBMITTED", "INTERVIEWING", "INTERVIEW", "SCREEN", "OFFER"}:
            active_application_count += 1
        if raw_st in {"SHORTLISTED", "DRAFTED", "APPLIED", "SUBMITTED", "INTERVIEWING", "INTERVIEW", "SCREEN", "OFFER"}:
            active_pipeline_count += 1
        if raw_st == "SHORTLISTED":
            funnel_counts["shortlisted"] += 1
        elif raw_st == "DRAFTED":
            funnel_counts["drafted"] += 1
        elif raw_st in ("APPLIED", "SUBMITTED"):
            funnel_counts["applied"] += 1
        elif raw_st in ("INTERVIEWING", "INTERVIEW", "SCREEN"):
            funnel_counts["interviewing"] += 1
        elif raw_st == "OFFER":
            funnel_counts["offer"] += 1
        elif raw_st == "REJECTED":
            funnel_counts["rejected"] += 1
        elif raw_st == "WITHDRAWN":
            funnel_counts["withdrawn"] += 1
        elif raw_st == "ARCHIVED":
            funnel_counts["archived"] += 1
        else:
            funnel_counts["not_applied"] += 1

    latest_discovery = None
    if market not in {"ALL", "REMOTE"}:
        try:
            discovery_batches = [
                batch for batch in get_country_batches(market).get("dates", [])
                if not batch.get("manual_import")
            ]
            if discovery_batches:
                latest_discovery = discovery_batches[0]
        except Exception:
            logging.exception("Could not determine latest discovery batch for stats (%s).", market)

    return {
        "country": market,
        "count_scope": "canonical registry, deduplicated by job id, scoped to the selected market",
        "registry_role_count": len(records),
        "found_in_latest_run_count": latest_discovery.get("total_inspected") if latest_discovery else None,
        "verified_eligible_in_latest_run_count": latest_discovery.get("jobs_count") if latest_discovery else None,
        "latest_run_date": latest_discovery.get("date") if latest_discovery else None,
        "saved_overall_count": saved_count,
        "active_application_count": active_application_count,
        "active_pipeline_count": active_pipeline_count,
        "total_inspected": len(records),
        "total_evaluated": len(eligible),
        "eligible_count": len(eligible),
        "status_counts": funnel_counts,
        "application_funnel": funnel_counts,
        "by_sponsorship": by_sponsorship,
        "by_level": by_level,
        "top_companies": sorted(by_company.items(), key=lambda x: x[1], reverse=True)[:10],
    }


def extract_evidence_summary(record: Dict[str, Any]) -> str:
    spons = record.get("sponsorship", {})
    ev = spons.get("evidence", [])
    if isinstance(ev, list) and ev:
        for item in ev:
            if isinstance(item, dict):
                summary = item.get("summary") or item.get("excerpt")
                if summary:
                    return str(summary)
            elif isinstance(item, str) and item:
                return item
def compute_expected_compensation(record: Dict[str, Any]) -> Dict[str, Any]:
    """Surface posted compensation or a configured market benchmark for the role level."""
    comp_details = record.get("compensation_details")
    if isinstance(comp_details, dict) and comp_details.get("formatted_compensation"):
        return {
            "display": comp_details.get("formatted_compensation"),
            "expected_tc": comp_details.get("formatted_compensation"),
            "is_posted": comp_details.get("evidence_status") == "STATED" and comp_details.get("min_amount") is not None,
            "benchmark_range": comp_details.get("formatted_compensation"),
            "currency": comp_details.get("currency", "USD"),
        }

    comp = record.get("compensation") or {}
    # Stage2 raw uses min/max without details: surface posted range directly
    _cmin, _cmax, _ccur = comp.get("min"), comp.get("max"), (comp.get("currency") or "USD")
    if (_cmin or _cmax) and not (isinstance(comp_details, dict) and comp_details.get("formatted_compensation")):
        try:
            _lo = f"${float(_cmin)/1000:.0f}k" if _cmin else ""
            _hi = f"${float(_cmax)/1000:.0f}k" if _cmax else ""
            _rng = f"{_lo}-{_hi}/year (posted)" if (_lo and _hi) else f"{_lo or _hi}/year (posted)"
            return {"raw": _rng, "expected_tc": _rng, "is_posted": True, "display": _rng}
        except Exception:
            pass
    raw = comp.get("raw") or ""
    country = (record.get("country_code") or "UK").upper()
    level = pipeline_api.normalize_level(record.get("level") or "SENIOR")

    BENCHMARKS = {
        "UK": {
            "currency": "£",
            "SENIOR": "£95,000 - £125,000",
            "STAFF": "£130,000 - £175,000",
            "PRINCIPAL": "£175,000 - £220,000+",
        },
        "CA": {
            "currency": "$",
            "SENIOR": "$140,000 - $175,000 CAD",
            "STAFF": "$180,000 - $230,000 CAD",
            "PRINCIPAL": "$230,000 - $280,000+ CAD",
        },
        "DE": {
            "currency": "€",
            "SENIOR": "€90,000 - €120,000",
            "STAFF": "€125,000 - €160,000",
            "PRINCIPAL": "€160,000 - €200,000+",
        },
        "NL": {
            "currency": "€",
            "SENIOR": "€95,000 - €125,000",
            "STAFF": "€130,000 - €165,000",
            "PRINCIPAL": "€165,000 - €210,000+",
        },
        "IE": {
            "currency": "€",
            "SENIOR": "€95,000 - €125,000",
            "STAFF": "€130,000 - €170,000",
            "PRINCIPAL": "€170,000 - €215,000+",
        },
        "AU": {
            "currency": "$",
            "SENIOR": "$160,000 - $200,000 AUD",
            "STAFF": "$210,000 - $260,000 AUD",
            "PRINCIPAL": "$260,000 - $320,000+ AUD",
        },
        "REMOTE": {
            "currency": "$",
            "SENIOR": "$130,000 - $180,000 USD (remote)",
            "STAFF": "$180,000 - $240,000 USD (remote)",
            "PRINCIPAL": "$240,000 - $300,000+ USD (remote)",
        },
    }

    country_bench = BENCHMARKS.get(country, {})
    expected_tc = country_bench.get(level)
    if expected_tc is None:
        expected_tc = "Not posted (no benchmark configured for this level)"

    if raw:
        return {
            "raw": raw,
            "expected_tc": raw,
            "is_posted": True,
            "display": raw,
        }

    return {
        "raw": "",
        "expected_tc": expected_tc,
        "is_posted": False,
        "display": expected_tc,
    }


def seniority_label(level: str | None) -> str:
    canonical = pipeline_api.normalize_level(level)
    return {
        "SDE_I": "SDE 1",
        "SDE_II": "SDE 2",
        "SENIOR": "Senior Engineer",
        "STAFF": "Lead / Staff",
        "PRINCIPAL": "Principal",
    }.get(canonical, "Unknown" if canonical == "UNKNOWN" else canonical.replace("_", " "))


def archive_salary_sort_value(record: Dict[str, Any]) -> Optional[float]:
    """Return a numeric stated-pay value for archive sorting; omit unknown pay."""
    comp_details = record.get("compensation_details")
    comp_details = comp_details if isinstance(comp_details, dict) else {}
    is_remote = record.get("track") == "GLOBAL_REMOTE" or str(record.get("country_code") or "").upper() == "REMOTE"

    if is_remote:
        amount = comp_details.get("annualized_usd_estimate")
        if isinstance(amount, (int, float)) and not isinstance(amount, bool) and math.isfinite(amount):
            return float(amount)

        salary = record.get("salary")
        if isinstance(salary, dict) and str(salary.get("currency") or "").upper() == "USD":
            minimum, maximum = salary.get("minimum"), salary.get("maximum")
            interval = str(salary.get("interval") or "").upper()
            if interval in {"ANNUAL", "MONTHLY", "HOURLY"}:
                factor = {"ANNUAL": 1, "MONTHLY": 12, "HOURLY": 2080}[interval]
                values = [value for value in (minimum, maximum) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)]
                if values:
                    return (sum(values) / len(values)) * factor
        return None

    annual_min = comp_details.get("calculated_annual_gross_min")
    annual_max = comp_details.get("calculated_annual_gross_max")
    annual_values = [value for value in (annual_min, annual_max) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)]
    if annual_values:
        return sum(annual_values) / len(annual_values)

    salary = record.get("salary")
    if isinstance(salary, dict) and salary.get("type") == "stated_base_range":
        values = [
            value for value in (salary.get("minimum"), salary.get("maximum"))
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        ]
        if values:
            return sum(values) / len(values)
    return None


def _job_view_fields(record: Dict[str, Any]) -> Dict[str, Any]:
    """Map canonical job data to the shared fields exposed by job endpoints."""
    compensation = compute_expected_compensation(record)
    level = pipeline_api.normalize_level(record.get("level"))
    fit = record.get("fit") or {}
    score = fit.get("score")
    fit_components = fit.get("components")
    fit_assessed = (
        isinstance(score, (int, float))
        and not isinstance(score, bool)
        and (score > 0 or (isinstance(fit_components, dict) and bool(fit_components)))
    )

    # Advertised title and level are preserved; title is never silently relabelled from candidate YOE
    title = str(record.get("title") or "").strip() or "Untitled role"

    # Required experience years: explicitly kept separate from advertised level
    # Missing years must be explicit ("Missing / unstated" or None)
    min_years = record.get("min_years_experience")
    req_years = record.get("years_experience_required")
    if req_years:
        experience_required = str(req_years)
    elif isinstance(min_years, (int, float)):
        experience_required = f"{min_years}+ years"
    else:
        experience_required = "Missing / unstated"

    block = preparation_block(record)
    return {
        "preparation_block_reason": block[1] if block else None,
        "id": record.get("job_id", ""),
        "title": title,
        "fit_score": score if fit_assessed else None,
        "fit_assessed": bool(fit_assessed),
        "salary": compensation["display"],
        "expected_tc": compensation["expected_tc"],
        "is_salary_posted": compensation["is_posted"],
        "level": level,
        "advertised_level": level,
        "seniority": seniority_label(level),
        "required_years_experience": experience_required,
        "min_years_experience": min_years if isinstance(min_years, (int, float)) else None,
        "url": record.get("exact_apply_url") or record.get("apply_url") or record.get("url") or "",
    }


def _job_detail_view(
    record: Dict[str, Any],
    job_id: str,
    checkpoints: Dict[str, Any],
) -> Dict[str, Any]:
    """Assemble the detail response from a canonical record and checkpoint."""
    record = pipeline_api.with_implicit_sponsor(record)
    result = dict(record)
    result.update(_job_view_fields(record))
    result["work_mode"] = record.get("work_mode") or "Unknown"
    result["sponsorship_evidence"] = extract_evidence_summary(record)
    application = checkpoints.get(job_id)
    if not isinstance(application, dict):
        application = {}
    result["application_status"] = _application_status_for_ui(application.get("status"))
    result["application_updated_at"] = application.get("updated_at")
    result["role_disposition"] = application.get("role_disposition", "ACTIVE")
    return result


def _pipeline_event_dates(application: Dict[str, Any], record: Dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
    """Return explicit Saved and Submitted dates; leave unknown legacy dates blank."""
    history = application.get("status_history")
    events = [item for item in history if isinstance(item, dict)] if isinstance(history, list) else []
    stage_events = [item for item in events if item.get("event") != "tracking_updated" and not item.get("superseded_by")]
    saved_event = next((item for item in stage_events if str(item.get("status") or "").upper() == "SHORTLISTED"), None)
    applied_event = next((item for item in reversed(stage_events) if str(item.get("status") or "").upper() in {"SUBMITTED", "APPLIED"}), None)
    saved_at = application.get("saved_at") or application.get("added_at") or record.get("saved_at")
    applied_at = application.get("applied_at") or record.get("applied_at")
    if not saved_at and saved_event:
        saved_at = saved_event.get("at")
    if not applied_at and applied_event:
        applied_at = applied_event.get("at")
    return (str(saved_at) if saved_at else None, str(applied_at) if applied_at else None)


def _pipeline_date(application: Dict[str, Any], status: str, record: Dict[str, Any]) -> tuple[Optional[str], str]:
    """Return the current row date, supported by an explicit saved/submitted event."""
    current = str(status or "").upper()
    saved_at, applied_at = _pipeline_event_dates(application, record)
    if applied_at and current in {"SUBMITTED", "APPLIED", "INTERVIEWING", "OFFER", "REJECTED", "WITHDRAWN", "ARCHIVED"}:
        return applied_at, "Applied"
    if saved_at:
        return saved_at, "Added"
    # first_seen, last_checked_at and updated_at are not proof of a save or
    # employer submission, so legacy records without those events stay blank.
    return None, current.replace("_", " ").title() if current else "Date unknown"


def _needs_role_verification(record: Dict[str, Any]) -> bool:
    """Verification and the ability to open a preparation form are independent."""
    return record.get("application_eligible") is not True or preparation_block(record) is not None


@jobs_router.get("/jobs")
def list_jobs(
    country: Optional[str] = "UK",
    date: Optional[str] = None,
    week: Optional[int] = None,
    min_score: int = 0,
    level: Optional[str] = None,
    sponsorship: Optional[str] = None,
    status: Optional[str] = "ELIGIBLE",  # "ELIGIBLE", "OPEN", "ALL"
    application_status: Optional[str] = None,
    role_disposition: Annotated[str, Query(pattern="^(ACTIVE|EXPIRED|INVALID|ALL)$")] = "ACTIVE",
    is_shortlist_view: bool = False,
    search: Optional[str] = None,
    company: Optional[str] = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 200,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    hire_type: Optional[str] = None,
    sort_by: Annotated[str, Query(pattern="^(recently_added|recently_applied|next_action|best_fit|company|signal_strength|signal_review)$")] = "best_fit",
    signal: Annotated[str, Query(pattern=SIGNAL_PATTERN)] = "ALL",
    date_type: Annotated[Optional[str], Query(pattern="^(added|applied)$")] = None,
    date_from: Optional[dt.date] = None,
    date_to: Optional[dt.date] = None,
) -> Dict[str, Any]:

    """List and filter job records with support for date batches and master shortlist view."""
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must be on or before date_to")
    if (date_from or date_to) and not date_type:
        raise HTTPException(status_code=422, detail="date_type is required when filtering by date")
    target_country = country or "UK"
    if is_shortlist_view and (not country or country.upper() == "ALL"):
        target_country = "ALL"

    # The pipeline tracks jobs across discovery runs. A country-specific
    # shortlist must therefore start from the canonical registry too; reading
    # only the latest country batch hides saved/manual-imported roles.
    records = job_repository.latest_records("ALL" if is_shortlist_view else target_country, date=date)
    checkpoints = job_repository.checkpoints().get("applications", {})
    records = _scope_records_by_country(records, target_country)

    filtered = []
    stage_counts = dict.fromkeys(("ALL", "not_applied", "shortlisted", "drafted", "applied", "interviewing", "offer", "rejected", "withdrawn", "archived"), 0)
    for r in records:
        # Date filter fallback if records contain checked_at/posted_at
        # Records already come from the specific dated file, so only filter on raw date part.
        # Run-numbered batches like 2026-09-20_run8 share raw date 2026-09-20; REMOTE ids use rem- prefix.
        if date and not is_shortlist_view:
            _raw_req = re.split(r"_(?:run|manual)", date, maxsplit=1)[0]
            record_date = (r.get("last_checked_at") or r.get("audit", {}).get("checked_at") or "")[:10]
            _jid = (r.get("job_id") or "").lower()
            _prefix_ok = _jid.startswith(target_country.lower()) or (_jid.startswith("rem-") and target_country.upper() == "REMOTE")
            if record_date and record_date != _raw_req and not _prefix_ok:
                continue

        # Status filter
        if status == "OPEN" and r.get("posting_status") != "OPEN":
            continue
        if status == "ELIGIBLE" and not r.get("application_eligible"):
            continue
        # Hide unverified Stage2 appends without scoring from ELIGIBLE view (visible via status=ALL)
        if status == "ELIGIBLE":
            _s0 = (r.get("fit") or {}).get("score", 0) or 0
            if _s0 <= 0:
                continue

        # Score filter
        score = (r.get("fit") or {}).get("score") or 0
        if min_score > 0 and score < min_score:
            continue

        # Level filter: single shared matcher (job_pipeline.level_matches_requested)
        if level and level.upper() != "ALL":
            if not level_matches_requested(r.get("level"), level):
                continue

        # Sponsorship filter (case-insensitive)
        current_signal = job_signal(r)
        if signal != "ALL" and current_signal != signal:
            continue
        if sponsorship and sponsorship.upper() != "ALL":
            rec_spons = ((r.get("sponsorship") or {}).get("status") or "").upper()
            req_spons = sponsorship.upper()
            if rec_spons != req_spons:
                continue

        # Hire-type filter (contractor / EOR / direct). Stored under
        # remote_details.engagement_model (legacy) or remote_details.hire_type.
        if hire_type and hire_type.upper() != "ALL":
            if normalize_hire_type(hire_type) != record_hire_type(r):
                continue

        # Application state (case-insensitive & maps aliases)
        job_id = r.get("job_id", "")
        application = checkpoints.get(job_id, {})
        if not isinstance(application, dict):
            application = {}
        current_disposition = str(application.get("role_disposition") or "ACTIVE").upper()
        if role_disposition != "ALL" and current_disposition != role_disposition:
            continue
        raw_app_state = application.get("status", "NOT_APPLIED")
        app_state_upper = _canonical_application_status(raw_app_state)

        # Search query
        if search:
            q = search.lower()
            text = f"{r.get('company', '')} {r.get('title', '')} {r.get('location', '')} {r.get('description_text', '')}".lower()
            if q not in text:
                continue

        # Company drill-down (normalized exact match for grouped view)
        if company:
            if _normalize_company_key(r.get("company")) != _normalize_company_key(company):
                continue

        added_at, applied_at = _pipeline_event_dates(application, r)
        selected_date = added_at if date_type == "added" else applied_at if date_type == "applied" else None
        if date_type and (date_from or date_to):
            event_day = str(selected_date or "")[:10]
            if not event_day or (date_from and event_day < date_from.isoformat()) or (date_to and event_day > date_to.isoformat()):
                continue
        # Stage buttons describe this exact filtered population, independent of
        # the selected stage and page. Apply the stage only after counting.
        stage = _application_status_for_ui(app_state_upper)
        stage_counts["ALL"] += 1
        stage_counts[stage] = stage_counts.get(stage, 0) + 1
        if (application_status or "").lower() == "needs_verification":
            if app_state_upper not in {"NOT_APPLIED", "SHORTLISTED", "DRAFTED"} or not _needs_role_verification(r):
                continue
        elif not _matches_application_status_filter(raw_app_state, application_status, shortlist_view=is_shortlist_view):
            continue

        # Attach application state and top-level convenience fields for frontend
        record_copy = dict(r)
        record_copy["signal"] = current_signal
        record_copy.update(_job_view_fields(r))
        record_copy["salary_sort_value"] = archive_salary_sort_value(r)
        record_copy["work_mode"] = r.get("work_mode") or "Unknown"
        record_copy["sponsorship_evidence"] = extract_evidence_summary(r)
        record_copy["application_status"] = stage
        record_copy["role_disposition"] = current_disposition
        record_copy["application_updated_at"] = application.get("updated_at")
        record_copy["pipeline_date"], record_copy["pipeline_date_label"] = _pipeline_date(application, app_state_upper, r)
        record_copy["pipeline_added_at"], record_copy["pipeline_applied_at"] = added_at, applied_at
        record_copy["next_action_due_at"] = application.get("next_action_due_at")
        record_copy["hire_type"] = record_hire_type(r)
        # Pipeline cards need identity, status, sort and screening summaries.
        # Long descriptions and evidence/history are loaded from /jobs/{id}
        # only when a user opens a role.
        for heavy_field in ("description_text", "decision_history", "evidence", "sponsorship_evidence"):
            record_copy.pop(heavy_field, None)
        sponsorship_summary = record_copy.get("sponsorship")
        if isinstance(sponsorship_summary, dict):
            sponsorship_summary = dict(sponsorship_summary)
            sponsorship_summary.pop("evidence", None)
            sponsorship_summary.pop("unresolved_questions", None)
            record_copy["sponsorship"] = sponsorship_summary
        filtered.append(record_copy)

    def timestamp(value: Any) -> Optional[float]:
        try:
            return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp() if value else None
        except (TypeError, ValueError, OverflowError):
            return None

    def sort_key(record: Dict[str, Any]) -> tuple[Any, ...]:
        job_id = str(record.get("job_id") or record.get("id") or "")
        if sort_by == "company":
            return (str(record.get("company") or "").casefold(), job_id)
        if sort_by == "next_action":
            value = str(record.get("next_action_due_at") or "")[:10]
            return (not bool(value), value or "9999-12-31", job_id)
        date_field = "pipeline_added_at" if sort_by == "recently_added" else "pipeline_applied_at" if sort_by == "recently_applied" else None
        if date_field:
            value = timestamp(record.get(date_field))
            return (value is None, -(value or 0), job_id)
        score = (record.get("fit") or {}).get("score")
        if score is None:
            score = record.get("fit_score")
        try:
            value = float(score) if score is not None else None
        except (TypeError, ValueError):
            value = None
        fit_key = (value is None, -(value or 0), job_id)
        if sort_by in {"signal_strength", "signal_review"}:
            priority = SIGNAL_PRIORITY[record["signal"]]
            return ((-priority if sort_by == "signal_review" else priority), *fit_key)
        return fit_key

    filtered.sort(key=sort_key)
    paginated = filtered[offset : offset + limit]

    return {
        "total": len(filtered),
        "limit": limit,
        "offset": offset,
        "jobs": paginated,
        "stage_counts": stage_counts,
    }


@jobs_router.get("/jobs/companies")
def list_job_companies(
    country: Optional[str] = "UK",
    date: Optional[str] = None,
    min_score: int = 0,
    level: Optional[str] = None,
    sponsorship: Optional[str] = None,
    status: Optional[str] = "ELIGIBLE",
    application_status: Optional[str] = None,
    role_disposition: Annotated[str, Query(pattern="^(ACTIVE|EXPIRED|INVALID|ALL)$")] = "ACTIVE",
    is_shortlist_view: bool = False,
    search: Optional[str] = None,
    hire_type: Optional[str] = None,
    signal: Annotated[str, Query(pattern=SIGNAL_PATTERN)] = "ALL",
    date_type: Annotated[Optional[str], Query(pattern="^(added|applied)$")] = None,
    date_from: Optional[dt.date] = None,
    date_to: Optional[dt.date] = None,
) -> Dict[str, Any]:
    """Per-company counts across all filtered roles (ungrouped pagination bypass).

    Reuses list_jobs filtering so counts always match the Pipeline list total.
    Frontend expands one company via GET /api/jobs?company=<normalized>.
    """
    result = list_jobs(
        country=country, date=date, min_score=min_score, level=level,
        sponsorship=sponsorship, status=status, application_status=application_status,
        role_disposition=role_disposition, is_shortlist_view=is_shortlist_view,
        search=search, company=None, limit=5000, offset=0,
        hire_type=hire_type, sort_by="company", signal=signal,
        date_type=date_type, date_from=date_from, date_to=date_to,
    )
    groups: Dict[str, Dict[str, Any]] = {}
    for job in result.get("jobs", []):
        key = _normalize_company_key(job.get("company"))
        entry = groups.get(key)
        if entry is None:
            raw = str(job.get("company") or "").strip() or "Employer unlisted"
            entry = {
                "company": raw, "normalized": key, "count": 0,
                "top_fit": None, "countries": set(), "stages": {},
            }
            groups[key] = entry
        entry["count"] += 1
        score = job.get("fit_score")
        try:
            value = float(score) if score is not None else None
        except (TypeError, ValueError):
            value = None
        if value is not None and (entry["top_fit"] is None or value > entry["top_fit"]):
            entry["top_fit"] = value
        country_code = str(job.get("country_code") or job.get("country") or "").upper()
        if country_code:
            entry["countries"].add(country_code)
        stage = str(job.get("application_status") or "not_applied")
        entry["stages"][stage] = int(entry["stages"].get(stage, 0)) + 1
    companies = []
    for entry in groups.values():
        companies.append({
            "company": entry["company"], "normalized": entry["normalized"],
            "count": entry["count"], "top_fit": entry["top_fit"],
            "countries": sorted(entry["countries"]), "stages": entry["stages"],
        })
    companies.sort(key=lambda item: (str(item["company"]).casefold(), item["normalized"]))
    return {
        "total_roles": int(result.get("total", 0)),
        "total_companies": len(companies),
        "companies": companies,
    }


@jobs_router.post("/jobs/import/preview")
def preview_manual_job_import(req: ManualJobImportRequest) -> Dict[str, Any]:
    """Validate a job CSV without writing to disk."""
    return manual_job_import_service.preview(req)


@jobs_router.post("/jobs/import")
def import_manual_jobs(req: ManualJobImportRequest) -> Dict[str, Any]:
    """Save a validated job CSV as an unverified batch."""
    return manual_job_import_service.import_jobs(req)


@jobs_router.post("/jobs/import/link/preview")
def preview_manual_job_link(req: ManualJobLinkPreviewRequest) -> Dict[str, Any]:
    preview = manual_job_import_service.preview_link(req.country_code, req.apply_url)
    _record_manual_preview_health(preview)
    return preview


@jobs_router.post("/jobs/capture/preview")
def preview_captured_job(req: CapturedJobPreviewRequest) -> Dict[str, Any]:
    return manual_job_import_service.preview_captured_text(req.country_code, req.pasted_text, req.apply_url)


@jobs_router.post("/jobs/capture/import")
def import_captured_job(req: CapturedJobImportRequest) -> Dict[str, Any]:
    return manual_job_import_service.import_captured_text(req)


@jobs_router.post("/preference-feedback/propose")
def propose_preference_feedback(req: PreferenceFeedbackRequest) -> Dict[str, Any]:
    try:
        return preference_feedback_service.propose(req)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@jobs_router.post("/preference-feedback/approve")
def approve_preference_feedback(req: PreferenceFeedbackRequest) -> Dict[str, Any]:
    try:
        return preference_feedback_service.approve(req)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@jobs_router.get("/preference-feedback")
def list_preference_feedback() -> Dict[str, Any]:
    return {"rules": preference_feedback_service.list_rules()}


@jobs_router.delete("/preference-feedback")
def reset_preference_feedback() -> Dict[str, Any]:
    return preference_feedback_service.reset()


@jobs_router.post("/jobs/import/link/bulk-preview")
def preview_manual_job_links(req: ManualJobLinkBulkPreviewRequest) -> Dict[str, Any]:
    result = manual_job_import_service.preview_links(req.country_code, req.urls)
    for item in result["results"]:
        if item.get("ok"):
            _record_manual_preview_health(item["preview"])
        else:
            _record_manual_preview_health({"original_apply_url": item.get("url"), "extraction_status": "failed", "extraction_error": item.get("error")})
    return result


def _record_manual_preview_health(preview: Dict[str, Any]) -> None:
    """Persist host-only preview outcomes; never store paths, query strings or job text."""
    if preview.get("cached"):
        return
    try:
        host = urlsplit(str(preview.get("original_apply_url") or "")).hostname
        if not host:
            return
        raw_error = str(preview.get("extraction_error") or "")
        safe_error = raw_error if re.fullmatch(r"[A-Za-z0-9_:-]{1,80}", raw_error) else ("EXTRACTION_FAILED" if raw_error else None)
        source_health_service.record_fetch_event(
            host,
            error=safe_error,
            details={
                "operation": "manual_link_preview",
                "extraction_status": preview.get("extraction_status", "failed"),
                "metadata_source": preview.get("metadata_source"),
            },
        )
    except Exception:
        # Telemetry is best-effort and must not turn a usable preview into an error.
        logger.warning("Could not record manual link preview health event")


@jobs_router.post("/jobs/import/link")
def import_manual_job_link(req: ManualJobLinkImportRequest) -> Dict[str, Any]:
    return manual_job_import_service.import_link(req)


@jobs_router.post("/jobs/{job_id}/metadata/refresh")
def refresh_manual_job_metadata(job_id: str, req: ManualJobMetadataRefreshRequest) -> Dict[str, Any]:
    return manual_job_import_service.refresh_existing_metadata(job_id, req)


@jobs_router.post("/jobs/{job_id}/verification/preview")
def preview_imported_role_verification(job_id: str) -> Dict[str, Any]:
    return imported_role_verification_service.preview(job_id)


@jobs_router.post("/jobs/{job_id}/verification/save")
def save_imported_role_verification(job_id: str, req: ImportedRoleVerificationSaveRequest) -> Dict[str, Any]:
    return imported_role_verification_service.save(job_id, req.preview_token)

@jobs_router.get("/jobs/export")
def export_jobs(
    country: Optional[str] = None,
    date: Optional[str] = None,
    min_score: int = 0,
    level: Optional[str] = None,
    sponsorship: Optional[str] = None,
    status: Optional[str] = "ELIGIBLE",
    application_status: Optional[str] = None,
    is_shortlist_view: bool = False,
    search: Optional[str] = None,
    company: Optional[str] = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 2000,
    hire_type: Optional[str] = None,
    sort_by: Annotated[str, Query(pattern="^(recently_added|recently_applied|next_action|best_fit|company|signal_strength|signal_review)$")] = "best_fit",
    signal: Annotated[str, Query(pattern=SIGNAL_PATTERN)] = "ALL",
    role_disposition: Annotated[str, Query(pattern="^(ACTIVE|EXPIRED|INVALID|ALL)$")] = "ACTIVE",
    date_type: Annotated[Optional[str], Query(pattern="^(added|applied)$")] = None,
    date_from: Optional[dt.date] = None,
    date_to: Optional[dt.date] = None,
) -> PlainTextResponse:
    """Export the currently filtered job list as CSV (Master Shortlist compatible)."""
    import csv as _csv
    import io as _io

    resolved_country = country
    if is_shortlist_view and (not resolved_country or resolved_country.upper() == "ALL"):
        resolved_country = "ALL"
    elif not resolved_country:
        resolved_country = "UK"

    result = list_jobs(
        country=resolved_country, date=date, min_score=min_score, level=level,
        sponsorship=sponsorship, status=status, application_status=application_status,
        is_shortlist_view=is_shortlist_view, search=search, company=company, limit=limit, offset=0,
        hire_type=hire_type, sort_by=sort_by, signal=signal, role_disposition=role_disposition, date_type=date_type,
        date_from=date_from, date_to=date_to,
    )
    buf = _io.StringIO()
    writer = _csv.writer(buf)
    writer.writerow(["job_id", "title", "company", "location", "country", "level",
                      "fit_score", "salary", "sponsorship", "posting_status",
                      "application_status", "hire_type", "apply_url"])
    for j in result.get("jobs", []):
        writer.writerow([
            j.get("job_id", ""), j.get("title", ""), j.get("company", ""),
            j.get("location", ""), j.get("country_code") or j.get("jurisdiction") or (resolved_country if resolved_country != "ALL" else ""),
            j.get("level", ""), (j.get("fit") or {}).get("score", j.get("fit_score", "")),
            j.get("salary", ""), (j.get("sponsorship") or {}).get("status", ""),
            j.get("posting_status", ""), j.get("application_status", ""),
            j.get("hire_type", ""),
            j.get("url", ""),
        ])
    slug = (resolved_country or "all").lower()
    return PlainTextResponse(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=jobs_{slug}_export.csv"},
    )


@jobs_router.get("/deduped")
def get_deduped_view(
    country: str = "REMOTE",
    include_closed: bool = True,
    include_dropped: bool = True,
    delta: Optional[str] = None,
    min_score: int = 0,
    level: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 200,
    offset: int = 0,
    fuzzy: bool = False,
    hire_type: Optional[str] = None,
) -> Dict[str, Any]:
    """On-demand deduplicated view across ALL dated batches for a country.

    Newest record wins per canonical_key. No files are written; computed live
    from jobs/{slug}_jobs_*.json via job_pipeline.build_deduped_view.
    Delta labels: NEW, CARRIED, RESCORED, REOPENED, REPOSTED, CLOSED, DROPPED_FROM_LATEST.

    With fuzzy=true, the configured provider can additionally collapse reposts
    (same role, new requisition ID) within one employer; merged clusters keep
    the newest record and list merged_keys. Pair verdicts are disk-cached.
    """
    slug = (country or "REMOTE").lower()
    provider = "off" if fuzzy else None
    try:
        if fuzzy and not is_demo():
            settings = configuration_service.load()["app_settings"]
            provider = settings.get("repost_matching_engine", DEFAULT_APP_SETTINGS["repost_matching_engine"])
        fuzzy = provider not in {None, "off"}
        if fuzzy:
            environment = _analysis_environment(provider, settings)
            view = pipeline_api.build_deduped_view(
                slug, job_repository.jobs_dir, fuzzy=True, repost_provider=provider,
                repost_model=environment["JOB_SEARCH_ANALYSIS_MODEL"] or None,
                repost_executable=environment["JOB_SEARCH_ANALYSIS_EXECUTABLE"] or None,
            )
        else:
            view = pipeline_api.build_deduped_view(slug, job_repository.jobs_dir)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Deduped build failed: {exc}")
    checkpoints = job_repository.checkpoints().get("applications", {})
    jobs: list[Dict[str, Any]] = []
    for key, entry in view["records"].items():
        r = pipeline_api.with_implicit_sponsor(entry["record"])
        dlabel = entry.get("delta", "CARRIED")
        if delta and dlabel != delta.upper():
            continue
        if not include_closed and dlabel in ("CLOSED",):
            continue
        if not include_dropped and dlabel == "DROPPED_FROM_LATEST":
            continue
        score = (r.get("fit") or {}).get("score", 0) or 0
        if min_score > 0 and score < min_score:
            continue
        if level and level.upper() != "ALL":
            if not level_matches_requested(r.get("level"), level):
                continue
        if search:
            q = search.lower()
            if q not in f"{r.get('company','')} {r.get('title','')} {r.get('location','')}".lower():
                continue
        if hire_type and hire_type.upper() != "ALL":
            if normalize_hire_type(hire_type) != record_hire_type(r):
                continue
        rc = dict(r)
        rc.update(_job_view_fields(r))
        rc["salary_sort_value"] = archive_salary_sort_value(r)
        jid = r.get("job_id", "")
        rc["application_status"] = _application_status_for_ui(checkpoints.get(jid, {}).get("status"))
        rc["delta"] = dlabel
        rc["hire_type"] = record_hire_type(r)
        rc["first_seen"] = entry.get("first_seen", "")
        rc["last_seen"] = entry.get("last_seen", "")
        rc["runs_seen"] = entry.get("runs_seen", [])
        rc["runs_count"] = len(entry.get("runs_seen", []))
        if entry.get("merged_keys"):
            rc["merged_keys"] = entry.get("merged_keys", [])
            rc["repost_count"] = entry.get("repost_count", 1)
        jobs.append(rc)
    jobs.sort(key=lambda x: ({"NEW": 0, "REOPENED": 1, "RESCORED": 2, "REPOSTED": 3, "CARRIED": 4, "CLOSED": 5, "DROPPED_FROM_LATEST": 6}.get(x.get("delta", "CARRIED"), 4), -(x.get("fit_score", 0) or 0)))
    total = len(jobs)
    counts: Dict[str, int] = {}
    for j in jobs:
        counts[j.get("delta", "CARRIED")] = counts.get(j.get("delta", "CARRIED"), 0) + 1
    result = {
        "country": (country or "REMOTE").upper(), "batches": view["batches"], "newest": view.get("newest", ""),
        "total_unique": total, "counts": counts, "limit": limit, "offset": offset, "fuzzy": fuzzy,
        "repost_matching_engine": provider, "jobs": jobs[offset:offset + limit],
    }
    if view.get("repost_warning"):
        result["repost_warning"] = view["repost_warning"]
    return result


@jobs_router.get("/deduped/export")
def export_deduped(
    country: str = "REMOTE",
    include_closed: bool = True,
    include_dropped: bool = True,
    delta: Optional[str] = None,
    min_score: int = 0,
    level: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 2000,
    fuzzy: bool = False,
    hire_type: Optional[str] = None,
) -> PlainTextResponse:
    """Export the deduplicated view across all dated batches as CSV."""
    import csv as _csv
    import io as _io

    result = get_deduped_view(
        country=country,
        include_closed=include_closed,
        include_dropped=include_dropped,
        delta=delta,
        min_score=min_score,
        level=level,
        search=search,
        limit=limit,
        offset=0,
        fuzzy=fuzzy,
        hire_type=hire_type,
    )
    buf = _io.StringIO()
    writer = _csv.writer(buf)
    writer.writerow(["job_id", "title", "company", "location", "country", "level",
                      "fit_score", "salary", "sponsorship", "posting_status",
                      "delta", "application_status", "hire_type", "apply_url"])
    for j in result.get("jobs", []):
        writer.writerow([
            j.get("job_id", ""), j.get("title", ""), j.get("company", ""),
            j.get("location", ""), j.get("country_code") or country.upper(),
            j.get("level", ""), (j.get("fit") or {}).get("score", j.get("fit_score", "")),
            j.get("salary", ""), (j.get("sponsorship") or {}).get("status", ""),
            j.get("posting_status", ""), j.get("delta", ""), j.get("application_status", ""),
            j.get("hire_type", ""),
            j.get("url", ""),
        ])
    slug = (country or "remote").lower()
    return PlainTextResponse(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=deduped_{slug}_export.csv"},
    )


@jobs_router.get("/deduped/report")
def export_deduped_markdown(
    country: str = "REMOTE",
    include_closed: bool = True,
    include_dropped: bool = True,
    delta: Optional[str] = None,
    min_score: int = 0,
    level: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 2000,
    fuzzy: bool = False,
    hire_type: Optional[str] = None,
) -> PlainTextResponse:
    """Download the deduplicated view as a Markdown report (no files written)."""
    result = get_deduped_view(
        country=country,
        include_closed=include_closed,
        include_dropped=include_dropped,
        delta=delta,
        min_score=min_score,
        level=level,
        search=search,
        limit=limit,
        offset=0,
        fuzzy=fuzzy,
        hire_type=hire_type,
    )
    jobs = result.get("jobs", [])
    counts = result.get("counts", {})
    lines = [
        f"# {(country or 'REMOTE').upper()} Deduped Report (on-demand{' + fuzzy reposts' if result.get('fuzzy') else ''}, newest wins)",
        "",
        f"Unique roles: {result.get('total_unique', len(jobs))} across {len(result.get('batches', []))} batches (newest: {result.get('newest', '')}).",
        f"Deltas: {', '.join(f'{k}: {v}' for k, v in sorted(counts.items()))}" if counts else "",
        "",
        *([result["repost_warning"], ""] if result.get("repost_warning") else []),
        "| Company | Role | Delta | Fit | Merged keys | First -> Last seen | Apply |",
        "|---|---|---|---|---|---|---|",
    ]
    for j in jobs:
        merged = j.get("repost_count", 1)
        lines.append(
            f"| {j.get('company', '')} | {j.get('title', '')} | {j.get('delta', '')} | "
            f"{j.get('fit_score', 0)} | {merged if merged > 1 else '-'} | "
            f"{j.get('first_seen', '')} -> {j.get('last_seen', '')} | [Apply]({j.get('url', '')}) |"
        )
    if not jobs:
        lines.append("| - | No unique roles found. Run discovery first. | - | - | - | - | - |")
    slug = (country or "remote").lower()
    return PlainTextResponse(
        "\n".join(lines) + "\n",
        media_type="text/markdown",
        headers={"Content-Disposition": f"attachment; filename=deduped_{slug}_report.md"},
    )


@jobs_router.get("/jobs/{job_id}")
def get_job(job_id: str, country: Optional[str] = None) -> Dict[str, Any]:
    # The canonical job ID uniquely identifies a registry record. Resolve it
    # before market/location filters: a role can belong to the UK pipeline while
    # its listed workplace is in another country, and the UI may also send a
    # stale market filter for a card that was already rendered.
    checkpoints = job_repository.checkpoints().get("applications", {})
    registry_records = job_repository.registry().get("records", {}).values()
    for record in registry_records:
        if record.get("job_id") == job_id:
            return _job_detail_view(record, job_id, checkpoints)

    inferred_country = country
    if not inferred_country or inferred_country.upper() == "ALL":
        if "-" in job_id:
            prefix = job_id.split("-")[0].upper()
            if len(prefix) == 2:
                inferred_country = prefix

    # 1. Search in inferred country or ALL
    records = job_repository.latest_records(inferred_country or "ALL")
    if inferred_country and inferred_country.upper() != "ALL":
        records = _scope_records_by_country(records, inferred_country)
    for r in records:
        if r.get("job_id") == job_id:
            return _job_detail_view(r, job_id, checkpoints)

    # 2. Global registry fallback
    if (inferred_country or "ALL") != "ALL":
        registry_records_scoped = _scope_records_by_country(job_repository.latest_records("ALL"), inferred_country or "")
        for r in registry_records_scoped:
            if r.get("job_id") == job_id:
                return _job_detail_view(r, job_id, checkpoints)

    raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")


@with_json_locks(lambda *args, **kwargs: [PIPELINE_ROOT / "jobs" / "registry" / "jobs.json"])
def _persist_rechecked_job(job: Dict[str, Any], original_checked_at: Optional[str]) -> None:
    job_id = str(job.get("job_id") or "")
    country_slug = str(job.get("country_code") or "UK").lower()
    persisted_fields = ("audit", "last_checked_at", "posting_status", "application_eligible", "hard_disqualifiers", "decision_history")
    update = {field: job[field] for field in persisted_fields if field in job}
    jobs_dir = PIPELINE_ROOT / "jobs"
    selected_file: Optional[Path] = None
    selected_records: Optional[list[dict[str, Any]]] = None
    fallback: tuple[Path, list[dict[str, Any]]] | None = None

    for path in sorted(jobs_dir.glob(f"{country_slug}_jobs_*.json"), reverse=True):
        try:
            rows = read_json(path)
        except Exception:
            continue
        if not isinstance(rows, list):
            continue
        matches = [row for row in rows if isinstance(row, dict) and row.get("job_id") == job_id]
        if not matches:
            continue
        if fallback is None:
            fallback = (path, rows)
        if original_checked_at and any(
            row.get("last_checked_at") == original_checked_at
            or (row.get("audit") if isinstance(row.get("audit"), dict) else {}).get("checked_at") == original_checked_at
            for row in matches
        ):
            selected_file, selected_records = path, rows
            break
    if selected_file is None and fallback is not None:
        selected_file, selected_records = fallback

    persisted = False
    if selected_file is not None and selected_records is not None:
        selected_records = [{**row, **update} if isinstance(row, dict) and row.get("job_id") == job_id else row for row in selected_records]
        try:
            write_json(selected_file, selected_records)
            persisted = True
        except Exception:
            logging.getLogger(__name__).warning("Could not persist posting recheck to %s.", selected_file.name)

    registry_path = PIPELINE_ROOT / "jobs" / "registry" / "jobs.json"
    if registry_path.exists():
        try:
            registry = load_registry(registry_path)
            for record in registry.get("records", {}).values():
                if isinstance(record, dict) and record.get("job_id") == job_id:
                    record.update(update)
                    write_json(registry_path, registry)
                    persisted = True
                    break
        except Exception:
            logging.getLogger(__name__).warning("Could not persist posting recheck to the job registry.")

    if not persisted:
        raise HTTPException(status_code=503, detail="The posting was checked, but its refreshed state could not be saved.")


@jobs_router.post("/jobs/{job_id}/recheck")
@with_json_locks(lambda *args, **kwargs: [job_repository.checkpoints_path])
def recheck_job_posting(job_id: str, country: Optional[str] = None) -> Dict[str, Any]:
    job = get_job(job_id, country)
    if job.get("link_quality") != "EXACT_REQUISITION" or not job.get("exact_apply_url"):
        raise HTTPException(status_code=409, detail="Only an exact requisition URL can be rechecked.")

    original_checked_at = job.get("last_checked_at") or (job.get("audit") or {}).get("checked_at")
    checked_at = iso_now()
    try:
        _title, _description, final_url, error = _read_job_link_details(job)
    except Exception as exc:
        logging.getLogger(__name__).warning("Posting recheck failed (%s).", type(exc).__name__)
        final_url, error = job.get("exact_apply_url"), "CHECK_FAILED"

    closed_errors = {"HTTP_404", "HTTP_410", "CLOSED_TEXT", "GENERIC_REDIRECT"}
    result = "CLOSED" if error in closed_errors else "CHECK_FAILED" if error else "OPEN"
    refreshed = dict(job)
    prior_audit = job.get("audit") if isinstance(job.get("audit"), dict) else {}
    refreshed["audit"] = {
        **prior_audit,
        "checked_at": checked_at,
        "source": "mission_control_targeted_recheck",
        "final_url": pipeline_api.canonicalize_url(final_url or job["exact_apply_url"]),
        "result": result,
        "detail": error or "Exact posting is reachable; sponsorship evidence was not re-audited.",
    }
    reasons = [error] if error else ["Targeted live posting check passed; existing eligibility and sponsorship evidence were retained."]
    if result == "CLOSED":
        refreshed["posting_status"] = "CLOSED"
        refreshed["application_eligible"] = False
        refreshed["last_checked_at"] = checked_at
        disqualifiers = set(refreshed.get("hard_disqualifiers") or [])
        disqualifiers.add(f"AUDIT_{error}")
        refreshed["hard_disqualifiers"] = sorted(disqualifiers)
    elif not error:
        refreshed["last_checked_at"] = checked_at
    history = list(job.get("decision_history") or [])
    history.append({
        "at": checked_at,
        "application_eligible": bool(refreshed.get("application_eligible")),
        "posting_status": refreshed.get("posting_status"),
        "sponsorship_status": (refreshed.get("sponsorship") or {}).get("status", "UNKNOWN"),
        "fit_score": (refreshed.get("fit") or {}).get("score", 0),
        "reasons": reasons,
        "source": "mission_control_targeted_recheck",
    })
    refreshed["decision_history"] = history
    _persist_rechecked_job(refreshed, original_checked_at)

    try:
        checkpoints = job_repository.checkpoints()
        application = checkpoints.get("applications", {}).get(job_id)
        if isinstance(application, dict) and not error:
            application["last_checked_at"] = checked_at
            job_repository.save_checkpoints(checkpoints)
    except Exception:
        logging.getLogger(__name__).warning("Could not update the application tracker with its posting check time.")

    return {
        "job_id": job_id,
        "checked_at": checked_at,
        "result": result,
        "error": error,
        "posting_status": refreshed.get("posting_status"),
        "application_eligible": bool(refreshed.get("application_eligible")),
        "last_checked_at": refreshed.get("last_checked_at"),
        "detail": refreshed["audit"]["detail"],
    }


async def _launch_application_for_job(
    job: dict[str, Any],
    engine: str,
    attach_resume_confirmed: bool = False,
    *,
    browser_mode: str = "managed",
    chrome_profile_dir_name: str | None = None,
    target_url: str | None = None,
    target_page_title: str | None = None,
) -> ApplicationAutofillV2Response:
    if engine == "gemini":
        if browser_mode == "managed":
            result = await application_autofill_service.launch_gemini_interactive(
                job, attach_resume_confirmed=attach_resume_confirmed,
            )
        else:
            result = await application_autofill_service.launch_gemini_interactive(
                job, attach_resume_confirmed=attach_resume_confirmed,
                browser_mode=browser_mode,
                chrome_profile_dir_name=chrome_profile_dir_name,
                target_url=target_url,
                target_page_title=target_page_title,
            )
    elif engine == "opencode" and browser_mode == "current_tab":
        if not target_url:
            raise HTTPException(status_code=400, detail="Open the extension on the job tab before starting this mode.")
        result = await application_autofill_service.launch_opencode(
            job, attach_resume_confirmed=attach_resume_confirmed,
            target_url=target_url, target_page_title=target_page_title,
        )
    elif engine in {"codex", "opencode"}:
        if browser_mode != "managed":
            raise HTTPException(status_code=400, detail="Choose AGY or OpenCode to fill the current Chrome tab.")
        launch = application_autofill_service.launch_opencode if engine == "opencode" else application_autofill_service.launch_codex_v2
        result = await launch(job, attach_resume_confirmed=attach_resume_confirmed)
    else:
        raise HTTPException(status_code=400, detail="Choose AGY/Gemini, Codex, or OpenCode.")
    try:
        if job_repository.checkpoints_path.exists():
            application_autofill_service.checkpoint_recorder(job)
        else:
            update_job_status(
                str(job.get("job_id") or ""),
                UpdateStatusRequest(application_status="drafted"),
                country=str(job.get("country_code") or "UK"),
            )
        result.tracker_updated = True
    except Exception as exc:
        logging.getLogger(__name__).warning("Interactive %s auto-fill launched but its application status was not recorded (%s).", engine, type(exc).__name__)
        result.warnings.append(f"{engine.title()} is running, but the application tracker did not update. You can still mark it submitted after you submit on the employer site.")
    return result


@jobs_router.post("/applications/autofill-v2/start", response_model=ApplicationAutofillV2Response)
async def start_application_autofill_v2(req: ApplicationAutofillV2Request) -> ApplicationAutofillV2Response:
    """Start an interactive Gemini or Codex CLI session for one application."""
    try:
        job = get_job(req.job_id, req.country)
    except HTTPException as exc:
        # The UI's selected market can change while a role card is still in
        # flight. Resolve the exact role ID without that stale country filter.
        if exc.status_code != 404 or not req.country:
            raise
        job = get_job(req.job_id)
    if req.posting_reviewed:
        job = {**job, "_preparation_reviewed": True}
    engine = req.engine or application_autofill_service._resolve_engine(None)[0]
    return await _launch_application_for_job(job, engine, req.attach_resume_confirmed)


def _request_host_is_loopback(request: Request) -> bool:
    host = request.url.hostname
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _development_ui_origin() -> str | None:
    value = os.environ.get("JOB_SEARCH_DEV_UI_ORIGIN", "").rstrip("/")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if port and parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"} and not (
        parsed.username is not None or parsed.password is not None or parsed.path or parsed.query or parsed.fragment
    ):
        return value
    return None


def _configured_ui_origins() -> set[str]:
    configured = {
        value.strip().rstrip("/")
        for value in os.environ.get(
            "MISSION_CONTROL_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if value.strip()
    }
    backend_port = os.environ.get("PORT", "8050")
    configured.update({f"http://localhost:{backend_port}", f"http://127.0.0.1:{backend_port}"})
    if dev_origin := _development_ui_origin():
        configured.add(dev_origin)
    return configured


def _require_local_ui_request(request: Request, *, mutation: bool) -> str:
    origin = request.headers.get("origin")
    if not origin and not mutation:
        referer = request.headers.get("referer")
        origin = f"{urlsplit(referer).scheme}://{urlsplit(referer).netloc}" if referer else ""
    if (
        not origin
        or origin.rstrip("/") not in _configured_ui_origins()
        or not _request_host_is_loopback(request)
        or (mutation and request.headers.get("x-requested-with") != "Mission-Control")
    ):
        raise HTTPException(status_code=403, detail="Use Job Search Settings on this device to manage the extension pairing.")
    parsed = urlsplit(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(status_code=403, detail="The application origin is not allowed for extension pairing.")
    try:
        loopback_origin = parsed.hostname == "localhost" or ipaddress.ip_address(parsed.hostname).is_loopback
    except ValueError:
        loopback_origin = False
    if not loopback_origin:
        raise HTTPException(status_code=403, detail="Pairing is limited to the local application.")
    return origin.rstrip("/")


def _require_chrome_extension_request(request: Request) -> None:
    origin = request.headers.get("origin")
    extension_id = request.headers.get("x-mission-control-extension-id")
    origin_id = origin.removeprefix("chrome-extension://") if origin in CHROME_EXTENSION_ORIGINS else None
    # Chrome omits Origin on extension GET requests covered by host permissions.
    # The explicit ID handles that case; it never replaces the pairing token/code,
    # and an unexpected web Origin must still be rejected even with this header.
    if (
        not _request_host_is_loopback(request)
        or (origin is not None and origin_id is None)
        or (extension_id is not None and extension_id not in CHROME_EXTENSION_IDS)
        or (origin_id is None and extension_id is None)
        or (origin_id is not None and extension_id is not None and extension_id != origin_id)
    ):
        raise HTTPException(status_code=403, detail={
            "code": "extension_identity_rejected",
            "message": "This Job Search installation does not recognize the Companion extension. Use the Companion build linked in Job Search Settings.",
        })


def _get_chrome_extension_pairing(request: Request) -> dict[str, Any]:
    _require_chrome_extension_request(request)
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail={"code": "pairing_required", "message": "Open Job Search Companion and select Connect."})
    pairing = chrome_extension_service.authenticate(token)
    if not pairing:
        raise HTTPException(status_code=401, detail={"code": "pairing_required", "message": "The extension connection is missing or revoked. Reconnect from Job Search Companion."})
    return pairing


@jobs_router.get("/extension/download", response_class=Response)
def download_chrome_extension(request: Request) -> Response:
    _require_local_ui_request(request, mutation=False)
    try:
        filename, content = build_extension_zip()
    except (OSError, ValueError):
        logger.exception("Chrome extension package could not be built.")
        raise HTTPException(status_code=503, detail="The Chrome extension package is unavailable.") from None
    return Response(
        content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


@jobs_router.post("/extension/pairing-codes")
def create_chrome_extension_pairing_code(request: Request) -> dict[str, Any]:
    app_origin = _require_local_ui_request(request, mutation=True)
    return chrome_extension_service.create_pairing_code(app_origin)


@jobs_router.post("/extension/pair")
def pair_chrome_extension(req: ChromeExtensionPairRequest, request: Request) -> dict[str, Any]:
    _require_chrome_extension_request(request)
    try:
        return chrome_extension_service.exchange_pairing_code(req.code, request.client.host if request.client else "local")
    except ValueError as exc:
        raise HTTPException(status_code=401, detail={"code": "pairing_code_invalid", "message": str(exc)}) from exc


@jobs_router.get("/extension/pairings")
def list_chrome_extension_pairings(request: Request) -> list[dict[str, Any]]:
    _require_local_ui_request(request, mutation=False)
    return chrome_extension_service.list_pairings()


@jobs_router.post("/extension/connection-requests", status_code=201)
def request_chrome_extension_connection(request: Request, response: Response) -> dict[str, str]:
    _require_chrome_extension_request(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        return chrome_extension_service.request_connection(_development_ui_origin() or f"{request.url.scheme}://{request.url.netloc}")
    except ValueError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc


@jobs_router.get("/extension/connection-requests/{request_id}")
def get_chrome_extension_connection(request_id: str, request: Request, response: Response) -> dict[str, str]:
    origin = _require_local_ui_request(request, mutation=False)
    response.headers["Cache-Control"] = "no-store"
    if not chrome_extension_service.has_pending_connection(request_id, origin):
        raise HTTPException(status_code=404, detail="This connection request has ended. Open the extension to check its status or connect again.")
    return {"status": "pending"}


@jobs_router.post("/extension/connection-requests/{request_id}/decision")
def decide_chrome_extension_connection(
    request_id: str, decision: ChromeExtensionConnectionDecision, request: Request, response: Response,
) -> dict[str, str]:
    origin = _require_local_ui_request(request, mutation=True)
    response.headers["Cache-Control"] = "no-store"
    if not chrome_extension_service.decide_connection(request_id, origin, decision.allow):
        raise HTTPException(status_code=404, detail="This connection request has ended. Open the extension to check its status or connect again.")
    return {"status": "approved" if decision.allow else "declined"}


@jobs_router.post("/extension/connection-requests/{request_id}/status")
def get_chrome_extension_connection_status(request_id: str, request: Request, response: Response) -> dict[str, str]:
    _require_chrome_extension_request(request)
    response.headers["Cache-Control"] = "no-store"
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(status_code=401, detail="The extension connection credential is missing or invalid.")
    return chrome_extension_service.connection_status(request_id, token)


@jobs_router.delete("/extension/pairings/{pairing_id}")
def revoke_chrome_extension_pairing(pairing_id: str, request: Request) -> dict[str, bool]:
    _require_local_ui_request(request, mutation=True)
    return {"revoked": chrome_extension_service.revoke_pairing(pairing_id)}


@jobs_router.delete("/extension/connection")
def disconnect_chrome_extension(request: Request) -> dict[str, bool]:
    """Revoke the pairing that authenticated this Companion request."""
    pairing = _get_chrome_extension_pairing(request)
    return {"revoked": chrome_extension_service.revoke_pairing(pairing["pairing_id"])}


@jobs_router.get("/extension/context")
def get_chrome_extension_context(request: Request) -> dict[str, Any]:
    return chrome_extension_service.context(_get_chrome_extension_pairing(request))


@jobs_router.post("/extension/preview")
async def preview_chrome_extension_job(req: ChromeExtensionPreviewRequest, request: Request) -> dict[str, Any]:
    _get_chrome_extension_pairing(request)
    try:
        return await asyncio.to_thread(chrome_extension_service.preview, req)
    except ManualJobImportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@jobs_router.post("/extension/preparations", status_code=202)
async def start_chrome_extension_preparation(
    req: ChromeExtensionPreparationRequest, request: Request,
) -> dict[str, Any]:
    pairing = _get_chrome_extension_pairing(request)
    try:
        operation, created = chrome_extension_service.accept_operation(pairing["pairing_id"], req)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": "request_conflict", "message": str(exc)}) from exc
    return {
        "operation_id": operation.get("operation_id"),
        "state": operation.get("state"),
        "created": created,
    }


@jobs_router.post("/extension/applied-preview")
def preview_chrome_extension_applied(req: ChromeExtensionPreviewRequest, request: Request) -> dict[str, Any]:
    _get_chrome_extension_pairing(request)
    try:
        return chrome_extension_service.applied_preview(req)
    except ManualJobImportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@jobs_router.post("/extension/applied")
def mark_chrome_extension_applied(req: ChromeExtensionAppliedRequest, request: Request) -> dict[str, Any]:
    pairing = _get_chrome_extension_pairing(request)
    if not req.confirmed_submission:
        raise HTTPException(status_code=400, detail="Confirm submission by clicking Mark as applied.")
    try:
        posting_url, record = chrome_extension_service.applied_target(req.country_code, req.url)
        if record:
            job_id, country = record["job_id"], record["country_code"]
        else:
            if not all(str(value or "").strip() for value in (req.company, req.title, req.description, req.reviewed_apply_url)):
                raise HTTPException(status_code=400, detail="Read and review the job details before saving a new application. On an unsupported confirmation page, open the original job posting.")
            preview = chrome_extension_service.manual_import.preview_link(req.country_code, posting_url)
            if preview.get("apply_url") != req.reviewed_apply_url:
                raise HTTPException(status_code=409, detail="The job link changed. Read the job again before marking it applied.")
            imported = chrome_extension_service.manual_import.import_link(SimpleNamespace(
                country_code=req.country_code, apply_url=req.reviewed_apply_url,
                original_apply_url=posting_url, company=req.company, title=req.title,
                description=req.description, location=req.location, requisition_id=req.requisition_id,
                already_applied=False, applied_at=None, metadata_source=preview.get("metadata_source"),
            ))
            job_id, country = imported["job_id"], imported["country_code"]
    except ManualJobImportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    application = get_application_tracking(job_id, country)
    status = _canonical_application_status(application.get("status"))
    already_applied = status == "SUBMITTED"
    if status not in {"NOT_APPLIED", "SHORTLISTED", "DRAFTED", "APPROVED", "SUBMISSION_UNCONFIRMED", "MANUAL_ACTION_REQUIRED", "SUBMITTED"}:
        raise HTTPException(status_code=409, detail="This job has a later or closed application stage. Update it in My Jobs to preserve its history.")
    if not already_applied:
        try:
            update_job_status(job_id, UpdateStatusRequest(
                application_status="applied", confirmed_submission=True,
                notes="User marked applied from the Job Search Companion Chrome extension.",
            ), country)
        except HTTPException as exc:
            # A simultaneous click may have completed the same transition.
            if exc.status_code != 409 or _canonical_application_status(get_application_tracking(job_id, country).get("status")) != "SUBMITTED":
                raise
            already_applied = True
    application = get_application_tracking(job_id, country)
    return {
        "job_id": job_id, "company": application.get("company"), "title": application.get("title"),
        "application_status": "applied", "already_applied": already_applied,
        "applied_at": application.get("applied_at"), "next_action_due_at": application.get("next_action_due_at"),
        "pipeline_url": f"{pairing['app_origin']}/?" + urlencode({"view": "jobs", "job_id": job_id}),
    }


@jobs_router.get("/extension/operations/by-client/{client_request_id}")
def get_chrome_extension_operation_by_client_id(client_request_id: str, request: Request) -> dict[str, Any]:
    pairing = _get_chrome_extension_pairing(request)
    response = chrome_extension_service.operation_for_client_request(client_request_id, pairing)
    if not response:
        raise HTTPException(status_code=404, detail="No accepted preparation request matches this ID.")
    return response


@jobs_router.post("/extension/operations/{operation_id}/resolve-launch")
def resolve_chrome_extension_launch(
    operation_id: str, req: AutofillLaunchResolutionRequest, request: Request,
) -> dict[str, Any]:
    pairing = _get_chrome_extension_pairing(request)
    try:
        operation = chrome_extension_service.resolve_unknown_operation(
            operation_id, pairing, req.confirm_no_running_process,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": "launch_resolution_required", "message": str(exc)}) from exc
    if not operation:
        raise HTTPException(status_code=404, detail="No unresolved launch was found for this operation.")
    return operation


@jobs_router.post("/extension/operations/{operation_id}/cancel")
async def cancel_chrome_extension_operation(operation_id: str, request: Request) -> dict[str, Any]:
    pairing = _get_chrome_extension_pairing(request)
    operation = await chrome_extension_service.cancel_operation(operation_id, pairing)
    if not operation:
        raise HTTPException(status_code=404, detail="Preparation operation was not found.")
    return operation


@jobs_router.post("/applications/{job_id}/resolve-launch-ownership")
def resolve_application_launch_ownership(
    job_id: str, req: AutofillLaunchResolutionRequest,
) -> dict[str, bool]:
    if not req.confirm_no_running_process:
        raise HTTPException(status_code=409, detail="Check that no AGY or Codex preparation window is still running before resolving this role.")
    return {"resolved": application_autofill_service.resolve_unknown_launch(job_id)}


@jobs_router.get("/extension/operations/{operation_id}")
def get_chrome_extension_operation(operation_id: str, request: Request) -> dict[str, Any]:
    pairing = _get_chrome_extension_pairing(request)
    response = chrome_extension_service.operation_response(operation_id, pairing)
    if not response:
        raise HTTPException(status_code=404, detail="Preparation operation was not found.")
    return response


def _normalise_application_notes(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, str) and value.strip():
        return [{"at": None, "text": value.strip(), "source": "legacy"}]
    return []


@jobs_router.get("/applications/preparation-sessions")
def list_application_preparation_sessions() -> list[dict[str, Any]]:
    """List recent application preparation sessions and their durable states."""
    return application_autofill_service.recent_preparation_sessions()


@jobs_router.post("/applications/preparation-sessions/{preparation_id}/close")
def close_application_preparation_session(preparation_id: str) -> dict[str, Any]:
    """Mark a reviewed role complete after its visible preparation window is closed."""
    return application_autofill_service.close_preparation_session(preparation_id)


@jobs_router.get("/diagnostics/bundle")
def get_diagnostics_bundle() -> dict[str, Any]:
    """Return an opt-in, sanitized diagnostics bundle without candidate PII or secrets."""
    from backend.services.diagnostics import create_diagnostic_bundle
    return create_diagnostic_bundle(PIPELINE_ROOT)


@jobs_router.post("/diagnostics/prune")
def prune_diagnostics(max_age_days: int = 14) -> dict[str, int]:
    """Prune local diagnostic audit logs and artifacts older than max_age_days."""
    from backend.services.diagnostics import prune_diagnostic_artifacts
    return prune_diagnostic_artifacts(PIPELINE_ROOT, max_age_days=max(1, min(365, max_age_days)))


@jobs_router.get("/applications/action-queue")
def list_application_action_queue() -> Dict[str, Any]:
    checkpoints = job_repository.checkpoints()
    applications = checkpoints.get("applications", {})
    if not isinstance(applications, dict):
        raise HTTPException(status_code=503, detail="Application state has an invalid structure.")

    terminal_statuses = {"REJECTED", "WITHDRAWN", "CLOSED", "ARCHIVED"}
    items: list[dict[str, Any]] = []
    for job_id, application in applications.items():
        if not isinstance(application, dict):
            continue
        action = str(application.get("next_action") or "").strip()
        status = _canonical_application_status(application.get("status") or "NOT_APPLIED")
        if not action or status in terminal_statuses:
            continue
        due_at = str(application.get("next_action_due_at") or "")[:10] or None
        items.append({
            "job_id": str(application.get("job_id") or job_id),
            "company": str(application.get("company") or ""),
            "title": str(application.get("title") or ""),
            "country_code": str(application.get("country_code") or ""),
            "status": status,
            "next_action": action,
            "next_action_due_at": due_at,
            "apply_url": application.get("apply_url"),
            "updated_at": application.get("updated_at"),
        })

    items.sort(key=lambda item: (str(item.get("next_action_due_at") or "9999-12-31"), item["company"].casefold(), item["title"].casefold()))
    today = dt.date.today().isoformat()
    overdue_items = [item for item in items if item.get("next_action_due_at") and item["next_action_due_at"] < today]
    due_today_items = [item for item in items if item.get("next_action_due_at") == today]
    upcoming_items = [item for item in items if item.get("next_action_due_at") and item["next_action_due_at"] > today]
    unscheduled_items = [item for item in items if not item.get("next_action_due_at")]

    return {
        "items": items,
        "overdue_items": overdue_items,
        "due_today_items": due_today_items,
        "upcoming_items": upcoming_items,
        "unscheduled_items": unscheduled_items,
        "overdue_count": len(overdue_items),
        "due_today_count": len(due_today_items),
        "upcoming_count": len(upcoming_items),
        "as_of": today,
    }


@jobs_router.get("/workspace/today")
def get_today_workspace() -> Dict[str, Any]:
    """Provide deterministic items and reconciled counts for the Today workspace.

    Includes:
    - Overdue and due-today follow-ups (strictly filtered by recorded next_action_due_at <= today)
    - Roles needing verification (unverified UK exact requisitions not in terminal stages)
    - Ready / resumable preparation (roles with an exact HTTPS link that are not yet submitted)
    """
    checkpoints = job_repository.checkpoints()
    applications = checkpoints.get("applications", {})
    if not isinstance(applications, dict):
        applications = {}

    terminal_statuses = {"REJECTED", "WITHDRAWN", "CLOSED", "ARCHIVED"}
    today = dt.date.today().isoformat()

    # 1. Follow-up items
    overdue_items = []
    due_today_items = []
    for job_id, app in applications.items():
        if not isinstance(app, dict):
            continue
        status = _canonical_application_status(app.get("status") or "NOT_APPLIED")
        if status in terminal_statuses:
            continue
        action = str(app.get("next_action") or "").strip()
        due_at = str(app.get("next_action_due_at") or "")[:10] or None
        if not due_at or not action:
            continue
        item = {
            "job_id": str(app.get("job_id") or job_id),
            "company": str(app.get("company") or "Employer unlisted"),
            "title": str(app.get("title") or "Untitled role"),
            "country_code": str(app.get("country_code") or ""),
            "status": _application_status_for_ui(status),
            "next_action": action,
            "next_action_due_at": due_at,
            "apply_url": app.get("apply_url") or "",
        }
        if due_at < today:
            overdue_items.append(item)
        elif due_at == today:
            due_today_items.append(item)

    overdue_items.sort(key=lambda x: (x["next_action_due_at"], x["company"].casefold()))
    due_today_items.sort(key=lambda x: (x["company"].casefold(), x["title"].casefold()))

    # 2. Registry roles
    reg = job_repository.registry()
    all_records = list(reg.get("records", {}).values())

    needs_verification_all = []
    ready_to_prepare_all = []
    drafting_count = 0

    for r in all_records:
        jid = str(r.get("job_id") or "")
        app = applications.get(jid, {})
        status = _canonical_application_status(app.get("status") if isinstance(app, dict) else "NOT_APPLIED")
        if status in {"SUBMITTED", "APPLIED", "APPROVED", "INTERVIEWING", "INTERVIEW", "SCREEN", "OFFER"}:
            continue

        # Check needs verification: UK exact ATS import not eligible
        is_uk = str(r.get("country_code") or "").upper() == "UK"
        has_exact = bool(r.get("exact_apply_url"))
        can_prepare = preparation_block(r) is None

        if is_uk and has_exact and _needs_role_verification(r) and status in {"NOT_APPLIED", "SHORTLISTED", "DRAFTED"}:
            needs_verification_all.append({
                "job_id": jid,
                "title": r.get("title") or "Untitled role",
                "company": r.get("company") or "Employer unlisted",
                "country_code": "UK",
                "exact_apply_url": r.get("exact_apply_url") or "",
                "source_site": (r.get("source") or {}).get("site") or "ATS",
            })

        # Preparation is available regardless of suitability or posting status;
        # a usable exact URL is the only role-level requirement.
        if can_prepare and has_exact:
            if status == "DRAFTED":
                drafting_count += 1
            fit_score = (r.get("fit") or {}).get("score")
            ready_to_prepare_all.append({
                "job_id": jid,
                "title": r.get("title") or "Untitled role",
                "company": r.get("company") or "Employer unlisted",
                "country_code": r.get("country_code") or "UK",
                "status": _application_status_for_ui(status),
                "fit_score": fit_score if isinstance(fit_score, (int, float)) else None,
                "is_drafting": status == "DRAFTED",
                "exact_apply_url": r.get("exact_apply_url") or r.get("apply_url") or "",
            })

    # Sort ready to prepare: drafting roles first, then descending fit score
    ready_to_prepare_all.sort(
        key=lambda x: (not x["is_drafting"], -(x["fit_score"] or 0), x["company"].casefold())
    )

    return {
        "as_of": today,
        "summary": {
            "overdue_count": len(overdue_items),
            "due_today_count": len(due_today_items),
            "needs_verification_count": len(needs_verification_all),
            "resumable_preparation_count": drafting_count,
            "ready_to_prepare_count": len(ready_to_prepare_all),
        },
        "follow_ups": {
            "overdue": overdue_items[:5],
            "today": due_today_items[:5],
            "overdue_count": len(overdue_items),
            "today_count": len(due_today_items),
        },
        "needs_verification": {
            "items": needs_verification_all[:5],
            "total_count": len(needs_verification_all),
        },
        "ready_to_prepare": {
            "items": ready_to_prepare_all[:5],
            "total_count": len(ready_to_prepare_all),
            "drafting_count": drafting_count,
        },
    }


@jobs_router.get("/applications/{job_id}/tracking")
def get_application_tracking(job_id: str, country: Optional[str] = None) -> Dict[str, Any]:
    checkpoints = job_repository.checkpoints()
    applications = checkpoints.get("applications", {})
    application = applications.get(job_id) if isinstance(applications, dict) else None
    if isinstance(application, dict):
        result = dict(application)
        history = result.get("status_history")
        if isinstance(history, list):
            result["status_history"] = [
                {
                    **event,
                    "event_id": event.get("event_id") or uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"mission-control:{job_id}:{index}:{event.get('at', '')}:{event.get('status', '')}",
                    ).hex,
                }
                if isinstance(event, dict) else event
                for index, event in enumerate(history)
            ]
        result["notes"] = _normalise_application_notes(result.get("notes"))
        if result.get("next_action_due_at"):
            result["next_action_due_at"] = str(result["next_action_due_at"])[:10]
        result["contacts"] = application.get("contacts") or []
        result["interviews"] = application.get("interviews") or []
        result["applied_at"] = application.get("applied_at")
        return result

    canonical_job = get_job(job_id, country)
    return {
        "job_id": job_id,
        "company": canonical_job.get("company", ""),
        "title": canonical_job.get("title", ""),
        "country_code": canonical_job.get("country_code") or country or "UK",
        "apply_url": canonical_job.get("exact_apply_url") or canonical_job.get("url"),
        "status": str(canonical_job.get("application_status") or "not_applied").upper(),
        "next_action": None,
        "next_action_due_at": None,
        "contact_route": None,
        "resume_variant": None,
        "notes": [],
        "status_history": [],
        "contacts": [],
        "interviews": [],
        "applied_at": canonical_job.get("applied_at"),
    }


@jobs_router.patch("/applications/{job_id}/events/correction")
@with_json_locks(lambda *args, **kwargs: [
    PIPELINE_ROOT / ".internal" / "transactions" / "transaction-gate",
    job_repository.checkpoints_path,
    PIPELINE_ROOT / "jobs" / "registry" / "jobs.json",
    *(PIPELINE_ROOT / "jobs").glob("*.json"),
])
def correct_application_event(
    job_id: str, req: CorrectApplicationEventRequest, country: Optional[str] = None,
) -> Dict[str, Any]:
    checkpoints_path = job_repository.checkpoints_path
    try:
        checkpoints = job_repository.checkpoints()
    except RepositoryStateError:
        raise HTTPException(status_code=503, detail="Application history is unreadable; refusing to correct it.") from None
    applications = checkpoints.get("applications", {})
    application = applications.get(job_id) if isinstance(applications, dict) else None
    if not isinstance(application, dict):
        raise HTTPException(status_code=404, detail="The tracked role was not found.")
    history = application.get("status_history")
    if not isinstance(history, list):
        raise HTTPException(status_code=409, detail="This role has no status events to correct.")

    target_index = None
    target = None
    for index, event in enumerate(history):
        if not isinstance(event, dict):
            continue
        event_id = event.get("event_id") or uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"mission-control:{job_id}:{index}:{event.get('at', '')}:{event.get('status', '')}",
        ).hex
        event["event_id"] = event_id
        if event_id == req.event_id:
            target_index, target = index, event
    if target is None or not target.get("status") or target.get("event_type") == "correction" or target.get("event") == "tracking_updated":
        raise HTTPException(status_code=404, detail="The status event was not found.")
    if target.get("superseded_by"):
        raise HTTPException(status_code=409, detail="This event was already corrected.")
    previous_event_status = str(target.get("status") or "").upper()
    if req.corrected_status == previous_event_status:
        raise HTTPException(status_code=400, detail="Choose a different stage to correct this event.")
    if req.corrected_status == "SUBMITTED":
        raise HTTPException(status_code=400, detail="Use the Applied action with submission confirmation to record a valid submission.")

    now_str = iso_now()
    correction_id = uuid.uuid4().hex
    target["superseded_by"] = correction_id
    target["correction_reason"] = req.reason.strip()
    correction_event = {
        "event_id": correction_id,
        "event_type": "correction",
        "corrects_event_id": req.event_id,
        "status": req.corrected_status,
        "at": now_str,
        "note": req.reason.strip(),
        "source": "mission_control_correction",
        "counts_as_status_event": req.corrected_status == "SUBMITTED",
    }
    history.append(correction_event)

    later_valid = [
        event for event in history[target_index + 1:-1]
        if isinstance(event, dict) and event.get("status") and not event.get("superseded_by")
        and event.get("event_type") != "correction" and event.get("event") != "tracking_updated"
    ]
    application["status"] = str(later_valid[-1]["status"]).upper() if later_valid else req.corrected_status
    application["stage_changed_at"] = now_str
    application["updated_at"] = now_str
    valid_events = [
        event for event in history if isinstance(event, dict) and event.get("status") and not event.get("superseded_by") and event.get("event") != "tracking_updated"
    ]
    submitted_events = [event for event in valid_events if str(event.get("status")).upper() in {"SUBMITTED", "APPLIED"}]
    if submitted_events:
        latest_submission = submitted_events[-1]
        application["applied_at"] = latest_submission.get("applied_at") or latest_submission.get("at")
    else:
        application.pop("applied_at", None)
    saved_events = [event for event in valid_events if str(event.get("status")).upper() == "SHORTLISTED" and event.get("event_type") != "correction"]
    if saved_events:
        application["saved_at"] = application.get("saved_at") or saved_events[0].get("at")
    else:
        application.pop("saved_at", None)
    checkpoints["updated_at"] = now_str
    checkpoints["funnel_metrics"] = _compute_funnel_metrics(applications)

    updates: dict[Path, Any] = {checkpoints_path: checkpoints}
    registry_path = PIPELINE_ROOT / "jobs" / "registry" / "jobs.json"
    if registry_path.exists():
        registry = load_registry(registry_path)
        for record in registry.get("records", {}).values():
            if isinstance(record, dict) and record.get("job_id") == job_id:
                record["application_status"] = application["status"]
                if application.get("saved_at"):
                    record["saved_at"] = application["saved_at"]
                else:
                    record.pop("saved_at", None)
                if application.get("applied_at"):
                    record["applied_at"] = application["applied_at"]
                else:
                    record.pop("applied_at", None)
                record.setdefault("decision_history", []).append({
                    "at": now_str, "application_status": application["status"],
                    "event": "status_corrected", "reason": req.reason.strip(),
                    "source": "mission_control_correction",
                })
                updates[registry_path] = registry
                break

    jobs_dir = PIPELINE_ROOT / "jobs"
    for batch_path in jobs_dir.glob("*.json") if jobs_dir.exists() else []:
        try:
            records = read_json(batch_path)
            if isinstance(records, list):
                changed = False
                for record in records:
                    if isinstance(record, dict) and record.get("job_id") == job_id:
                        record["application_status"] = application["status"]
                        if application.get("saved_at"):
                            record["saved_at"] = application["saved_at"]
                        else:
                            record.pop("saved_at", None)
                        if application.get("applied_at"):
                            record["applied_at"] = application["applied_at"]
                        else:
                            record.pop("applied_at", None)
                        changed = True
                if changed:
                    updates[batch_path] = records
        except Exception:
            continue
    try:
        commit_json_transaction_locked(PIPELINE_ROOT, updates)
    except Exception:
        logging.exception("Could not commit application event correction")
        raise HTTPException(status_code=503, detail="The correction is recorded in a recovery journal. Restart Mission Control and retry if it is not visible.") from None
    _refresh_application_funnel_report()
    return {**application, "job_id": job_id, "corrected_event_id": req.event_id,
            "correction_reason": req.reason.strip(), "funnel_metrics": checkpoints["funnel_metrics"]}


@jobs_router.post("/applications/{job_id}/responses")
@with_json_locks(lambda *args, **kwargs: [
    PIPELINE_ROOT / ".internal" / "transactions" / "transaction-gate",
    job_repository.checkpoints_path,
])
def record_recruiter_response(job_id: str, req: RecordRecruiterResponseRequest) -> Dict[str, Any]:
    if req.confirmed_response is not True:
        raise HTTPException(status_code=400, detail="Confirm that you received a recruiter or employer response.")
    try:
        checkpoints = job_repository.checkpoints()
    except RepositoryStateError:
        raise HTTPException(status_code=503, detail="Application history is unreadable; refusing to record a response.") from None
    applications = checkpoints.get("applications", {})
    application = applications.get(job_id) if isinstance(applications, dict) else None
    if not isinstance(application, dict):
        raise HTTPException(status_code=404, detail="Track this application before recording a response.")
    history = application.get("status_history")
    if not isinstance(history, list):
        raise HTTPException(status_code=409, detail="Application event history is invalid.")
    has_submission = any(
        isinstance(event, dict) and not event.get("superseded_by") and is_confirmed_submission_event(event)
        for event in history
    )
    if not has_submission:
        raise HTTPException(status_code=409, detail="Record a confirmed application submission before its response.")
    now = dt.datetime.now(dt.timezone.utc)
    occurred_at = req.occurred_at.astimezone(dt.timezone.utc) if req.occurred_at else now
    if occurred_at > now:
        raise HTTPException(status_code=400, detail="The response date cannot be in the future.")
    response_event = {
        "event_id": uuid.uuid4().hex,
        "event_type": "recruiter_response",
        "status": "RECRUITER_RESPONSE",
        "at": occurred_at.isoformat(),
        "note": "User confirmed recruiter response received." + (f" {req.note.strip()}" if req.note and req.note.strip() else ""),
        "source": "mission_control_ui",
    }
    history.append(response_event)
    application["updated_at"] = iso_now()
    checkpoints["updated_at"] = application["updated_at"]
    checkpoints["funnel_metrics"] = _compute_funnel_metrics(applications)
    try:
        commit_json_transaction_locked(PIPELINE_ROOT, {job_repository.checkpoints_path: checkpoints})
    except Exception:
        logging.exception("Could not record recruiter response")
        raise HTTPException(status_code=503, detail="The response event is in a recovery journal. Restart Mission Control and check the tracker.") from None
    _refresh_application_funnel_report()
    return {**application, "job_id": job_id, "recorded_response": response_event,
            "funnel_metrics": checkpoints["funnel_metrics"]}


@jobs_router.patch("/applications/{job_id}/responses/{event_id}/correction")
@with_json_locks(lambda *args, **kwargs: [
    PIPELINE_ROOT / ".internal" / "transactions" / "transaction-gate",
    job_repository.checkpoints_path,
])
def correct_recruiter_response(
    job_id: str, event_id: str, req: CorrectRecruiterResponseRequest,
) -> Dict[str, Any]:
    try:
        checkpoints = job_repository.checkpoints()
    except RepositoryStateError:
        raise HTTPException(status_code=503, detail="Application history is unreadable; refusing to correct the response.") from None
    applications = checkpoints.get("applications", {})
    application = applications.get(job_id) if isinstance(applications, dict) else None
    if not isinstance(application, dict) or not isinstance(application.get("status_history"), list):
        raise HTTPException(status_code=404, detail="The recruiter response event was not found.")
    target = next((event for event in application["status_history"]
                   if isinstance(event, dict) and event.get("event_id") == event_id), None)
    if not target or target.get("event_type") != "recruiter_response":
        raise HTTPException(status_code=404, detail="The recruiter response event was not found.")
    if target.get("superseded_by"):
        raise HTTPException(status_code=409, detail="This recruiter response was already corrected.")
    correction_id = uuid.uuid4().hex
    target["superseded_by"] = correction_id
    target["correction_reason"] = req.reason.strip()
    application["status_history"].append({
        "event_id": correction_id,
        "event_type": "recruiter_response_correction",
        "corrects_event_id": event_id,
        "at": iso_now(),
        "note": req.reason.strip(),
        "source": "mission_control_correction",
    })
    application["updated_at"] = iso_now()
    checkpoints["updated_at"] = application["updated_at"]
    checkpoints["funnel_metrics"] = _compute_funnel_metrics(applications)
    try:
        commit_json_transaction_locked(PIPELINE_ROOT, {job_repository.checkpoints_path: checkpoints})
    except Exception:
        logging.exception("Could not correct recruiter response")
        raise HTTPException(status_code=503, detail="The correction is in a recovery journal. Restart Mission Control and check the tracker.") from None
    _refresh_application_funnel_report()
    return {**application, "job_id": job_id, "corrected_response_event_id": event_id,
            "correction_event_id": correction_id,
            "correction_reason": req.reason.strip(), "funnel_metrics": checkpoints["funnel_metrics"]}


@jobs_router.patch("/applications/{job_id}/tracking")
@with_json_locks(lambda *args, **kwargs: [job_repository.checkpoints_path])
def update_application_tracking(
    job_id: str,
    req: UpdateApplicationTrackingRequest,
    country: Optional[str] = None,
) -> Dict[str, Any]:
    try:
        checkpoints = read_json(job_repository.checkpoints_path) if job_repository.checkpoints_path.exists() else job_repository.checkpoints()
    except Exception:
        raise HTTPException(status_code=503, detail="Application state is unreadable; refusing to overwrite it.") from None
    if not isinstance(checkpoints, dict) or not isinstance(checkpoints.get("applications", {}), dict):
        raise HTTPException(status_code=503, detail="Application state has an invalid structure; refusing to overwrite it.")

    applications = checkpoints.setdefault("applications", {})
    application = applications.get(job_id)
    if not isinstance(application, dict):
        try:
            canonical_job = get_job(job_id, country)
        except HTTPException:
            raise HTTPException(status_code=404, detail="The job record was not found.") from None
        application = {
            "job_id": job_id,
            "company": canonical_job.get("company", ""),
            "title": canonical_job.get("title", ""),
            "country_code": canonical_job.get("country_code") or country or "UK",
            "apply_url": canonical_job.get("exact_apply_url") or canonical_job.get("url"),
            "last_checked_at": canonical_job.get("last_checked_at") or (canonical_job.get("audit") or {}).get("checked_at"),
            "status": _normalize_application_status_input(canonical_job.get("application_status") or "not_applied"),
            "status_history": [],
            "notes": [],
        }

    supplied = req.model_fields_set
    next_action = str(req.next_action or "").strip() if "next_action" in supplied else str(application.get("next_action") or "").strip()
    if "next_action_due_at" in supplied and req.next_action_due_at and not next_action:
        raise HTTPException(status_code=400, detail="Set a next action before assigning its due date.")

    if "snooze_days" in supplied and req.snooze_days:
        snooze_date = dt.date.today() + dt.timedelta(days=req.snooze_days)
        application["next_action_due_at"] = snooze_date.isoformat()
        if not (next_action or application.get("next_action")):
            next_action = "Follow up"
            application["next_action"] = next_action

    now_str = iso_now()
    if "next_action" in supplied:
        application["next_action"] = next_action or None
        if not next_action and "next_action_due_at" not in supplied and "snooze_days" not in supplied:
            application["next_action_due_at"] = None
    if "next_action_due_at" in supplied:
        application["next_action_due_at"] = req.next_action_due_at.isoformat() if req.next_action_due_at and next_action else None
    for field_name in ("contact_route", "resume_variant"):
        if field_name in supplied:
            value = getattr(req, field_name)
            application[field_name] = str(value).strip() or None if value is not None else None
    if "contacts" in supplied:
        application["contacts"] = [c.model_dump() if hasattr(c, "model_dump") else c for c in (req.contacts or [])]
    if "interviews" in supplied:
        application["interviews"] = [i.model_dump() if hasattr(i, "model_dump") else i for i in (req.interviews or [])]
    if "applied_at" in supplied:
        application["applied_at"] = req.applied_at.isoformat() if req.applied_at else None

    notes = _normalise_application_notes(application.get("notes"))
    note = str(req.note or "").strip()
    if not note and "snooze_days" in supplied and req.snooze_days:
        note = f"Follow-up snoozed by {req.snooze_days} days until {application.get('next_action_due_at')}."
    if note:
        notes.append({"at": now_str, "text": note, "source": "mission_control_ui"})
    application["notes"] = notes
    application["updated_at"] = now_str

    status = str(application.get("status") or "NOT_APPLIED").upper()
    application["job_id"] = application.get("job_id") or job_id
    application["status"] = status
    application.setdefault("next_action", None)
    application.setdefault("next_action_due_at", None)
    application.setdefault("contact_route", None)
    application.setdefault("resume_variant", None)
    application.setdefault("contacts", [])
    application.setdefault("interviews", [])
    history = application.get("status_history")
    if not isinstance(history, list):
        history = []
    if not history:
        history.append({"event_id": uuid.uuid4().hex, "status": status, "at": now_str, "source": "mission_control_ui"})
    if supplied - {"note"} or note:
        history.append({
            "event_id": uuid.uuid4().hex,
            "status": status,
            "at": now_str,
            "note": note or "Updated application tracking details.",
            "source": "mission_control_ui",
            "event": "tracking_updated",
        })
    application["status_history"] = history
    applications[job_id] = application
    checkpoints["updated_at"] = now_str
    checkpoints["version"] = "2.1.0"
    checkpoints.setdefault("description", "Local application status and follow-up history; application answer values are not stored here.")
    job_repository.save_checkpoints(checkpoints)
    result = dict(application)
    result["notes"] = notes
    return result


@jobs_router.patch("/jobs/{job_id}/disposition")
@with_json_locks(lambda *args, **kwargs: [job_repository.checkpoints_path])
def update_job_disposition(job_id: str, req: UpdateRoleDispositionRequest) -> Dict[str, Any]:
    try:
        canonical_job = get_job(job_id)
    except HTTPException:
        raise HTTPException(status_code=404, detail="The job record was not found.") from None

    checkpoints_path = job_repository.checkpoints_path
    if checkpoints_path.exists():
        try:
            checkpoints = read_json(checkpoints_path)
        except Exception:
            raise HTTPException(status_code=503, detail="Application state is unreadable; refusing to overwrite it.") from None
    else:
        checkpoints = job_repository.checkpoints()
    if not isinstance(checkpoints, dict) or not isinstance(checkpoints.get("applications", {}), dict):
        raise HTTPException(status_code=503, detail="Application state has an invalid structure; refusing to overwrite it.")

    applications = checkpoints.setdefault("applications", {})
    application = applications.get(job_id)
    if not isinstance(application, dict):
        application = {}
    previous = str(application.get("role_disposition") or "ACTIVE").upper()
    now_str = iso_now()
    application.update({
        "job_id": job_id,
        "company": canonical_job.get("company", ""),
        "title": canonical_job.get("title", ""),
        "country_code": canonical_job.get("country_code", ""),
        "role_disposition": req.role_disposition,
        "role_disposition_updated_at": now_str,
    })
    history = application.get("role_disposition_history")
    if not isinstance(history, list):
        history = []
    if previous != req.role_disposition:
        history.append({"disposition": req.role_disposition, "previous": previous, "at": now_str})
    application["role_disposition_history"] = history
    applications[job_id] = application
    checkpoints["updated_at"] = now_str
    checkpoints["version"] = "2.1.0"
    checkpoints.setdefault("description", "Local application status and follow-up history; application answer values are not stored here.")
    job_repository.save_checkpoints(checkpoints)
    return {
        "job_id": job_id,
        "role_disposition": req.role_disposition,
        "previous_role_disposition": previous,
        "updated_at": now_str,
    }


@jobs_router.patch("/jobs/{job_id}/status")
@with_json_locks(lambda *args, **kwargs: [
    PIPELINE_ROOT / ".internal" / "transactions" / "transaction-gate",
    job_repository.checkpoints_path,
    PIPELINE_ROOT / "jobs" / "registry" / "jobs.json",
    *(PIPELINE_ROOT / "jobs").glob("*.json"),
])
def update_job_status(job_id: str, req: UpdateStatusRequest, country: str = "UK") -> Dict[str, Any]:
    checkpoints_path = job_repository.checkpoints_path
    if checkpoints_path.exists():
        try:
            checkpoints = read_json(checkpoints_path)
        except Exception:
            raise HTTPException(status_code=503, detail="Application state is unreadable; refusing to overwrite it.") from None
    else:
        checkpoints = job_repository.checkpoints()
    if not isinstance(checkpoints, dict) or not isinstance(checkpoints.get("applications", {}), dict):
        raise HTTPException(status_code=503, detail="Application state has an invalid structure; refusing to overwrite it.")
    apps = checkpoints.setdefault("applications", {})

    now_str = iso_now()
    normalized_status = _normalize_application_status_input(req.application_status)
    if req.applied_at is not None and normalized_status != "SUBMITTED":
        raise HTTPException(status_code=400, detail="An applied date is only valid when recording a submitted application.")
    try:
        canonical_job = get_job(job_id, country)
    except HTTPException:
        canonical_job = None
    existing_application = apps.get(job_id)
    if canonical_job is None and not isinstance(existing_application, dict):
        raise HTTPException(status_code=404, detail="The job record was not found.")
    if normalized_status == "SUBMITTED":
        if not req.confirmed_submission:
            raise HTTPException(status_code=400, detail="Confirm that the employer application was submitted before recording it.")
        if canonical_job is None:
            raise HTTPException(status_code=404, detail="The canonical job record was not found.")
        previous = existing_application
        previous_status = previous.get("status") if isinstance(previous, dict) else ""
        if str(previous_status or "").upper() in {"SUBMITTED", "APPLIED"}:
            raise HTTPException(status_code=409, detail="This application is already marked submitted.")

    application = apps.get(job_id)
    if not isinstance(application, dict):
        application = {}
    previous_status = str(application.get("status") or "NOT_APPLIED").upper()
    if canonical_job:
        application.setdefault("job_id", job_id)
        application.setdefault("company", canonical_job.get("company", ""))
        application.setdefault("title", canonical_job.get("title", ""))
        application.setdefault("country_code", canonical_job.get("country_code", country))
        application.setdefault("level", canonical_job.get("level", ""))
        application.setdefault("channel", canonical_job.get("channel", ""))
        application.setdefault("sponsorship_status", (canonical_job.get("sponsorship") or {}).get("status", "UNKNOWN"))
        application["apply_url"] = canonical_job.get("exact_apply_url") or canonical_job.get("apply_url") or canonical_job.get("url")
        application["last_checked_at"] = canonical_job.get("last_checked_at") or (canonical_job.get("audit") or {}).get("checked_at")
    application.setdefault("resume_variant", None)
    application.setdefault("contact_route", None)
    application.setdefault("next_action", "Review the job and record the next concrete application step.")
    application.setdefault("next_action_due_at", None)
    application.setdefault("notes", [])
    application["job_id"] = application.get("job_id") or job_id
    application["status"] = normalized_status
    application["updated_at"] = now_str
    if normalized_status == "SHORTLISTED" and not application.get("saved_at"):
        application["saved_at"] = now_str
    if normalized_status == "SUBMITTED":
        if req.applied_at is not None and req.applied_at > dt.datetime.now(dt.timezone.utc):
            raise HTTPException(status_code=400, detail="The applied date cannot be in the future.")
        application["applied_at"] = (
            req.applied_at.astimezone(dt.timezone.utc).isoformat() if req.applied_at else now_str
        )
    if previous_status != normalized_status:
        application["stage_changed_at"] = now_str
    if normalized_status == "SUBMITTED":
        application["next_action"] = "Track employer response and update the application stage when it changes."
        application["next_action_due_at"] = (dt.date.today() + dt.timedelta(days=7)).isoformat()
    elif normalized_status in {"REJECTED", "WITHDRAWN", "ARCHIVED", "NOT_APPLIED"}:
        application["next_action"] = None
        application["next_action_due_at"] = None
    notes = _normalise_application_notes(application.get("notes"))
    if req.notes and req.notes.strip():
        notes.append({"at": now_str, "text": req.notes.strip(), "source": "mission_control_ui"})
    application["notes"] = notes
    history = application.setdefault("status_history", [])
    if not isinstance(history, list):
        history = []
        application["status_history"] = history
    history.append({
        "event_id": uuid.uuid4().hex,
        "status": normalized_status,
        "at": now_str,
        "note": (
            "User confirmed submission in Mission Control. " + req.notes.strip()
            if normalized_status == "SUBMITTED" and req.notes and req.notes.strip()
            else "User confirmed submission in Mission Control." if normalized_status == "SUBMITTED"
            else (req.notes.strip() if req.notes and req.notes.strip() else None)
        ),
        "source": "mission_control_ui",
    })
    if normalized_status == "SUBMITTED":
        history[-1]["applied_at"] = application.get("applied_at")
    apps[job_id] = application
    checkpoints["updated_at"] = now_str
    checkpoints["version"] = "2.1.0"
    checkpoints.setdefault("description", "Local application status and follow-up history; application answer values are not stored here.")
    checkpoints.setdefault("runs", {})
    checkpoints["funnel_metrics"] = _compute_funnel_metrics(apps)
    # Prepare the canonical ledger, registry and matching dated snapshots as
    # one recoverable transaction. A startup/retry replays its durable journal.
    transaction_updates: dict[Path, Any] = {checkpoints_path: checkpoints}
    registry_path = PIPELINE_ROOT / "jobs" / "registry" / "jobs.json"
    if registry_path.exists():
        registry = load_registry(registry_path)
        for rec in registry.get("records", {}).values():
            if isinstance(rec, dict) and rec.get("job_id") == job_id:
                rec["application_status"] = "APPLIED" if normalized_status == "SUBMITTED" else normalized_status
                if application.get("saved_at"):
                    rec["saved_at"] = application["saved_at"]
                if application.get("applied_at"):
                    rec["applied_at"] = application["applied_at"]
                history = rec.setdefault("decision_history", [])
                history.append({
                    "at": now_str,
                    "application_status": "APPLIED" if normalized_status == "SUBMITTED" else normalized_status,
                    "notes": None if normalized_status == "SUBMITTED" else req.notes,
                    "source": "mission_control_ui",
                })
                transaction_updates[registry_path] = registry
                break

    # 2. Update dated job files in jobs/
    jobs_dir = PIPELINE_ROOT / "jobs"
    if jobs_dir.exists():
        for job_file in jobs_dir.glob("*.json"):
            try:
                data = read_json(job_file)
                if isinstance(data, list):
                    updated = False
                    for r in data:
                        if isinstance(r, dict) and r.get("job_id") == job_id:
                            r["application_status"] = "APPLIED" if normalized_status == "SUBMITTED" else normalized_status
                            updated = True
                    if updated:
                        transaction_updates[job_file] = data
            except Exception:
                pass

    try:
        commit_json_transaction_locked(PIPELINE_ROOT, transaction_updates)
    except Exception:
        logging.exception("Could not commit application status transaction")
        raise HTTPException(
            status_code=503,
            detail="The status change is being recovered from a local transaction journal. Restart Mission Control and retry if it is not visible.",
        ) from None

    _refresh_application_funnel_report()
    return {"status": "success", "job_id": job_id, "application_status": _application_status_for_ui(normalized_status), "updated_at": now_str}


@jobs_router.post("/jobs/bulk-status")
def bulk_update_job_status(req: BulkUpdateStatusRequest) -> Dict[str, Any]:
    if not req.job_ids:
        raise HTTPException(status_code=400, detail="Provide at least one job ID.")
    updated_ids = []
    previous_states: dict[str, str] = {}

    checkpoints = job_repository.checkpoints()
    apps = checkpoints.get("applications", {}) if isinstance(checkpoints, dict) else {}

    # If expected_current_status is specified (e.g. undo verification), check for conflicts first
    if req.expected_current_status:
        expected_normalized = _normalize_application_status_input(req.expected_current_status)
        for jid in req.job_ids:
            app = apps.get(jid) if isinstance(apps, dict) else None
            curr_status = str(app.get("status") if app else "NOT_APPLIED").upper()
            if curr_status != expected_normalized:
                raise HTTPException(
                    status_code=409,
                    detail=f"Cannot undo status change: role '{jid}' is currently in '{_application_status_for_ui(curr_status)}' rather than expected '{_application_status_for_ui(expected_normalized)}'.",
                )

    for jid in req.job_ids:
        try:
            app = apps.get(jid) if isinstance(apps, dict) else None
            curr_status = str(app.get("status") if app else "NOT_APPLIED").upper()
            if curr_status in {"SUBMITTED", "APPLIED"}:
                # External submissions cannot be modified via bulk operations
                continue
            prev_status = _application_status_for_ui(curr_status)
            previous_states[jid] = prev_status

            update_job_status(
                jid,
                UpdateStatusRequest(application_status=req.application_status, notes=req.notes),
                country=req.country or "UK",
            )
            updated_ids.append(jid)
        except Exception as exc:
            logging.warning("Could not update status for %s during bulk action: %s", jid, exc)
    return {
        "status": "success",
        "target_status": _application_status_for_ui(req.application_status),
        "updated_count": len(updated_ids),
        "updated_job_ids": updated_ids,
        "previous_states": previous_states,
    }


@jobs_router.get("/search/presets")
def list_search_presets() -> Dict[str, Any]:
    return {"presets": saved_search_presets_service.list_presets()}


@jobs_router.post("/search/presets")
@map_value_key_errors
def save_search_preset(req: SavedSearchPresetRequest) -> Dict[str, Any]:
    preset = saved_search_presets_service.save_preset(req.model_dump())
    return {"status": "success", "preset": preset}


@jobs_router.put("/search/presets/{preset_id}")
@map_value_key_errors
def update_search_preset(preset_id: str, req: UpdateSavedSearchPresetRequest) -> Dict[str, Any]:
    updated = saved_search_presets_service.update_preset(preset_id, req.model_dump(exclude_unset=True))
    return {"status": "success", "preset": updated}


@jobs_router.post("/search/presets/{preset_id}/duplicate")
@map_value_key_errors
def duplicate_search_preset(preset_id: str) -> Dict[str, Any]:
    duplicated = saved_search_presets_service.duplicate_preset(preset_id)
    return {"status": "success", "preset": duplicated}


@jobs_router.post("/search/presets/{preset_id}/run")
@map_value_key_errors
def run_search_preset(preset_id: str) -> Dict[str, Any]:
    preset = saved_search_presets_service.record_run(preset_id)
    return {"status": "success", "preset": preset}


@jobs_router.delete("/search/presets/{preset_id}")
@map_value_key_errors
def delete_search_preset(preset_id: str) -> Dict[str, Any]:
    saved_search_presets_service.delete_preset(preset_id)
    return {"status": "success", "deleted_id": preset_id}


@jobs_router.get("/search/presets/reset")
def get_search_preset_reset() -> Dict[str, Any]:
    return {"filters": saved_search_presets_service.reset_criteria()}


@jobs_router.get("/sources/health")
def get_source_health() -> Dict[str, Any]:
    return source_health_service.get_source_health_report()


@jobs_router.post("/sources/health/record")
def record_source_health_event(req: RecordSourceHealthEventRequest) -> Dict[str, Any]:
    event = source_health_service.record_fetch_event(
        req.host_or_url,
        status_code=req.status_code,
        error=req.error,
        is_unreachable=req.is_unreachable,
        is_closed=req.is_closed,
        details=req.details,
    )
    return {"status": "success", "event": event}


def _search_diff_roles(search_key: str, country: str) -> Optional[list[Dict[str, Any]]]:
    if search_key == "DEFAULT":
        return None
    preset_id = search_key.removeprefix("schedule:").rsplit(":", 1)[0] if search_key.startswith("schedule:") else search_key
    preset = saved_search_presets_service.get_preset(preset_id)
    if not preset:
        raise ValueError("The saved search no longer exists. Choose another preset.")
    filters = preset.get("filters") or {}
    # ALL loads the canonical registry; country scoping follows in SearchDiffService.
    # Reuse the pipeline's filter semantics instead of a second interpretation.
    result = list_jobs(
        country="ALL", status="ALL", application_status=filters.get("status") or "ALL",
        min_score=float(filters.get("minimum_score") or 0), level=filters.get("level") or "ALL",
        hire_type=filters.get("hire_type") or "ALL", search=filters.get("search") or None,
        date_type=filters.get("date_type") or "added",
        date_from=dt.date.fromisoformat(filters["date_from"]) if filters.get("date_from") else None,
        date_to=dt.date.fromisoformat(filters["date_to"]) if filters.get("date_to") else None,
        sort_by=filters.get("sort_by") or "best_fit", signal=filters.get("signal") or "ALL", offset=0,
        limit=max(1, len(job_repository.registry().get("records", {}))),
    )
    return result["jobs"]


@jobs_router.get("/search/diff")
@map_value_key_errors
def get_search_diff(search_key: str = Query("DEFAULT", min_length=1), country: str = "ALL") -> Dict[str, Any]:
    return search_diff_service.compute_diff(search_key, country=country)


@jobs_router.post("/search/diff/mark-reviewed")
@map_value_key_errors
def mark_search_reviewed(req: MarkSearchReviewedRequest) -> Dict[str, Any]:
    return search_diff_service.mark_reviewed(req.search_key, country=req.country or "ALL")


_funnel_refresh_lock = threading.Lock()
_funnel_refresh_pending = threading.Event()


def _refresh_application_funnel_report() -> None:
    """Regenerate the funnel report in the background.

    The report is a derived markdown artifact, but it used to run inline on every
    status change. Shortlisting a role is the most frequent action in the app, and
    each click paid a PowerShell process spawn (~0.9s) before the PATCH could
    return. Coalesce refreshes onto one background worker so a burst of clicks
    never queues up work or blocks the response.
    """
    _funnel_refresh_pending.set()
    if _funnel_refresh_lock.locked():
        return

    def worker() -> None:
        # Collapse a burst of status changes into a single regeneration.
        time.sleep(0.4)
        while _funnel_refresh_pending.is_set():
            _funnel_refresh_pending.clear()
            _run_funnel_report()

    threading.Thread(target=worker, name="funnel-report", daemon=True).start()


def _run_funnel_report() -> None:
    import subprocess

    with _funnel_refresh_lock:
        try:
            result = subprocess.run(
                [sys.executable, "-m", "pipeline.scripts.generate_funnel_report", "--workspace-root", str(PIPELINE_ROOT)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            logging.warning("Application funnel report refresh failed (%s).", type(exc).__name__)
            return
        if result.returncode != 0:
            # Report output can include local job details; never echo it to logs.
            logging.warning("Application funnel report refresh exited with code %s.", result.returncode)


@jobs_router.get("/profile")
def get_candidate_profile() -> Dict[str, Any]:
    try:
        sys.path.insert(0, str(PIPELINE_SCRIPTS))
        from candidate_config import load_candidate_profile as _load_profile
        return _load_profile(PIPELINE_ROOT / "config")
    except Exception:
        pass
    profile_path = PIPELINE_ROOT / "config" / "candidate_profile.json"
    if not profile_path.exists():
        raise HTTPException(status_code=404, detail="Candidate profile config not found")
    return read_json(profile_path)


@jobs_router.post("/outreach/generate")
@with_json_locks(lambda *args, **kwargs: [job_repository.checkpoints_path])
def generate_outreach(req: GenerateOutreachRequest, country: Optional[str] = None) -> Dict[str, Any]:
    job = get_job(req.job_id, req.country or country)
    country_key = str(job.get("country_code") or req.country or country or "UK").upper()
    candidate = get_candidate_profile().get("candidate", {})
    company = job.get("company") or "the team"
    title = job.get("title") or "Engineering"
    req_id = job.get("requisition_id")
    req_str = f" (Req ID: {req_id})" if req_id else ""

    matched_ids = (job.get("fit") or {}).get("matched_claim_ids", [])
    claims = [claim for claim in candidate.get("verified_claims", []) if isinstance(claim, dict)]
    selected_claim = next((claim for claim in claims if claim.get("claim_id") in matched_ids), None)
    selected_claim = selected_claim or next((claim for claim in claims if claim.get("achievement") or claim.get("statement")), None)
    achievement = str((selected_claim or {}).get("achievement") or (selected_claim or {}).get("statement") or "").strip()

    checkpoints = job_repository.checkpoints()
    application = checkpoints.get("applications", {}).get(req.job_id)
    if application is not None and not isinstance(application, dict):
        raise RepositoryStateError("application history")
    history = (application or {}).get("status_history", [])
    if not isinstance(history, list) or any(not isinstance(event, dict) for event in history):
        raise RepositoryStateError("application history")
    submitted = any(is_confirmed_submission_event(event) for event in history)
    opening = (f"I submitted my application for the {title} role at {company}{req_str}."
               if submitted else f"I am interested in the {title} role at {company}{req_str}.")
    name = candidate.get("identity", {}).get("full_name") or "Candidate"
    claim_paragraph = f"\n\nA relevant example from my experience: {achievement}" if achievement else ""
    is_linkedin = (req.channel or "").strip().lower() == "linkedin"
    greeting = f"Hi {req.recipient_role}," if is_linkedin else f"Dear {company} Hiring Team,"
    message = (
        f"{greeting}\n\n{opening}{claim_paragraph}\n\n"
        f"I would welcome a conversation about the role and how I could contribute to your team.\n\n"
        f"Best regards,\n{name}"
    )
    linkedin = candidate.get("links", {}).get("linkedin")
    if not is_linkedin and linkedin:
        message += f"\nLinkedIn: {linkedin}"

    employment = candidate.get("employment") or {}
    notice_days = employment.get("notice_period_days")
    screening_answers = {
        "work_authorization": (candidate.get("ats_screening_assertions") or {}).get("sponsorship_notes", {}).get(country_key) or "Not provided; confirm before use.",
        "notice_period": f"{notice_days} days" if notice_days is not None else "Not provided; confirm before use.",
        "current_company": employment.get("current_company") or "Not provided; confirm before use.",
        "total_yoe": str(employment["total_years_experience"]) if employment.get("total_years_experience") is not None else "Not provided; confirm before use.",
    }
    draft_record = {
        "id": uuid.uuid4().hex, "recipient_role": req.recipient_role, "channel": req.channel,
        "message": message, "matched_claim_id": selected_claim.get("claim_id") if selected_claim else None,
        "created_at": iso_now(), "status": "draft_only",
    }
    draft_saved = application is not None
    if draft_saved:
        drafts = application.setdefault("outreach_drafts", [])
        if not isinstance(drafts, list):
            raise RepositoryStateError("outreach drafts")
        drafts.append(draft_record)
        job_repository.save_checkpoints(checkpoints)
    return {
        "job_id": req.job_id, "company": company, "title": title,
        "recipient_role": req.recipient_role, "channel": req.channel,
        "outreach_message": message, "outreach_text": message,
        "screening_answers": screening_answers, "matched_claim": selected_claim,
        "draft": draft_record, "draft_saved": draft_saved,
        "authorization_notice": "Outreach is drafted for your review and is never sent automatically or without explicit authorization.",
    }


@jobs_router.get("/applications/{job_id}/artifacts")
def get_application_artifacts(job_id: str, country: Optional[str] = None) -> Dict[str, Any]:
    checkpoints = job_repository.checkpoints()
    applications = checkpoints.get("applications", {})
    application = applications.get(job_id) if isinstance(applications, dict) else {}
    if not isinstance(application, dict):
        application = {}

    try:
        canonical_job = get_job(job_id, country)
    except HTTPException:
        canonical_job = {}

    resume_path = PIPELINE_ROOT / "config" / "Resume.pdf"
    resume_sha = None
    if resume_path.exists():
        import hashlib
        try:
            resume_sha = hashlib.sha256(resume_path.read_bytes()).hexdigest()
        except OSError:
            pass

    resume_artifact = {
        "variant": application.get("resume_variant") or "Standard (Backend/Platform)",
        "filename": "Resume.pdf",
        "sha256": application.get("resume_sha256") or resume_sha,
        "attached_at": application.get("applied_at") or application.get("saved_at"),
        "is_local": True,
        "storage_notice": "Stored locally only; never uploaded without explicit confirmation.",
    }

    answers = application.get("approved_answers") or []
    outreach_drafts = application.get("outreach_drafts") or []
    screenshots = application.get("screenshots") or []
    timeline = []
    if application.get("saved_at"):
        timeline.append({"event": "Saved role", "at": application["saved_at"], "type": "saved"})
    for h in (application.get("status_history") or []):
        if isinstance(h, dict):
            timeline.append({
                "event": f"Stage: {_canonical_application_status(h.get('status', ''))}",
                "at": h.get("at"),
                "note": h.get("note") or h.get("correction_reason"),
                "type": "status_change",
            })
    for iv in (application.get("interviews") or []):
        if isinstance(iv, dict) and iv.get("scheduled_at"):
            timeline.append({
                "event": f"Interview: {iv.get('round')}",
                "at": iv.get("scheduled_at"),
                "note": f"With {iv.get('interviewer')}" if iv.get("interviewer") else None,
                "type": "interview",
            })
    for od in outreach_drafts:
        if isinstance(od, dict) and od.get("created_at"):
            timeline.append({
                "event": f"Draft outreach ({od.get('channel', 'message')})",
                "at": od.get("created_at"),
                "note": f"Recipient: {od.get('recipient_role')}",
                "type": "outreach_draft",
            })
    timeline.sort(key=lambda x: str(x.get("at") or ""), reverse=True)

    return {
        "job_id": job_id,
        "company": application.get("company") or canonical_job.get("company", ""),
        "title": application.get("title") or canonical_job.get("title", ""),
        "resume": resume_artifact,
        "answers": answers,
        "outreach_drafts": outreach_drafts,
        "screenshots": screenshots,
        "timeline": timeline,
        "confirmation_reference": application.get("confirmation_reference"),
        "authorization_notice": "Application artifacts and outreach drafts are kept local and never sent or submitted without explicit user authorization.",
    }


@jobs_router.post("/applications/{job_id}/outreach/draft")
@with_json_locks(lambda *args, **kwargs: [job_repository.checkpoints_path])
def save_outreach_draft(job_id: str, req: SaveOutreachDraftRequest, country: Optional[str] = None) -> Dict[str, Any]:
    checkpoints = job_repository.checkpoints()
    applications = checkpoints.setdefault("applications", {})
    application = applications.get(job_id)
    if not isinstance(application, dict):
        canonical_job = get_job(job_id, country)
        application = {
            "job_id": job_id,
            "company": canonical_job.get("company", ""),
            "title": canonical_job.get("title", ""),
            "country_code": canonical_job.get("country_code") or country or "UK",
            "status": str(canonical_job.get("application_status") or "not_applied").upper(),
            "status_history": [],
            "notes": [],
        }
        applications[job_id] = application
    drafts = application.setdefault("outreach_drafts", [])
    draft_entry = {
        "id": uuid.uuid4().hex,
        "recipient_role": req.recipient_role,
        "channel": req.channel,
        "message": req.message,
        "matched_claim_id": req.matched_claim_id,
        "created_at": iso_now(),
        "status": "draft_only",
    }
    drafts.append(draft_entry)
    job_repository.save_checkpoints(checkpoints)
    return {"status": "success", "draft": draft_entry}


# -----------------------------------------------------------------------------
# Skill Runner & SSE Log Streaming
# -----------------------------------------------------------------------------

# -----------------------------------------------------------------------------
# Multi-stage run progress with live ETA (Find Jobs progress bar)
# -----------------------------------------------------------------------------
# Fixed stage pipeline for every discovery run: collect -> gate -> audit ->
# agent -> finalize. Totals come from measured output (scraper counts,
# [PROGRESS] done/total lines, batch-file role counts), never estimates.
# ETA per stage is linear extrapolation from that stage's own observed
# rate, smoothed to avoid jumpiness; None means "not yet knowable" and the
# UI renders "calculating…". The agent stage is inherently indeterminate
# (LLM browsing) so it reports elapsed + action count instead of a fake %.
PROGRESS_STAGES = (
    ("collect", "Collect leads"),
    ("gate", "Evidence gates"),
    ("audit", "Live URL audit"),
    ("agent", "AI browser discovery"),
    ("finalize", "Verify & save"),
)

# Relative weights for the overall bar. Stage 1 (collect/gate/audit) is
# fast and deterministic, agent dominates wall-clock, finalize is quick.
PROGRESS_WEIGHTS = {
    "collect": 0.15,
    "gate": 0.20,
    "audit": 0.20,
    "agent": 0.35,
    "finalize": 0.10,
}

# Matches: [PROGRESS] COLLECT 40% (4/10) and legacy STAGE1_GATES / STAGE1_AUDIT.
_PROGRESS_RE = re.compile(
    r"\[PROGRESS\]\s+(\S+)\s+(\d+)%\s+\((\d+)\s*/\s*(\d+|None|\?)?\)?"
)

# Matches: [PLAN] COLLECT total=21 — announces the true total upfront so the
# bar and ETA are exact from the first second instead of "calculating…" forever.
_PLAN_RE = re.compile(r"\[PLAN\]\s+(\S+)\s+total=(\d+)")

# Legacy stage token -> canonical stage key.
_STAGE_ALIASES = {
    "COLLECT": "collect",
    "STAGE1_COLLECT": "collect",
    "GATES": "gate",
    "GATE": "gate",
    "STAGE1_GATES": "gate",
    "AUDIT": "audit",
    "STAGE1_AUDIT": "audit",
    "AGENT": "agent",
    "STAGE2_AGENT": "agent",
    "FINALIZE": "finalize",
    "VERIFY": "finalize",
    "STAGE2_VERIFY": "finalize",
    "RERANK": "finalize",
}

_STAGE_ORDER = [k for k, _ in PROGRESS_STAGES]


def _new_progress() -> Dict[str, Any]:
    now = time.time()
    return {
        "started_at": now,
        "last_emit": 0.0,
        "last_pct": -1,
        "stages": {
            key: {
                "key": key, "label": label, "done": 0, "total": None,
                "status": "pending", "started_at": None, "updated_at": None,
                "finished_at": None,
                "eta_seconds": None, "rate": None,
                "rate_ema": None, "last_done": 0, "last_t": None,
            }
            for key, label in PROGRESS_STAGES
        },
    }


def _ensure_stage_started(progress: Dict[str, Any], key: str) -> None:
    st = progress["stages"][key]
    now = time.time()
    if st.get("started_at") is None:
        st["started_at"] = now
    if st.get("status") == "pending":
        st["status"] = "running"
        # All earlier stages with a known total that never reported completion
        # stay as-is; only mark zero-total earlier stages complete so the bar
        # does not stall on country runs that skip a separate audit loop.
        # Never auto-seal "agent": Stage-1 FINALIZE lines arrive before Stage 2
        # exists, and sealing it then freezes the bar at 100% while agy works.
        idx = _STAGE_ORDER.index(key)
        for prev in _STAGE_ORDER[:idx]:
            if prev == "agent":
                continue
            pst = progress["stages"][prev]
            if pst.get("status") in {"pending", "running"} and not pst.get("total") and not pst.get("done"):
                _finish_stage(progress, prev)
    st["updated_at"] = now


def _finish_stage(progress: Dict[str, Any], key: str, status: str = "complete") -> None:
    st = progress["stages"][key]
    now = time.time()
    if status == "complete" and st.get("total"):
        st["done"] = st["total"]
    if st.get("status") != status or st.get("finished_at") is None:
        st["finished_at"] = now
    st["status"] = status
    st["updated_at"] = now
    if st.get("started_at") is None:
        st["started_at"] = now


def _apply_progress_line(progress: Dict[str, Any], line_text: str, *, baseline: bool = False) -> bool:
    """Fold one stdout line into structured progress. Returns True if changed."""
    if not line_text:
        return False
    # [PLAN] lines announce exact totals upfront — apply before anything else.
    if "[PLAN]" in line_text:
        pm = _PLAN_RE.search(line_text)
        if pm:
            raw_stage, total_s = pm.groups()
            key = _STAGE_ALIASES.get(raw_stage.upper())
            if key and key in progress["stages"]:
                if baseline and key == "finalize":
                    return False
                try:
                    total = int(total_s)
                except Exception:
                    return _apply_system_marker(progress, line_text, baseline=baseline)
                st = progress["stages"][key]
                _ensure_stage_started(progress, key)
                if total == 0:
                    _finish_stage(progress, key)
                    return True
                st["total"] = total
                if st.get("status") != "complete":
                    st["status"] = "running"
                st["updated_at"] = time.time()
                return True
    if "[PROGRESS]" not in line_text:
        return _apply_system_marker(progress, line_text, baseline=baseline)
    m = _PROGRESS_RE.search(line_text)
    if not m:
        return _apply_system_marker(progress, line_text, baseline=baseline)
    raw_stage, _pct, done_s, total_s = m.groups()
    if raw_stage in {"STAGE1_ANALYSIS", "STAGE2_ANALYSIS"} and total_s and total_s.isdecimal():
        phase = "gate" if raw_stage == "STAGE1_ANALYSIS" else "agent"
        _ensure_stage_started(progress, phase)
        st = progress["stages"][phase]
        st["analysis"] = {"done": int(done_s), "total": int(total_s), "active": True}
        st["note"] = "Analyzing postings with OpenCode"
        return True
    key = _STAGE_ALIASES.get(raw_stage.upper())
    if not key or key not in progress["stages"] or (baseline and key == "finalize"):
        return False
    try:
        done = int(done_s)
    except Exception:
        return False
    total: Optional[int] = None
    try:
        total = int(total_s) if total_s not in (None, "None", "?") else None
    except Exception:
        total = None
    st = progress["stages"][key]
    if key == "gate" and (st.get("analysis") or {}).get("active"):
        st["analysis"]["active"] = False
        st.pop("note", None)
    changed = (st.get("done") != done) or (st.get("total") != total)
    _ensure_stage_started(progress, key)
    if total is not None and total >= 0:
        # A 0/0 heartbeat means "stage has nothing to do" -> complete it so
        # the overall bar keeps moving instead of stalling at 0%. The note
        # surfaces in the UI instead of a bare "—".
        if total == 0:
            _finish_stage(progress, key)
            st["note"] = "skipped (0 new)"
            return True
        st["total"] = total
    st["done"] = max(st.get("done", 0) or 0, done)
    if total is not None and total > 0 and done >= total:
        _finish_stage(progress, key)
    else:
        st["status"] = "running"
        st["finished_at"] = None
    # When a later stage starts reporting, earlier determinate stages that
    # already reached their total are sealed complete.
    idx = _STAGE_ORDER.index(key)
    for prev in _STAGE_ORDER[:idx]:
        pst = progress["stages"][prev]
        if pst.get("total") and (pst.get("done", 0) or 0) >= pst["total"]:
            _finish_stage(progress, prev)
    return changed or True


def _apply_system_marker(progress: Dict[str, Any], line_text: str, *, baseline: bool = False) -> bool:
    """Map well-known log banners to stage transitions. Returns True if changed."""
    if not line_text:
        return False
    t = line_text
    if "⚡ [STAGE 1]" in t or "[DISCOVERY_ENGINE] Initializing" in t or "[PASS 1" in t or "Querying Global Remote" in t or "[PASS 2]" in t:
        _ensure_stage_started(progress, "collect")
        return True
    if "[SOURCE] Inspecting" in t:
        _ensure_stage_started(progress, "collect")
        st = progress["stages"]["collect"]
        st["done"] = (st.get("done", 0) or 0) + 1
        st["updated_at"] = time.time()
        return True
    if "Total Requisitions Inspected" in t or "Total raw leads aggregated" in t or "[PASS 3]" in t or "Evaluating hard gates" in t or "Preliminary Evidence Gates" in t:
        _finish_stage(progress, "collect")
        _ensure_stage_started(progress, "gate")
        return True
    if "[PASS 4]" in t or "Live URL Audit" in t or "Live url audit" in t:
        _finish_stage(progress, "gate")
        _ensure_stage_started(progress, "audit")
        return True
    if "✅ [STAGE 1 COMPLETE]" in t or "Discovery Complete for" in t or "Discovery complete:" in t or "Live audited:" in t:
        for k in ("collect", "gate", "audit"):
            _finish_stage(progress, k)
        if not baseline:
            _ensure_stage_started(progress, "agent")
        return True
    if "Launching Stage 2" in t or "STAGE 2" in t or "[AGY_SESSION]" in t or "[CODEX_THREAD]" in t:
        if baseline:
            return False
        for k in ("collect", "gate", "audit"):
            pst = progress["stages"][k]
            if pst.get("status") != "complete" and pst.get("total") and (pst.get("done", 0) or 0) >= pst["total"]:
                _finish_stage(progress, k)
        # Stage 2 launch (re)opens the agent stage: it may predate any activity
        # and must never stay sealed complete while the agent works.
        ast = progress["stages"]["agent"]
        ast["status"] = "running"
        ast["finished_at"] = None
        if ast.get("started_at") is None:
            ast["started_at"] = time.time()
        ast["updated_at"] = time.time()
        _ensure_stage_started(progress, "agent")
        return True
    if "[STAGE2_VERIFY]" in t or "[COMBINED_RERANK]" in t or "[PERSISTENCE_GUARANTEE]" in t:
        if baseline:
            return False
        _finish_stage(progress, "agent")
        _ensure_stage_started(progress, "finalize")
        return True
    if "[STRAY_RECOVERY]" in t or "[PERSISTENCE_VERIFIED]" in t or "[REGISTRY] Saved" in t or "[DATA] Saved" in t or "[REPORT] Saved" in t:
        if baseline:
            return False
        _ensure_stage_started(progress, "finalize")
        st = progress["stages"]["finalize"]
        st["done"] = (st.get("done", 0) or 0) + 1
        st["updated_at"] = time.time()
        return True
    return False


def _note_agent_activity(progress: Dict[str, Any], n: int = 1) -> None:
    try:
        _ensure_stage_started(progress, "agent")
        st = progress["stages"]["agent"]
        st["done"] = (st.get("done", 0) or 0) + n
        st["updated_at"] = time.time()
    except Exception:
        pass


def _stage_eta(st: Dict[str, Any]) -> Optional[float]:
    if st.get("status") == "complete":
        return 0.0
    # The agent stage is open-ended LLM browsing: never fabricate a
    # countdown from action counts. Elapsed time is shown separately.
    if st.get("key") == "agent":
        return None
    done = st.get("done", 0) or 0
    total = st.get("total")
    started = st.get("started_at")
    if not started or done <= 0 or total is None or total <= 0:
        return None
    now = time.time()
    elapsed = now - started
    # Require a stable sample before extrapolating so the first seconds do
    # not swing wildly (accuracy over instant feedback).
    if elapsed < 2 or done < 1:
        return None
    instant_rate = done / elapsed
    # EMA smoothing (alpha=0.35): blends the new instant rate with history so
    # one fast item followed by a slow network audit does not whip the ETA.
    prev_ema = st.get("rate_ema")
    ema = instant_rate if not prev_ema else (0.35 * instant_rate + 0.65 * prev_ema)
    st["rate_ema"] = ema
    st["rate"] = round(ema, 3)
    st["last_done"] = done
    st["last_t"] = now
    if ema <= 0:
        return None
    remaining = total - done
    if remaining <= 0:
        return 0.0
    # Clamp absurd spikes (e.g. one fast item then a slow network audit).
    eta = remaining / ema
    return max(0.0, min(eta, 6 * 3600))


def _progress_snapshot(progress: Dict[str, Any]) -> Dict[str, Any]:
    stages = []
    weighted = 0.0
    weight_sum = 0.0
    eta_sum = 0.0
    eta_known = True
    now = time.time()
    for key, _label in PROGRESS_STAGES:
        st = progress["stages"][key]
        analysis = st.get("analysis")
        eta = None if analysis and analysis["active"] else _stage_eta(st)
        st["eta_seconds"] = eta
        total = st.get("total")
        done = st.get("done", 0) or 0
        w = PROGRESS_WEIGHTS.get(key, 1.0)
        weight_sum += w
        if st.get("status") == "complete":
            frac = 1.0
        elif total:
            frac = min(1.0, done / total)
            if key == "gate" and analysis and analysis["total"]:
                frac = max(frac, min(1.0, (done + analysis["done"]) / (total + analysis["total"])))
        else:
            # Indeterminate running stage: small pulse credit once work is
            # observed so the overall bar never looks dead, without faking %.
            if st.get("status") == "running" and done > 0:
                frac = 0.25
                if key == "agent":
                    eta_known = False
            elif st.get("status") == "running":
                frac = 0.05
                if key == "agent":
                    eta_known = False
            else:
                frac = 0.0
            if st.get("status") == "running" and key != "agent":
                eta_known = False
        weighted += frac * w
        if st.get("status") != "complete":
            if eta is None:
                if total:
                    eta_known = False
                elif key != "agent":
                    eta_known = False
            else:
                eta_sum += eta
        started = st.get("started_at")
        ended = st.get("finished_at") if st.get("status") != "running" else None
        stages.append({
            "key": st["key"], "label": st["label"], "done": done,
            "total": total, "status": st.get("status"), "eta_seconds": eta,
            "rate": st.get("rate"), "note": st.get("note"),
            "analysis": analysis,
            "elapsed_seconds": round((ended if ended is not None else now) - started, 1) if started else 0.0,
        })
    overall_pct = round(weighted / weight_sum * 100) if weight_sum else 0
    elapsed_total = round(now - progress.get("started_at", now), 1)
    return {
        "stages": stages,
        "overall": {
            "pct": overall_pct,
            "eta_seconds": eta_sum if eta_known else None,
            "elapsed_seconds": elapsed_total,
        },
    }


@dashboard_router.get("/application-outcomes")
def get_application_outcomes(
    days: int = Query(90, ge=1, le=3650),
    country: str = Query("ALL", min_length=2, max_length=10),
) -> Dict[str, Any]:
    """Return confirmed-submission cohorts and their later recorded outcomes."""
    try:
        checkpoints = job_repository.checkpoints()
        applications = checkpoints.get("applications", {}) if isinstance(checkpoints, dict) else {}
        records = job_repository.latest_records("ALL")
        return build_outcome_funnel(applications, records, days=days, country=country)
    except RepositoryStateError:
        raise HTTPException(status_code=503, detail="Application history is unreadable; refusing to report incomplete funnel metrics.") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _count_verified_posting_states(records: List[Dict[str, Any]]) -> int:
    """Count exact-URL checks that returned a known posting state.

    Failed/unverified requests may have a timestamp too, so a timestamp alone
    is not proof that the posting state was established.
    """
    from pipeline.schemas.record_ops import is_source_observed_audit

    verified_results = {"OPEN", "CLOSED", "EXPIRED", "RESTRICTED"}
    return sum(
        1 for record in records
        if isinstance(record.get("audit"), dict)
        and bool(record["audit"].get("checked_at"))
        and not is_source_observed_audit(record)
        and record["audit"].get("exact_link_checked") is not False
        and not record["audit"].get("last_attempt")
        and str(record["audit"].get("result") or "").upper() in verified_results
    )


@scout_router.post("/run")
async def run_skill(req: RunSkillRequest) -> Dict[str, Any]:
    if any(info.get("status") == "RUNNING" for info in RUNS.values()):
        raise HTTPException(
            status_code=409,
            detail="A discovery run is already active; wait for it to finish or stop it before starting another.",
        )

    try:
        app_settings = configuration_service.load()["app_settings"]
    except ConfigurationError as exc:
        raise HTTPException(status_code=500, detail=f"Could not load scout settings: {exc}") from exc
    setting_by_request_field = {
        "country": "default_country",
        "engine": "default_engine",
        "level": "default_level",
        "guidance_prompt": "default_guidance",
        "max_per_source": "max_per_source",
        "use_jev_browser": "use_jev_browser",
        "dry_run": "dry_run",
        "audit_rejections": "audit_rejections",
        "analysis_engine": "default_url_audit_engine" if req.skill == "audit_job_urls" else "default_analysis_engine",
    }
    req = req.model_copy(update={
        field: app_settings[key]
        for field, key in setting_by_request_field.items()
        if field not in req.model_fields_set and key in app_settings
    })
    if req.level:
        req = req.model_copy(update={"level": pipeline_api.normalize_level(req.level)})

    run_id = f"run-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
    today_str = dt.datetime.now(dt.timezone.utc).date().isoformat()
    country_code = req.country.upper()
    country_slug = req.country.lower()
    engine_name = req.engine.lower()
    run_browser_discovery = req.skill != "audit_job_urls" and req.use_jev_browser and engine_name != "direct"
    audit_id = f"{run_id}-{uuid.uuid4().hex[:8]}" if req.audit_rejections and not req.dry_run and req.skill != "audit_job_urls" else None
    role_audit_file = (
        str(PIPELINE_ROOT / "searches" / "audits" / f"{country_code}_{audit_id}_role_decisions.jsonl")
        if audit_id else None
    )

    agent_cli = {"direct": "Direct ATS Engine", "codex": "Codex CLI", "opencode": "OpenCode CLI", "gemini": "Gemini CLI · Antigravity"}[engine_name]
    model_key = f"{engine_name}_model"
    agent_model = app_settings.get(model_key, DEFAULT_APP_SETTINGS.get(model_key, "")).strip()
    analysis_engine = req.analysis_engine
    uses_analysis_cli = analysis_engine in pipeline_api.CLI_ANALYSIS_PROVIDERS
    analysis_environment = _analysis_environment(analysis_engine, app_settings)
    analysis_model = analysis_environment["JOB_SEARCH_ANALYSIS_MODEL"] or None
    analysis_cli = {"gemini": "Google Gemini CLI", "codex": "Codex CLI", "opencode": "OpenCode CLI", "jev": "JEV"}.get(analysis_engine)
    provider_metadata = {
        "analysis_engine": analysis_engine,
        "analysis_cli": analysis_cli,
        "analysis_model": analysis_model,
        "browser_cli": agent_cli if run_browser_discovery else None,
        "browser_model": (agent_model or None) if run_browser_discovery else None,
        "agent_cli": agent_cli if run_browser_discovery else analysis_cli if uses_analysis_cli else None,
        "model": (agent_model or None) if run_browser_discovery else analysis_model,
    }

    # Stage 1 Command: Always configure Deterministic Python Scraper
    cmd_stage1: list[str] = [sys.executable, "-u"]
    if req.skill == "audit_job_urls":
        cmd_stage1.extend([str(PIPELINE_SCRIPTS / "audit_job_urls.py")])
        if not req.dry_run:
            cmd_stage1.append("--apply")
    else:
        if country_code == "REMOTE":
            cmd_stage1.extend([
                str(PIPELINE_SCRIPTS / "run_remote_pipeline.py"),
                "--level", req.level or "ALL", "--date", today_str,
            ])
            if audit_id:
                cmd_stage1.extend(["--audit-rejections", "--audit-id", audit_id])
            if req.dry_run:
                cmd_stage1.append("--dry-run")
        else:
            cmd_stage1.extend([
                str(PIPELINE_SCRIPTS / "discover_country_jobs.py"),
                "--country", country_code,
                "--max-per-source", str(req.max_per_source),
            ])
            if req.guidance_prompt:
                cmd_stage1.extend(["--guidance", req.guidance_prompt])
            if req.level:
                cmd_stage1.extend(["--level", req.level])
            if audit_id:
                cmd_stage1.extend(["--audit-rejections", "--audit-id", audit_id])
            if req.dry_run:
                cmd_stage1.append("--dry-run")

    log_queue = _SequencedEventQueue()
    init_events = [
        {"type": "system", "text": f"🚀 [MISSION_CONTROL] Initializing 2-Stage Hybrid Discovery for {country_code}..."},
        {"type": "system", "text": "Stage 1: Audit existing job links." if req.skill == "audit_job_urls" else "Stage 1: Direct employer listing collection and posting evidence checks."},
        {"type": "system", "text": f"🌐 Stage 2: Additional browser discovery ({agent_cli})" if run_browser_discovery else "🌐 Stage 2: Disabled (Stage 1 only)"},
        {"type": "system", "text": f"🎯 YOE band: {req.level or 'SENIOR'} | No fixed result-count cap; evidence gates apply"},
        {"type": "system", "text": f"📝 Guidance: {req.guidance_prompt or 'None provided'}"},
        {"type": "system", "text": "═" * 70},
    ]
    for ev in init_events:
        await log_queue.put(ev)

    _prune_finished_runs()
    RUNS[run_id] = {
        "run_id": run_id,
        "skill": req.skill,
        "engine": engine_name,
        "dry_run": req.dry_run,
        **provider_metadata,
        "country": country_code,
        "guidance_prompt": req.guidance_prompt,
        "role_audit_file": role_audit_file,
        "cmd": cmd_stage1,
        "status": "RUNNING",
        "stage_outcomes": {
            "stage1": {"status": "RUNNING"},
            "stage2": {"status": "PENDING" if run_browser_discovery else "SKIPPED"},
        },
        "started_at": iso_now(),
        "queue": log_queue,
        "lines": list(init_events),
        "process": None,
        "process_job_handles": [],
        "owner_pid": os.getpid(),
        "worker_pid": None,
        "progress": _new_progress(),
        "progress_snapshot": None,
        "token_usage": {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "turns": 0,
            "history_chars": 0,
            "reported_usage": None,
        },
        "run_metrics": {
            "requested_total": None,
            "request_limit_per_source": req.max_per_source,
            "inspected_count": None,
            "unique_count": None,
            "verified_count": None,
            "saved_count": 0,
            "duration_seconds": None,
            "usage_metadata": None,
        },
    }
    log_queue.set_event_callback(lambda event, target=run_id: _persist_discovery_event(target, event))
    try:
        DISCOVERY_RUN_STATE.initialize_events(run_id, RUNS[run_id]["lines"])
        _persist_discovery_run(RUNS[run_id])
    except Exception as exc:
        RUNS.pop(run_id, None)
        raise HTTPException(status_code=503, detail=f"Could not safely persist discovery run state: {type(exc).__name__}") from exc

    def format_stream_event(engine: str, raw_line: str) -> List[Dict[str, Any]]:
        raw = raw_line.strip()
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except Exception:
            return [{"type": "log", "text": raw, "token_usage": RUNS[run_id]["token_usage"]}]

        if not isinstance(data, dict):
            return [{"type": "log", "text": raw}]
        token_usage = RUNS[run_id]["token_usage"]
        out: List[Dict[str, Any]] = []

        if engine in ("gemini", "agy"):
            if data.get("usage"):
                u = data["usage"]
                token_usage["input_tokens"] = u.get("input_tokens", token_usage["input_tokens"])
                token_usage["output_tokens"] = u.get("output_tokens", token_usage["output_tokens"])
                token_usage["total_tokens"] = token_usage["input_tokens"] + token_usage["output_tokens"]
                token_usage["reported_usage"] = {
                    "source": "Gemini provider usage event",
                    "input_tokens": u.get("input_tokens"),
                    "output_tokens": u.get("output_tokens"),
                    "total_tokens": (u.get("input_tokens", 0) or 0) + (u.get("output_tokens", 0) or 0),
                }

            ev = data.get("event")
            if ev == "init":
                cid = data.get("conversation_id", "")
                init_data = data.get("init", {})
                out.append({
                    "type": "system",
                    "id": f"init-{cid}",
                    "text": f"✨ [AGY_SESSION] Active Conversation ID: {cid}",
                    "conversation_id": cid,
                    "cwd": init_data.get("cwd", ""),
                    "tools_count": len(init_data.get("tools", [])),
                })
            elif ev == "step_update":
                su = data.get("step_update", {})
                stype = su.get("step_type")
                state = su.get("state", "ACTIVE")
                step_idx = su.get("step_index", 0)
                dur = su.get("duration_seconds")

                if stype == "tool":
                    tname = su.get("tool_name", "")
                    tinfo = su.get("tool_info", {})
                    params = tinfo.get("parameters", {})
                    output = tinfo.get("output", "")
                    error = tinfo.get("error")

                    # Track token accumulation
                    token_usage["turns"] += 1
                    param_len = len(json.dumps(params)) if isinstance(params, (dict, list)) else len(str(params or ""))
                    out_len = len(str(output or ""))
                    token_usage["history_chars"] = token_usage.get("history_chars", 0) + param_len + out_len
                    current_ctx = max(token_usage["history_chars"] // 4, 1500)
                    token_usage["current_context"] = current_ctx
                    token_usage["input_tokens"] += current_ctx
                    token_usage["total_tokens"] = token_usage["input_tokens"] + token_usage["output_tokens"]

                    tool_event: Dict[str, Any] = {
                        "type": "tool",
                        "id": f"step-{step_idx}",
                        "step_index": step_idx,
                        "tool_name": tname,
                        "state": state,
                        "duration_seconds": dur,
                        "output": output,
                    }

                    if tname == "run_command":
                        cmd_str = params.get("CommandLine", "")
                        tool_event.update({
                            "action": "bash",
                            "title": f"Bash: {cmd_str[:90]}..." if len(cmd_str) > 90 else f"Bash: {cmd_str}",
                            "command": cmd_str,
                            "cwd": params.get("Cwd", ""),
                            "text": f"💻 [BASH] {cmd_str}",
                        })
                    elif tname in ("replace_file_content", "multi_replace_file_content"):
                        target_file = params.get("TargetFile", "")
                        fname = Path(target_file).name if target_file else "file"
                        instruction = params.get("Instruction", "")
                        tool_event.update({
                            "action": "edit",
                            "title": f"Edit: {fname}",
                            "file": target_file,
                            "instruction": instruction,
                            "diff": {
                                "target": params.get("TargetContent", ""),
                                "replacement": params.get("ReplacementContent", ""),
                                "start_line": params.get("StartLine"),
                                "end_line": params.get("EndLine"),
                            },
                            "text": f"✏️ [EDIT] {fname}: {instruction}" if instruction else f"✏️ [EDIT] {fname}",
                        })
                    elif tname == "write_to_file":
                        target_file = params.get("TargetFile", "")
                        fname = Path(target_file).name if target_file else "file"
                        code_content = params.get("CodeContent", "")
                        desc = params.get("Description", "")
                        tool_event.update({
                            "action": "write",
                            "title": f"Write: {fname}",
                            "file": target_file,
                            "description": desc,
                            "preview": code_content[:400] if code_content else "",
                            "text": f"📝 [WRITE] {fname} ({desc})" if desc else f"📝 [WRITE] {fname}",
                        })
                    elif tname == "view_file":
                        abs_path = params.get("AbsolutePath", "")
                        fname = Path(abs_path).name if abs_path else "file"
                        sl = params.get("StartLine")
                        el = params.get("EndLine")
                        lrange = f"lines {sl}-{el}" if sl and el else ""
                        tool_event.update({
                            "action": "read",
                            "title": f"Read: {fname} {lrange}".strip(),
                            "file": abs_path,
                            "range": lrange,
                            "text": f"📖 [READ] {fname} {lrange}".strip(),
                        })
                    elif tname == "call_mcp_tool":
                        sname = str(params.get("ServerName", "")).strip('"\'')
                        sub_tname = str(params.get("ToolName", "")).strip('"\'')
                        args_raw = params.get("Arguments", "")
                        url = ""
                        task = ""
                        if "jev_navigate" in sub_tname:
                            try:
                                jargs = json.loads(args_raw) if isinstance(args_raw, str) else args_raw
                                url = jargs.get("start_url", "")
                                task = jargs.get("task", "")
                            except Exception:
                                pass
                        tool_event.update({
                            "action": "browser" if "jev" in sub_tname else "mcp",
                            "server": sname,
                            "sub_tool": sub_tname,
                            "url": url,
                            "task": task,
                            "title": f"Browser: {url}" if url else f"MCP: {sname}.{sub_tname}",
                            "text": f"🌐 [BROWSER] Scraping: {url}" if url else f"🔧 [MCP] {sname}.{sub_tname}",
                        })
                    elif tname == "search_web":
                        q = params.get("query", "")
                        tool_event.update({
                            "action": "search",
                            "title": f"Search: {q}",
                            "query": q,
                            "text": f"🔍 [SEARCH] {q}",
                        })
                    else:
                        tool_event.update({
                            "action": "tool",
                            "title": f"Tool: {tname}",
                            "parameters": params,
                            "text": f"⚡ [TOOL] {tname}",
                        })

                    if state == "ERROR":
                        err_msg = error.get("message") if isinstance(error, dict) else str(error or "Error executing tool")
                        tool_event["error"] = err_msg
                        tool_event["text"] = f"⚠️ [TOOL_ERROR] {tname}: {err_msg[:120]}"

                    out.append(tool_event)

                elif stype == "agent_response":
                    td = su.get("text_delta", "")
                    out_tok = max(1, len(td) // 4)
                    token_usage["output_tokens"] += out_tok
                    token_usage["total_tokens"] = token_usage["input_tokens"] + token_usage["output_tokens"]
                    out.append({
                        "type": "agent",
                        "id": f"agent-{step_idx}",
                        "step_index": step_idx,
                        "state": state,
                        "delta": td,
                        "text": td,
                        "duration_seconds": dur,
                    })
            elif ev == "result":
                res = data.get("result", {})
                if res.get("usage"):
                    u = res["usage"]
                    token_usage["input_tokens"] = u.get("input_tokens", token_usage["input_tokens"])
                    token_usage["output_tokens"] = u.get("output_tokens", token_usage["output_tokens"])
                    token_usage["total_tokens"] = token_usage["input_tokens"] + token_usage["output_tokens"]
                    token_usage["reported_usage"] = {
                        "source": "Gemini provider result usage",
                        "input_tokens": u.get("input_tokens"),
                        "output_tokens": u.get("output_tokens"),
                        "total_tokens": (u.get("input_tokens", 0) or 0) + (u.get("output_tokens", 0) or 0),
                    }
                st = res.get("status", "SUCCESS")
                dur = res.get("duration_seconds", 0)
                resp = res.get("response", "")
                out.append({
                    "type": "result",
                    "id": f"result-{run_id}",
                    "status": st,
                    "duration_seconds": dur,
                    "response": resp,
                    "text": f"🎉 [AGENT_COMPLETED] Status: {st} in {dur:.1f}s",
                })
            else:
                out.append({"type": "log", "text": raw})

        elif engine == "codex":
            ctype = data.get("type")
            if ctype == "thread.started":
                tid = data.get("thread_id", "")
                out.append({
                    "type": "system",
                    "id": f"thread-{tid}",
                    "text": f"🧵 [CODEX_THREAD] Active Thread ID: {tid}",
                    "thread_id": tid,
                })
            elif ctype in ("item.created", "item.completed"):
                item = data.get("item", {})
                itype = item.get("type")
                item_id = item.get("id") or str(uuid.uuid4())[:8]
                state = "DONE" if ctype == "item.completed" else "ACTIVE"

                if itype == "agent_message":
                    txt = item.get("text", "")
                    token_usage["output_tokens"] += max(1, len(txt) // 4)
                    token_usage["total_tokens"] = token_usage["input_tokens"] + token_usage["output_tokens"]
                    out.append({
                        "type": "agent",
                        "id": f"codex-{item_id}",
                        "state": state,
                        "text": txt,
                        "delta": txt,
                    })
                elif itype == "command_execution":
                    cmd_txt = item.get("command", "")
                    out_txt = item.get("output", "") or item.get("aggregated_output", "")
                    out.append({
                        "type": "tool",
                        "id": f"item-{item_id}",
                        "tool_name": "run_command",
                        "action": "bash",
                        "state": state,
                        "title": f"Bash: {cmd_txt[:90]}...",
                        "command": cmd_txt,
                        "output": out_txt,
                        "text": f"💻 [BASH] {cmd_txt}",
                    })
                elif itype in ("file_change", "apply_patch"):
                    fpath = item.get("path", "")
                    out.append({
                        "type": "tool",
                        "id": f"item-{item_id}",
                        "tool_name": "replace_file_content",
                        "action": "edit",
                        "state": state,
                        "title": f"Edit: {Path(fpath).name if fpath else 'file'}",
                        "file": fpath,
                        "diff": {"target": "", "replacement": item.get("diff", "")},
                        "text": f"✏️ [EDIT] {fpath}",
                    })
                elif itype == "mcp_tool_call":
                    sname = item.get("server", "")
                    tname = item.get("tool", "")
                    out.append({
                        "type": "tool",
                        "id": f"item-{item_id}",
                        "tool_name": tname,
                        "action": "browser" if "jev" in tname else "mcp",
                        "server": sname,
                        "state": state,
                        "title": f"MCP: {sname}.{tname}",
                        "output": item.get("result", ""),
                        "text": f"🔧 [MCP] {sname}.{tname}",
                    })
            elif ctype == "turn.completed":
                usage = data.get("usage", {})
                in_tok = usage.get("input_tokens", 0)
                out_tok = usage.get("output_tokens", 0)
                token_usage["input_tokens"] += in_tok
                token_usage["output_tokens"] += out_tok
                token_usage["total_tokens"] = token_usage["input_tokens"] + token_usage["output_tokens"]
                token_usage["turns"] += 1
                if "input_tokens" in usage or "output_tokens" in usage:
                    token_usage["reported_usage"] = {
                        "source": "Codex turn usage",
                        "input_tokens": in_tok,
                        "output_tokens": out_tok,
                        "total_tokens": in_tok + out_tok,
                    }
                out.append({
                    "type": "system",
                    "text": f"✓ [TURN_COMPLETED] Tokens: in={in_tok}, out={out_tok}",
                    "usage": usage,
                })
            else:
                out.append({"type": "log", "text": raw})
        elif engine == "opencode":
            part = data.get("part")
            part = part if isinstance(part, dict) else {}
            if data.get("type") == "text" and isinstance(part.get("text"), str):
                out.append({"type": "agent", "id": part.get("id"), "state": "DONE", "text": part["text"]})
            elif data.get("type") == "tool_use":
                tool_state = part.get("state")
                tool_status = tool_state.get("status") if isinstance(tool_state, dict) else None
                state = {"pending": "ACTIVE", "running": "ACTIVE", "completed": "DONE", "error": "ERROR"}.get(str(tool_status), "INFO")
                tool = str(part.get("tool", ""))
                server = "chrome_devtools" if tool.startswith("chrome_devtools_") else "OpenCode"
                out.append({"type": "tool", "id": part.get("id"), "state": state, "action": "mcp",
                            "server": server, "tool_name": tool.removeprefix("chrome_devtools_")})
            elif data.get("type") == "step_finish" and isinstance(part.get("tokens"), dict):
                for field in ("input", "output"):
                    count = part["tokens"].get(field)
                    if isinstance(count, int) and count >= 0:
                        token_usage[f"{field}_tokens"] += count
                token_usage["total_tokens"] = token_usage["input_tokens"] + token_usage["output_tokens"]
                token_usage["turns"] += 1
                token_usage["reported_usage"] = {
                    "source": "OpenCode step usage", "input_tokens": token_usage["input_tokens"],
                    "output_tokens": token_usage["output_tokens"], "total_tokens": token_usage["total_tokens"],
                }
        else:
            out.append({"type": "log", "text": raw})

        for item in out:
            item["token_usage"] = {
                "input_tokens": token_usage["input_tokens"],
                "output_tokens": token_usage["output_tokens"],
                "total_tokens": token_usage["total_tokens"],
                "turns": token_usage["turns"],
            }

        return out

    def publish(event):
        RUNS[run_id]["lines"].append(event)
        log_queue.put_nowait(event)

    def track_analysis(marker):
        match = re.fullmatch(
            r"\[ANALYSIS\] provider=(gemini|codex|opencode) status=(?:DEGRADED|COMPLETE) missing=(\d{1,8}) total=(\d{1,8})(?: reason=([a-z_]{1,32}))?",
            marker,
        )
        run = RUNS[run_id]
        if not match or match[1] != analysis_engine or run.get("status") != "RUNNING":
            return False
        missing, total = int(match[2]), int(match[3])
        if missing > total:
            return False
        run["analysis_missing"] = run.get("analysis_missing", 0) + missing
        run["analysis_total"] = run.get("analysis_total", 0) + total
        if run["analysis_missing"]:
            label = {"gemini": "Google Gemini", "codex": "Codex", "opencode": "OpenCode"}[analysis_engine]
            guidance = {
                "authentication_failed": f"Check that the {label} CLI is signed into a supported account.",
                "cli_not_found": f"Install the {label} CLI or set its executable path in Settings → AI providers → Provider setup.",
                "unsupported_client": (
                    "Use the standard Google Gemini CLI with a supported sign-in. "
                    "If Google rejects your account, choose Codex for posting analysis."
                    if analysis_engine == "gemini"
                    else f"Set the executable path to a supported {label} CLI in Settings → AI providers → Provider setup."
                ),
                "rate_limited": f"The {label} provider hit its usage limit.",
                "model_unavailable": f"Choose a model available to your {label} account.",
                "timeout": f"The {label} CLI timed out.",
                "invalid_response": f"The {label} CLI returned unusable analysis.",
                "cli_failed": f"The {label} CLI reported an error.",
                "cancelled": "The analysis was cancelled.",
            }
            reason = match[4]
            reasons = run.setdefault("analysis_failure_reasons", [])
            if reason in guidance and reason not in reasons:
                reasons.append(reason)
            run["analysis_warning"] = (
                f"{label} posting analysis could not complete {run['analysis_missing']} of {run['analysis_total']} evidence checks. "
                "Review unresolved findings before applying."
            )
            if reasons:
                run["analysis_warning"] += " " + " ".join(guidance[reason] for reason in reasons)
        publish({"type": "analysis", "text": marker, **analysis_metadata(run)})
        return True

    async def execute() -> None:
        agent_workspace = None
        def _track_progress(line_text: str, force: bool = False, *, baseline: bool = False) -> None:
            try:
                prog = RUNS[run_id].get("progress")
                if not prog:
                    return
                _apply_progress_line(prog, line_text, baseline=baseline)
                now = time.time()
                snap = _progress_snapshot(prog)
                pct = snap["overall"]["pct"]
                if not force and (now - prog.get("last_emit", 0) < 0.5) and pct == prog.get("last_pct"):
                    RUNS[run_id]["progress_snapshot"] = snap
                    return
                prog["last_emit"] = now
                prog["last_pct"] = pct
                RUNS[run_id]["progress_snapshot"] = snap
                log_queue.put_nowait({"type": "progress", "progress": snap})
            except Exception:
                pass


        preview_records = []

        async def run_process(command, *, engine=None, cwd=ROOT, deadline=None, env=None):
            proc = await asyncio.create_subprocess_exec(
                *command, cwd=str(cwd), stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                limit=discovery_results.MAX_AGENT_OUTPUT_BYTES, env=env,
                **DISCOVERY_CREATION_FLAGS,
            )
            _own_discovery_process(run_id, proc)
            output, output_bytes = [], 0
            conversation_id = None
            try:
                async with asyncio.timeout(deadline):
                    while line := await proc.stdout.readline():
                        decoded = line.decode("utf-8", errors="replace").rstrip()
                        if not engine and req.dry_run and decoded.startswith("[DISCOVERY_PREVIEW] "):
                            preview_records.append(json.loads(decoded.removeprefix("[DISCOVERY_PREVIEW] ")))
                            continue
                        if not engine and decoded.startswith("[ANALYSIS] ") and track_analysis(decoded):
                            continue
                        if engine:
                            output_bytes += len(line)
                            if output_bytes > discovery_results.MAX_AGENT_OUTPUT_BYTES:
                                raise ValueError("Browser discovery exceeded the bounded output size")
                            output.append(decoded)
                            if engine == "gemini":
                                try:
                                    event = json.loads(decoded)
                                    if isinstance(event, dict) and event.get("event") == "init":
                                        conversation_id = event.get("conversation_id")
                                except ValueError:
                                    pass
                        events = format_stream_event(engine, decoded) if engine else [{"type": "log", "text": decoded}]
                        for event in events:
                            publish(event)
                            if event.get("type") in {"tool", "agent"}:
                                _note_agent_activity(RUNS[run_id]["progress"])
                        if engine:
                            _track_progress("")
                        else:
                            _track_progress(decoded, baseline=req.skill != "audit_job_urls")
                    return await proc.wait(), output
            except BaseException:
                _close_discovery_process_jobs(RUNS[run_id])
                if proc.returncode is None:
                    proc.kill()
                    try:
                        await asyncio.wait_for(proc.wait(), 5)
                    except asyncio.TimeoutError:
                        pass
                raise
            finally:
                if engine == "gemini" and proc.returncode is not None and conversation_id:
                    try:
                        removed = await asyncio.to_thread(cleanup_session_outputs, conversation_id)
                        if removed:
                            publish({"type": "system", "text": f"[CLI_CLEANUP] Removed {removed} temporary tool-output files."})
                    except Exception:
                        logger.exception("Could not clean completed AGY session %s", conversation_id)

        try:
            before_paths = set((PIPELINE_ROOT / "jobs").glob(f"{country_slug}_jobs_*.json"))
            stage1_env = {**os.environ, **analysis_environment, "JOB_SEARCH_PREVIEW_COUNTS": "1" if req.dry_run else "0"}
            code1, _ = await run_process(cmd_stage1, env=stage1_env)
            RUNS[run_id]["stage_outcomes"]["stage1"] = {
                "status": "COMPLETED" if code1 == 0 else "PARTIAL" if code1 == 3 else "FAILED", "exit_code": code1,
            }
            if RUNS[run_id].get("status") == "STOPPED":
                return
            if req.skill == "audit_job_urls":
                outcome = summarize_discovery_outcome({"stage1": RUNS[run_id]["stage_outcomes"]["stage1"]}, 0)
                RUNS[run_id].update(outcome, completed_at=iso_now(), exit_code=code1)
                publish({"type": "done", "text": f"[PROCESS_TERMINATED] Exit code: {code1}", "exit_code": code1, **outcome, **analysis_metadata(RUNS[run_id])})
                return
            fresh = set((PIPELINE_ROOT / "jobs").glob(f"{country_slug}_jobs_*.json")) - before_paths
            target = max(fresh, key=lambda path: path.stat().st_mtime) if fresh and not req.dry_run else None
            records = discovery_results.read_batch(target, pipeline_api) if target is not None else preview_records
            if target is not None and not req.dry_run:
                eligible_count = sum(r.get("application_eligible") is True for r in records)
                RUNS[run_id].update(saved_jobs=eligible_count, eligible_count=eligible_count,
                                    saved_count=len(records),
                                    analysis_review_count=sum(discovery_results.requires_analysis_review(r) for r in records),
                                    batch_key=target.stem.removeprefix(f"{country_slug}_jobs_"))
            if code1 == 0 and target is None and not req.dry_run:
                RUNS[run_id]["stage_outcomes"]["stage1"] = {"status": "FAILED", "exit_code": 0, "error": "Discovery produced no batch"}
            publish({"type": "system", "text": f"[STAGE 1 COMPLETE] Exit {code1}. " + ("Launching browser discovery." if run_browser_discovery else "Stage 2 disabled.")})
            code = code1
            evaluated = []
            if run_browser_discovery:
                RUNS[run_id]["stage_outcomes"]["stage2"] = {"status": "RUNNING"}
                _ensure_stage_started(RUNS[run_id]["progress"], "agent")
                _track_progress("", force=True)
                try:
                    agent_workspace = tempfile.TemporaryDirectory(prefix="job-discovery-", ignore_cleanup_errors=True)
                    browser_mcp = None
                    browser_env = None
                    if engine_name in {"codex", "opencode"}:
                        node, devtools_cli, _ = await prepare_devtools_mcp(ROOT)
                        browser_mcp = (node, [str(devtools_cli), "--headless", "--isolated", *DEVTOOLS_MCP_COMMON_ARGS])
                        browser_env = os.environ.copy()
                        browser_env.pop("TYPESAFE_API_KEY", None)
                    meta_leads = []
                    if browser_mcp and country_code == "UK" and any(
                        event.get("type") == "log" and "[META_BROWSER_REQUIRED]" in event.get("text", "")
                        for event in RUNS[run_id]["lines"]
                    ):
                        from backend.services.meta_discovery import collect_meta_london

                        try:
                            meta_leads = await collect_meta_london(
                                browser_mcp, requested_level=req.level or "ALL",
                                own_process=lambda proc: _own_discovery_process(run_id, proc),
                            )
                            publish({"type": "system", "text": f"[META_BROWSER] Read {len(meta_leads)} exact London postings with Chrome DevTools."})
                        except Exception as exc:
                            publish({"type": "warning", "text": f"[META_BROWSER] Could not read the public listings ({str(exc) or type(exc).__name__})."})
                    if RUNS[run_id].get("status") == "STOPPED":
                        return
                    workspace = Path(agent_workspace.name)
                    executable = configuration_service.resolve_cli(engine_name, app_settings)
                    pending_employers = [
                        str(event.get("text", "")).partition("[EMPLOYER_BROWSER_REQUIRED] ")[2].strip()
                        for event in RUNS[run_id]["lines"] if "[EMPLOYER_BROWSER_REQUIRED] " in str(event.get("text", ""))
                    ]
                    from candidate_config import load_candidate_profile
                    from pipeline.schemas.search_priority import SearchPriority
                    profile_dir = PIPELINE_ROOT / "config"
                    profile = load_candidate_profile(profile_dir) if (profile_dir / "candidate_profile.json").is_file() else {}
                    work_modes = profile.get("candidate", {}).get("work_modes") or {}
                    prompt = discovery_results.browser_prompt(
                        country_code, req.level, req.guidance_prompt, engine=engine_name,
                        pending_employers=pending_employers, run_id=run_id,
                        role_titles=SearchPriority.from_profile(profile, req.level).roles,
                        avoid_relocation_office=work_modes.get("reject_hybrid_or_in_person_relocation_roles") is True,
                    )
                    if engine_name == "opencode":
                        executable = resolve_opencode(executable)
                        if not executable:
                            raise ValueError("OpenCode CLI was not found. Set its executable path in Settings.")
                        browser_env = configure_opencode(workspace, browser=browser_mcp, browser_tools=CODEX_DISCOVERY_BROWSER_TOOLS)
                        command = [*opencode_command(executable, agent_model), "--", prompt]
                    else:
                        command = build_agent_command(
                            engine_name, executable, agent_model, workspace, prompt,
                            str(app_settings.get("gemini_effort") or "medium"), browser_only=True, browser_mcp=browser_mcp,
                        )
                    publish({"type": "system", "source": "agent_runtime", "agent_cli": agent_cli, "model": agent_model,
                             "text": f"[AGENT_LAUNCH] {agent_cli} started with {agent_model or 'CLI default'}"})
                    browser_deadline = discovery_results.OPENCODE_BROWSER_TIMEOUT_SECONDS if engine_name == "opencode" else 300
                    browser_error = None
                    try:
                        try:
                            code, output = await run_process(
                                command, engine=engine_name, cwd=agent_workspace.name, deadline=browser_deadline, env=browser_env,
                            )
                        except TimeoutError as exc:
                            raise TimeoutError(f"{agent_cli} browser discovery exceeded its {browser_deadline}-second limit") from exc
                        if code != 0 and engine_name != "opencode":
                            raise ValueError(f"Browser discovery exited with code {code}")
                        leads = discovery_results.decode_browser_leads(output, engine=engine_name)
                        if code != 0:
                            raise ValueError(f"Browser discovery exited with code {code}")
                    except Exception as exc:
                        if not meta_leads:
                            raise
                        leads, code = [], 1
                        browser_error = str(exc) or type(exc).__name__
                        publish({"type": "error", "text": f"[BROWSER_DISCOVERY_FAILED] {browser_error}. Meta browser results were retained."})
                    leads = [*meta_leads, *leads]
                    if RUNS[run_id].get("status") == "STOPPED":
                        return
                    loop = asyncio.get_running_loop()
                    run_info = RUNS[run_id]

                    def report_browser_analysis(done, total):
                        marker = f"[PROGRESS] STAGE2_ANALYSIS {int(done*100/max(1,total))}% ({done}/{total})"
                        loop.call_soon_threadsafe(_track_progress, marker, True)

                    def report_meta_levels(levels):
                        summary = ", ".join(f"{level}={count}" for level, count in sorted(levels.items())) or "No records reached the gates"
                        loop.call_soon_threadsafe(publish, {
                            "type": "system", "text": f"[META_BROWSER_LEVELS] Requested {req.level or 'ALL'}. {summary}."
                        })

                    def evaluate_leads():
                        with pipeline_api.analysis_settings(
                            analysis_environment,
                            notify=lambda marker: loop.call_soon_threadsafe(track_analysis, marker),
                            cancelled=lambda: run_info.get("status") != "RUNNING",
                        ):
                            return discovery_results.evaluate_browser_leads(
                                leads, root=PIPELINE_ROOT, country=country_code, level=req.level,
                                guidance=req.guidance_prompt, api=pipeline_api, audit_id=audit_id,
                                audit_path=Path(role_audit_file) if role_audit_file and not req.dry_run else None,
                                analysis_progress=report_browser_analysis,
                                browser_verified_urls=[lead["apply_url"] for lead in meta_leads],
                                report_verified_levels=report_meta_levels,
                            )

                    evaluated = await asyncio.to_thread(evaluate_leads)
                    records.extend(evaluated)
                    RUNS[run_id]["stage_outcomes"]["stage2"] = {"status": "COMPLETED" if code == 0 else "FAILED", "exit_code": code}
                    if browser_error:
                        RUNS[run_id]["stage_outcomes"]["stage2"]["error"] = browser_error
                    publish({"type": "system", "text": f"[BROWSER_LEADS] Evaluated {len(evaluated)} records from {len(leads)} observed leads."})
                except Exception as exc:
                    code = 1
                    browser_error = str(exc) or type(exc).__name__
                    RUNS[run_id]["stage_outcomes"]["stage2"] = {"status": "FAILED", "exit_code": code, "error": browser_error}
                    publish({"type": "error", "text": f"[BROWSER_DISCOVERY_FAILED] {browser_error}. Stage 1 results were retained."})
            else:
                RUNS[run_id]["stage_outcomes"]["stage2"] = {"status": "SKIPPED"}
            if RUNS[run_id].get("status") == "STOPPED":
                return
            stage2_status = RUNS[run_id]["stage_outcomes"]["stage2"]["status"]
            _finish_stage(RUNS[run_id]["progress"], "agent", {
                "COMPLETED": "complete", "FAILED": "failed", "SKIPPED": "skipped",
            }[stage2_status])
            _track_progress("[PLAN] FINALIZE total=1", force=True)
            if target is None and evaluated and not req.dry_run:
                target = pipeline_api.resolve_run_paths(PIPELINE_ROOT / "jobs", country_slug, today_str)["jobs_path"]
            inspected_count = len(records)
            report_warnings = []
            ranked, _ = await asyncio.to_thread(
                discovery_results.finalize_records, records, root=PIPELINE_ROOT, path=target,
                country=country_code, date=today_str, api=pipeline_api, dry_run=req.dry_run,
                persist=bool(evaluated), warnings=report_warnings,
            )
            for warning in report_warnings:
                publish({"type": "warning", "text": warning})
            file_name = target.name if target and target.exists() and not req.dry_run else None
            saved_records = discovery_results.read_batch(target, pipeline_api) if file_name else []
            saved_count = len(saved_records)
            saved_jobs_count = sum(r.get("application_eligible") is True for r in saved_records)
            RUNS[run_id].update(
                saved_count=saved_count, saved_jobs=saved_jobs_count, eligible_count=saved_jobs_count,
                analysis_review_count=sum(discovery_results.requires_analysis_review(r) for r in saved_records),
            )
            usage_metadata = RUNS[run_id]["token_usage"].get("reported_usage")
            if not run_browser_discovery and analysis_engine == "off":
                usage_metadata = {"source": "direct ATS engine (no LLM)", "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
            elif run_browser_discovery and uses_analysis_cli and usage_metadata:
                usage_metadata = {**usage_metadata, "source": f"Browser discovery only ({usage_metadata['source']})"}
            retained_count = saved_count
            if req.dry_run:
                preview_eligible = sum(r.get("application_eligible") is True for r in ranked)
                preview_review = sum(discovery_results.requires_analysis_review(r) for r in ranked)
                preview = {"eligible": preview_eligible, "needs_review": preview_review}
                retained_count = preview_eligible + preview_review
                RUNS[run_id]["run_metrics"]["preview"] = preview
            RUNS[run_id]["run_metrics"].update({
                "inspected_count": inspected_count, "unique_count": retained_count,
                "verified_count": _count_verified_posting_states(ranked), "saved_count": saved_count,
                "eligible_count": saved_jobs_count,
                "usage_metadata": usage_metadata,
            })
            outcome = summarize_discovery_outcome(
                RUNS[run_id].get("stage_outcomes", {}),
                saved_jobs_count,
                saved_count=retained_count,
                analysis_incomplete=bool(RUNS[run_id].get("analysis_missing")),
                country_scope_failed=bool(RUNS[run_id].get("country_scope_failed")),
            )
            if req.dry_run:
                outcome["summary"] = f"Dry run: {preview_eligible} eligible, {preview_review} need review, 0 saved. " + outcome["source_coverage"]
            RUNS[run_id].update(outcome)
            RUNS[run_id]["completed_at"] = iso_now()
            metrics = RUNS[run_id].setdefault("run_metrics", {})
            metrics.setdefault("requested_total", None)
            metrics.setdefault("request_limit_per_source", req.max_per_source)
            if metrics.get("inspected_count") is None:
                metrics["inspected_count"] = inspected_count
            if metrics.get("unique_count") is None:
                metrics["unique_count"] = 0
            if metrics.get("verified_count") is None:
                metrics["verified_count"] = 0
            try:
                started_dt = dt.datetime.fromisoformat(str(RUNS[run_id].get("started_at")).replace("Z", "+00:00"))
                completed_dt = dt.datetime.fromisoformat(str(RUNS[run_id]["completed_at"]).replace("Z", "+00:00"))
                metrics["duration_seconds"] = max(0, round((completed_dt - started_dt).total_seconds()))
            except (TypeError, ValueError):
                metrics["duration_seconds"] = None
            success_ev = {
                "type": "system",
                "text": (f"[DRY_RUN] {outcome['summary']}" if req.dry_run else
                         f"💾 [PERSISTENCE_VERIFIED] {outcome['summary']} Saved results: {file_name}"),
                "saved_jobs_count": saved_jobs_count,
                "saved_count": saved_count,
                "file": file_name,
                "status": outcome["status"],
                "stage_outcomes": outcome["stage_outcomes"],
                "failed_stages": outcome["failed_stages"],
                "source_coverage": outcome["source_coverage"],
            }
            publish(success_ev)
            _finish_stage(RUNS[run_id]["progress"], "finalize")

            m_match = re.search(r"(\d{4}-\d{2}-\d{2})(?:_run(\d+))?", file_name or "")
            batch_key = (f"{m_match.group(1)}_run{m_match.group(2)}" if m_match.group(2) else m_match.group(1)) if m_match else None

            role_audit_rows = None
            if role_audit_file:
                try:
                    with Path(role_audit_file).open("r", encoding="utf-8") as _audit_stream:
                        role_audit_rows = sum(1 for _line in _audit_stream if _line.strip())
                    RUNS[run_id]["role_audit_rows"] = role_audit_rows
                except OSError:
                    audit_warning = {
                        "type": "system",
                        "text": f"[ROLE_AUDIT] Requested audit file was not found/readable: {role_audit_file}",
                    }
                    publish(audit_warning)

            run = RUNS[run_id]
            terminal_code = {"COMPLETED": 0, "PARTIAL": 3, "FAILED": 1}[outcome["status"]]
            run["exit_code"] = terminal_code
            final_progress, run["run_metrics"] = discovery_report(run, _progress_snapshot(run["progress"]))
            run["progress_snapshot"] = final_progress
            await log_queue.put({"type": "progress", "progress": final_progress})
            term_ev = {
                "type": "done",
                "text": f"[PROCESS_TERMINATED] Discovery {outcome['status'].lower()}.",
                "status": RUNS[run_id]["status"],
                "exit_code": terminal_code,
                "saved_jobs": saved_jobs_count,
                "saved_count": saved_count,
                "eligible_count": saved_jobs_count,
                "stage_outcomes": outcome["stage_outcomes"],
                "failed_stages": outcome["failed_stages"],
                "source_coverage": outcome["source_coverage"],
                "summary": outcome["summary"],
                "batch_key": batch_key,
                "run_metrics": RUNS[run_id].get("run_metrics"),
                "role_audit_file": role_audit_file if role_audit_rows is not None else None,
                "role_audit_rows": role_audit_rows,
                **analysis_metadata(run),
            }
            # Attach the final progress snapshot so the UI can render the
            # completed bar without waiting for a separate progress event.
            try:
                if RUNS[run_id].get("progress_snapshot"):
                    term_ev["progress"] = RUNS[run_id]["progress_snapshot"]
            except Exception:
                pass
            RUNS[run_id]["batch_key"] = batch_key
            manifest_path = PIPELINE_ROOT / "searches" / "runs" / f"{country_slug}_{batch_key}_discovery.json"
            manifest_data = {
                "run_id": run_id,
                "country": country_code,
                "engine": engine_name,
                "date": today_str,
                "batch_key": batch_key,
                "guidance_prompt": req.guidance_prompt,
                "completed_at": iso_now(),
                "status": RUNS[run_id]["status"],
                "completed": RUNS[run_id]["status"] == "COMPLETED",
                "run_metrics": RUNS[run_id]["run_metrics"],
                "stage_outcomes": outcome["stage_outcomes"],
                "retained_count": saved_count,
                "saved_jobs": saved_jobs_count,
                "saved_count": saved_count,
                "eligible_count": saved_jobs_count,
                "role_audit_file": role_audit_file if role_audit_rows is not None else None,
                "role_audit_rows": role_audit_rows,
                **analysis_metadata(run),
            }
            try:
                if not req.dry_run and batch_key:
                    # The source sweep already recorded coverage and rejection reasons here.
                    with pipeline_api.edit_json(manifest_path, {}) as manifest:
                        manifest.update(manifest_data)
            except (OSError, ValueError, AttributeError):
                logger.exception("Could not update discovery manifest for %s", run_id)
                publish({"type": "warning", "text": "The batch was saved, but the run manifest could not be updated."})
            publish(term_ev)
        except Exception as exc:
            if RUNS[run_id].get("status") in {"STOPPED", "INTERRUPTED"}:
                return
            RUNS[run_id]["status"] = "FAILED"
            RUNS[run_id]["summary"] = f"Discovery failed before completion: {type(exc).__name__}: {exc}"
            RUNS[run_id]["failed_stages"] = ["Finalization"]
            RUNS[run_id]["completed_at"] = iso_now()
            err_ev = {"type": "error", "text": f"[PROCESS_ERROR] {str(exc)}"}
            publish(err_ev)
            run = RUNS[run_id]
            run["progress_snapshot"], run["run_metrics"] = discovery_report(run, _progress_snapshot(run["progress"]))
            done_ev = {
                "type": "done",
                "text": "[PROCESS_TERMINATED] Run failed before completion.",
                "status": RUNS[run_id]["status"],
                "summary": RUNS[run_id]["summary"],
                "stage_outcomes": run.get("stage_outcomes"),
                "progress": run["progress_snapshot"],
                "run_metrics": run["run_metrics"],
                "failed_stages": RUNS[run_id]["failed_stages"],
                "source_coverage": RUNS[run_id].get("source_coverage", "Source coverage is incomplete because finalization failed."),
                **analysis_metadata(run),
            }
            publish(done_ev)
        except asyncio.CancelledError:
            if RUNS[run_id].get("status") == "RUNNING":
                RUNS[run_id]["status"] = "INTERRUPTED"
                RUNS[run_id]["completed_at"] = iso_now()
                cancelled_ev = {
                    "type": "done", "status": "INTERRUPTED",
                    "text": "[PROCESS_TERMINATED] Discovery worker was cancelled.",
                    "saved_jobs": int(RUNS[run_id].get("saved_jobs") or 0),
                    "batch_key": RUNS[run_id].get("batch_key"),
                    **analysis_metadata(RUNS[run_id]),
                }
                publish(cancelled_ev)
            raise
        finally:
            _close_discovery_process_jobs(RUNS[run_id])
            if agent_workspace is not None:
                agent_workspace.cleanup()
            RUNS[run_id]["process"] = None
            try:
                _persist_discovery_run(RUNS[run_id])
            except Exception:
                logger.exception("Could not persist final discovery run state for %s", run_id)

    RUN_TASKS[run_id] = asyncio.create_task(execute(), name=f"discovery:{run_id}")
    RUN_TASKS[run_id].add_done_callback(lambda _task, target=run_id: RUN_TASKS.pop(target, None))
    return {
        "run_id": run_id,
        "status": "RUNNING",
        "skill": req.skill,
        "engine": engine_name,
        **provider_metadata,
        "role_audit_file": role_audit_file,
    }


@scout_router.get("/progress/{run_id}")
async def get_run_progress(run_id: str) -> Dict[str, Any]:
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="Run not found")
    snap = RUNS[run_id].get("progress_snapshot")
    if snap is None:
        try:
            snap = _progress_snapshot(RUNS[run_id].get("progress") or _new_progress())
        except Exception:
            snap = None
    snap, _ = discovery_report(RUNS[run_id], snap)
    return {"run_id": run_id, "status": RUNS[run_id].get("status"), "progress": snap}


@scout_router.get("/runs/latest")
async def get_latest_discovery_run() -> Dict[str, Any]:
    if not RUNS:
        return {"run": None}
    run_info = next(reversed(RUNS.values()))
    progress, metrics = discovery_report(run_info, run_info.get("progress_snapshot"))
    return {
        "run": {
            "run_id": run_info.get("run_id"),
            "skill": run_info.get("skill"),
            "engine": run_info.get("engine"),
            "country": run_info.get("country"),
            "dry_run": run_info.get("dry_run"),
            "status": run_info.get("status"),
            "started_at": run_info.get("started_at"),
            "completed_at": run_info.get("completed_at"),
            "progress": progress,
            "saved_jobs": run_info.get("saved_jobs"),
            "saved_count": run_info.get("saved_count"),
            "eligible_count": run_info.get("eligible_count"),
            "batch_key": run_info.get("batch_key"),
            "stage_outcomes": run_info.get("stage_outcomes"),
            "failed_stages": run_info.get("failed_stages"),
            "source_coverage": run_info.get("source_coverage"),
            "summary": run_info.get("summary"),
            "run_metrics": metrics,
            "events": run_info.get("lines", []),
            **analysis_metadata(run_info),
        }
    }


@scout_router.get("/stream/{run_id}", response_class=EventSourceResponse)
async def stream_skill_logs(
    run_id: str,
    last_event_id: Optional[str] = Header(None, alias="Last-Event-ID"),
) -> AsyncGenerator[ServerSentEvent, None]:
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="Run not found")

    run_info = RUNS[run_id]
    queue: asyncio.Queue[Any] = run_info["queue"]
    try:
        cursor = max(0, int(last_event_id or 0))
    except ValueError:
        cursor = 0

    def encode_event(item: Any) -> ServerSentEvent:
        if isinstance(item, dict):
            event_id = item.get("_sse_id")
            data = {key: value for key, value in item.items() if key != "_sse_id"}
            return ServerSentEvent(data=data, id=str(event_id) if event_id is not None else None)

        line = str(item)
        if "[PROCESS_TERMINATED]" in line:
            data = {"type": "done", "text": line, "status": run_info["status"]}
        else:
            data = {"type": "log", "text": line}
        return ServerSentEvent(data=data)

    subscriber = queue.subscribe()
    current_id = cursor
    try:
        # Subscribe before taking the snapshot. Overlap is de-duplicated by event ID.
        history = tuple(run_info["lines"])
        for item in history:
            event_id = item.get("_sse_id") if isinstance(item, dict) else None
            if event_id is not None and event_id <= current_id:
                continue
            yield encode_event(item)
            if event_id is not None:
                current_id = event_id
            if isinstance(item, dict) and item.get("type") == "done":
                return

        while True:
            try:
                item = await asyncio.wait_for(subscriber.get(), timeout=1.0)
                event_id = item.get("_sse_id") if isinstance(item, dict) else None
                if event_id is not None and event_id <= current_id:
                    continue
                yield encode_event(item)
                if event_id is not None:
                    current_id = event_id
                if isinstance(item, dict) and item.get("type") == "done":
                    break
            except asyncio.TimeoutError:
                if run_info["status"] != "RUNNING":
                    # A real terminal event may be queued behind slow report writes.
                    done_lines = [l for l in run_info["lines"] if isinstance(l, dict) and l.get("type") == "done"]
                    if done_lines:
                        final_event = done_lines[-1]
                        final_id = final_event.get("_sse_id")
                        if final_id is None or final_id > current_id:
                            yield encode_event(final_event)
                        break
    finally:
        queue.unsubscribe(subscriber)


@scout_router.post("/stop/{run_id}")
async def stop_skill_run(run_id: str) -> Dict[str, Any]:
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="Run not found")

    run_info = RUNS[run_id]
    if run_info.get("status") != "RUNNING":
        return {"status": run_info.get("status"), "run_id": run_id, "token_usage": run_info.get("token_usage", {})}

    run_info["status"] = "STOPPED"
    run_info["completed_at"] = iso_now()
    proc = run_info.get("process")
    _close_discovery_process_jobs(run_info)

    if proc and proc.returncode is None:
        try:
            if sys.platform == "win32":
                killer = await asyncio.create_subprocess_exec(
                    "taskkill",
                    "/F",
                    "/T",
                    "/PID",
                    str(proc.pid),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await asyncio.wait_for(killer.wait(), timeout=10)
            else:
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        except Exception as exc:
            logger.warning("Error stopping process: %s", exc)

    stop_ev = {
        "type": "system",
        "status": "stopped",
        "text": "🛑 [STOPPED_BY_USER] Execution and Gemini CLI stopped by user.",
        "token_usage": run_info.get("token_usage", {}),
    }
    run_info["lines"].append(stop_ev)
    await run_info["queue"].put(stop_ev)

    done_ev = {
        "type": "done",
        "status": "stopped",
        "text": "[PROCESS_TERMINATED] Execution stopped by user.",
        "token_usage": run_info.get("token_usage", {}),
        "run_metrics": run_info.get("run_metrics"),
        "saved_jobs": run_info.get("saved_jobs", 0),
        "batch_key": run_info.get("batch_key"),
        **analysis_metadata(run_info),
    }
    run_info["lines"].append(done_ev)
    await run_info["queue"].put(done_ev)
    _persist_discovery_run(run_info)

    return {"status": "STOPPED", "run_id": run_id, "token_usage": run_info.get("token_usage", {})}


@scout_router.post("/stop")
async def stop_any_skill_run() -> Dict[str, Any]:
    for rid, run in reversed(list(RUNS.items())):
        if run.get("status") == "RUNNING":
            return await stop_skill_run(rid)
    return {"status": "NO_RUNNING_JOB"}


@scout_router.get("/runs")
def list_runs() -> List[Dict[str, Any]]:
    return [
        {
            "run_id": info["run_id"],
            "skill": info["skill"],
            "status": info["status"],
            "started_at": info["started_at"],
            "completed_at": info.get("completed_at"),
            "lines_count": len(info["lines"]),
        }
        for info in sorted(RUNS.values(), key=lambda x: x["started_at"], reverse=True)
    ]


# -----------------------------------------------------------------------------
# Static Frontend Serving
# -----------------------------------------------------------------------------
# External tooling (IDE preview panes, browser extensions) sometimes polls
# /ws?clientId=... against this origin. We accept the WebSocket connection
# cleanly and keep it alive so the client does not reconnect in an aggressive retry loop.
# Plain HTTP polls return 204 No Content instead of falling through to index.html.

app.include_router(dashboard_router)
app.include_router(jobs_router)
app.include_router(scout_router)


@app.websocket("/ws")
async def websocket_service(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        while True:
            await websocket.receive()
    except Exception:
        pass


@app.api_route("/ws", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
async def no_websocket_service() -> Response:
    return Response(status_code=204)


FRONTEND_DIST = ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    def serve_frontend(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        frontend_root = FRONTEND_DIST.resolve()
        target = (frontend_root / full_path).resolve()
        if target.is_relative_to(frontend_root) and target.is_file():
            return FileResponse(target)
        return FileResponse(FRONTEND_DIST / "index.html")


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8050))
    print(f"🚀 Job Search Mission Control starting on http://localhost:{port}")
    uvicorn.run(app, host="127.0.0.1", port=port)
