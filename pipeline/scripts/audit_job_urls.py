#!/usr/bin/env python3
"""Re-open exact requisitions and update their evidence without corrupting history.

`CHECK_FAILED` means the auditor could not establish current state. It is never
silently converted to `CLOSED`, and a network failure never changes a job's prior
decision evidence.
"""

from __future__ import annotations

from workspace_runtime import runtime_pipeline

import typer
try:
    from .cli_support import run_cli, cli_error, Seniority
except ImportError:
    from cli_support import run_cli, cli_error, Seniority

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from job_pipeline import (
    CLI_ANALYSIS_PROVIDERS,
    analysis_provider,
    assess_sponsorship,
    canonicalize_url,
    classify_job_family,
    classify_level,
    cli_posting_verdicts,
    evaluate_eligibility,
    evidence,
    fetch_json,
    fetch_url,
    flag_uk_sponsor_affiliate,
    with_implicit_sponsor,
    iso_now,
    jev_enabled,
    jev_verdicts,
    load_uk_sponsors,
    normalize_entity_name,
    read_json,
    score_record,
    strip_html,
    write_json,
)
from candidate_config import load_candidate_profile


ROOT = Path(__file__).resolve().parent.parent


ROOT = Path(__file__).resolve().parent.parent


class _TitleParser(HTMLParser):
    """Extract <title> text without regex."""

    def __init__(self) -> None:
        super().__init__()
        self._in_title = False
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.chunks.append(data)

    @property
    def title(self) -> str:
        return "".join(self.chunks).strip()


class _JobPageParser(HTMLParser):
    """Extract structured posting data and user-visible page content."""

    _IGNORED = {"script", "style", "nav", "header", "footer", "aside", "noscript", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.meta_title: str | None = None
        self.meta_description: str | None = None
        self.canonical_url: str | None = None
        self.jsonld: list[str] = []
        self.main_text: list[str] = []
        self.page_text: list[str] = []
        self._title_depth = 0
        self._ignored_depth = 0
        self._main_depth = 0
        self._article_depth = 0
        self._script_type = ""
        self._script_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        values = {key.lower(): value for key, value in attrs if value is not None}
        if tag == "title":
            self._title_depth += 1
        if tag == "main":
            self._main_depth += 1
        if tag == "article":
            self._article_depth += 1
        if tag in self._IGNORED and not (tag == "script" and values.get("type", "").lower() == "application/ld+json"):
            self._ignored_depth += 1
        if tag == "script" and values.get("type", "").lower() == "application/ld+json":
            self._script_type = "application/ld+json"
            self._script_depth += 1
        if tag == "meta":
            key = (values.get("property") or values.get("name") or "").lower()
            content = values.get("content")
            if content:
                if key in {"og:title", "twitter:title"}:
                    self.meta_title = content.strip()
                elif key in {"description", "og:description", "twitter:description"} and not self.meta_description:
                    self.meta_description = content.strip()
        if tag == "link" and "canonical" in (values.get("rel") or "").lower().split():
            self.canonical_url = values.get("href")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title" and self._title_depth:
            self._title_depth -= 1
        if tag == "main" and self._main_depth:
            self._main_depth -= 1
        if tag == "article" and self._article_depth:
            self._article_depth -= 1
        if tag in self._IGNORED and self._ignored_depth:
            self._ignored_depth -= 1
        if tag == "script" and self._script_depth:
            self._script_depth -= 1
            if not self._script_depth:
                self._script_type = ""

    def handle_data(self, data: str) -> None:
        value = data.strip()
        if not value:
            return
        if self._title_depth:
            self.title_parts.append(value)
        if self._script_depth and self._script_type == "application/ld+json":
            self.jsonld.append(data)
            return
        if not self._ignored_depth:
            self.page_text.append(value)
            if self._main_depth or self._article_depth:
                self.main_text.append(value)


def _job_postings_from_jsonld(value: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(value, list):
        for item in value:
            found.extend(_job_postings_from_jsonld(item))
    elif isinstance(value, dict):
        kind = value.get("@type")
        if "JobPosting" in (kind if isinstance(kind, list) else [kind]):
            found.append(value)
        for key in ("@graph", "mainEntity", "itemListElement"):
            if key in value:
                found.extend(_job_postings_from_jsonld(value[key]))
    return found


def _job_location_value(value: Any, job_location_type: Any = None) -> str | None:
    locations = value if isinstance(value, list) else [value]
    labels: list[str] = []
    for location in locations:
        if not isinstance(location, dict):
            continue
        address = location.get("address") if isinstance(location.get("address"), dict) else location
        parts = [address.get(key) for key in ("addressLocality", "addressRegion", "addressCountry") if address.get(key)]
        label = ", ".join(dict.fromkeys(str(part).strip() for part in parts if str(part).strip()))
        if label and label not in labels:
            labels.append(label)
    if "TELECOMMUTE" in str(job_location_type or "").upper():
        labels.append("Remote")
    return " · ".join(labels) or None


def _posting_page_verdicts(url: str, final_url: str, plain: str) -> tuple[str | None, str | None]:
    from job_pipeline import link_quality_jev, page_status_jev
    if analysis_provider() in CLI_ANALYSIS_PROVIDERS:
        verdicts = cli_posting_verdicts([{
            "apply_url": url, "final_url": final_url, "page_text": plain,
        }], profile=None, want=("link", "page_status"))[0]
        return verdicts.get("page_status"), verdicts.get("link")
    try:
        state = page_status_jev(plain, final_url)
    except Exception:
        state = None
    if state == "CLOSED":
        return state, None
    try:
        return state, link_quality_jev(url, final_url)
    except Exception:
        return state, None


def _parse_job_page(page: str) -> _JobPageParser:
    parser = _JobPageParser()
    try:
        parser.feed(page[:2_000_000])
        parser.close()
    except Exception:
        pass
    return parser


def _structured_job_metadata(
    parser: _JobPageParser, requisition_id: str | None, *, expected_id: str | None = None,
) -> dict[str, Any] | None:
    for block in parser.jsonld:
        try:
            postings = _job_postings_from_jsonld(json.loads(block))
        except (json.JSONDecodeError, TypeError):
            continue
        for posting in postings:
            identifier = posting.get("identifier")
            if isinstance(identifier, dict):
                identifier = identifier.get("value") or identifier.get("name")
            if expected_id and str(identifier or "").strip().casefold() != expected_id.casefold():
                continue
            organization = posting.get("hiringOrganization")
            company = str(organization.get("name") or "").strip() if isinstance(organization, dict) else ""
            return {
                "title": str(posting.get("title") or "").strip() or None,
                "description": strip_html(str(posting.get("description") or "")) or None,
                "company": company or None,
                "location": _job_location_value(posting.get("jobLocation"), posting.get("jobLocationType")),
                "requisition_id": str(identifier or requisition_id or "").strip() or None,
                "company_inferred": not company,
                "metadata_source": "jobposting_jsonld",
                "error": None,
            }
    return None


def _ashby_posting_page(url: str, board: str, job_id: str) -> str | None:
    if (urlsplit(url).hostname or "").lower().rstrip(".") != "jobs.ashbyhq.com":
        return None
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", board, re.I | re.ASCII):
        return None
    if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", job_id, re.I):
        return None
    return f"https://jobs.ashbyhq.com/{board}/{job_id}"


def _ashby_posting_metadata(posting_url: str, job_id: str) -> dict[str, Any] | None:
    body, final_url, error = fetch_url(posting_url, accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.8")
    if error or not body or (final_url or posting_url).rstrip("/") != posting_url:
        return None
    parser = _parse_job_page(body.decode("utf-8", errors="replace"))
    metadata = _structured_job_metadata(parser, job_id, expected_id=job_id)
    if metadata and metadata["title"] and metadata["description"]:
        return metadata
    return None


def general_job_metadata(url: str, requisition_id: str | None = None) -> dict[str, Any]:

    body, final_url, error = fetch_url(url, accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.8")
    result: dict[str, Any] = {
        "title": None, "description": None, "company": None, "location": None,
        "requisition_id": requisition_id, "final_url": final_url or url, "error": error,
        "company_inferred": True, "metadata_source": None,
    }
    if error:
        return result
    page = body.decode("utf-8", errors="replace")
    plain = strip_html(page)
    state, quality = _posting_page_verdicts(url, final_url or url, plain)
    if state == "CLOSED":
        result["error"] = "CLOSED_TEXT"
        return result
    if quality == "GENERIC_CAREER_PAGE":
        result["error"] = "GENERIC_REDIRECT"
        return result

    parser = _parse_job_page(page)
    structured = _structured_job_metadata(parser, requisition_id)
    if structured:
        result.update(structured)
    else:
        content = parser.main_text or parser.page_text
        result.update(
            title=parser.meta_title or " ".join(parser.title_parts) or None,
            description=parser.meta_description or strip_html(" ".join(content)) or None,
            final_url=final_url or url,
            canonical_url=parser.canonical_url,
            metadata_source="page_metadata_and_main" if parser.meta_description or parser.main_text else "page_metadata",
            error=None,
        )
    return result


def _path_segments(url: str) -> list[str]:
    return [seg for seg in urlsplit(url).path.split("/") if seg]


def greenhouse_details(url: str, requisition_id: str | None) -> tuple[str | None, str | None, str | None, str | None]:
    segs = _path_segments(url)
    board, job_id = "", ""
    for index, seg in enumerate(segs):
        if seg.lower() == "jobs" and index + 1 < len(segs):
            job_id = segs[index + 1]
            board = segs[0] if segs else ""
    if not board or not job_id or not job_id.isdigit():
        return None, None, None, "UNSUPPORTED_GREENHOUSE_URL"
    data, _, error = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}")
    if error:
        return None, None, None, error
    return data.get("title"), strip_html(data.get("content")), url, None


def lever_details(url: str, requisition_id: str | None) -> tuple[str | None, str | None, str | None, str | None]:
    segs = _path_segments(url)
    company = segs[0] if len(segs) > 0 else ""
    job_id = segs[1] if len(segs) > 1 else ""
    if not company or len(job_id) < 16 or any(char not in "0123456789abcdef-" for char in job_id.lower()):
        return None, None, None, "UNSUPPORTED_LEVER_URL"
    data, _, error = fetch_json(f"https://api.lever.co/v0/postings/{company}/{job_id}")
    if error:
        return None, None, None, error
    return data.get("text"), strip_html(data.get("descriptionPlain") or data.get("description") or ""), data.get("hostedUrl") or url, None


def smartrecruiters_details(url: str, requisition_id: str | None) -> tuple[str | None, str | None, str | None, str | None]:
    segs = _path_segments(url)
    if (
        len(segs) >= 5
        and segs[0].lower() == "oneclick-ui"
        and segs[1].lower() == "company"
        and segs[3].lower() == "publication"
    ):
        # One-click application links use
        # /oneclick-ui/company/{company}/publication/{posting-id}.
        company, job_id = segs[2], segs[4]
    elif len(segs) >= 2:
        # Standard hosted postings use /{company}/{posting-id}.
        company, job_id = segs[0], segs[1]
    else:
        return None, None, None, "UNSUPPORTED_SMARTRECRUITERS_URL"
    data, _, error = fetch_json(f"https://api.smartrecruiters.com/v1/companies/{company}/postings/{job_id}")
    if error:
        return None, None, None, error
    job_ad = data.get("jobAd")
    sections = job_ad.get("sections") if isinstance(job_ad, dict) else None
    if isinstance(sections, dict):
        description_parts = [
            str(section.get("text") or "")
            for section in sections.values()
            if isinstance(section, dict) and section.get("text")
        ]
    else:
        description_parts = [str(job_ad or "")]
    description_parts.extend(
        str(data.get(field) or "")
        for field in ("description", "qualifications", "additionalInformation")
    )
    description = " ".join(description_parts)
    return data.get("name"), strip_html(description), url, None


def ashby_details(url: str, requisition_id: str | None) -> tuple[str | None, str | None, str | None, str | None]:
    segs = _path_segments(url)
    board = segs[0] if len(segs) > 0 else ""
    job_id = segs[1] if len(segs) > 1 else ""
    if not board or len(job_id) < 16 or any(char not in "0123456789abcdef-" for char in job_id.lower()):
        return None, None, None, "UNSUPPORTED_ASHBY_URL"
    data, _, error = fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{board}")
    if error:
        is_posting = len(segs) == 2 or (len(segs) == 3 and segs[2].casefold() == "application")
        if error == "RESPONSE_TOO_LARGE" and is_posting:
            posting_url = _ashby_posting_page(url, board, job_id)
            if posting_url and (metadata := _ashby_posting_metadata(posting_url, job_id)):
                return metadata["title"], metadata["description"], url, None
        return None, None, None, error
    for job in data.get("jobs", []):
        if str(job.get("id")).lower() == job_id.lower():
            desc = strip_html(job.get("descriptionPlain") or job.get("descriptionHtml") or "")
            return job.get("title"), desc, url, None
    return None, None, url, "HTTP_404"


def general_details(
    url: str, requisition_id: str | None, *, page_observer: Callable[[str, str], None] | None = None,
) -> tuple[str | None, str | None, str | None, str | None]:
    body, final_url, error = fetch_url(url, accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.8")
    if error:
        return None, None, final_url, error
    page = body.decode("utf-8", errors="replace")
    plain = strip_html(page)
    if page_observer is None:
        state, shape = _posting_page_verdicts(url, final_url or url, plain)
        if state == "CLOSED":
            return None, None, final_url, "CLOSED_TEXT"
        if shape == "GENERIC_CAREER_PAGE":
            return None, None, final_url, "GENERIC_REDIRECT"
    parser = _TitleParser()
    try:
        parser.feed(page[:20000])
    except Exception:
        pass
    title = strip_html(parser.title) or None
    if title and title.lower().strip() in {"jobs", "careers", "job search"}:
        return None, None, final_url, "GENERIC_REDIRECT"
    if page_observer is not None:
        page_observer(final_url or url, plain)
    elif (analysis_provider() in CLI_ANALYSIS_PROVIDERS or jev_enabled()) and (
        state != "OPEN" or shape != "EXACT_REQUISITION"
    ):
        return None, None, final_url, "LINK_ANALYSIS_UNVERIFIED"
    return title, plain, final_url, None


def fetch_details(record: dict[str, Any], *, page_observer: Callable[[str, str], None] | None = None) -> tuple[str | None, str | None, str | None, str | None]:
    url = record["exact_apply_url"]
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    if host == "greenhouse.io" or host.endswith(".greenhouse.io"):
        return greenhouse_details(url, record.get("requisition_id"))
    if host == "lever.co" or host.endswith(".lever.co"):
        return lever_details(url, record.get("requisition_id"))
    if host == "smartrecruiters.com" or host.endswith(".smartrecruiters.com"):
        return smartrecruiters_details(url, record.get("requisition_id"))
    if host == "ashbyhq.com" or host.endswith(".ashbyhq.com"):
        return ashby_details(url, record.get("requisition_id"))
    if page_observer is None:
        return general_details(url, record.get("requisition_id"))
    return general_details(url, record.get("requisition_id"), page_observer=page_observer)


def fetch_job_metadata(record: dict[str, Any]) -> dict[str, Any]:
    """Read title, description, location, company and requisition from a public ATS API.

    Company names derived from a board slug are explicitly marked inferred. This
    richer preview contract is separate from ``fetch_details`` so audit callers
    retain their existing tuple API.
    """
    url = str(record.get("exact_apply_url") or "")
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    segments = _path_segments(url)
    result: dict[str, Any] = {
        "title": None, "description": None, "company": None, "location": None,
        "requisition_id": None, "final_url": url, "error": None,
        "company_inferred": True, "metadata_source": None,
    }

    def text(value: Any) -> str | None:
        if isinstance(value, dict):
            value = value.get("name") or value.get("label") or value.get("text") or value.get("city")
        value = str(value or "").strip()
        return value or None

    def location_text(value: Any) -> str | None:
        if isinstance(value, dict):
            parts = [value.get(key) for key in ("city", "region") if value.get(key)]
            country = value.get("country")
            if country:
                country_text = str(country).strip()
                parts.append(country_text.upper() if len(country_text) == 2 else country_text)
            if not parts and value.get("name"):
                parts = [value["name"]]
            if value.get("remote") and not any("remote" in str(part).lower() for part in parts):
                parts.append("Remote")
            value = ", ".join(str(part).strip() for part in parts if str(part).strip())
        value = str(value or "").strip()
        return value or None

    try:
        if host == "smartrecruiters.com" or host.endswith(".smartrecruiters.com"):
            if (len(segments) >= 5 and [part.lower() for part in segments[:2]] == ["oneclick-ui", "company"]
                    and segments[3].lower() == "publication"):
                company_slug, posting_id = segments[2], segments[4]
            elif len(segments) >= 2:
                company_slug, posting_id = segments[0], segments[1]
            else:
                result["error"] = "UNSUPPORTED_SMARTRECRUITERS_URL"
                return result
            data, _, error = fetch_json(f"https://api.smartrecruiters.com/v1/companies/{company_slug}/postings/{posting_id}")
            if error:
                result["error"] = error
                return result
            company = data.get("company") if isinstance(data.get("company"), dict) else {}
            location = data.get("location") or {}
            job_ad = data.get("jobAd") if isinstance(data.get("jobAd"), dict) else {}
            sections = job_ad.get("sections") if isinstance(job_ad.get("sections"), dict) else {}
            description_parts = [
                str(section.get("text") or "") for section in sections.values()
                if isinstance(section, dict) and section.get("text")
            ]
            description_parts.extend(str(data.get(key) or "") for key in ("description", "qualifications", "additionalInformation"))
            result.update(
                title=text(data.get("name")),
                description=strip_html(" ".join(description_parts)) or None,
                company=text(company.get("name")) or company_slug,
                company_inferred=not bool(text(company.get("name"))),
                location=location_text(location) or location_text(job_ad.get("location")),
                requisition_id=text(data.get("refNumber") or data.get("jobId") or data.get("id")),
                metadata_source="smartrecruiters_api",
            )
            return result

        if host == "greenhouse.io" or host.endswith(".greenhouse.io"):
            try:
                index = next(i for i, part in enumerate(segments) if part.lower() == "jobs")
                board, job_id = segments[0], segments[index + 1]
            except (StopIteration, IndexError):
                result["error"] = "UNSUPPORTED_GREENHOUSE_URL"
                return result
            data, _, error = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}")
            if error:
                result["error"] = error
                return result
            company_name = text(data.get("company_name") or data.get("companyName"))
            result.update(
                title=text(data.get("title")), description=strip_html(data.get("content") or "") or None,
                company=company_name or board.replace("-", " ").title(), company_inferred=company_name is None,
                location=location_text(data.get("location")), requisition_id=text(data.get("requisition_id") or data.get("id") or job_id),
                metadata_source="greenhouse_job_board_api",
            )
            return result

        if host == "lever.co" or host.endswith(".lever.co"):
            if len(segments) < 2:
                result["error"] = "UNSUPPORTED_LEVER_URL"
                return result
            board, job_id = segments[0], segments[1]
            data, _, error = fetch_json(f"https://api.lever.co/v0/postings/{board}/{job_id}")
            if error:
                result["error"] = error
                return result
            categories = data.get("categories") if isinstance(data.get("categories"), dict) else {}
            company_name = text(data.get("company") or data.get("companyName"))
            result.update(
                title=text(data.get("text")), description=strip_html(data.get("descriptionPlain") or data.get("description") or "") or None,
                company=company_name or board.replace("-", " ").title(), company_inferred=company_name is None,
                location=location_text(categories.get("location")), requisition_id=text(data.get("id") or job_id),
                final_url=data.get("hostedUrl") or url, metadata_source="lever_postings_api",
            )
            return result

        if host == "ashbyhq.com" or host.endswith(".ashbyhq.com"):
            if len(segments) < 2:
                result["error"] = "UNSUPPORTED_ASHBY_URL"
                return result
            board, job_id = segments[0], segments[1]
            posting_url = _ashby_posting_page(url, board, job_id)
            is_application = len(segments) == 3 and segments[2].casefold() == "application" and posting_url is not None
            inferred_company = board.replace("-", " ").title()
            if posting_url:
                result["company"] = inferred_company
            if is_application and (metadata := _ashby_posting_metadata(posting_url, job_id)):
                return {**result, **metadata, "company": metadata["company"] or inferred_company}
            data, _, error = fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{board}")
            if error:
                if error == "RESPONSE_TOO_LARGE" and posting_url and len(segments) == 2:
                    if metadata := _ashby_posting_metadata(posting_url, job_id):
                        return {**result, **metadata, "company": metadata["company"] or inferred_company}
                result["error"] = error
                return result
            job = next((item for item in data.get("jobs", []) if str(item.get("id", "")).lower() == job_id.lower()), None)
            if not job:
                result["error"] = "HTTP_404"
                return result
            company_name = text(job.get("organizationName") or job.get("companyName"))
            result.update(
                title=text(job.get("title")), description=strip_html(job.get("descriptionPlain") or job.get("descriptionHtml") or "") or None,
                company=company_name or inferred_company, company_inferred=company_name is None,
                location=location_text(job.get("location")), requisition_id=text(job.get("id") or job_id),
                final_url=url if is_application else job.get("jobUrl") or url, metadata_source="ashby_job_board_api",
            )
            return result

        return general_job_metadata(url, record.get("requisition_id"))
    except Exception as exc:
        result["error"] = f"METADATA_PARSE_ERROR:{type(exc).__name__}"
        return result


def append_unique_evidence(previous: list[dict[str, Any]], current: list[dict[str, Any]]) -> list[dict[str, Any]]:
    values: dict[str, dict[str, Any]] = {}
    for item in [*previous, *current]:
        key = "|".join(str(item.get(name, "")) for name in ("source_type", "source_url", "evidence_type", "excerpt", "summary"))
        values[key] = item
    return list(values.values())


def audit_record(
    record: dict[str, Any], profile: dict[str, Any], policy: dict[str, Any], visa_rules: dict[str, Any],
    sponsor_names: set[str], sponsor_source: str | None, *, fetched_metadata: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    checked_at = iso_now()
    if fetched_metadata is None:
        title, description, final_url, error = fetch_details(record)
    else:
        title = fetched_metadata.get("title")
        description = fetched_metadata.get("description")
        final_url = fetched_metadata.get("final_url")
        error = fetched_metadata.get("error")
    provider = analysis_provider()
    effective_title = title or record["title"]
    effective_description = description or ""
    verdicts: dict[str, Any] = {}
    if not error and provider != "off":
        if not effective_description.strip():
            error = "POSTING_TEXT_UNAVAILABLE"
        else:
            fields = ("seniority", "blocks", "family", "visa_signal", "offshore_signal", "relocation_signal", "fit")
            if provider in CLI_ANALYSIS_PROVIDERS:
                verdicts = cli_posting_verdicts([{
                    "title": effective_title, "description": effective_description,
                    "company": record.get("company"), "location": record.get("location"),
                    "country_code": record["country_code"], "apply_url": record["exact_apply_url"],
                }], profile=profile, want=fields)[0]
            else:
                try:
                    verdicts = jev_verdicts(effective_title, effective_description, profile=profile, want=fields)
                except Exception:
                    pass
            barriers = verdicts.get("blocks")
            if not set(fields).issubset(verdicts) or not isinstance(barriers, dict) or not all(
                isinstance(barriers.get(key), bool) for key in ("visa", "work", "clearance", "location")
            ):
                error = "POSTING_ANALYSIS_UNVERIFIED"

    updated = dict(record)
    updated["audit"] = {
        "checked_at": checked_at, "source": "audit_job_urls.py",
        "final_url": canonicalize_url(final_url or record["exact_apply_url"]),
    }
    history = list(record.get("decision_history", []))
    if error:
        status = "CLOSED" if error in {"HTTP_404", "HTTP_410", "CLOSED_TEXT", "GENERIC_REDIRECT"} else "CHECK_FAILED"
        updated["audit"].update({"result": status, "detail": error})
        if status == "CLOSED":
            updated["posting_status"] = status
            updated["hard_disqualifiers"] = sorted(set([*record.get("hard_disqualifiers", []), f"AUDIT_{error}"]))
            updated["application_eligible"] = False
        # Preserve prior score/evidence when the network or parser fails.
        history.append({"at": checked_at, "application_eligible": updated.get("application_eligible", False), "posting_status": status, "sponsorship_status": updated.get("sponsorship", {}).get("status", "UNKNOWN"), "fit_score": updated.get("fit", {}).get("score", 0), "reasons": [error], "source": "audit_job_urls.py"})
        updated["decision_history"] = history
        return with_implicit_sponsor(updated), status

    if provider == "off":
        updated["audit"].update({"result": "REACHABLE", "detail": "Link reachable. AI analysis is off."})
        return updated, "REACHABLE"

    eligibility = evaluate_eligibility(
        effective_title, effective_description, record["country_code"], visa_rules, True,
        profile=profile, precomputed_verdicts=verdicts,
    )
    legal_name = record.get("legal_employer_name")
    sponsorship = assess_sponsorship(
        effective_description, record["country_code"] == "UK" and normalize_entity_name(legal_name) in sponsor_names,
        record["exact_apply_url"], checked_at, legal_name, sponsor_source if record["country_code"] == "UK" else None,
        title=effective_title, precomputed_verdicts=verdicts,
    )
    restricted = any(eligibility[name] == "FAIL" for name in ("visa_sponsorship", "work_authorization", "clearance_or_nationality", "candidate_location"))
    updated.update({
        "title": effective_title,
        "job_family": classify_job_family(effective_title, effective_description, precomputed_verdicts=verdicts),
        "level": classify_level(effective_title, effective_description, precomputed_verdicts=verdicts),
        "description_text": effective_description,
        "last_checked_at": checked_at,
        "posting_status": "RESTRICTED" if restricted else "OPEN",
        "eligibility": eligibility,
        "sponsorship": sponsorship,
        "hard_disqualifiers": sorted(set(eligibility["reasons"])),
    })
    flag_uk_sponsor_affiliate(updated, lambda name: normalize_entity_name(name) in sponsor_names, sponsor_source)
    sponsorship["evidence"] = append_unique_evidence(record.get("sponsorship", {}).get("evidence", []), sponsorship["evidence"])
    updated = with_implicit_sponsor(updated)
    updated["audit"].update({"result": updated["posting_status"], "detail": "Exact requisition re-opened and parsed."})
    updated["fit"] = score_record(updated, profile, policy, precomputed_verdicts=verdicts)
    from workspace_runtime import authorization_context
    authorized, needs_sponsor = authorization_context(profile, record["country_code"])
    sponsorship_needed = needs_sponsor is True or authorized is not True
    updated["candidate_requirements"] = {"work_authorized": authorized, "requires_sponsorship": needs_sponsor}
    allowed = set(policy["application_thresholds"]["allowed_sponsorship_statuses"])
    updated["application_eligible"] = bool(
        updated["posting_status"] == "OPEN" and eligibility["overall"] == "PASS"
        and (not sponsorship_needed or sponsorship["status"] in allowed) and not updated["hard_disqualifiers"]
        and updated["fit"]["score"] >= policy["application_thresholds"]["minimum_fit_score"]
    )
    history.append({"at": checked_at, "application_eligible": updated["application_eligible"], "posting_status": updated["posting_status"], "sponsorship_status": sponsorship["status"], "fit_score": updated["fit"]["score"], "reasons": updated["hard_disqualifiers"] + sponsorship["unresolved_questions"], "source": "audit_job_urls.py"})
    updated["decision_history"] = history
    return updated, updated["posting_status"]


def _command(
    job_file: str | None = typer.Option(None, '--job-file', help='Path to a canonical job JSON file. Defaults to latest UK file.', show_default=False),
    apply: bool = typer.Option(False, '--apply', '--fix', help='Persist audit results after review.', show_default=False),
    include_held: bool = typer.Option(False, '--include-held', help='Audit held records in addition to records currently eligible.', show_default=False),
) -> int:
    candidates = sorted((runtime_pipeline() / "jobs").glob("uk_jobs_*.json"), reverse=True)
    job_file = Path(job_file) if job_file else (candidates[0] if candidates else None)
    if not job_file or not job_file.exists():
        cli_error("No UK job file found; provide --job-file.")
    records = read_json(job_file)
    if not isinstance(records, list):
        cli_error("Job file must contain a JSON array.")
    profile = load_candidate_profile(runtime_pipeline() / "config")
    policy = read_json(runtime_pipeline() / "config" / "search_policy.json")
    visa_rules = read_json(runtime_pipeline() / "config" / "visa_rules.json")
    sponsors, sponsor_source = load_uk_sponsors(runtime_pipeline() / "jobs" / "evidence")
    output = []
    results: dict[str, int] = {}
    for record in records:
        if not include_held and not record.get("application_eligible"):
            output.append(record)
            continue
        updated, result = audit_record(record, profile, policy, visa_rules, sponsors, sponsor_source)
        output.append(updated)
        results[result] = results.get(result, 0) + 1
        print(f"[{result}] {updated['job_id']} {updated['company']} — {updated['title']}")
    if apply:
        write_json(job_file, output)
        print(f"Updated {job_file}")
    else:
        print("Dry audit only. Re-run with --apply to persist the results.")
    print(" | ".join(f"{name}:{count}" for name, count in sorted(results.items())) or "No records selected.")
    return 0 if not any(name in results for name in ("CLOSED", "RESTRICTED", "CHECK_FAILED")) else 1


def main():
    return run_cli(_command, 'Audit exact requisitions without treating network failures as closures.')


if __name__ == "__main__":
    sys.exit(main())
