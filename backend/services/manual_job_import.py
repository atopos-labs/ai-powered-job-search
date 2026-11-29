"""Validate and persist manually sourced job CSVs as unverified leads."""

from __future__ import annotations

import csv
import datetime as dt
import io
import logging
import math
import re
import threading
import time
from types import SimpleNamespace
import urllib.parse
from pathlib import Path
from typing import Any, Optional

from backend.repositories.job_repository import JobRepository, RepositoryStateError
from backend.schemas import ManualJobImportRequest

from pipeline.schemas.markets import MARKETS
from pipeline.scripts.safe_job_fetch import UnsafeJobURL, _validate_url_syntax


class ManualJobImportError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class ManualJobImportService:
    """Own CSV validation, deduplication, and canonical lead persistence."""

    COUNTRIES = frozenset(MARKETS)
    REQUIRED_COLUMNS = {"company", "title", "apply_url", "description"}
    OPTIONAL_COLUMNS = {
        "location", "legal_employer_name", "requisition_id", "posted_at",
        "seniority",
        "salary_min", "salary_max", "salary_currency", "salary_interval",
        "work_mode", "source_name", "source_url", "notes",
        "sponsorship_notes", "sponsorship_source_url",
    }
    SENIORITY_ALIASES = {
        "sde 1": "SDE_I", "sde i": "SDE_I", "sde_i": "SDE_I",
        "sde 2": "SDE_II", "sde ii": "SDE_II", "sde_ii": "SDE_II",
        "senior": "SENIOR", "senior engineer": "SENIOR",
        "staff": "STAFF", "lead": "LEAD", "lead/staff": "STAFF",
        "staff/lead": "STAFF", "principal": "PRINCIPAL", "unknown": "UNKNOWN",
    }

    def __init__(self, repository: JobRepository, pipeline_api: Any, fetch_job_details: Any, fetch_job_metadata: Any = None) -> None:
        self.repository = repository
        self.pipeline_api = pipeline_api
        self.fetch_job_details = fetch_job_details
        self.fetch_job_metadata = fetch_job_metadata
        self._write_lock = threading.Lock()
        self._preview_lock = threading.Lock()
        self._preview_cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
        self.preview_cache_ttl_seconds = 3600

    def preview(self, req: ManualJobImportRequest) -> dict[str, Any]:
        country_code = req.country_code.strip().upper()
        try:
            existing_keys = self._existing_keys(country_code)
        except ManualJobImportError:
            raise
        except RepositoryStateError as exc:
            raise ManualJobImportError(
                503,
                f"The local {exc.label} file is invalid or unreadable. Restore a known-good backup or repair it before importing.",
            ) from exc
        except Exception as exc:
            logging.exception("Could not read existing jobs before manual import preview")
            raise ManualJobImportError(503, "Existing job data could not be read safely.") from exc

        parsed = self._parse(req, existing_keys)
        return {
            "country_code": parsed["country_code"],
            "filename": parsed["filename"],
            "row_count": parsed["row_count"],
            "ready_count": len(parsed["rows"]),
            "duplicate_count": parsed["duplicate_count"],
            "errors": parsed["errors"],
            "unknown_columns": parsed["unknown_columns"],
            "preview": [
                {"company": row["company"], "title": row["title"], "location": row.get("location"), "apply_url": row["apply_url"]}
                for row in parsed["rows"][:8]
            ],
        }

    def import_jobs(self, req: ManualJobImportRequest) -> dict[str, Any]:
        with self._write_lock:
            try:
                country_code = req.country_code.strip().upper()
                registry_path = self.repository.registry_path
                result: dict[str, Any] = {}

                def mutate(state: dict[Path, Any]) -> dict[Path, Any]:
                    nonlocal result
                    parsed = self._parse(req, self._existing_keys(country_code))
                    if not parsed["rows"]:
                        raise ManualJobImportError(400, "There are no new valid rows to import.")
                    date_str = self.pipeline_api.date_today()
                    batch_path, batch_key = self._next_batch_path(country_code.lower(), date_str)
                    records = [self._make_record(row, country_code, parsed["filename"]) for row in parsed["rows"]]
                    registry = state[registry_path]
                    if not isinstance(registry, dict) or not isinstance(registry.get("records"), dict):
                        raise RepositoryStateError("job registry")
                    for record in records:
                        self.pipeline_api.merge_into_registry(registry, record)
                    result.update(parsed=parsed, records=records, batch_key=batch_key)
                    return {registry_path: registry, batch_path: records}

                self.pipeline_api.transact_json_files(
                    self.repository.pipeline_root, [registry_path],
                    {registry_path: {"version": "2.0.0", "updated_at": None, "records": {}}},
                    mutate,
                )
                parsed = result["parsed"]
                records = result["records"]
                batch_key = result["batch_key"]
            except ManualJobImportError:
                raise
            except RepositoryStateError as exc:
                raise ManualJobImportError(
                    503,
                    f"The local {exc.label} file is invalid or unreadable. Restore a known-good backup or repair it before importing.",
                ) from exc
            except Exception as exc:
                logging.exception("Manual job import failed")
                raise ManualJobImportError(503, "The import could not be saved safely. Pending local changes will be recovered on restart or retry.") from exc

        return {
            "country_code": country_code,
            "date": batch_key,
            "imported_count": len(records),
            "duplicate_count": parsed["duplicate_count"],
            "error_count": len(parsed["errors"]),
            "errors": parsed["errors"],
            "unknown_columns": parsed["unknown_columns"],
        }

    def preview_link(self, country_code: str, apply_url: str) -> dict[str, Any]:
        country_code = country_code.strip().upper()
        if country_code not in self.COUNTRIES:
            raise ManualJobImportError(400, "Choose one supported country or Global Remote.")
        try:
            self._validate_url(apply_url, "apply_url")
        except (ValueError, UnsafeJobURL) as exc:
            raise ManualJobImportError(400, str(exc)) from exc
        cache_key = (country_code, apply_url.strip())
        now_monotonic = time.monotonic()
        with self._preview_lock:
            cached = self._preview_cache.get(cache_key)
            if cached and now_monotonic - cached[0] <= self.preview_cache_ttl_seconds:
                preview = dict(cached[1])
                age_seconds = max(0, int(now_monotonic - cached[0]))
                preview["cached"] = True
                preview["cache_age_seconds"] = age_seconds
                preview["cache_age_label"] = f"Cached {age_seconds // 60} min ago" if age_seconds >= 60 else f"Cached {age_seconds} sec ago"
                return preview
            if cached:
                self._preview_cache.pop(cache_key, None)
        try:
            job_input = {
                "exact_apply_url": apply_url, "country_code": country_code,
                "requisition_id": None,
            }
            if self.fetch_job_metadata:
                metadata = self.fetch_job_metadata(job_input)
                title = metadata.get("title")
                description = metadata.get("description")
                final_url = metadata.get("final_url")
                error = metadata.get("error")
                company_value = metadata.get("company")
                location = metadata.get("location")
                requisition_id = metadata.get("requisition_id")
                company_inferred = bool(metadata.get("company_inferred", not company_value))
                metadata_source = metadata.get("metadata_source")
            else:
                title, description, final_url, error = self.fetch_job_details(job_input)
                company_value = location = requisition_id = metadata_source = None
                company_inferred = True
        except Exception as exc:
            logging.exception("Could not read the supplied job link")
            raise ManualJobImportError(502, "The job page could not be read. Enter the job details manually.") from exc
        host = urllib.parse.urlsplit(apply_url).hostname or ""
        company = company_value or host.removeprefix("www.").split(".")[0].replace("-", " ").title()
        path_segments = [
            urllib.parse.unquote(segment)
            for segment in urllib.parse.urlsplit(apply_url).path.strip("/").split("/")
            if segment
        ]
        if not company_value and "smartrecruiters.com" in host.lower() and path_segments:
            if (
                len(path_segments) >= 5
                and path_segments[0].lower() == "oneclick-ui"
                and path_segments[1].lower() == "company"
            ):
                company = path_segments[2]
            else:
                company = path_segments[0]
        path_title = (path_segments[-1] if path_segments else "").replace("-", " ").replace("_", " ").strip()
        if host.lower().rstrip(".") == "jobs.ashbyhq.com" and len(path_segments) >= 2:
            path_title = ""
        extracted_fields = []
        if company_value and not company_inferred:
            extracted_fields.append("company")
        if title:
            extracted_fields.append("title")
        if description:
            extracted_fields.append("description")
        if location:
            extracted_fields.append("location")
        if requisition_id:
            extracted_fields.append("requisition_id")
        extraction_status = (
            "complete" if title and description
            else "partial" if extracted_fields
            else "failed"
        )
        company_provenance = "company was inferred from the URL" if company_inferred else "company was read from the ATS posting"
        location_provenance = f" Location: {location}." if location else " Location is unknown."
        review_fallback = (
            "The displayed title is inferred from the URL; enter and verify the role details manually."
            if path_title else "Enter and verify the role details manually."
        )
        extraction_message = (
            f"Title and description were read from the posting; {company_provenance}.{location_provenance}"
            if extraction_status == "complete"
            else f"Read {', '.join(extracted_fields)} from the posting; review missing fields manually. {company_provenance}.{location_provenance}"
            if extraction_status == "partial"
            else f"No job title or description was extracted. {review_fallback}"
        )
        if error and extraction_status == "failed":
            error_text = str(error)
            if any(marker in error_text.upper() for marker in ("CAPTCHA", "LOGIN_REQUIRED", "AUTH_REQUIRED", "SIGN_IN")):
                extraction_message = "This posting requires a sign-in or CAPTCHA check. Open it in your browser and enter the details manually; automated reading will not bypass the check."
            elif error_text == "RESPONSE_TOO_LARGE":
                extraction_message = f"The job source returned too much data to read. {review_fallback}"
            else:
                extraction_message = f"The posting reader could not retrieve job details ({error_text}). {review_fallback}"
        preview = {
            "original_apply_url": apply_url,
            "apply_url": final_url or apply_url,
            "final_url": final_url or apply_url,
            "company": company,
            "title": title or path_title,
            "description": description or "",
            "location": location or "",
            "requisition_id": requisition_id,
            "company_inferred": company_inferred,
            "metadata_source": metadata_source,
            "field_sources": {
                "company": "url_inferred" if company_inferred else "ats",
                "location": "ats" if location else "unknown",
                "requisition_id": "ats" if requisition_id else "unknown",
            },
            "extraction_error": error,
            "extracted": bool(extracted_fields),
            "extracted_fields": extracted_fields,
            "extraction_status": extraction_status,
            "extraction_message": extraction_message,
            "company_inferred": company_inferred,
            "cached": False,
            "cache_age_seconds": 0,
            "cache_age_label": "Just read",
        }
        with self._preview_lock:
            # Keep the local cache bounded; stale entries are safe to discard.
            if len(self._preview_cache) >= 100:
                oldest = min(self._preview_cache, key=lambda key: self._preview_cache[key][0])
                self._preview_cache.pop(oldest, None)
            self._preview_cache[cache_key] = (time.monotonic(), dict(preview))
        return preview

    def preview_captured_text(self, country_code: str, pasted_text: str, apply_url: str | None = None) -> dict[str, Any]:
        """Extract only labeled/plain fields; never interpret pasted content as instructions."""
        country = country_code.strip().upper()
        if country not in self.COUNTRIES:
            raise ManualJobImportError(400, "Choose one supported country or Global Remote.")
        if apply_url:
            try:
                self._validate_url(apply_url, "apply_url")
            except (ValueError, UnsafeJobURL) as exc:
                raise ManualJobImportError(400, str(exc)) from exc
        text = pasted_text.strip()
        if len(text) < 20:
            raise ManualJobImportError(400, "Paste at least 20 characters of job-posting text.")
        labels = {
            "title": re.compile(r"^(?:job\s+)?(?:title|role|position)\s*:\s*(.+)$", re.I),
            "company": re.compile(r"^(?:company|employer|organization)\s*:\s*(.+)$", re.I),
            "location": re.compile(r"^(?:location|work\s+location)\s*:\s*(.+)$", re.I),
            "description": re.compile(r"^(?:job\s+)?description\s*:\s*(.*)$", re.I),
            "requisition_id": re.compile(r"^(?:requisition|job)\s*(?:id|number)\s*:\s*(.+)$", re.I),
        }
        values: dict[str, str] = {}
        description_started = False
        description_lines: list[str] = []
        content_lines = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                if description_started:
                    description_lines.append("")
                continue
            matched = False
            for name, pattern in labels.items():
                match = pattern.match(stripped)
                if match:
                    matched = True
                    if name == "description":
                        description_started = True
                        if match.group(1).strip():
                            description_lines.append(match.group(1).strip())
                    else:
                        values.setdefault(name, match.group(1).strip())
                    break
            if not matched:
                content_lines.append(stripped)
                if description_started:
                    description_lines.append(stripped)
        provenance: dict[str, dict[str, str]] = {}
        for name in ("company", "title", "location", "requisition_id"):
            if values.get(name):
                provenance[name] = {"source": "labeled_pasted_text", "confidence": "high"}
        if not values.get("title") and content_lines:
            first = content_lines[0]
            at_match = re.match(r"^(.{3,120}?)\s+at\s+(.{2,120})$", first, re.I)
            if at_match:
                values["title"], values["company"] = at_match.group(1).strip(), at_match.group(2).strip()
                provenance["title"] = provenance["company"] = {"source": "first_line_pattern", "confidence": "medium"}
            elif len(first) <= 120:
                values["title"] = first
                provenance["title"] = {"source": "first_nonempty_line", "confidence": "low"}
        description = "\n".join(description_lines).strip() if description_started else "\n".join(content_lines[1:] if values.get("title") and content_lines and content_lines[0] == values["title"] else content_lines).strip()
        if description:
            provenance["description"] = {"source": "pasted_text", "confidence": "medium" if description_started else "low"}
        values.setdefault("description", description)
        values.setdefault("company", "")
        values.setdefault("title", "")
        values.setdefault("location", "")
        values.setdefault("requisition_id", "")
        candidates = []
        try:
            records = self.repository.latest_records("ALL")
        except Exception as exc:
            raise ManualJobImportError(503, "Could not safely check for duplicate roles in the local registry.") from exc
        company_key = self.pipeline_api.normalize_entity_name(values["company"])
        title_key = " ".join(values["title"].casefold().split())
        incoming_ats = self.pipeline_api.ats_url_identity(apply_url) if apply_url else None
        for record in records:
            if not isinstance(record, dict) or str(record.get("country_code") or "").upper() != country:
                continue
            record_url = str(record.get("exact_apply_url") or "")
            same_url = bool(apply_url and record_url and (
                incoming_ats and self.pipeline_api.ats_url_identity(record_url) == incoming_ats
                or self.pipeline_api.canonical_key(country, None, None, apply_url) == self.pipeline_api.canonical_key(country, None, None, record_url)
            ))
            same_title_company = bool(company_key and title_key and self.pipeline_api.normalize_entity_name(str(record.get("company") or "")) == company_key and " ".join(str(record.get("title") or "").casefold().split()) == title_key)
            if same_url or same_title_company:
                candidates.append({"job_id": record.get("job_id"), "company": record.get("company"), "title": record.get("title"), "canonical_match": same_url})
        return {
            "country_code": country, "apply_url": apply_url or "", "company": values["company"],
            "title": values["title"], "description": values["description"],
            "location": values["location"], "requisition_id": values["requisition_id"] or None,
            "provenance": provenance, "possible_duplicates": candidates[:5],
            "input_retained": False,
            "message": "Review the extracted fields. Pasted content is treated only as data; no instructions inside it are executed.",
        }

    def import_captured_text(self, req: Any) -> dict[str, Any]:
        country = req.country_code.strip().upper()
        if country not in self.COUNTRIES:
            raise ManualJobImportError(400, "Choose one supported country or Global Remote.")
        row = {
            "company": req.company.strip(), "title": req.title.strip(),
            "description": req.description.strip(), "location": (req.location or "").strip(),
            "requisition_id": (req.requisition_id or "").strip(), "source_name": "Pasted job text",
            "apply_url": (req.apply_url or "").strip(),
        }
        if not all(row[name] for name in ("company", "title", "description")):
            raise ManualJobImportError(400, "Review and complete company, title, and job description before saving.")
        if req.apply_url:
            linked_request = SimpleNamespace(
                country_code=country, apply_url=row["apply_url"], original_apply_url=row["apply_url"],
                company=row["company"], title=row["title"], description=row["description"],
                location=row["location"], requisition_id=row["requisition_id"], metadata_source=None,
                capture_method="pasted_text", already_applied=False, applied_at=None,
            )
            return self.import_link(linked_request)
        company_key = self.pipeline_api.normalize_entity_name(row["company"])
        title_key = " ".join(row["title"].casefold().split())
        requisition_key = " ".join(row["requisition_id"].casefold().split())
        capture_key = "|".join((country, "CAPTURE", company_key, title_key, requisition_key))
        registry_path = self.repository.registry_path
        checkpoints_path = self.repository.checkpoints_path
        result: dict[str, Any] = {}
        with self._write_lock:
            try:
                def mutate(state: dict[Path, Any]) -> dict[Path, Any]:
                    registry, checkpoints = state[registry_path], state[checkpoints_path]
                    if not isinstance(registry, dict) or not isinstance(registry.get("records"), dict):
                        raise RepositoryStateError("job registry")
                    if not isinstance(checkpoints, dict) or not isinstance(checkpoints.get("applications", {}), dict):
                        raise RepositoryStateError("application history")
                    existing = next((record for record in registry["records"].values()
                        if isinstance(record, dict)
                        and str(record.get("country_code") or "").upper() == country
                        and (
                            record.get("canonical_key") == capture_key
                            or (
                                self.pipeline_api.normalize_entity_name(str(record.get("company") or "")) == company_key
                                and " ".join(str(record.get("title") or "").casefold().split()) == title_key
                                and (
                                    not requisition_key
                                    or not " ".join(str(record.get("requisition_id") or "").casefold().split())
                                    or " ".join(str(record.get("requisition_id") or "").casefold().split()) == requisition_key
                                )
                            )
                        )), None)
                    if existing:
                        application = (checkpoints.get("applications") or {}).get(existing.get("job_id"), {})
                        if not isinstance(application, dict):
                            application = {}
                        existing_status = application.get("status") or existing.get("application_status") or "NOT_APPLIED"
                        result.update(
                            duplicate=True,
                            record=existing,
                            application_status=str(existing_status).lower(),
                        )
                        return {}
                    batch_path, batch_key = self._next_batch_path(country.lower(), self.pipeline_api.date_today())
                    record = self._make_record(row, country, "pasted-text-capture")
                    now = self.pipeline_api.iso_now()
                    record["canonical_key"] = capture_key
                    record["job_id"] = self.pipeline_api.make_job_id(country, capture_key)
                    record["exact_apply_url"] = ""
                    record["saved_at"] = now
                    record["source"].update({"manual_capture": True, "capture_method": "pasted_text", "name": "Pasted job text"})
                    record["audit"].update({"source": "pasted_text_capture", "final_url": None, "detail": "Captured from text; no exact posting URL was supplied."})
                    record["opportunity_type"] = "LEAD_ONLY"
                    self.pipeline_api.merge_into_registry(registry, record)
                    self._record_link_application(record, False, checkpoints)
                    result.update(record=record, batch_key=batch_key)
                    return {registry_path: registry, checkpoints_path: checkpoints, batch_path: [record]}
                self.pipeline_api.transact_json_files(
                    self.repository.pipeline_root, [registry_path, checkpoints_path],
                    {registry_path: {"version": "2.0.0", "updated_at": None, "records": {}}, checkpoints_path: {"version": "2.0.0", "updated_at": self.pipeline_api.iso_now(), "applications": {}}}, mutate,
                )
            except (ManualJobImportError, RepositoryStateError):
                raise
            except Exception as exc:
                logging.exception("Could not save captured job text")
                raise ManualJobImportError(503, "The captured role could not be saved safely.") from exc
        record = result["record"]
        return {"duplicate": bool(result.get("duplicate")), "job_id": record.get("job_id"), "country_code": country,
                "application_status": result.get("application_status", "shortlisted"), "date": result.get("batch_key")}

    def preview_links(self, country_code: str, urls: list[str]) -> dict[str, Any]:
        """Read a bounded URL list independently so every row gets an outcome."""
        if len(urls) > 20:
            raise ManualJobImportError(400, "Preview at most 20 links at a time.")
        results = []
        for url in urls:
            try:
                results.append({"url": url, "ok": True, "preview": self.preview_link(country_code, url)})
            except ManualJobImportError as exc:
                results.append({"url": url, "ok": False, "error": exc.detail})
            except Exception:
                logging.exception("Bulk job-link preview failed")
                results.append({"url": url, "ok": False, "error": "Could not read this link. Enter its details manually."})
        return {
            "country_code": country_code.strip().upper(),
            "requested_count": len(urls),
            "previewed_count": sum(1 for item in results if item["ok"]),
            "request_error_count": sum(1 for item in results if not item["ok"]),
            "complete_count": sum(1 for item in results if item.get("preview", {}).get("extraction_status") == "complete"),
            "partial_count": sum(1 for item in results if item.get("preview", {}).get("extraction_status") == "partial"),
            "needs_manual_count": sum(1 for item in results if item.get("preview", {}).get("extraction_status") == "failed" or not item["ok"]),
            "results": results,
        }

    def import_link(self, req: Any) -> dict[str, Any]:
        country_code = req.country_code.strip().upper()
        if country_code not in self.COUNTRIES:
            raise ManualJobImportError(400, "Choose one supported country or Global Remote.")
        try:
            self._validate_url(req.apply_url, "apply_url")
            if req.original_apply_url:
                self._validate_url(req.original_apply_url, "original_apply_url")
        except (ValueError, UnsafeJobURL) as exc:
            raise ManualJobImportError(400, str(exc)) from exc
        row = {
            "company": req.company.strip(), "title": req.title.strip(),
            "apply_url": req.apply_url.strip(), "description": req.description.strip(),
            "original_apply_url": (req.original_apply_url or req.apply_url).strip(),
            "location": (req.location or "").strip(), "source_name": "Manual link import",
            "requisition_id": (getattr(req, "requisition_id", None) or "").strip(),
            "metadata_source": getattr(req, "metadata_source", None),
        }
        if not all(row[name] for name in ("company", "title", "description")):
            raise ManualJobImportError(400, "Company, title, and description are required. Review the extracted fields.")
        if req.applied_at is not None and not req.already_applied:
            raise ManualJobImportError(400, "Set the submitted flag before providing an applied date.")
        if req.applied_at is not None and req.applied_at > dt.datetime.now(dt.timezone.utc):
            raise ManualJobImportError(400, "The applied date cannot be in the future.")

        with self._write_lock:
            try:
                key = self.pipeline_api.canonical_key(country_code, row["company"], None, row["apply_url"])
                url_key = self.pipeline_api.canonical_key(country_code, None, None, row["apply_url"])
                registry_path = self.repository.registry_path
                checkpoints_path = self.repository.checkpoints_path
                result: dict[str, Any] = {}

                def mutate(state: dict[Path, Any]) -> dict[Path, Any]:
                    nonlocal result
                    registry = state[registry_path]
                    checkpoints = state[checkpoints_path]
                    if not isinstance(registry, dict) or not isinstance(registry.get("records"), dict):
                        raise RepositoryStateError("job registry")
                    if not isinstance(checkpoints, dict) or not isinstance(checkpoints.get("applications", {}), dict):
                        raise RepositoryStateError("application history")
                    existing_record = self._find_duplicate_record(
                        registry["records"], country_code, row["apply_url"], row["company"], row["requisition_id"],
                    )
                    if existing_record:
                        application = (checkpoints.get("applications") or {}).get(existing_record.get("job_id"), {})
                        result.update(
                            duplicate=True,
                            record=existing_record,
                            existing_country_code=existing_record.get("country_code") or country_code,
                            application_status=str(application.get("status") or existing_record.get("application_status") or "NEW").lower(),
                            refresh_proposal={
                                "company": row["company"], "title": row["title"], "description": row["description"],
                                "location": row["location"], "original_apply_url": row["original_apply_url"],
                                "metadata_source": row.get("metadata_source"),
                                "final_url": row["apply_url"],
                            },
                        )
                        return {}
                    existing = self._existing_keys(country_code)
                    if key in existing or url_key in existing:
                        raise ManualJobImportError(409, "A matching link exists in an older batch but its canonical record could not be opened safely.")
                    date_str = self.pipeline_api.date_today()
                    batch_path, batch_key = self._next_batch_path(country_code.lower(), date_str)
                    record = self._make_record(row, country_code, "manual-link")
                    capture_method = getattr(req, "capture_method", None)
                    if capture_method:
                        record.setdefault("source", {}).update({
                            "manual_capture": True,
                            "capture_method": capture_method,
                            "name": "Pasted job text",
                        })
                    now = self.pipeline_api.iso_now()
                    record["saved_at"] = now
                    applied_at = req.applied_at.astimezone(dt.timezone.utc).isoformat() if req.applied_at else (now if req.already_applied else None)
                    if applied_at:
                        record["applied_at"] = applied_at
                    self.pipeline_api.merge_into_registry(registry, record)
                    self._record_link_application(record, req.already_applied, checkpoints, applied_at=applied_at)
                    result.update(record=record, batch_key=batch_key)
                    return {registry_path: registry, checkpoints_path: checkpoints, batch_path: [record]}

                self.pipeline_api.transact_json_files(
                    self.repository.pipeline_root,
                    [registry_path, checkpoints_path],
                    {
                        registry_path: {"version": "2.0.0", "updated_at": None, "records": {}},
                        checkpoints_path: {"version": "2.0.0", "updated_at": self.pipeline_api.iso_now(), "applications": {}},
                    },
                    mutate,
                )
                if result.get("duplicate"):
                    duplicate_record = result["record"]
                    return {
                        "duplicate": True,
                        "job_id": duplicate_record.get("job_id"),
                        "country_code": result["existing_country_code"],
                        "application_status": result["application_status"],
                        "refresh_proposal": result["refresh_proposal"],
                    }
                record = result["record"]
                batch_key = result["batch_key"]
            except ManualJobImportError:
                raise
            except RepositoryStateError as exc:
                raise ManualJobImportError(
                    503,
                    f"The local {exc.label} file is invalid or unreadable. Restore a known-good backup or repair it before importing.",
                ) from exc
            except Exception as exc:
                logging.exception("Manual job link import failed")
                raise ManualJobImportError(503, "The job could not be saved safely. Pending local changes will be recovered on restart or retry.") from exc
        return {"duplicate": False, "job_id": record["job_id"], "country_code": country_code, "date": batch_key,
                "application_status": "applied" if req.already_applied else "shortlisted"}

    def _find_duplicate_record(
        self, records: dict[str, Any], country_code: str, url: str,
        company: str | None, requisition_id: str | None,
    ) -> dict[str, Any] | None:
        incoming_key = self.pipeline_api.canonical_key(country_code, company, requisition_id, url)
        incoming_url_key = self.pipeline_api.canonical_key(country_code, None, None, url)
        incoming_ats_identity = self.pipeline_api.ats_url_identity(url)
        for record in records.values():
            if not isinstance(record, dict):
                continue
            existing_url = str(record.get("exact_apply_url") or "")
            existing_country = str(record.get("country_code") or "").upper()
            if incoming_ats_identity and existing_url and self.pipeline_api.ats_url_identity(existing_url) == incoming_ats_identity:
                return record
            if existing_country != country_code.upper():
                continue
            existing_keys = {
                record.get("canonical_key"),
                self.pipeline_api.canonical_key(existing_country, record.get("company"), record.get("requisition_id"), existing_url) if existing_url else None,
                self.pipeline_api.canonical_key(existing_country, None, None, existing_url) if existing_url else None,
            }
            if incoming_key in existing_keys or incoming_url_key in existing_keys:
                return record
        return None

    def refresh_existing_metadata(self, job_id: str, req: Any) -> dict[str, Any]:
        registry_path = self.repository.registry_path
        result: dict[str, Any] = {}
        proposal = {
            "company": req.company.strip(), "title": req.title.strip(),
            "description": req.description.strip(), "location": (req.location or "").strip(),
            "original_apply_url": req.original_apply_url, "final_url": req.final_url,
            "metadata_source": req.metadata_source,
        }
        if req.original_apply_url:
            try:
                self._validate_url(req.original_apply_url, "original_apply_url")
            except (ValueError, UnsafeJobURL) as exc:
                raise ManualJobImportError(400, str(exc)) from exc
        with self._write_lock:
            def mutate(state: dict[Path, Any]) -> dict[Path, Any]:
                registry = state[registry_path]
                if not isinstance(registry, dict) or not isinstance(registry.get("records"), dict):
                    raise RepositoryStateError("job registry")
                entry = next((item for item in registry["records"].values()
                              if isinstance(item, dict) and str(item.get("job_id")) == job_id), None)
                if not entry:
                    raise ManualJobImportError(404, "The existing role could not be found.")
                previous = {key: entry.get(key) for key in ("company", "title", "location")}
                description_changed = entry.get("description_text") != proposal["description"]
                updated = {"company": proposal["company"], "title": proposal["title"],
                           "location": proposal["location"] or None, "description_text": proposal["description"]}
                entry.update(updated)
                source = entry.setdefault("source", {})
                if not isinstance(source, dict):
                    source = entry["source"] = {}
                refreshes = source.setdefault("metadata_refreshes", [])
                if not isinstance(refreshes, list):
                    refreshes = source["metadata_refreshes"] = []
                refreshes.append({
                    "at": self.pipeline_api.iso_now(),
                    "source": proposal["metadata_source"] or "manual_link_preview",
                    "original_url": proposal["original_apply_url"],
                    "final_url": proposal["final_url"],
                    "previous": previous,
                    "description_changed": description_changed,
                    "updated_fields": [key for key in ("company", "title", "location") if previous.get(key) != updated[key]]
                    + (["description"] if description_changed else []),
                })
                source["metadata_refreshes"] = refreshes[-20:]
                registry["updated_at"] = self.pipeline_api.iso_now()
                result["job"] = entry
                return {registry_path: registry}

            try:
                self.pipeline_api.transact_json_files(
                    self.repository.pipeline_root, [registry_path],
                    {registry_path: {"version": "2.0.0", "updated_at": None, "records": {}}}, mutate,
                )
            except ManualJobImportError:
                raise
            except RepositoryStateError as exc:
                raise ManualJobImportError(503, f"The local {exc.label} file is invalid or unreadable.") from exc
            except Exception as exc:
                logging.exception("Could not refresh metadata for existing job %s", job_id)
                raise ManualJobImportError(503, "The role details could not be refreshed safely.") from exc
        return {"job_id": job_id, "country_code": result["job"].get("country_code"), "job": result["job"]}

    def _record_link_application(
        self, record: dict[str, Any], already_applied: bool, checkpoints: dict[str, Any],
        *, applied_at: str | None = None,
    ) -> None:
        applications = checkpoints.setdefault("applications", {})
        now = self.pipeline_api.iso_now()
        job_id = record["job_id"]
        status = "SUBMITTED" if already_applied else "SHORTLISTED"
        applications[job_id] = {
            "job_id": job_id, "company": record["company"], "title": record["title"],
            "country_code": record["country_code"], "apply_url": record["exact_apply_url"],
            "status": status, "updated_at": now,
            "saved_at": record.get("saved_at"),
            "applied_at": applied_at,
            "stage_changed_at": now,
            "next_action": "Track employer response and update the application stage when it changes." if already_applied else "Review the job and decide whether to apply.",
            "next_action_due_at": (dt.date.today() + dt.timedelta(days=7)).isoformat() if already_applied else None,
            "notes": [], "status_history": [{"event_id": self.pipeline_api.uuid.uuid4().hex, "status": status, "at": now,
                "note": "User confirmed submission in link import." if already_applied else "Job added from a supplied link.",
                "source": "manual_link_import"}],
        }
        checkpoints["updated_at"] = now
        checkpoints["version"] = "2.1.0"
        from backend.services.application_status import compute_funnel_metrics
        checkpoints["funnel_metrics"] = compute_funnel_metrics(applications)

    def _existing_keys(self, country_code: str) -> set[str]:
        if country_code.upper() not in self.COUNTRIES:
            raise ManualJobImportError(400, "Choose one supported country or Global Remote.")
        keys: set[str] = set()
        registry = self.repository.registry()
        for record in (registry.get("records") or {}).values():
            if isinstance(record, dict) and record.get("canonical_key"):
                keys.add(str(record["canonical_key"]))
            if isinstance(record, dict) and record.get("exact_apply_url"):
                keys.add(self.pipeline_api.canonical_key(
                    str(record.get("country_code") or country_code), None, None, str(record["exact_apply_url"]),
                ))

        for path in self.repository.jobs_dir.glob(f"{country_code.lower()}_jobs_*.json"):
            try:
                records = self.pipeline_api.read_json(path)
            except Exception:
                continue
            if not isinstance(records, list):
                continue
            keys.update(
                str(record["canonical_key"])
                for record in records
                if isinstance(record, dict) and record.get("canonical_key")
            )
            keys.update(
                self.pipeline_api.canonical_key(country_code, None, None, str(record["exact_apply_url"]))
                for record in records
                if isinstance(record, dict) and record.get("exact_apply_url")
            )
        return keys

    def _parse(self, req: ManualJobImportRequest, existing_keys: set[str]) -> dict[str, Any]:
        country_code = req.country_code.strip().upper()
        if country_code not in self.COUNTRIES:
            raise ManualJobImportError(400, "Choose one supported country or Global Remote.")
        if "\x00" in req.csv_text:
            raise ManualJobImportError(400, "The CSV contains invalid null characters.")

        csv_content = req.csv_text.lstrip("\ufeff")
        try:
            dialect = csv.Sniffer().sniff(csv_content.splitlines()[0], delimiters=",;")
        except (csv.Error, IndexError):
            dialect = csv.excel
        reader = csv.DictReader(io.StringIO(csv_content, newline=""), dialect=dialect)
        if not reader.fieldnames:
            raise ManualJobImportError(400, "The CSV needs a header row.")
        headers = [str(name or "").strip().lower().replace(" ", "_").replace("-", "_") for name in reader.fieldnames]
        if len(set(headers)) != len(headers):
            raise ManualJobImportError(400, "The CSV has duplicate column names after normalization.")
        missing = sorted(self.REQUIRED_COLUMNS - set(headers))
        if missing:
            raise ManualJobImportError(400, f"Missing required columns: {', '.join(missing)}.")

        unknown_columns = sorted(set(headers) - self.REQUIRED_COLUMNS - self.OPTIONAL_COLUMNS)
        rows: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        duplicate_count = 0
        seen_keys = set(existing_keys)
        row_count = 0
        try:
            for line, raw_row in enumerate(reader, start=2):
                if raw_row is None or not any(str(value or "").strip() for value in raw_row.values()):
                    continue
                row_count += 1
                if row_count > 1000:
                    raise ManualJobImportError(400, "A single CSV can contain at most 1,000 job rows.")
                if None in raw_row:
                    errors.append({"line": line, "message": "Too many values for the header columns."})
                    continue
                row = {headers[index]: str(value or "").strip() for index, value in enumerate(raw_row.values())}
                try:
                    for field_name, limit in (("company", 200), ("title", 300), ("apply_url", 2048), ("description", 20000)):
                        if not row.get(field_name):
                            raise ValueError(f"{field_name} is required")
                        if len(row[field_name]) > limit:
                            raise ValueError(f"{field_name} exceeds {limit} characters")
                    self._validate_url(row["apply_url"], "apply_url")
                    for field_name, limit in (
                        ("location", 300), ("legal_employer_name", 200), ("requisition_id", 100),
                        ("seniority", 50), ("work_mode", 100), ("source_name", 200), ("source_url", 2048),
                        ("notes", 2000), ("sponsorship_notes", 2000), ("sponsorship_source_url", 2048),
                    ):
                        if len(row.get(field_name, "")) > limit:
                            raise ValueError(f"{field_name} exceeds {limit} characters")
                    for field_name in ("source_url", "sponsorship_source_url"):
                        if row.get(field_name):
                            self._validate_url(row[field_name], field_name)
                    if row.get("posted_at"):
                        dt.date.fromisoformat(row["posted_at"])
                    seniority = re.sub(r"\s+", " ", row.get("seniority", "").casefold())
                    seniority = re.sub(r"\s*/\s*", "/", seniority)
                    if seniority and seniority not in self.SENIORITY_ALIASES:
                        raise ValueError("seniority must be SDE 1, SDE 2, Senior Engineer, Lead / Staff, Principal, or Unknown")
                    salary_values = self._parse_salary(row)
                    row["salary_values"] = salary_values

                    key = self.pipeline_api.canonical_key(
                        country_code,
                        row.get("legal_employer_name") or row["company"],
                        row.get("requisition_id") or None,
                        row["apply_url"],
                    )
                    url_key = self.pipeline_api.canonical_key(country_code, None, None, row["apply_url"])
                    if key in seen_keys or url_key in seen_keys:
                        duplicate_count += 1
                        continue
                    seen_keys.update((key, url_key))
                    rows.append(row)
                except (ValueError, OverflowError) as exc:
                    errors.append({"line": line, "message": str(exc) or "Invalid value."})
        except csv.Error as exc:
            raise ManualJobImportError(400, f"Could not parse CSV: {exc}") from None

        return {
            "country_code": country_code,
            "filename": Path(req.filename).name,
            "rows": rows,
            "errors": errors,
            "duplicate_count": duplicate_count,
            "unknown_columns": unknown_columns,
            "row_count": row_count,
        }

    @staticmethod
    def _validate_url(value: str, label: str) -> str:
        if any(char.isspace() for char in value):
            raise ValueError(f"{label} must be a complete http:// or https:// URL")
        try:
            _validate_url_syntax(value)
        except UnsafeJobURL as exc:
            raise ValueError(f"{label} is not a supported public job URL: {exc}") from exc
        return value

    @staticmethod
    def _parse_salary(row: dict[str, str]) -> dict[str, Optional[float]]:
        values: dict[str, Optional[float]] = {}
        for name in ("salary_min", "salary_max"):
            raw = re.sub(r"[\s,£€$₹]", "", row.get(name, ""))
            amount = float(raw) if raw else None
            if amount is not None and (not math.isfinite(amount) or amount < 0):
                raise ValueError(f"{name} must be a non-negative number")
            values[name] = amount
        if any(value is not None for value in values.values()):
            if not re.fullmatch(r"[A-Za-z]{3}", row.get("salary_currency", "")):
                raise ValueError("salary_currency must be a 3-letter code when salary is provided")
            if row.get("salary_interval", "").upper() not in {"ANNUAL", "MONTHLY", "HOURLY"}:
                raise ValueError("salary_interval must be ANNUAL, MONTHLY, or HOURLY when salary is provided")
            if values["salary_min"] is not None and values["salary_max"] is not None and values["salary_min"] > values["salary_max"]:
                raise ValueError("salary_min cannot exceed salary_max")
        return values

    def _next_batch_path(self, country_slug: str, date_str: str) -> tuple[Path, str]:
        next_sequence = 1
        for path in self.repository.jobs_dir.glob(f"{country_slug}_jobs_{date_str}_manual*.json"):
            match = re.search(r"_manual(\d+)", path.stem)
            if match:
                next_sequence = max(next_sequence, int(match.group(1)) + 1)
        batch_key = f"{date_str}_manual{next_sequence}"
        return self.repository.jobs_dir / f"{country_slug}_jobs_{batch_key}.json", batch_key

    def _make_record(self, row: dict[str, Any], country_code: str, filename: str) -> dict[str, Any]:
        now = self.pipeline_api.iso_now()
        key = self.pipeline_api.canonical_key(
            country_code,
            row.get("legal_employer_name") or row["company"],
            row.get("requisition_id") or None,
            row["apply_url"],
        )
        salary_values = row.get("salary_values") or {}
        salary = None
        if any(value is not None for value in salary_values.values()):
            salary = {
                "type": "stated_base_range", "currency": row["salary_currency"].upper(),
                "minimum": salary_values.get("salary_min"), "maximum": salary_values.get("salary_max"),
                "interval": row["salary_interval"].upper(),
            }
        source = {
            "name": row.get("source_name") or "Manual CSV import",
            "checked_at": now,
            "manual_import": True,
            "import_file": filename,
        }
        if row.get("original_apply_url"):
            source["original_url"] = row["original_apply_url"]
        normalized_seniority = re.sub(r"\s+", " ", row.get("seniority", "").strip().casefold())
        normalized_seniority = re.sub(r"\s*/\s*", "/", normalized_seniority)
        level = self.SENIORITY_ALIASES.get(normalized_seniority, "UNKNOWN")
        for field_name, target_name in (
            ("source_url", "url"), ("notes", "import_notes"),
            ("sponsorship_notes", "unverified_sponsorship_notes"),
            ("sponsorship_source_url", "unverified_sponsorship_source_url"),
        ):
            if row.get(field_name):
                source[target_name] = row[field_name]

        return {
            "schema_version": "2.0.0",
            "job_id": self.pipeline_api.make_job_id(country_code, key),
            "canonical_key": key,
            "canonical_employer_key": self.pipeline_api.normalize_entity_name(row.get("legal_employer_name") or row["company"]),
            "company": row["company"],
            "legal_employer_name": row.get("legal_employer_name") or None,
            "requisition_id": row.get("requisition_id") or None,
            "title": row["title"],
            "job_family": "UNKNOWN",
            "country_code": country_code,
            "location": row.get("location") or None,
            "track": "GLOBAL_REMOTE" if country_code == "REMOTE" else "RELOCATION",
            "level": level,
            "channel": "Manual import",
            "exact_apply_url": row["apply_url"],
            "link_quality": "UNKNOWN",
            "posting_status": "UNVERIFIED",
            "posted_at": row.get("posted_at") or None,
            "last_checked_at": now,
            "audit": {
                "checked_at": now, "result": "UNVERIFIED", "source": "manual_csv_import",
                "final_url": row["apply_url"],
                "detail": "Uploaded manually; posting and eligibility not yet verified.",
            },
            "eligibility": {
                "overall": "FAIL", "role_family": "FAIL", "seniority": "FAIL", "live_requisition": "FAIL",
                "visa_sponsorship": "FAIL", "work_authorization": "FAIL", "clearance_or_nationality": "FAIL",
                "candidate_location": "FAIL", "reasons": ["MANUAL_IMPORT_UNVERIFIED"], "evidence": [],
                "unresolved_questions": ["Verify the live requisition, role fit, and sponsorship before applying."],
            },
            "sponsorship": {
                "status": "UNKNOWN", "visa_sponsorship": {"status": "UNKNOWN"},
                "offshore_hiring": {"status": "UNKNOWN"}, "relocation_assistance": {"status": "UNKNOWN"},
                "employer_capability": {"status": "UNKNOWN", "legal_employer_verified": False},
                "evidence": [], "unresolved_questions": ["Sponsorship has not been independently verified."],
            },
            "hard_disqualifiers": ["MANUAL_IMPORT_UNVERIFIED"],
            "fit": {"score": 0, "components": {}, "matched_claim_ids": [], "matched_terms": []},
            "application_eligible": False,
            "description_text": row["description"],
            "work_mode": row.get("work_mode") or "Unspecified",
            "salary": salary,
            "opportunity_type": "LEAD_ONLY",
            "source": source,
            "decision_history": [{
                "at": now, "application_eligible": False, "posting_status": "UNVERIFIED",
                "sponsorship_status": "UNKNOWN", "fit_score": 0,
                "reasons": ["MANUAL_IMPORT_UNVERIFIED"], "source": "manual_csv_import",
            }],
        }
