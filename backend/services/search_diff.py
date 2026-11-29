"""Search diff service: 'New since your last search' with per-preset review cursors.

Distinguishes genuinely new canonical role identities from material updates (location,
sponsorship status, posting status). Re-auditing an unchanged role never makes it new.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.repositories.job_repository import RepositoryStateError
from backend.services.local_json_state import read_collection
from backend.services.market_scope import scope_market_records
from pipeline.schemas.markets import MARKETS
from pipeline.scripts.job_pipeline import with_json_locks, write_json


def _role_identity_key(role: Dict[str, Any]) -> str:
    return str(role.get("job_id") or role.get("canonical_key") or role.get("exact_apply_url") or f"{role.get('company')}::{role.get('title')}").strip().lower()


def _extract_material_snapshot(role: Dict[str, Any]) -> Dict[str, Any]:
    """Extract fields that represent material changes to candidate evaluation."""
    location = str(
        role.get("location")
        or (role.get("locations") and "; ".join(role["locations"]))
        or role.get("country_code")
        or ""
    ).strip()

    sponsorship_status = str(
        (role.get("sponsorship") or {}).get("status")
        or role.get("sponsorship_status")
        or "UNKNOWN"
    ).strip()

    posting_status = str(role.get("posting_status") or "UNKNOWN").strip().upper()
    title = str(role.get("title") or "").strip()

    # Content signature
    sig_raw = f"{title}|{location}|{sponsorship_status}|{posting_status}"
    sig_hash = hashlib.sha256(sig_raw.encode("utf-8")).hexdigest()[:16]

    return {
        "title": title,
        "location": location,
        "sponsorship_status": sponsorship_status,
        "posting_status": posting_status,
        "signature_hash": sig_hash,
    }


class SearchDiffService:
    def __init__(self, root: Path, job_repository: Any = None, roles_loader: Any = None) -> None:
        self.root = root
        self.job_repository = job_repository
        self.roles_loader = roles_loader
        self.cursors_file = root / "searches" / "search_review_cursors.json"

    def _read_cursors(self) -> Dict[str, Dict[str, Any]]:
        cursors = read_collection(self.cursors_file, "cursors", dict, "search review cursors")
        if any(not isinstance(cursor.get("known_roles"), dict) or any(not isinstance(snapshot, dict) for snapshot in cursor["known_roles"].values()) for cursor in cursors.values()):
            raise RepositoryStateError("search review cursors")
        return cursors

    def _write_cursors(self, cursors: Dict[str, Dict[str, Any]]) -> None:
        payload = {"version": "1.0.0", "cursors": cursors}
        write_json(self.cursors_file, payload)

    def _current_roles(self, roles, country, search_key):
        country = str(country or "ALL").strip().upper()
        if country != "ALL" and country not in MARKETS:
            raise ValueError("Choose a supported market or All markets.")
        if roles is None:
            roles = self.roles_loader(search_key, country) if self.roles_loader else None
            if roles is None:
                roles = list(self.job_repository.registry().get("records", {}).values()) if self.job_repository else []
            scoped = scope_market_records(roles, country)
            roles = scoped if scoped is not None else [r for r in roles if str(r.get("country_code") or "").upper() == country]
        return list({_role_identity_key(role): role for role in roles if isinstance(role, dict)}.values())

    def compute_diff(
        self,
        search_key: str,
        current_roles: Optional[List[Dict[str, Any]]] = None,
        country: str = "ALL",
    ) -> Dict[str, Any]:
        """Compute diff between current roles and the review cursor for search_key."""
        current_roles = self._current_roles(current_roles, country, search_key)

        cursors = self._read_cursors()
        cursor = cursors.get(f"{search_key}::{country.strip().upper()}")

        new_roles: List[Dict[str, Any]] = []
        updated_roles: List[Dict[str, Any]] = []
        unchanged_roles: List[Dict[str, Any]] = []

        if cursor is None:
            # First time running this search: all roles are initial baseline
            last_reviewed_at = None
            known_roles = {}
            for r in current_roles:
                new_roles.append(dict(r))
        else:
            last_reviewed_at = cursor.get("last_reviewed_at")
            known_roles = cursor.get("known_roles", {})

            for r in current_roles:
                key = _role_identity_key(r)
                current_snap = _extract_material_snapshot(r)

                if key not in known_roles:
                    # New canonical identity
                    new_roles.append(dict(r))
                else:
                    prev_snap = known_roles[key]
                    # Check for material changes
                    changed_fields: List[Dict[str, Any]] = []
                    for field in ("location", "sponsorship_status", "posting_status", "title"):
                        if current_snap[field] != prev_snap.get(field):
                            changed_fields.append({
                                "field": field,
                                "old": prev_snap.get(field),
                                "new": current_snap[field],
                            })

                    if changed_fields:
                        # Materially updated role
                        role_copy = dict(r)
                        role_copy["changed_fields"] = changed_fields
                        updated_roles.append(role_copy)
                    else:
                        # Unchanged role: re-auditing never makes it new!
                        unchanged_roles.append(r)

        return {
            "search_key": search_key,
            "last_reviewed_at": last_reviewed_at,
            "new_count": len(new_roles),
            "updated_count": len(updated_roles),
            "unchanged_count": len(unchanged_roles),
            "new_roles": new_roles,
            "updated_roles": updated_roles,
        }

    @with_json_locks(lambda self, *args, **kwargs: [self.cursors_file])
    def mark_reviewed(
        self,
        search_key: str,
        current_roles: Optional[List[Dict[str, Any]]] = None,
        country: str = "ALL",
    ) -> Dict[str, Any]:
        """Advance the review cursor for search_key to now, recording all current role snapshots."""
        current_roles = self._current_roles(current_roles, country, search_key)

        cursors = self._read_cursors()
        now_iso = datetime.now(timezone.utc).isoformat()

        cursor_key = f"{search_key}::{country.strip().upper()}"
        known_roles: Dict[str, Dict[str, Any]] = dict(cursors.get(cursor_key, {}).get("known_roles", {}))
        for r in current_roles:
            key = _role_identity_key(r)
            known_roles[key] = _extract_material_snapshot(r)

        cursor_entry = {
            "last_reviewed_at": now_iso,
            "role_count": len(current_roles),
            "known_roles": known_roles,
            "country": country.strip().upper(),
        }

        cursors[cursor_key] = cursor_entry
        self._write_cursors(cursors)
        return {
            "status": "success",
            "search_key": search_key,
            "last_reviewed_at": now_iso,
            "marked_reviewed_count": len(current_roles),
        }
