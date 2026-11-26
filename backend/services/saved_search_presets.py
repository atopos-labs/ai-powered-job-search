"""Saved search presets service for reproducible pipeline filtering."""

from __future__ import annotations

import json
from copy import deepcopy
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.services.local_json_state import read_collection
from backend.services.job_signals import SIGNAL_PRIORITY
from pipeline.scripts.job_pipeline import with_json_locks, write_json

VALID_LEVELS = {"ALL", "SDE_I", "SDE_II", "SENIOR", "STAFF", "PRINCIPAL"}
VALID_HIRE_TYPES = {"ALL", "B2B_CONTRACT", "EOR", "DIRECT_EMPLOYMENT", "AI_EVAL_CONTRACT", "UNKNOWN"}
VALID_STATUSES = {
    "ALL", "not_applied", "shortlisted", "drafted", "applied",
    "interviewing", "offer", "CLOSED", "rejected", "withdrawn", "archived", "needs_verification"
}
VALID_DATE_TYPES = {"added", "applied"}
VALID_SORTS = {"best_fit", "recently_added", "recently_applied", "next_action", "company", "signal_strength", "signal_review"}

SYSTEM_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "uk_saved",
        "label": "UK Saved",
        "is_system": True,
        "guidance": "Saved UK software engineer roles",
        "filters": {
            "country": "UK",
            "status": "shortlisted",
            "level": "ALL",
            "minimum_score": 0,
            "search": "",
            "hire_type": "ALL",
            "sort_by": "best_fit",
            "date_type": "added",
            "date_from": "",
            "date_to": "",
        },
    },
    {
        "id": "needs_verification",
        "label": "Needs verification",
        "is_system": True,
        "guidance": "Unapplied roles blocked by incomplete or conflicting verification",
        "filters": {
            "country": "ALL",
            "status": "needs_verification",
            "level": "ALL",
            "minimum_score": 0,
            "search": "",
            "hire_type": "ALL",
            "sort_by": "best_fit",
            "date_type": "added",
            "date_from": "",
            "date_to": "",
        },
    },
    {
        "id": "applied_recent",
        "label": "Applied this month",
        "is_system": True,
        "guidance": "Roles marked as applied or submitted",
        "filters": {
            "country": "ALL",
            "status": "applied",
            "level": "ALL",
            "minimum_score": 0,
            "search": "",
            "hire_type": "ALL",
            "sort_by": "recently_applied",
            "date_type": "applied",
            "date_from": "",
            "date_to": "",
        },
    },
    {
        "id": "remote_high_fit",
        "label": "Remote High Fit",
        "is_system": True,
        "guidance": "Global remote roles scoring 75+ fit",
        "filters": {
            "country": "REMOTE",
            "status": "ALL",
            "level": "ALL",
            "minimum_score": 75,
            "search": "",
            "hire_type": "ALL",
            "sort_by": "best_fit",
            "date_type": "added",
            "date_from": "",
            "date_to": "",
        },
    },
]

DEFAULT_FILTER_CRITERIA: Dict[str, Any] = {
    "country": "ALL",
    "status": "ALL",
    "level": "ALL",
    "minimum_score": 0,
    "search": "",
    "hire_type": "ALL",
    "signal": "ALL",
    "sort_by": "best_fit",
    "date_type": "added",
    "date_from": "",
    "date_to": "",
}


def validate_preset_filters(filters: Dict[str, Any]) -> None:
    if not isinstance(filters, dict):
        raise ValueError("Filters must be a dictionary.")
    if "level" in filters and filters["level"] not in VALID_LEVELS:
        raise ValueError(f"Invalid seniority level '{filters['level']}'. Allowed: {sorted(VALID_LEVELS)}")
    if "hire_type" in filters and filters["hire_type"] not in VALID_HIRE_TYPES:
        raise ValueError(f"Invalid engagement type '{filters['hire_type']}'. Allowed: {sorted(VALID_HIRE_TYPES)}")
    if "status" in filters and filters["status"] not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{filters['status']}'. Allowed: {sorted(VALID_STATUSES)}")
    if "date_type" in filters and filters["date_type"] not in VALID_DATE_TYPES:
        raise ValueError(f"Invalid date_type '{filters['date_type']}'. Allowed: {sorted(VALID_DATE_TYPES)}")
    if "signal" in filters and filters["signal"] not in {"ALL", *SIGNAL_PRIORITY}:
        raise ValueError("Invalid signal filter.")
    if "sort_by" in filters and filters["sort_by"] not in VALID_SORTS:
        raise ValueError(f"Invalid sort_by '{filters['sort_by']}'. Allowed: {sorted(VALID_SORTS)}")
    if "minimum_score" in filters and filters["minimum_score"] is not None:
        try:
            score = float(filters["minimum_score"])
            if score < 0 or score > 100:
                raise ValueError("Minimum score must be between 0 and 100.")
        except (ValueError, TypeError):
            raise ValueError("Minimum score must be a number between 0 and 100.")
    if "country" in filters and filters["country"]:
        country = str(filters["country"]).upper()
        if not re.match(r"^[A-Z_-]{2,10}$", country) and country != "ALL":
            raise ValueError(f"Invalid country '{filters['country']}'.")


def _slugify(text: str) -> str:
    cleaned = re.sub(r"[^\w\s-]", "", text).strip().lower()
    return re.sub(r"[-\s]+", "_", cleaned)[:40] or "custom_preset"


class SavedSearchPresetsService:
    def __init__(self, root: Path) -> None:
        self.state_file = root / "searches" / "saved_search_presets.json"

    def _read_custom_presets(self) -> List[Dict[str, Any]]:
        return read_collection(self.state_file, "presets", list, "saved search presets")

    def _write_custom_presets(self, presets: List[Dict[str, Any]]) -> None:
        payload = {"version": "1.0.0", "presets": presets}
        write_json(self.state_file, payload)

    def list_presets(self) -> List[Dict[str, Any]]:
        custom = self._read_custom_presets()
        system = deepcopy(SYSTEM_PRESETS)
        today = datetime.now(timezone.utc).date()
        recent = next(preset for preset in system if preset["id"] == "applied_recent")
        recent["filters"]["date_from"] = today.replace(day=1).isoformat()
        recent["filters"]["date_to"] = today.isoformat()
        return [*system, *custom]

    def get_preset(self, preset_id: str) -> Optional[Dict[str, Any]]:
        for p in self.list_presets():
            if p["id"] == preset_id:
                return p
        return None

    @with_json_locks(lambda self, *args, **kwargs: [self.state_file])
    def save_preset(self, preset_data: Dict[str, Any]) -> Dict[str, Any]:
        label = str(preset_data.get("label") or "").strip()
        if not label:
            raise ValueError("Preset label is required.")

        custom = self._read_custom_presets()
        preset_id = preset_data.get("id")

        if preset_id and any(sp["id"] == preset_id for sp in SYSTEM_PRESETS):
            raise ValueError("System presets cannot be modified.")

        filters = dict(DEFAULT_FILTER_CRITERIA)
        supplied_filters = preset_data.get("filters") or {}
        if supplied_filters:
            validate_preset_filters(supplied_filters)

        for k in DEFAULT_FILTER_CRITERIA:
            if k in supplied_filters and supplied_filters[k] is not None:
                filters[k] = supplied_filters[k]

        if "preferred_stack" in preset_data and preset_data["preferred_stack"] is not None:
            filters["preferred_stack"] = preset_data["preferred_stack"]
        if "preferred_engagement" in preset_data and preset_data["preferred_engagement"] is not None:
            filters["preferred_engagement"] = preset_data["preferred_engagement"]

        guidance = preset_data.get("guidance")
        if guidance is not None:
            guidance = str(guidance).strip()[:4000]

        now_iso = datetime.now(timezone.utc).isoformat()

        if not preset_id:
            base_id = _slugify(label)
            existing_ids = {p["id"] for p in [*SYSTEM_PRESETS, *custom]}
            preset_id = base_id
            counter = 1
            while preset_id in existing_ids:
                preset_id = f"{base_id}_{counter}"
                counter += 1
            created_at = now_iso
        else:
            created_at = None

        new_entry: Dict[str, Any] = {
            "id": preset_id,
            "label": label,
            "is_system": False,
            "filters": filters,
            "guidance": guidance,
            "updated_at": now_iso,
        }

        updated = False
        for i, existing in enumerate(custom):
            if existing["id"] == preset_id:
                new_entry["created_at"] = existing.get("created_at") or now_iso
                new_entry["last_run_at"] = existing.get("last_run_at")
                custom[i] = new_entry
                updated = True
                break

        if not updated:
            new_entry["created_at"] = created_at or now_iso
            new_entry["last_run_at"] = None
            custom.append(new_entry)

        self._write_custom_presets(custom)
        return new_entry

    @with_json_locks(lambda self, *args, **kwargs: [self.state_file])
    def update_preset(self, preset_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        if any(sp["id"] == preset_id for sp in SYSTEM_PRESETS):
            raise ValueError("System presets cannot be modified.")

        custom = self._read_custom_presets()
        target_idx = -1
        for i, p in enumerate(custom):
            if p["id"] == preset_id:
                target_idx = i
                break

        if target_idx == -1:
            raise KeyError(f"Preset '{preset_id}' not found.")

        target = custom[target_idx]
        if "label" in updates and updates["label"]:
            target["label"] = str(updates["label"]).strip()

        if "filters" in updates and updates["filters"] is not None:
            validate_preset_filters(updates["filters"])
            for k in DEFAULT_FILTER_CRITERIA:
                if k in updates["filters"]:
                    target["filters"][k] = updates["filters"][k]
            if "preferred_stack" in updates["filters"]:
                target["filters"]["preferred_stack"] = updates["filters"]["preferred_stack"]
            if "preferred_engagement" in updates["filters"]:
                target["filters"]["preferred_engagement"] = updates["filters"]["preferred_engagement"]

        if "guidance" in updates:
            target["guidance"] = str(updates["guidance"]).strip()[:4000] if updates["guidance"] else None

        target["updated_at"] = datetime.now(timezone.utc).isoformat()
        custom[target_idx] = target
        self._write_custom_presets(custom)
        return target

    def duplicate_preset(self, preset_id: str) -> Dict[str, Any]:
        preset = self.get_preset(preset_id)
        if not preset:
            raise KeyError(f"Preset '{preset_id}' not found.")

        new_label = f"{preset['label']} (Copy)"
        new_data = {
            "label": new_label,
            "filters": dict(preset.get("filters") or {}),
            "guidance": preset.get("guidance"),
        }
        return self.save_preset(new_data)

    @with_json_locks(lambda self, *args, **kwargs: [self.state_file])
    def record_run(self, preset_id: str) -> Dict[str, Any]:
        custom = self._read_custom_presets()
        now_iso = datetime.now(timezone.utc).isoformat()
        for i, p in enumerate(custom):
            if p["id"] == preset_id:
                custom[i]["last_run_at"] = now_iso
                self._write_custom_presets(custom)
                return custom[i]

        for sp in SYSTEM_PRESETS:
            if sp["id"] == preset_id:
                cloned = dict(sp)
                cloned["last_run_at"] = now_iso
                return cloned

        raise KeyError(f"Preset '{preset_id}' not found.")

    @with_json_locks(lambda self, *args, **kwargs: [self.state_file])
    def delete_preset(self, preset_id: str) -> bool:
        if any(sp["id"] == preset_id for sp in SYSTEM_PRESETS):
            raise ValueError("System presets cannot be deleted.")

        custom = self._read_custom_presets()
        filtered = [p for p in custom if p["id"] != preset_id]
        if len(filtered) == len(custom):
            raise KeyError(f"Preset '{preset_id}' not found.")

        self._write_custom_presets(filtered)
        return True

    def reset_criteria(self) -> Dict[str, Any]:
        return dict(DEFAULT_FILTER_CRITERIA)
