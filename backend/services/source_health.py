"""Service for measuring source health, tracking fetch failures, and connector yield.

Crucially distinguishes unreachable host errors (timeouts, DNS, connection errors)
from closed job postings (404, expired requisitions).
"""

from __future__ import annotations

import json
import re
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.services.local_json_state import read_collection
from pipeline.scripts.job_pipeline import with_json_locks, write_json

HOST_DISPLAY_NAMES: Dict[str, str] = {
    "boards.greenhouse.io": "Greenhouse",
    "greenhouse.io": "Greenhouse",
    "jobs.lever.co": "Lever",
    "lever.co": "Lever",
    "jobs.ashbyhq.com": "Ashby",
    "ashbyhq.com": "Ashby",
    "apply.workable.com": "Workable",
    "workable.com": "Workable",
    "jobs.smartrecruiters.com": "SmartRecruiters",
    "smartrecruiters.com": "SmartRecruiters",
    "careers.microsoft.com": "Microsoft PCSX",
    "metacareers.com": "Meta Careers",
    "otta.com": "Otta",
    "relocate.me": "Relocate.me",
    "jobbank.gc.ca": "Job Bank Canada",
}


def extract_source_host(job: Dict[str, Any]) -> str:
    """Extract canonical source domain/host from job record."""
    url = (
        job.get("exact_apply_url")
        or job.get("url")
        or job.get("apply_url")
        or (job.get("source") or {}).get("url")
        or job.get("source_url")
        or ""
    )
    if url:
        try:
            parsed = urllib.parse.urlsplit(str(url))
            host = parsed.netloc.lower()
            if host:
                host = host.split(":")[0]
                if host.startswith("www."):
                    host = host[4:]
                return host
        except Exception:
            pass

    source_info = job.get("source") or {}
    source_name = (
        source_info.get("host")
        or source_info.get("name")
        or source_info.get("source_type")
        or job.get("source_type")
        or "direct_company"
    )
    return str(source_name).lower()


class SourceHealthService:
    def __init__(self, root: Path, job_repository: Any = None) -> None:
        self.root = root
        self.job_repository = job_repository
        self.events_file = root / "searches" / "source_health_events.json"

    def _read_events(self) -> List[Dict[str, Any]]:
        return read_collection(self.events_file, "events", list, "source health events")

    def _write_events(self, events: List[Dict[str, Any]]) -> None:
        payload = {"version": "1.0.0", "events": events[-500:]}  # retain latest 500 events
        write_json(self.events_file, payload)

    @with_json_locks(lambda self, *args, **kwargs: [self.events_file])
    def record_fetch_event(
        self,
        host_or_url: str,
        *,
        status_code: Optional[int] = None,
        error: Optional[str] = None,
        is_unreachable: bool = False,
        is_closed: bool = False,
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Record an outcome for a source request.

        Distinguishes unreachable (connection dropped / timeout / DNS failure / 5xx)
        from closed postings (404 / 410 / requisition inactive).
        """
        host = host_or_url
        if "://" in host_or_url:
            try:
                parsed = urllib.parse.urlsplit(host_or_url)
                host = parsed.netloc.lower().split(":")[0]
                if host.startswith("www."):
                    host = host[4:]
            except Exception:
                host = host_or_url

        # Auto-classify if not explicitly flagged
        if not is_unreachable and not is_closed:
            if status_code in (404, 410):
                is_closed = True
            elif status_code is not None and status_code >= 500:
                is_unreachable = True
            elif error:
                err_lower = error.lower()
                if any(x in err_lower for x in ("timeout", "connection refused", "dns", "unreachable", "timed out", "ssl")):
                    is_unreachable = True
                elif any(x in err_lower for x in ("404", "closed", "not found", "expired", "withdrawn")):
                    is_closed = True

        event = {
            "host": host,
            "status_code": status_code,
            "error": error,
            "is_unreachable": is_unreachable,
            "is_closed": is_closed,
            "details": details or {},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        events = self._read_events()
        events.append(event)
        self._write_events(events)
        return event

    def get_source_health_report(self) -> Dict[str, Any]:
        """Generate a complete health dashboard distinguishing unreachable from closed."""
        all_jobs: List[Dict[str, Any]] = []
        if self.job_repository:
            registry = self.job_repository.registry()
            records = registry.get("records", {})
            if isinstance(records, dict):
                all_jobs = list(records.values())

        # Also aggregate recorded events
        events = self._read_events()
        events_by_host: Dict[str, List[Dict[str, Any]]] = {}
        for ev in events:
            h = ev.get("host", "unknown")
            events_by_host.setdefault(h, []).append(ev)

        # Group jobs by host
        jobs_by_host: Dict[str, List[Dict[str, Any]]] = {}
        for job in all_jobs:
            h = extract_source_host(job)
            jobs_by_host.setdefault(h, []).append(job)

        all_hosts = set(jobs_by_host.keys()) | set(events_by_host.keys())
        sources_list: List[Dict[str, Any]] = []

        total_unique_roles = 0
        healthy_count = 0
        degraded_count = 0
        unreachable_count = 0
        manual_preview_totals = {"complete": 0, "partial": 0, "failed": 0}

        for host in sorted(all_hosts):
            jobs = jobs_by_host.get(host, [])
            host_events = events_by_host.get(host, [])
            preview_events = [
                event for event in host_events
                if isinstance(event.get("details"), dict)
                and event["details"].get("operation") == "manual_link_preview"
            ]
            preview_counts = {
                state: sum(1 for event in preview_events if event["details"].get("extraction_status") == state)
                for state in ("complete", "partial", "failed")
            }
            for state, count in preview_counts.items():
                manual_preview_totals[state] += count

            total_roles = len(jobs)
            # Deduplicate by job_id or normalized (title + company)
            unique_keys = set()
            for j in jobs:
                key = j.get("job_id") or f"{j.get('company')}::{j.get('title')}".lower()
                unique_keys.add(key)
            unique_yield = len(unique_keys)
            total_unique_roles += unique_yield

            # Classification
            open_roles = sum(1 for j in jobs if str(j.get("posting_status")).upper() == "OPEN")
            closed_roles_from_jobs = sum(
                1 for j in jobs if str(j.get("posting_status")).upper() in ("CLOSED", "EXPIRED")
            )
            closed_roles_from_events = sum(1 for e in host_events if e.get("is_closed"))
            closed_count = max(closed_roles_from_jobs, closed_roles_from_events)

            unreachable_events_count = sum(1 for e in host_events if e.get("is_unreachable"))

            stale_postings = sum(
                1 for j in jobs
                if str(j.get("posting_status")).upper() == "CHECK_FAILED"
                or (j.get("audit") and j["audit"].get("stale_days", 0) > 14)
            )

            verified_yield_count = sum(
                1 for j in jobs
                if j.get("application_eligible") is True
                and (j.get("sponsorship") or {}).get("status") in ("ROLE_CONFIRMED", "EMPLOYER_CAPABLE")
            )
            verified_yield_pct = round((verified_yield_count / total_roles * 100), 1) if total_roles > 0 else 0.0

            # Health status calculation:
            # Unreachable vs Closed: closed postings DO NOT make a host unreachable!
            total_checks = len(host_events) + total_roles
            failure_rate = (unreachable_events_count / max(1, total_checks))

            if unreachable_events_count > 0 and (failure_rate >= 0.40 or (open_roles == 0 and total_roles > 0 and unreachable_events_count > 2)):
                health_status = "UNREACHABLE"
                unreachable_count += 1
            elif failure_rate >= 0.15 or (stale_postings > 0 and stale_postings >= total_roles * 0.4):
                health_status = "DEGRADED"
                degraded_count += 1
            else:
                health_status = "HEALTHY"
                healthy_count += 1

            # Last checked timestamp
            last_checked = None
            if host_events:
                last_checked = host_events[-1].get("timestamp")
            elif jobs:
                for j in jobs:
                    chk = (j.get("audit") or {}).get("checked_at") or j.get("created_at")
                    if chk and (not last_checked or chk > last_checked):
                        last_checked = chk

            sources_list.append({
                "source_host": host,
                "display_name": HOST_DISPLAY_NAMES.get(host, host.capitalize()),
                "health_status": health_status,
                "total_roles": total_roles,
                "unique_yield": unique_yield,
                "open_roles": open_roles,
                "closed_roles": closed_count,
                "unreachable_count": unreachable_events_count,
                "manual_link_previews": preview_counts,
                "stale_count": stale_postings,
                "verified_yield_count": verified_yield_count,
                "verified_yield_pct": verified_yield_pct,
                "last_checked_at": last_checked,
            })

        return {
            "summary": {
                "total_sources": len(sources_list),
                "healthy_sources": healthy_count,
                "degraded_sources": degraded_count,
                "unreachable_sources": unreachable_count,
                "total_unique_roles": total_unique_roles,
                "manual_link_previews": manual_preview_totals,
            },
            "sources": sources_list,
        }

    @staticmethod
    def normalize_connector_lead(raw_lead: Dict[str, Any], source_host: str) -> Dict[str, Any]:
        """Normalize raw lead from a connector into canonical schema."""
        title = str(raw_lead.get("title") or raw_lead.get("text") or raw_lead.get("name") or "Untitled role").strip()
        company = str(raw_lead.get("company") or raw_lead.get("organization") or raw_lead.get("company_name") or "Unknown Employer").strip()
        url = str(raw_lead.get("url") or raw_lead.get("apply_url") or raw_lead.get("hostedUrl") or "").strip()

        # Generate deterministic job ID
        clean_company = re.sub(r"[^\w]", "", company).lower()
        clean_title = re.sub(r"[^\w]", "", title).lower()
        req_id = raw_lead.get("id") or raw_lead.get("requisition_id")
        if req_id:
            job_id = f"{clean_company}-{req_id}".lower()
        else:
            job_id = f"{clean_company}-{clean_title[:30]}".lower()

        return {
            "job_id": job_id,
            "title": title,
            "company": company,
            "url": url,
            "posting_status": "OPEN",
            "source": {
                "host": source_host,
                "name": HOST_DISPLAY_NAMES.get(source_host, source_host),
                "url": url,
            },
            "application_eligible": bool(raw_lead.get("application_eligible", False)),
            "sponsorship": raw_lead.get("sponsorship") or {"status": "UNKNOWN"},
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
