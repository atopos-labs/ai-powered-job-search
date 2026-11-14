"""Application status rules shared by API routes and job views."""

_NOT_APPLIED = frozenset({"NOT_APPLIED"})
_SHORTLISTED = frozenset({"SHORTLISTED"})
_APPLIED = frozenset({"APPLIED", "SUBMITTED"})
_DRAFTED = frozenset({"DRAFTED"})
_INTERVIEWING = frozenset({"INTERVIEWING", "INTERVIEW", "SCREEN"})
_OFFER = frozenset({"OFFER"})
_REJECTED = frozenset({"REJECTED"})
_WITHDRAWN = frozenset({"WITHDRAWN"})
_ARCHIVED = frozenset({"ARCHIVED"})

_FILTER_GROUPS = {
    "NOT_APPLIED": _NOT_APPLIED,
    "DISCOVERED": _NOT_APPLIED,
    "BACKLOG": _NOT_APPLIED,
    "SHORTLISTED": _SHORTLISTED,
    "APPLIED": _APPLIED,
    "DRAFTED": _DRAFTED,
    "INTERVIEWING": _INTERVIEWING,
    "INTERVIEW": _INTERVIEWING,
    "SCREEN": _INTERVIEWING,
    "OFFER": _OFFER,
    "REJECTED": _REJECTED,
    "WITHDRAWN": _WITHDRAWN,
    "ARCHIVED": _ARCHIVED,
    "NOT_INTERESTED": _ARCHIVED,
    "PASS": _ARCHIVED,
    "CLOSED": _REJECTED | _WITHDRAWN | _ARCHIVED,
}

# The My jobs view uses the same status vocabulary as the full job list.
# Unknown values leave its default deck unchanged, matching the route contract.
_SHORTLIST_FILTER_GROUPS = {
    "NOT_APPLIED": _NOT_APPLIED,
    "DISCOVERED": _NOT_APPLIED,
    "BACKLOG": _NOT_APPLIED,
    "SHORTLISTED": _SHORTLISTED,
    "APPLIED": _APPLIED,
    "DRAFTED": _DRAFTED,
    "INTERVIEWING": _INTERVIEWING,
    "INTERVIEW": _INTERVIEWING,
    "OFFER": _OFFER,
    "REJECTED": _REJECTED,
    "WITHDRAWN": _WITHDRAWN,
    "ARCHIVED": _ARCHIVED,
    "NOT_INTERESTED": _ARCHIVED,
    "PASS": _ARCHIVED,
    "CLOSED": _REJECTED | _WITHDRAWN | _ARCHIVED,
}
_ACTIVE_SHORTLIST_STATUSES = _SHORTLISTED | _APPLIED | _DRAFTED | _INTERVIEWING | _OFFER

_INPUT_ALIASES = {
    "not_applied": "NOT_APPLIED",
    "not applied": "NOT_APPLIED",
    "discovered": "NOT_APPLIED",
    "backlog": "NOT_APPLIED",
    "not_interested": "ARCHIVED",
    "not interested": "ARCHIVED",
    "shortlisted": "SHORTLISTED",
    "shortlist": "SHORTLISTED",
    "applied": "SUBMITTED",
    "submitted": "SUBMITTED",
    "ready_to_apply": "DRAFTED",
    "ready to apply": "DRAFTED",
    "drafted": "DRAFTED",
    "interviewing": "INTERVIEWING",
    "interview": "INTERVIEWING",
    "screen": "INTERVIEWING",
    "shortlisted": "SHORTLISTED",
    "offer": "OFFER",
    "rejected": "REJECTED",
    "archived": "ARCHIVED",
    "pass": "ARCHIVED",
    "closed": "ARCHIVED",
    "withdrawn": "WITHDRAWN",
    "not_interested": "ARCHIVED",
    "not interested": "ARCHIVED",
}

_SUPPORTED_APPLICATION_STATUSES = frozenset({
    "NOT_APPLIED", "SHORTLISTED", "DRAFTED", "SUBMITTED", "INTERVIEWING", "OFFER", "REJECTED", "WITHDRAWN", "ARCHIVED",
})

FUNNEL_STATUS_MAP = {
    "drafted": "DRAFTED", "approved": "APPROVED", "submitted": "SUBMITTED",
    "recruiter_responses": "RECRUITER_RESPONSE", "technical_screens": "TECHNICAL_SCREEN",
    "onsites": "ONSITE", "offers": "OFFER", "rejected": "REJECTED", "withdrawn": "WITHDRAWN",
}


def valid_application_events(value: object) -> list[dict]:
    """Return status events that remain valid after explicit corrections."""
    if not isinstance(value, list):
        return []
    return [
        event for event in value
        if isinstance(event, dict) and not event.get("superseded_by")
        and event.get("event") != "tracking_updated"
    ]


def compute_funnel_metrics(applications: object) -> dict[str, int]:
    apps = applications.values() if isinstance(applications, dict) else []
    result: dict[str, int] = {}
    for metric, status in FUNNEL_STATUS_MAP.items():
        result[metric] = sum(
            1 for application in apps
            if isinstance(application, dict)
            and any(
                str(event.get("status", "")).upper() == status
                and (event.get("event_type") != "correction" or event.get("counts_as_status_event") is True)
                for event in valid_application_events(application.get("status_history"))
            )
        )
    return result


def canonical_application_status(value: object) -> str:
    """Normalize legacy empty/discovery states while preserving later stages."""
    status = str(value or "NOT_APPLIED").upper()
    if status in {"", "NOT_APPLIED", "DISCOVERED", "BACKLOG"}:
        return "NOT_APPLIED"
    if status in {"NOT_INTERESTED", "PASS", "CLOSED"}:
        return "ARCHIVED"
    if status in {"INTERVIEW", "SCREEN"}:
        return "INTERVIEWING"
    if status == "APPLIED":
        return "SUBMITTED"
    return status


def normalize_application_status_input(value: object) -> str:
    """Map user-facing status aliases to the checkpoint vocabulary."""
    raw = str(value).strip()
    return _INPUT_ALIASES.get(raw.lower(), raw.upper())


def is_supported_application_status_input(value: object) -> bool:
    """Return whether a status input maps to a supported canonical stage."""
    return normalize_application_status_input(value) in _SUPPORTED_APPLICATION_STATUSES


def application_status_for_ui(value: object) -> str:
    status = canonical_application_status(value)
    if status == "NOT_APPLIED":
        return "not_applied"
    if status in _APPLIED:
        return "applied"
    return status.lower()


def matches_application_status_filter(
    current_status: object,
    requested_status: str | None,
    *,
    shortlist_view: bool = False,
) -> bool:
    current = canonical_application_status(current_status)
    requested = (requested_status or "").upper()

    if shortlist_view:
        if not requested:
            return current in _ACTIVE_SHORTLIST_STATUSES
        if requested == "ALL":
            return True
        group = _SHORTLIST_FILTER_GROUPS.get(requested)
        return group is None or current in group

    if not requested or requested == "ALL":
        return True
    group = _FILTER_GROUPS.get(requested)
    return current in group if group is not None else current == requested
