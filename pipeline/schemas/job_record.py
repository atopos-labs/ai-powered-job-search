"""One canonical record shape for relocation and global-remote observations.

Dates and URLs stay strings: parsing them into rich types would change saved JSON.
Emitter-specific fields survive validation, and absent optional fields stay absent.
Thin agent appends are repaired separately; they are not complete observations yet.
"""

from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict


class JobRecord(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)

    # Partial Stage-2 records keep unknown structural values as explicit nulls.
    # Do not apply the complete-observation defaults or policy verdicts to them.
    STRUCTURAL_DEFAULTS: ClassVar[dict[str, Any]] = {
        "schema_version": "2.0.0", "country_code": None, "location": None,
        "level": None, "job_family": None, "requisition_id": None,
        "posted_at": None, "salary": None,
    }

    schema_version: Literal["2.0.0"]
    job_id: str
    canonical_key: str
    canonical_employer_key: str | None = None
    company: str
    legal_employer_name: str | None = None
    requisition_id: str | None = None
    title: str
    job_family: str
    country_code: str
    location: str | None = None
    track: str | None = None
    level: str | None = None
    channel: str | None = None
    exact_apply_url: str
    link_quality: str
    posting_status: str
    posted_at: str | None = None
    last_checked_at: str
    audit: dict[str, Any]
    eligibility: dict[str, Any]
    sponsorship: dict[str, Any]
    hard_disqualifiers: list[str] | None = None
    salary: dict[str, Any] | None = None
    description_text: str | None = None
    source: dict[str, Any] | None = None
    fit: dict[str, Any]
    application_eligible: bool
    decision_history: list[dict[str, Any]]
    opportunity_type: str | None = None
    company_hq_country: str | None = None
    legal_employer_country: str | None = None
    worker_country: str | None = None
    paying_entity: str | None = None
    engagement_intermediary: str | None = None
    geo_eligibility: dict[str, Any] | None = None
    engagement: dict[str, Any] | None = None
    remote_details: dict[str, Any] | None = None
    compensation_details: dict[str, Any] | None = None

    @staticmethod
    def observation(
        *, identity: dict[str, str], company: str, legal_employer_name: str | None,
        requisition_id: str | None, title: str, job_family: str, location: str | None,
        level: str, channel: str, exact_apply_url: str, link_quality: str,
        posting_status: str, posted_at: str | None, checked_at: str,
        audit: dict[str, Any], eligibility: dict[str, Any], sponsorship: dict[str, Any],
        hard_disqualifiers: list[str], salary: dict[str, Any] | None,
        description: str, source: dict[str, Any], extensions: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build the shared draft; policy-specific scoring still receives a dict."""
        return {
            "schema_version": "2.0.0", "job_id": identity["job_id"],
            "canonical_key": identity["canonical_key"],
            "canonical_employer_key": identity["canonical_employer_key"],
            "company": company, "legal_employer_name": legal_employer_name,
            "requisition_id": str(requisition_id) if requisition_id else None,
            "title": title.strip(), "job_family": job_family,
            "country_code": identity["country_code"], "location": location,
            "level": level, "channel": channel, "exact_apply_url": exact_apply_url,
            "link_quality": link_quality, "posting_status": posting_status,
            "posted_at": posted_at, "last_checked_at": checked_at, "audit": audit,
            "eligibility": eligibility, "sponsorship": sponsorship,
            "hard_disqualifiers": hard_disqualifiers, "salary": salary,
            "description_text": description, "source": source, "decision_history": [],
            **(extensions or {}),
        }

    @staticmethod
    def decision_event(
        record: dict[str, Any], *, checked_at: str, source: str, reasons: list[str],
        sponsorship_status: str | None = None, extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "at": checked_at, "application_eligible": record["application_eligible"],
            "posting_status": record["posting_status"],
            "sponsorship_status": sponsorship_status if sponsorship_status is not None else record["sponsorship"]["status"],
            "fit_score": (record.get("fit") or {}).get("score", 0),
            **(extra or {}), "reasons": reasons, "source": source,
        }

    @classmethod
    def finalize(
        cls, record: dict[str, Any], *, fit: dict[str, Any], eligible: bool,
        reasons: list[str], source: str, decision_extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Finish and validate a complete observation without adding optional keys."""
        record["fit"] = fit
        record["application_eligible"] = bool(eligible)
        record["decision_history"].append(cls.decision_event(
            record, checked_at=record["last_checked_at"], source=source,
            reasons=reasons, extra=decision_extra,
        ))
        validated = cls.model_validate(record).model_dump(exclude_unset=True)
        # Keep callers' field order as well as their values and explicit nulls.
        return {key: validated[key] for key in record}

    @staticmethod
    def dedupe_key(record: dict[str, Any]) -> str | None:
        """Historical batches may only have an ID or URL; never invent identity."""
        return record.get("canonical_key") or record.get("job_id") or record.get("exact_apply_url")

    @staticmethod
    def observation_summary(record: dict[str, Any], run: str) -> dict[str, Any]:
        return {
            "run": run, "posting_status": record.get("posting_status", "UNVERIFIED"),
            "sponsorship": (record.get("sponsorship") or {}).get("status", "UNKNOWN"),
            "fit": (record.get("fit") or {}).get("score", 0) or 0,
            "eligible": bool(record.get("application_eligible")),
        }

    @staticmethod
    def remote_eligibility(evaluation: dict[str, Any]) -> dict[str, Any]:
        """Map remote policy results onto the same persisted gate names."""
        return {
            "overall": evaluation["overall"], "role_family": evaluation["role_family"],
            "seniority": evaluation["seniority"], "live_requisition": evaluation["live_requisition"],
            "visa_sponsorship": "PASS", "work_authorization": "PASS",
            "clearance_or_nationality": "PASS", "candidate_location": evaluation["remote_eligibility"],
            "reasons": evaluation["reasons"], "evidence": evaluation["evidence"],
            "unresolved_questions": evaluation["unresolved_questions"],
        }

    @staticmethod
    def ensure_remote_evidence(record: dict[str, Any], *, replace: bool = False) -> None:
        unknown = {
            "geo_eligibility": {"status": "UNKNOWN", "confidence": "LOW", "allowed_countries": [],
                                "excluded_countries": [], "allowed_regions": [], "timezone_requirements": [], "evidence": []},
            "engagement": {"status": "UNKNOWN", "confidence": "LOW", "invoicing_confirmed": False,
                           "payment_currency_confirmed": False, "evidence": []},
        }
        for field, value in unknown.items():
            if replace:
                record[field] = value
            else:
                record.setdefault(field, value)

    @classmethod
    def mark_unavailable(cls, record: dict[str, Any], posting_status: str, checked_at: str) -> None:
        """Apply a failed remote liveness observation to a thin append in place."""
        record["posting_status"] = posting_status
        record["application_eligible"] = False
        cls.ensure_remote_evidence(record, replace=True)
        record["hard_disqualifiers"] = sorted(set(record.get("hard_disqualifiers") or []) | {"REQUISITION_NOT_OPEN"})
        record.setdefault("decision_history", []).append(cls.decision_event(
            record, checked_at=checked_at, source="stage2-verification",
            reasons=record["hard_disqualifiers"], sponsorship_status="NOT_APPLICABLE_REMOTE",
        ))

    @classmethod
    def repair_partial(cls, record: dict[str, Any], url: str) -> int:
        """Repair shape in place; never infer an ID, score, eligibility or evidence."""
        from .identity import canonicalize_url

        repairs = 0
        for field in ("apply_url", "exact_apply_url"):
            if not record.get(field):
                record[field] = canonicalize_url(url)
                repairs += 1
        for key, default in cls.STRUCTURAL_DEFAULTS.items():
            if key not in record:
                record[key] = default
                repairs += 1
        if "description_text" not in record and isinstance(record.get("description"), str):
            record["description_text"] = record["description"]
            repairs += 1
        if not isinstance(record.get("source"), dict):
            record["source"] = {"name": record.get("source_name") or "stage2_append"}
            repairs += 1
        if not isinstance(record.get("decision_history"), list):
            record["decision_history"] = []
            repairs += 1
        if not (record.get("description_text") or "").strip() or not isinstance(record.get("fit"), dict):
            record["needs_verification"] = True
        return repairs
