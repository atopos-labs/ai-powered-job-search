"""Registry record merging; clock and persistence are owned by the caller."""

from typing import Any, Iterable


def is_source_observed_audit(record: dict[str, Any]) -> bool:
    """Identify source observations written in the legacy relocation record shape."""
    audit = record.get("audit")
    if not isinstance(audit, dict) or audit.get("result") != "OPEN":
        return False
    exact_check = audit.get("exact_link_checked")
    if isinstance(exact_check, bool):
        return not exact_check
    source = record.get("source")
    return bool(
        isinstance(source, dict) and "detail" not in audit and audit.get("source")
        and audit["source"] == source.get("name") and audit.get("checked_at")
        and audit["checked_at"] == source.get("checked_at")
    )


def _dedupe_evidence(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: dict[str, dict[str, Any]] = {}
    for item in items:
        key = "|".join(str(item.get(name, "")) for name in ("source_type", "source_url", "evidence_type", "excerpt", "summary"))
        unique[key] = item
    return list(unique.values())


def merge_record(registry: dict[str, Any], record: dict[str, Any], *, updated_at: str) -> dict[str, Any]:
    key = record["canonical_key"]
    previous = registry["records"].get(key)
    if previous:
        prior_audit = previous.get("audit")
        if (isinstance(prior_audit, dict) and prior_audit.get("checked_at")
                and prior_audit.get("result") == "OPEN" and not is_source_observed_audit(previous)
                and is_source_observed_audit(record) and previous.get("exact_apply_url") == record.get("exact_apply_url")):
            latest_attempt = record["audit"].get("last_attempt")
            record["audit"] = dict(prior_audit)
            if latest_attempt:
                record["audit"]["last_attempt"] = latest_attempt
        old_evidence = previous.get("sponsorship", {}).get("evidence", [])
        record["sponsorship"]["evidence"] = _dedupe_evidence([*old_evidence, *record["sponsorship"]["evidence"]])
        old_history = previous.get("decision_history", [])
        record["decision_history"] = [*old_history, *record["decision_history"]]
        record["first_seen_at"] = previous.get("first_seen_at", previous.get("last_checked_at"))
        record["previous_job_ids"] = sorted(set([*previous.get("previous_job_ids", []), previous.get("job_id", "")]) - {record["job_id"]})
    else:
        record["first_seen_at"] = record["last_checked_at"]
        record["previous_job_ids"] = []
    registry["records"][key] = record
    registry["updated_at"] = updated_at
    return record
