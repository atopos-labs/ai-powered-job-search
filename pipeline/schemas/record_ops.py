"""Registry record merging; clock and persistence are owned by the caller."""

from typing import Any, Iterable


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
