"""Explicit, reversible search preference overlay; never modifies eligibility gates."""

from __future__ import annotations

import datetime as dt
import re
import uuid
from pathlib import Path
from typing import Any


class PreferenceFeedbackService:
    ALLOWED = {"domain", "language"}

    def __init__(self, pipeline_root: Path, pipeline_api: Any) -> None:
        self.root = Path(pipeline_root)
        self.api = pipeline_api
        self.path = self.root / "state" / "explicit_preference_feedback.json"

    @staticmethod
    def normalize(text: str) -> str:
        return " ".join(re.findall(r"[a-z0-9+#.]+", text.casefold()))

    def list_rules(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        value = self.api.read_json(self.path)
        if not isinstance(value, dict) or not isinstance(value.get("rules"), list):
            raise ValueError("Preference feedback state is invalid")
        return [item for item in value["rules"] if isinstance(item, dict)]

    def propose(self, req: Any) -> dict[str, Any]:
        self._validate(req)
        key = self.normalize(req.term)
        current = next((item for item in self.list_rules() if item.get("category") == req.category and self.normalize(str(item.get("term") or "")) == key), None)
        decision = "prioritize" if req.outcome == "saved" else "deprioritize"
        return {"role": {"job_id": req.job_id, "company": req.company, "title": req.title}, "outcome": req.outcome,
                "reason": req.reason, "category": req.category, "term": req.term.strip(), "current_decision": current.get("decision") if current else None,
                "proposed_decision": decision, "requires_approval": True,
                "effect": "Changes only the transparent preference overlay used to order Opportunity Map results. It cannot change sponsorship, work authorization, posting status, or eligibility gates."}

    def approve(self, req: Any) -> dict[str, Any]:
        proposal = self.propose(req)
        category = req.category
        key = self.normalize(req.term)
        rules_path = self.path
        result = {}

        def mutate(state):
            value = state[rules_path]
            if not isinstance(value, dict) or not isinstance(value.get("rules"), list):
                raise ValueError("Preference feedback state is invalid")
            rules = [item for item in value["rules"] if not (isinstance(item, dict) and item.get("category") == category and self.normalize(str(item.get("term") or "")) == key)]
            rules.append({"id": uuid.uuid4().hex, "category": category, "term": req.term.strip(), "decision": proposal["proposed_decision"],
                          "reason": req.reason.strip(), "outcome": req.outcome, "job_id": req.job_id,
                          "company": req.company.strip(), "title": req.title.strip(), "updated_at": dt.datetime.now(dt.timezone.utc).isoformat()})
            value.update(version=1, rules=rules[-100:], updated_at=dt.datetime.now(dt.timezone.utc).isoformat())
            result["rules"] = value["rules"]
            return {rules_path: value}

        self.api.transact_json_files(self.root, [rules_path], {rules_path: {"version": 1, "rules": [], "updated_at": None}}, mutate)
        return {"approved": True, "rule": result["rules"][-1], "rules": result["rules"]}

    def reset(self) -> dict[str, Any]:
        rules_path = self.path
        def mutate(state):
            value = state[rules_path]
            if not isinstance(value, dict) or not isinstance(value.get("rules"), list):
                raise ValueError("Preference feedback state is invalid")
            value.update(rules=[], updated_at=dt.datetime.now(dt.timezone.utc).isoformat())
            return {rules_path: value}
        self.api.transact_json_files(self.root, [rules_path], {rules_path: {"version": 1, "rules": [], "updated_at": None}}, mutate)
        return {"rules": []}

    def _validate(self, req: Any) -> None:
        if req.category not in self.ALLOWED:
            raise ValueError("Only domain and language preferences can be adjusted here.")
        if req.outcome not in {"saved", "passed"}:
            raise ValueError("Feedback must describe a saved or passed role.")
        if not req.term.strip() or len(req.term.strip()) > 100 or not req.reason.strip() or len(req.reason.strip()) > 250:
            raise ValueError("Provide a preference term and a short reason.")
