"""Order limited source reads. Eligibility and fit are evaluated on the posting."""

import re
from dataclasses import dataclass
from functools import cached_property
from urllib.parse import unquote

from .identity import normalize_level


_LEVELS = {
    "SENIOR": {"sr", "senior", "iii", "sde3", "swe3"}, "STAFF": {"staff", "lead"},
    "PRINCIPAL": {"principal", "distinguished"}, "SDE_II": {"ii", "mid", "sde2", "swe2"},
    "SDE_I": {"i", "junior", "jr", "entry", "sde1", "swe1"},
}
_ENGINEERING = {"software", "backend", "frontend", "platform", "swe", "sde", "developer",
                "devops", "sre", "infrastructure", "fullstack", "reliability", "swe1", "swe2", "swe3",
                "sde1", "sde2", "sde3"}
_ENGINEERING_ROLES = {"engineer", "developer", "swe", "sde", "sre", "devops", "architect",
                      "swe1", "swe2", "swe3", "sde1", "sde2", "sde3"}


def _words(text):
    normalized = unquote(str(text or "")).casefold()
    normalized = re.sub(r"\b(back|front|full)[ -](end|stack)\b", r"\1\2", normalized)
    normalized = re.sub(r"\b(sde|swe)[ -]([123])\b", r"\1\2", normalized)
    return set(re.findall(r"[a-z0-9]+", normalized))


@dataclass(frozen=True)
class SearchPriority:
    roles: tuple
    level: str

    @classmethod
    def from_profile(cls, profile, level):
        candidate = (profile or {}).get("candidate") or {}
        prefs = candidate.get("search_preferences") or {}
        roles = [role for key in ("desired_roles", "primary_levels") for role in (prefs.get(key) or [])]
        return cls(tuple(dict.fromkeys(role for role in roles if isinstance(role, str) and role.strip())), normalize_level(level or "ALL"))

    @cached_property
    def _terms(self):
        targets = set().union(*(_words(role) for role in self.roles))
        seniority = _LEVELS.get(self.level, set())
        if self.level == "ALL":
            seniority = set().union(*(terms for terms in _LEVELS.values() if terms & targets))
        specialty = targets - set().union(*_LEVELS.values()) - {"engineer", "engineers", "engineering", "of", "and"}
        return specialty, seniority

    def rank(self, title):
        words = _words(title)
        specialty, seniority = self._terms
        engineering_role = bool(words & _ENGINEERING_ROLES)
        technical = bool(words & _ENGINEERING)
        target = bool(words & specialty)
        level_match = bool(words & seniority)
        wrong_level = bool(seniority and self.level != "ALL" and not level_match
                           and any(words & terms for terms in _LEVELS.values()))
        return (engineering_role and not wrong_level, engineering_role and (target or technical),
                engineering_role, target, level_match, len(words & specialty))
