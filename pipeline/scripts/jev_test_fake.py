#!/usr/bin/env python3
"""Deterministic Jev test double: answers every SystemOne question from fixture
content so unit tests exercise pipeline wiring without network access.

This is a simulator keyed on fixed fixture phrases — production code itself
contains zero keyword decisions.
"""

from __future__ import annotations

import json
import unittest.mock as mock
from typing import Any


def _words(state: str) -> set[str]:
    return set("".join(c if c.isalnum() else " " for c in state.lower()).split())


def _seniority(state: str) -> str:
    s = state.lower()
    if "12+" in s or "12 years" in s or "principal" in s or "distinguished" in s:
        return "PRINCIPAL"
    if "8 to less than 12" in s or "8-12" in s or "staff" in s or "lead" in s:
        return "STAFF"
    if "5 to less than 8" in s or "5-8" in s or "senior" in s or "sr." in s or " iii" in s or "sde 3" in s or "engineer 3" in s:
        return "SENIOR"
    if "2 to less than 5" in s or "2-5" in s or " ii" in s or "sde 2" in s or "engineer 2" in s or "intermediate" in s or "mid-level" in s or "mid level" in s:
        return "SDE_II"
    if "under 2" in s or "sde i" in s or "engineer i" in s or "junior" in s or "graduate" in s or "intern" in s or "1 year" in s:
        return "SDE_I"
    if "3-5" in s or "4 years" in s:
        return "SDE_II"
    if "5+" in s or "5 years" in s or "6 years" in s or "7 years" in s:
        return "SENIOR"
    if "8+" in s or "8 years" in s or "9 years" in s or "10 years" in s or "11 years" in s:
        return "STAFF"
    return "SDE_II"


def _family(state: str) -> str:
    s = state.lower()
    if "recruiter" in s or "product manager" in s or "engineering manager" in s or "director" in s or "sales engineer" in s or "security engineer" in s:
        return "NON_ENGINEERING"
    if "research scientist" in s or ("scientist" in s and "engineer" not in s):
        return "ML_RESEARCH"
    if "machine learning engineer" in s:
        return "ML_ENGINEERING"
    if "sre" in s or "devops" in s or "reliability" in s or "infrastructure engineer" in s or "production engineer" in s:
        return "PLATFORM_RELIABILITY"
    if "data engineer" in s or "analytics engineer" in s:
        return "DATA_ENGINEERING"
    return "SOFTWARE_ENGINEERING"


def _location_line(state: str) -> str:
    for line in state.split("\n"):
        if line.strip().lower().startswith("location:"):
            return line.split(":", 1)[1].strip().lower()
    return ""


def _geo(state: str) -> str:
    s = state.lower()
    loc = _location_line(state)
    if "india" in s:
        return "INDIA_CONFIRMED"
    restricted = ("only", "must reside", "must be located", "must relocate", "hybrid", "onsite", "on-site")
    if any(m in s for m in restricted):
        return "REGION_RESTRICTED"
    for country in ("canada", "united states", "germany", "uk", "ireland", "australia", "netherlands", "poland"):
        if country in loc and not any(g in s for g in ("worldwide", "anywhere", "open globally", "india", "apac")):
            return "REGION_RESTRICTED"
    if "worldwide" in s or "anywhere" in s or "open globally" in s:
        return "GLOBAL_CONFIRMED"
    if "apac" in s:
        return "APAC_ELIGIBLE"
    if ("hire" in s or "hiring" in s) and "globally" in s:
        return "GLOBAL_POLICY_CONFIRMED"
    return "UNKNOWN"


def _engagement(state: str) -> str:
    s = state.lower()
    if any(k in s for k in ("employer of record", "via deel", "remote.com", "oyster", " eor ")):
        return "EOR_CONFIRMED"
    if any(k in s for k in ("independent contractor", "b2b", "freelance", "consultant agreement", "invoic")):
        return "B2B_CONFIRMED"
    if any(k in s for k in ("full-time employee", "employment agreement", "w-2")):
        return "DIRECT_EMPLOYMENT_CONFIRMED"
    return "UNKNOWN"


def _fit(state: str) -> str:
    s = state.lower()
    if any(k in s for k in ("go", "kafka", "distributed", "microservices", "backend", "java", "kubernetes", "aws")):
        return "EXCELLENT_BACKEND_MATCH"
    return "STRONG_MATCH"


def _comp(state: str) -> tuple[str, str]:
    s = state.lower()
    currency = "UNSTATED"
    for code, markers in (("INR", ("inr", "₹")), ("EUR", ("eur", "€")), ("GBP", ("gbp", "£")),
                          ("USD", ("usd", "$")), ("CHF", ("chf",)), ("SGD", ("sgd",)),
                          ("CAD", ("cad",)), ("AUD", ("aud",))):
        if any(m in s for m in markers):
            currency = code
            break
    interval = "UNSTATED"
    if "/hr" in s or "hour" in s:
        interval = "HOURLY"
    elif "/mo" in s or "month" in s:
        interval = "MONTHLY"
    elif "/year" in s or "year" in s or "annual" in s:
        interval = "ANNUAL"
    return currency, interval


def fake_jev_answers(state: str, questions: dict[str, Any]) -> dict[str, Any]:
    """Build a SystemOne-style answers payload for the asked questions."""
    answers: dict[str, Any] = {}
    if "seniority" in questions:
        answers["seniority"] = {"choice": _seniority(state)}
    if "backend_fit" in questions:
        answers["backend_fit"] = {"choice": _fit(state)}
    if "engagement" in questions:
        answers["engagement"] = {"choice": _engagement(state)}
    for key in ("visa_barrier", "work_barrier", "clearance_barrier", "location_barrier"):
        if key in questions:
            answers[key] = {"choice": "NO"}
    s = state.lower()
    if any(m in s for m in ("will not sponsor", "no sponsorship", "sponsorship is not available", "unable to sponsor")):
        answers["visa_barrier"] = {"choice": "YES"}
    if any(m in s for m in ("right to work", "transfer", "without sponsorship")):
        answers["work_barrier"] = {"choice": "YES"}
    if any(m in s for m in ("clearance", "sole british", "citizenship")):
        answers["clearance_barrier"] = {"choice": "YES"}
    if any(m in s for m in ("already be based", "local candidates")) or ("must" in s and "located in" in s):
        answers["location_barrier"] = {"choice": "YES"}
    if "job_family" in questions:
        answers["job_family"] = {"choice": _family(state)}
    if "geo_eligibility" in questions:
        answers["geo_eligibility"] = {"choice": _geo(state)}
    if "visa_signal" in questions:
        if any(m in s for m in ("will not sponsor", "no sponsorship", "sponsorship is not available", "unable to sponsor")):
            answers["visa_signal"] = {"choice": "DENIED"}
        elif "sponsorship is available" in s or "sponsorship available" in s:
            answers["visa_signal"] = {"choice": "CONFIRMED"}
        else:
            answers["visa_signal"] = {"choice": "UNKNOWN"}
    if "offshore_hiring" in questions:
        if any(m in s for m in ("local candidates", "already be based", "right to work")):
            answers["offshore_hiring"] = {"choice": "DENIED"}
        else:
            answers["offshore_hiring"] = {"choice": "UNKNOWN"}
    if "relocation_signal" in questions:
        if "no relocation" in s:
            answers["relocation_signal"] = {"choice": "NOT_PROVIDED"}
        elif "relocation" in s and any(m in s for m in ("available", "offer", "provide")):
            answers["relocation_signal"] = {"choice": "PROVIDED"}
        else:
            answers["relocation_signal"] = {"choice": "UNKNOWN"}
    if "link_shape" in questions:
        if any(m in s for m in ("/jobs/", "/job/", "greenhouse", "lever", "ashby", "requisition", "remote-jobs")):
            answers["link_shape"] = {"choice": "EXACT_REQUISITION"}
        else:
            answers["link_shape"] = {"choice": "GENERIC_CAREER_PAGE"}
    if "page_state" in questions:
        answers["page_state"] = {"choice": "CLOSED" if any(m in s for m in ("closed", "no longer", "expired", "filled")) else "OPEN"}
    if "comp_currency" in questions:
        currency, interval = _comp(state)
        answers["comp_currency"] = {"choice": currency}
        answers["comp_interval"] = {"choice": interval}
    if "country_match" in questions:
        answers["country_match"] = {"choice": "MATCH"}
    if "guidance_fit" in questions:
        answers["guidance_fit"] = {"choice": "FITS_GUIDANCE"}
    return answers


def fake_urlopen(req: Any, timeout: Any = None) -> Any:
    """Drop-in for urllib.request.urlopen answering every Jev question."""
    payload = json.loads(req.data.decode("utf-8"))
    answers = fake_jev_answers(payload.get("state", ""), payload.get("questions", {}))
    resp = mock.MagicMock()
    resp.read.return_value = json.dumps({"answers": answers}).encode()
    ctx = mock.MagicMock()
    ctx.__enter__.return_value = resp
    return ctx
