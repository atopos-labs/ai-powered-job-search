"""Validated HTTP request DTOs for the Mission Control API."""

from datetime import date, datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from backend.services.application_status import (
    is_supported_application_status_input,
    normalize_application_status_input,
)
from backend.services.settings import PostingAnalysisEngine
from pipeline.schemas.markets import MARKETS


class RunSkillRequest(BaseModel):
    skill: str = Field("discover_uk_jobs", description="Skill/script name: 'discover_uk_jobs' or 'audit_job_urls'")
    country: Literal[tuple(MARKETS)] = Field("UK", description="Target market code")
    engine: Literal["gemini", "codex", "opencode", "direct"] = Field("gemini", description="Engine for additional browser discovery. Every discovery run collects direct employer listings.")
    use_jev_browser: bool = Field(True, description="Enable additional browser discovery for the selected engine")
    analysis_engine: PostingAnalysisEngine = Field("jev", description="AI provider for collected postings, or off")
    max_per_source: int = Field(50, ge=1, le=100, description="Max requisitions per automated source")
    guidance_prompt: Optional[str] = Field(None, max_length=4000, description="Natural language search guidance and criteria")
    level: Optional[str] = Field("SENIOR", description="YOE band: SDE_I (<2), SDE_II (2-<5), SENIOR (5-<8), STAFF (8-<12), PRINCIPAL (12+), or ALL")
    dry_run: bool = Field(False, description="Run in dry-run mode without writing files")
    audit_rejections: bool = Field(False, description="Write per-role Stage 1 decisions and drop reasons to a JSONL file")

    @field_validator("country", "engine", "analysis_engine", mode="before")
    @classmethod
    def normalize_discovery_choice(cls, value, info):
        if isinstance(value, str):
            return value.upper() if info.field_name == "country" else value.lower()
        return value


class ManualJobImportRequest(BaseModel):
    country_code: str = Field(..., min_length=2, max_length=6)
    filename: str = Field("jobs.csv", min_length=1, max_length=255)
    csv_text: str = Field(..., min_length=1, max_length=2_500_000)


class ManualJobLinkPreviewRequest(BaseModel):
    country_code: str = Field(..., min_length=2, max_length=6)
    apply_url: str = Field(..., min_length=8, max_length=2048)


class ManualJobLinkBulkPreviewRequest(BaseModel):
    country_code: str = Field(..., min_length=2, max_length=6)
    urls: list[str] = Field(..., min_length=1, max_length=20)

    @field_validator("urls")
    @classmethod
    def validate_urls(cls, values: list[str]) -> list[str]:
        normalized = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        if not normalized:
            raise ValueError("Add at least one job URL.")
        if any(len(value) > 2048 for value in normalized):
            raise ValueError("Each job URL must be 2048 characters or fewer.")
        return normalized


class ManualJobLinkImportRequest(BaseModel):
    country_code: str = Field(..., min_length=2, max_length=6)
    apply_url: str = Field(..., min_length=8, max_length=2048)
    original_apply_url: Optional[str] = Field(None, max_length=2048)
    company: str = Field(..., min_length=1, max_length=200)
    title: str = Field(..., min_length=1, max_length=300)
    description: str = Field(..., min_length=1, max_length=20000)
    location: Optional[str] = Field(None, max_length=300)
    requisition_id: Optional[str] = Field(None, max_length=100)
    metadata_source: Optional[str] = Field(None, max_length=80)
    capture_method: Optional[str] = Field(None, max_length=40)
    already_applied: bool = False
    applied_at: Optional[datetime] = None

    @field_validator("applied_at")
    @classmethod
    def validate_applied_at_timezone(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is not None and value.tzinfo is None:
            raise ValueError("applied_at must include a timezone")
        return value


class ManualJobMetadataRefreshRequest(BaseModel):
    company: str = Field(..., min_length=1, max_length=200)
    title: str = Field(..., min_length=1, max_length=300)
    description: str = Field(..., min_length=1, max_length=20000)
    location: Optional[str] = Field(None, max_length=300)
    original_apply_url: Optional[str] = Field(None, max_length=2048)
    final_url: Optional[str] = Field(None, max_length=2048)
    metadata_source: Optional[str] = Field(None, max_length=80)


class ImportedRoleVerificationSaveRequest(BaseModel):
    preview_token: str = Field(..., min_length=32, max_length=64)


class UpdateStatusRequest(BaseModel):
    application_status: str = Field(..., description="Supported stages: New, Saved, Drafting, Applied, Interviewing, Offer, Rejected, Withdrawn, or Archived. Legacy aliases are normalized.")
    notes: Optional[str] = Field(None, max_length=4000, description="Optional notes regarding this status transition")
    confirmed_submission: bool = Field(False, description="Explicit confirmation that the employer form was submitted")
    applied_at: Optional[datetime] = Field(None, description="Actual submission time for backdated application tracking; must include a timezone")

    @field_validator("application_status")
    @classmethod
    def validate_application_status(cls, value: str) -> str:
        normalized = normalize_application_status_input(value)
        if not is_supported_application_status_input(normalized):
            raise ValueError("Choose a supported application stage.")
        return normalized

    @field_validator("applied_at")
    @classmethod
    def validate_applied_at_timezone(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is not None and value.tzinfo is None:
            raise ValueError("applied_at must include a timezone")
        return value


class UpdateRoleDispositionRequest(BaseModel):
    role_disposition: Literal["ACTIVE", "EXPIRED", "INVALID"]


class BulkUpdateStatusRequest(BaseModel):
    job_ids: list[str] = Field(..., min_length=1, max_length=100)
    application_status: str
    notes: Optional[str] = Field(None, max_length=1000)
    country: Optional[str] = Field("UK", max_length=10)
    expected_current_status: Optional[str] = Field(None, max_length=50)

    @field_validator("application_status")
    @classmethod
    def validate_application_status(cls, value: str) -> str:
        normalized = normalize_application_status_input(value)
        if not is_supported_application_status_input(normalized):
            raise ValueError("Choose a supported application stage.")
        if normalized == "SUBMITTED":
            raise ValueError("Bulk submission is prohibited; submit applications individually with explicit confirmation.")
        return normalized


class InterviewEvent(BaseModel):
    id: Optional[str] = None
    round: str = Field(..., min_length=1, max_length=100)
    scheduled_at: Optional[str] = Field(None, max_length=50)
    interviewer: Optional[str] = Field(None, max_length=200)
    location_or_link: Optional[str] = Field(None, max_length=500)
    notes: Optional[str] = Field(None, max_length=2000)
    completed: bool = False
    feedback: Optional[str] = Field(None, max_length=2000)


class ContactEntry(BaseModel):
    id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=100)
    role: Optional[str] = Field(None, max_length=100)
    email: Optional[str] = Field(None, max_length=200)
    phone: Optional[str] = Field(None, max_length=50)
    linkedin: Optional[str] = Field(None, max_length=500)
    notes: Optional[str] = Field(None, max_length=1000)


class UpdateApplicationTrackingRequest(BaseModel):
    next_action: Optional[str] = Field(None, max_length=500)
    next_action_due_at: Optional[date] = None
    contact_route: Optional[str] = Field(None, max_length=300)
    resume_variant: Optional[str] = Field(None, max_length=300)
    note: Optional[str] = Field(None, max_length=4000)
    snooze_days: Optional[int] = Field(None, ge=1, le=90)
    contacts: Optional[list[ContactEntry]] = None
    interviews: Optional[list[InterviewEvent]] = None
    applied_at: Optional[datetime] = None

    @field_validator("applied_at")
    @classmethod
    def validate_applied_at_timezone(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is not None and value.tzinfo is None:
            raise ValueError("applied_at must include a timezone")
        return value


class CorrectApplicationEventRequest(BaseModel):
    event_id: str = Field(..., min_length=1, max_length=128)
    corrected_status: str = Field(..., description="Supported canonical stage replacing the mistaken event")
    reason: str = Field(..., min_length=3, max_length=1000)

    @field_validator("corrected_status")
    @classmethod
    def validate_corrected_status(cls, value: str) -> str:
        normalized = normalize_application_status_input(value)
        if not is_supported_application_status_input(normalized):
            raise ValueError("Choose a supported application stage.")
        return normalized


class RecordRecruiterResponseRequest(BaseModel):
    confirmed_response: bool = Field(..., description="Explicitly confirm a recruiter/employer response was received")
    occurred_at: Optional[datetime] = None
    note: Optional[str] = Field(None, max_length=1000)

    @field_validator("occurred_at")
    @classmethod
    def validate_response_timestamp_timezone(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is not None and value.tzinfo is None:
            raise ValueError("occurred_at must include a timezone")
        return value


class CorrectRecruiterResponseRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


class GenerateOutreachRequest(BaseModel):
    job_id: str = Field(..., description="Job ID to generate outreach for")
    country: Optional[str] = Field(None, description="Country code (optional, inferred from job_id if omitted)")
    recipient_role: str = Field("Hiring Manager", description="Target recipient: 'Hiring Manager', 'Technical Recruiter', or 'Engineer'")
    channel: str = Field("LinkedIn", description="Outreach channel: 'LinkedIn' or 'Email'")


class SaveOutreachDraftRequest(BaseModel):
    recipient_role: str = Field("Hiring Manager", min_length=1, max_length=100)
    channel: str = Field("LinkedIn", min_length=1, max_length=50)
    message: str = Field(..., min_length=1, max_length=4000)
    matched_claim_id: Optional[str] = None


class ApplicationAutofillV2Request(BaseModel):
    job_id: str = Field(..., min_length=1, max_length=160)
    country: Optional[str] = Field(None, min_length=2, max_length=6)
    engine: Literal["gemini", "codex", "opencode"] | None = None
    attach_resume_confirmed: bool = False
    posting_reviewed: bool = False


class ApplicationAutofillV2Response(BaseModel):
    job_id: str
    company: str
    title: str
    apply_url: str
    model: str
    terminal_pid: int
    preparation_session_id: Optional[str] = None
    tracker_updated: bool = False
    warnings: list[str] = Field(default_factory=list)


class ChromeExtensionPreviewRequest(BaseModel):
    country_code: str = Field(..., min_length=2, max_length=6)
    url: str = Field(..., min_length=8, max_length=2048)
    page_title: Optional[str] = Field(None, max_length=300)
    captured_text: Optional[str] = Field(None, min_length=20, max_length=20_000)


class ChromeExtensionPairRequest(BaseModel):
    code: str = Field(..., min_length=8, max_length=8)


class ChromeExtensionConnectionDecision(BaseModel):
    allow: bool = Field(..., strict=True)


class ChromeExtensionAppliedRequest(ChromeExtensionPreviewRequest):
    confirmed_submission: bool = False
    reviewed_apply_url: Optional[str] = Field(None, min_length=8, max_length=2048)
    company: Optional[str] = Field(None, max_length=200)
    title: Optional[str] = Field(None, max_length=300)
    description: Optional[str] = Field(None, max_length=20_000)
    location: Optional[str] = Field(None, max_length=300)
    requisition_id: Optional[str] = Field(None, max_length=100)


class ChromeExtensionPreparationRequest(BaseModel):
    client_request_id: str = Field(..., min_length=36, max_length=36)
    country_code: str = Field(..., min_length=2, max_length=6)
    url: str = Field(..., min_length=8, max_length=2048)
    reviewed_apply_url: str = Field(..., min_length=8, max_length=2048)
    company: str = Field(..., min_length=1, max_length=200)
    title: str = Field(..., min_length=1, max_length=300)
    description: str = Field(..., min_length=1, max_length=20_000)
    location: Optional[str] = Field(None, max_length=300)
    requisition_id: Optional[str] = Field(None, max_length=100)
    engine: Optional[Literal["gemini", "codex", "opencode"]] = None
    browser_mode: Literal["managed", "current_tab"] = "managed"
    chrome_profile_key: Optional[str] = Field(
        None,
        min_length=36,
        max_length=36,
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    )
    chrome_tab_id: Optional[int] = Field(None, ge=0, le=2_147_483_647)
    chrome_window_id: Optional[int] = Field(None, ge=0, le=2_147_483_647)
    chrome_profile_dir_name: Optional[str] = Field(
        None,
        max_length=100,
        pattern=r"^[A-Za-z0-9 _.-]+$",
    )
    page_title: Optional[str] = Field(None, max_length=300)
    attach_resume_confirmed: bool = False
    resume_confirmation_ref: Optional[str] = Field(None, max_length=64)
    metadata_reviewed: bool = False


class AutofillLaunchResolutionRequest(BaseModel):
    confirm_no_running_process: bool = False


class SavedSearchPresetRequest(BaseModel):
    id: Optional[str] = None
    label: str = Field(..., min_length=1, max_length=100)
    filters: Optional[dict[str, Any]] = None
    guidance: Optional[str] = Field(None, max_length=4000)
    preferred_stack: Optional[list[str]] = None
    preferred_engagement: Optional[str] = None


class UpdateSavedSearchPresetRequest(BaseModel):
    label: Optional[str] = Field(None, min_length=1, max_length=100)
    filters: Optional[dict[str, Any]] = None
    guidance: Optional[str] = Field(None, max_length=4000)


class RecordSourceHealthEventRequest(BaseModel):
    host_or_url: str = Field(..., min_length=1, max_length=500)
    status_code: Optional[int] = None
    error: Optional[str] = Field(None, max_length=1000)
    is_unreachable: bool = False
    is_closed: bool = False
    details: Optional[dict[str, Any]] = None


class MarkSearchReviewedRequest(BaseModel):
    search_key: str = Field(..., min_length=1, max_length=100)
    country: Optional[str] = "ALL"




class CapturedJobPreviewRequest(BaseModel):
    country_code: str = Field(..., min_length=2, max_length=6)
    pasted_text: str = Field(..., min_length=20, max_length=20_000)
    apply_url: Optional[str] = Field(None, max_length=2048)


class CapturedJobImportRequest(BaseModel):
    country_code: str = Field(..., min_length=2, max_length=6)
    apply_url: Optional[str] = Field(None, max_length=2048)
    company: str = Field(..., min_length=1, max_length=200)
    title: str = Field(..., min_length=1, max_length=300)
    description: str = Field(..., min_length=1, max_length=20_000)
    location: Optional[str] = Field(None, max_length=300)
    requisition_id: Optional[str] = Field(None, max_length=100)


class PreferenceFeedbackRequest(BaseModel):
    job_id: str = Field(..., min_length=1, max_length=200)
    company: str = Field(..., min_length=1, max_length=200)
    title: str = Field(..., min_length=1, max_length=300)
    outcome: Literal["saved", "passed"]
    category: Literal["domain", "language"]
    term: str = Field(..., min_length=1, max_length=100)
    reason: str = Field(..., min_length=1, max_length=250)
