"""Technical gates for opening an application form during preparation."""

from urllib.parse import urlparse


def preparation_block(record: dict) -> tuple[str, str] | None:
    if record.get("fictional_demo"):
        return "fictional_demo", "Fictional demo postings cannot be used for application preparation."
    if ((record.get("source") or {}).get("manual_import") and record.get("posting_status") == "UNVERIFIED"
            and record.get("_preparation_reviewed") is not True):
        return "posting_unverified", "Review this imported posting and acknowledge its unverified evidence before preparation."
    parsed = urlparse(str(record.get("exact_apply_url") or ""))
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        return "invalid_apply_url", "A verified HTTPS requisition URL is required."
    return None
