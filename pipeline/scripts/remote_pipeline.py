#!/usr/bin/env python3
"""Evidence-first primitives for global remote and overseas contractor discovery.

Remote is not a location. A role becomes application-eligible only after an
exact requisition is live, the posting supports the configured residence, and every
displayed conclusion has evidence. Unknown is a valid and intentional state.
"""

from __future__ import annotations

from workspace_runtime import runtime_pipeline

import datetime as dt
import urllib.parse
from pathlib import Path
from typing import Any

import job_pipeline as jp
from pipeline.schemas import JobRecord
from pipeline.schemas.identity import remote_identity
from pipeline.schemas.normalization import normalize_posted_at


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent.parent
REMOTE_POLICY_PATH = runtime_pipeline() / "config" / "remote_search_policy.json"

TARGET_REMOTE_FAMILIES = jp.TARGET_FAMILIES
TARGET_REMOTE_LEVELS = jp.TARGET_LEVELS
CURRENCY_TO_USD_ESTIMATE = {"USD": 1.0, "EUR": 1.09, "GBP": 1.28, "CHF": 1.14, "SGD": 0.77, "CAD": 0.73, "AUD": 0.66}
STANDARD_ANNUAL_HOURS = 2080.0
CONSERVATIVE_ANNUAL_HOURS = 1760.0


def load_remote_policy(path: Path = REMOTE_POLICY_PATH) -> dict[str, Any]:
    """Load tracked defaults, replaced by a complete gitignored local policy when present."""
    policy = jp.read_json(path)
    local_override_path = path.with_name(f"{path.stem}.local{path.suffix}")
    if local_override_path.exists():
        override = jp.read_json(local_override_path)
        if isinstance(override, dict):
            policy = override
    required = ("compensation_rules", "hard_gates", "ranking_weights", "application_thresholds")
    missing = [name for name in required if name not in policy]
    if missing:
        raise ValueError(f"Remote policy missing required sections: {', '.join(missing)}")
    return policy


def _evidence(url: str, checked_at: str, summary: str, excerpt: str | None, evidence_type: str) -> dict[str, Any]:
    return jp.evidence("exact_job_posting", url, checked_at, summary, excerpt, evidence_type)


def classify_link_quality(url: str, final_url: str | None = None) -> str:
    """Jev-decided: stable exact requisition vs generic listing page. UNKNOWN fail-closed offline."""
    value = (final_url or url or "").strip()
    if not value:
        return "UNKNOWN"
    try:
        if jp.analysis_provider() in jp.CLI_ANALYSIS_PROVIDERS:
            verdict = jp.cli_posting_verdicts(
                [{"apply_url": url, "final_url": final_url}], profile=None, want=("link",),
            )[0].get("link")
        else:
            verdict = jp.link_quality_jev(url or "", final_url)
    except Exception:
        verdict = None
    return verdict if verdict in ("EXACT_REQUISITION", "GENERIC_CAREER_PAGE") else "UNKNOWN"


def audit_remote_url(url: str) -> dict[str, Any]:
    """Audit a requisition. Failure is not evidence that it remains open.

    On a successful fetch the plain posting text is returned as `page_text`
    (capped) so gates can run on the full requisition instead of short
    aggregator snippets.
    """
    return audit_remote_urls([url])[0]


def _fetch_remote_audit(url: str) -> dict[str, Any]:
    checked_at = jp.iso_now()
    if not url or not urllib.parse.urlsplit(url).scheme:
        return {"status": "UNVERIFIED", "checked_at": checked_at, "final_url": url or "", "detail": "Missing or invalid application URL.", "page_text": ""}
    body, final_url, error = jp.fetch_url(url, accept="text/html, application/json;q=0.9, */*;q=0.8", retries=0, timeout_seconds=15)
    final = jp.canonicalize_url(final_url or url)
    if error:
        return {"status": "CLOSED" if error in {"HTTP_404", "HTTP_410"} else "CHECK_FAILED", "checked_at": checked_at, "final_url": final, "detail": error, "page_text": ""}
    if body is None:
        return {"status": "CHECK_FAILED", "checked_at": checked_at, "final_url": final, "detail": "Empty audit response.", "page_text": ""}
    page_text = jp.strip_html(body.decode("utf-8", errors="replace"))[:30000]
    return {"checked_at": checked_at, "final_url": final, "page_text": page_text}


def audit_remote_urls(urls: list[str]) -> list[dict[str, Any]]:
    provider = jp.analysis_provider()
    if provider in jp.CLI_ANALYSIS_PROVIDERS:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as pool:
            observations = list(pool.map(_fetch_remote_audit, urls))
        candidates = [(index, url, row) for index, (url, row) in enumerate(zip(urls, observations)) if "status" not in row]
        verdicts = jp.cli_posting_verdicts(
            [{"apply_url": url, "final_url": row["final_url"], "page_text": row["page_text"]} for _, url, row in candidates],
            profile=None, want=("link", "page_status"),
        )
        by_index = {index: verdict for (index, _, _), verdict in zip(candidates, verdicts)}
        return [
            _finish_remote_audit(url, row, by_index.get(index, {}))
            for index, (url, row) in enumerate(zip(urls, observations))
        ]
    return [_finish_remote_audit(url, _fetch_remote_audit(url)) for url in urls]


def _finish_remote_audit(url: str, observation: dict[str, Any], verdicts: dict[str, Any] | None = None) -> dict[str, Any]:
    provider = jp.analysis_provider()
    final = observation["final_url"]
    page_text = observation["page_text"]
    if provider == "jev" and url and urllib.parse.urlsplit(url).scheme:
        quality = classify_link_quality(url, final)
    else:
        quality = (verdicts or {}).get("link", "UNKNOWN")
    observation["link_quality"] = quality
    if observation.get("status"):
        return observation
    page_verdict = (verdicts or {}).get("page_status")
    checked_at = observation["checked_at"]
    if quality != "EXACT_REQUISITION":
        detail = "Posting analysis could not verify an exact requisition." if quality == "UNKNOWN" else "URL resolved to a generic careers page."
        return {**observation, "status": "UNVERIFIED", "detail": detail, "analysis_unverified": provider != "jev" and quality == "UNKNOWN"}
    # Open vs closed is decided by Jev reading the page; without Jev a
    # fetched exact page counts as OPEN (HTTP errors already handled above).
    if provider == "jev":
        try:
            page_verdict = jp.page_status_jev(page_text, final)
        except Exception:
            page_verdict = None
    if page_verdict == "CLOSED":
        return {"status": "CLOSED", "link_quality": quality, "checked_at": checked_at, "final_url": final, "detail": "Posting analysis found a closure marker on the requisition.", "page_text": page_text}
    if page_verdict is None and provider == "jev" and not jp.jev_enabled():
        return {"status": "OPEN", "link_quality": quality, "checked_at": checked_at, "final_url": final, "detail": "Exact requisition fetched successfully (Jev unavailable; openness assumed from HTTP 200).", "page_text": page_text}
    if page_verdict != "OPEN":
        return {**observation, "status": "UNVERIFIED", "detail": "Posting analysis could not confirm the requisition is open.", "analysis_unverified": provider != "jev"}
    return {"status": "OPEN", "link_quality": quality, "checked_at": checked_at, "final_url": final, "detail": "Exact requisition fetched successfully.", "page_text": page_text}


def evaluate_geo_eligibility(*, description: str, location_str: str | None, posting_url: str, checked_at: str, company_global_policy: str | dict[str, str] | None = None, profile: dict[str, Any] | None = None, precomputed_verdicts: dict[str, Any] | None = None) -> dict[str, Any]:
    """Jev-decided configured-residence compatibility. Without Jev the verdict is UNKNOWN (fail-closed)."""
    policy_text = company_global_policy.get("text", "") if isinstance(company_global_policy, dict) else (company_global_policy or "")
    policy_url = company_global_policy.get("url", posting_url) if isinstance(company_global_policy, dict) else posting_url
    try:
        verdict = (precomputed_verdicts.get("geo") if precomputed_verdicts is not None else jp.geo_verdict_jev(description and f"{location_str or ''}\n{description}" or "", description or "", location_str, policy_text or None, profile=profile)) or {}
    except Exception:
        verdict = {}
    status = verdict.get("status", "UNKNOWN") if isinstance(verdict, dict) else "UNKNOWN"
    if status not in ("INDIA_CONFIRMED", "GLOBAL_CONFIRMED", "GLOBAL_POLICY_CONFIRMED", "APAC_ELIGIBLE", "RESIDENCE_CONFIRMED", "REGION_RESTRICTED", "UNKNOWN"):
        status = "UNKNOWN"
    from candidate_config import load_candidate_profile
    profile = profile if profile is not None else load_candidate_profile()
    residence = profile.get("candidate", {}).get("identity", {}).get("current_country", "").upper()
    if not residence:
        status = "UNKNOWN"
    if status == "INDIA_CONFIRMED" and residence not in {"IN", "INDIA"}:
        status = "UNKNOWN"
    if status == "APAC_ELIGIBLE" and residence not in {"IN", "INDIA", "AU", "AUSTRALIA", "SG", "SINGAPORE", "JP", "JAPAN", "NZ", "NEW ZEALAND"}:
        status = "UNKNOWN"
    summaries = {
        "RESIDENCE_CONFIRMED": "Exact role includes the configured residence.",
        "INDIA_CONFIRMED": "Exact role explicitly includes India.",
        "GLOBAL_CONFIRMED": "Exact role explicitly supports global or worldwide remote work.",
        "GLOBAL_POLICY_CONFIRMED": "Unrestricted remote role with global hiring context.",
        "APAC_ELIGIBLE": "Exact role supports APAC with no conflicting restriction.",
        "REGION_RESTRICTED": "Exact role has an incompatible location or work-mode restriction.",
        "UNKNOWN": "Geographic eligibility could not be determined.",
    }
    confidence = {"INDIA_CONFIRMED": "HIGH", "GLOBAL_CONFIRMED": "HIGH", "REGION_RESTRICTED": "HIGH"}.get(status, "MODERATE" if status != "UNKNOWN" else "LOW")
    evidence = []
    if status != "UNKNOWN":
        excerpt = f"Location: {(location_str or 'Remote').strip()} | {(verdict.get('reason', '') if isinstance(verdict, dict) else '')}"
        source_url = policy_url if status == "GLOBAL_POLICY_CONFIRMED" and policy_url else posting_url
        evidence = [_evidence(source_url, checked_at, summaries[status], excerpt, "remote_geography")]
    return {"status": status, "confidence": confidence,
            "allowed_countries": [residence] if status in {"INDIA_CONFIRMED", "RESIDENCE_CONFIRMED"} else [],
            "excluded_countries": [residence] if status == "REGION_RESTRICTED" else [],
            "allowed_regions": {"INDIA_CONFIRMED": ["INDIA"], "GLOBAL_CONFIRMED": ["GLOBAL"], "GLOBAL_POLICY_CONFIRMED": ["GLOBAL"], "APAC_ELIGIBLE": ["APAC"]}.get(status, []),
            "timezone_requirements": [], "evidence": evidence}


def classify_engagement(*, description: str, location_str: str | None, posting_url: str, checked_at: str, source_name: str, platform_contract: bool = False, title: str = "", use_jev: bool = True, precomputed_verdicts: dict[str, Any] | None = None) -> dict[str, Any]:
    """Classify engagement via Jev only. No regex fallback."""
    try:
        _jev = precomputed_verdicts.get("engagement") if precomputed_verdicts is not None else (
            jp.classify_engagement_jev(title or "", description or "", location_str, source_name) if use_jev else None
        )
    except Exception:
        _jev = None
    if _jev is not None:
        _status, _conf, _summary = _jev
        _low = f"{location_str or ' '} {description or ' '}".lower()
        _inv = "invoic" in _low
        _pay = any(k in _low for k in ("usd", "eur", "gbp", "cad", "aud", "sgd", "chf", "$", "\u20ac", "\u00a3"))
        evidence_type = "remote_engagement_jev" if jp.analysis_provider() == "jev" else "remote_engagement_analysis"
        return {"status": _status, "confidence": _conf, "invoicing_confirmed": _inv, "payment_currency_confirmed": _pay, "evidence": [_evidence(posting_url, checked_at, _summary, None, evidence_type)]}
    if platform_contract:
        return {"status": "PLATFORM_CONTRACT_CONFIRMED", "confidence": "MODERATE", "invoicing_confirmed": False, "payment_currency_confirmed": False, "evidence": [_evidence(posting_url, checked_at, f"Authoritative contract platform source: {source_name}.", None, "remote_engagement")]}
    return {"status": "UNKNOWN", "confidence": "LOW", "invoicing_confirmed": False, "payment_currency_confirmed": False, "evidence": []}

_CURRENCY_SYMBOLS = ("$", "€", "£", "₹")
_CURRENCY_CODES = ("USD", "EUR", "GBP", "CHF", "SGD", "CAD", "AUD", "INR")


def extract_amounts(text: str) -> list[float]:
    """Deterministic number tokenizer (no regex): amounts adjacent to a currency
    marker only, so bare percentages and headcounts never become salaries."""
    raw = text or ""
    lowered = raw.lower()
    values: list[float] = []
    i, n = 0, len(raw)
    while i < n:
        char = raw[i]
        if char.isdigit() or (char == "." and i + 1 < n and raw[i + 1].isdigit()):
            j = i
            while j < n and (raw[j].isdigit() or raw[j] in ",."):
                j += 1
            num_text = raw[i:j].replace(",", "")
            suffix = ""
            if j < n and raw[j].lower() in ("k", "m", "l") and (j + 1 >= n or not raw[j + 1].isalpha()):
                suffix = raw[j].lower()
                j += 1
            window = lowered[max(0, i - 8):i]
            has_marker = any(sym in window for sym in _CURRENCY_SYMBOLS) or any(
                code.lower() in window.split() or window.rstrip().endswith(code.lower()) for code in _CURRENCY_CODES
            )
            if has_marker:
                try:
                    value = float(num_text)
                except ValueError:
                    value = None
                if value is not None:
                    values.append(value * {"k": 1000, "m": 1000000, "l": 100000}.get(suffix, 1))
            i = j
        else:
            i += 1
    return sorted(values)


def parse_currency_and_numbers(text: str, *, precomputed_verdicts: dict[str, Any] | None = None) -> tuple[str | None, list[float], str]:
    """Currency/interval from Jev; amounts from the deterministic tokenizer."""
    try:
        verdict = (precomputed_verdicts.get("comp") if precomputed_verdicts is not None else jp.comp_verdict_jev(text or "")) or {}
    except Exception:
        verdict = {}
    currency = verdict.get("currency")
    interval = verdict.get("interval", "UNKNOWN")
    if interval not in ("HOURLY", "MONTHLY", "ANNUAL"):
        interval = "UNKNOWN"
    values = extract_amounts(text or "")
    if values and interval == "UNKNOWN" and jp.analysis_provider() == "jev":
        interval = "HOURLY" if max(values) <= 500 else "ANNUAL"
    return currency, values, interval


def calculate_gross_compensation(comp_text: str | None, stated_currency: str | None = None, stated_interval: str | None = None, min_amt: float | None = None, max_amt: float | None = None, is_localized: bool = False, geographic_scope: str | None = None, policy: dict[str, Any] | None = None, description: str | None = None, *, precomputed_verdicts: dict[str, Any] | None = None) -> dict[str, Any]:
    """Normalize stated compensation without turning missing data into USD.

    Currency/interval are Jev verdicts over the comp snippet (or full posting
    text when no snippet exists); amounts come from the deterministic
    tokenizer; tier math stays exact arithmetic.
    """
    policy = policy or load_remote_policy(); rules = policy["compensation_rules"]
    extract_source = comp_text if (comp_text or "").strip() else (description or "")
    detected_currency, numbers, detected_interval = parse_currency_and_numbers(extract_source or "", precomputed_verdicts=precomputed_verdicts)
    currency = (stated_currency or detected_currency or None)
    currency = currency.upper() if currency else None
    interval = stated_interval or detected_interval
    if min_amt is None and numbers:
        min_amt = numbers[0]; max_amt = numbers[-1] if len(numbers) > 1 else numbers[0]
    elif min_amt is not None and max_amt is None:
        max_amt = min_amt
    if min_amt is None or max_amt is None or not currency or interval not in {"HOURLY", "MONTHLY", "ANNUAL"}:
        return {"currency": currency, "rate_interval": interval if interval in {"HOURLY", "MONTHLY", "ANNUAL"} else "UNKNOWN", "stated_rate": "Unstated / Unknown", "min_amount": None, "max_amount": None, "calculated_monthly_gross_min": None, "calculated_monthly_gross_max": None, "calculated_annual_gross_min": None, "calculated_annual_gross_max": None, "formatted_compensation": "Compensation not stated", "is_very_high_pay": False, "is_localized_band": is_localized, "annualized_usd_estimate": None, "annualized_usd_minimum": None, "evidence_status": "UNSTATED", "geographic_scope": geographic_scope, "annualized_2080h": None, "annualized_conservative": None}
    minimum, maximum = float(min_amt), float(max_amt)
    if minimum <= 0 or maximum < minimum:
        return {"currency": currency, "rate_interval": interval, "stated_rate": "Invalid stated range", "min_amount": minimum, "max_amount": maximum, "calculated_monthly_gross_min": None, "calculated_monthly_gross_max": None, "calculated_annual_gross_min": None, "calculated_annual_gross_max": None, "formatted_compensation": "Invalid compensation range", "is_very_high_pay": False, "is_localized_band": is_localized, "annualized_usd_estimate": None, "annualized_usd_minimum": None, "evidence_status": "STATED", "geographic_scope": geographic_scope, "annualized_2080h": None, "annualized_conservative": None}
    symbol = {"EUR": "€", "GBP": "£", "INR": "₹"}.get(currency, "$" if currency == "USD" else f"{currency} ")
    if interval == "HOURLY":
        annual_min, annual_max = minimum * STANDARD_ANNUAL_HOURS, maximum * STANDARD_ANNUAL_HOURS
        monthly_min, monthly_max = annual_min / 12, annual_max / 12
        conservative = {"minimum": round(minimum * CONSERVATIVE_ANNUAL_HOURS, 2), "maximum": round(maximum * CONSERVATIVE_ANNUAL_HOURS, 2)}
        annualized = {"minimum": round(annual_min, 2), "maximum": round(annual_max, 2)}
        stated = f"{symbol}{minimum:g}-{symbol}{maximum:g}/hr" if minimum != maximum else f"{symbol}{minimum:g}/hr"
        formatted = f"{stated} (modeled: ~{symbol}{annual_min/1000:.1f}k-{symbol}{annual_max/1000:.1f}k/year at 2,080h)"
    elif interval == "MONTHLY":
        monthly_min, monthly_max = minimum, maximum; annual_min, annual_max = minimum * 12, maximum * 12
        annualized = conservative = None
        stated = f"{symbol}{minimum/1000:.1f}k-{symbol}{maximum/1000:.1f}k/month" if minimum != maximum else f"{symbol}{minimum/1000:.1f}k/month"
        formatted = f"{stated} (stated annual equivalent: ~{symbol}{annual_min/1000:.1f}k-{symbol}{annual_max/1000:.1f}k)"
    else:
        annual_min, annual_max = minimum, maximum; monthly_min, monthly_max = minimum / 12, maximum / 12
        annualized = conservative = None
        stated = f"{symbol}{minimum/1000:.1f}k-{symbol}{maximum/1000:.1f}k/year" if minimum != maximum else f"{symbol}{minimum/1000:.1f}k/year"
        formatted = f"{stated} (stated monthly equivalent: ~{symbol}{monthly_min/1000:.1f}k-{symbol}{monthly_max/1000:.1f}k)"
    multiplier = CURRENCY_TO_USD_ESTIMATE.get(currency)
    usd_min = annual_min * multiplier if multiplier else None
    usd_mid = ((annual_min + annual_max) / 2) * multiplier if multiplier else None
    very_high = bool(not is_localized and multiplier and (usd_min >= float(rules["very_high_pay_threshold_annual_usd"]) or (interval == "HOURLY" and minimum * multiplier >= float(rules["very_high_pay_threshold_hourly_usd"]))))
    if is_localized: formatted += " [regional band; applicability must be confirmed]"
    return {"currency": currency, "rate_interval": interval, "stated_rate": stated, "min_amount": minimum, "max_amount": maximum, "calculated_monthly_gross_min": round(monthly_min, 2), "calculated_monthly_gross_max": round(monthly_max, 2), "calculated_annual_gross_min": round(annual_min, 2), "calculated_annual_gross_max": round(annual_max, 2), "formatted_compensation": formatted, "is_very_high_pay": very_high, "is_localized_band": is_localized, "annualized_usd_estimate": round(usd_mid, 2) if usd_mid else None, "annualized_usd_minimum": round(usd_min, 2) if usd_min else None, "evidence_status": "STATED", "geographic_scope": geographic_scope, "annualized_2080h": annualized, "annualized_conservative": conservative}


def classify_remote_category(title: str, description: str, company: str = "") -> str:
    text = f"{title} {description[:1500]} {company}".lower()
    return "AI_EVALUATION_CONTRACT" if any(term in text for term in ("ai evaluation", "rlhf", "coding agent", "model evaluation", "ai trainer", "data annotation")) else "CONVENTIONAL_ENGINEERING"


# Unified on job_pipeline.classify_job_family (one Jev-decided taxonomy).
def classify_remote_role_family(title: str, description: str) -> str:
    return jp.classify_job_family(title, description)


def _remote_type(geo_status: str, engagement_status: str) -> str:
    if engagement_status == "EOR_CONFIRMED": return "EOR_GLOBAL"
    if engagement_status in {"B2B_CONFIRMED", "PLATFORM_CONTRACT_CONFIRMED"}: return "OVERSEAS_CONTRACT"
    if geo_status == "APAC_ELIGIBLE": return "APAC_REMOTE"
    return "GLOBAL_REMOTE" if geo_status in {"INDIA_CONFIRMED", "GLOBAL_CONFIRMED", "GLOBAL_POLICY_CONFIRMED"} else "UNKNOWN"


def _legacy_engagement(status: str) -> str:
    return {"B2B_CONFIRMED": "B2B_CONTRACT", "EOR_CONFIRMED": "EOR", "DIRECT_EMPLOYMENT_CONFIRMED": "DIRECT_EMPLOYMENT", "PLATFORM_CONTRACT_CONFIRMED": "AI_EVAL_CONTRACT"}.get(status, "UNKNOWN")


_INDIA_HQ_CODES = {"IN", "IND", "INDIA", "BHARAT"}
_INDIA_CITIES = (
    "bangalore", "bengaluru", "hyderabad", "chennai", "pune", "mumbai",
    "delhi", "new delhi", "noida", "gurgaon", "gurugram", "kolkata",
    "ahmedabad", "kochi", "cochin", "coimbatore", "jaipur", "lucknow",
    "indore", "nagpur", "surat", "chandigarh", "thiruvananthapuram",
    "trivandrum", "vijayawada", "visakhapatnam", "vizag", "mysore",
    "mysuru", "bhopal", "patna", "bhubaneswar",
)
_INDIA_PAYROLL_MARKERS = (
    "indian payroll", "india payroll", "indian entity", "india entity",
    "indian subsidiary", "india subsidiary", "pf and esi", "tds deduction",
    "indian labour", "indian labor",
)
_INR_TEXT_MARKERS = ("inr", "lpa", "lakh", "lacs", "lac per annum")


def _is_india_hq(company_hq_country: str | None) -> bool:
    if not company_hq_country:
        return False
    return company_hq_country.strip().upper() in _INDIA_HQ_CODES


def _is_indian_company_name(company: str) -> bool:
    low = (company or "").lower()
    if not low:
        return False
    if "india" in low and ("pvt" in low or "private" in low or "ltd" in low or "limited" in low):
        return True
    for suffix in (" india", "(india", "india)"):
        if suffix in low:
            return True
    return False


def _has_inr_markers(*texts: str | None) -> bool:
    combined = f"{' '.join(t or '' for t in texts)}".lower()
    if "₹" in combined:
        return True
    padded = f" {combined} "
    return any(marker in padded for marker in _INR_TEXT_MARKERS)


def _is_india_based_role(*, company: str, location_str: str | None, description: str, comp_text: str | None = None) -> tuple[bool, str]:
    """Foreign-employer-only guard (deterministic plumbing, no regex).

    Global Remote means: worker may sit in India, but the employer, work
    location basis, currency, and payroll must be foreign (overseas B2B /
    invoice contractor or global EOR). India-based roles — Indian HQ,
    Indian subsidiary/office payroll, INR/LPA bands, or India-only
    onsite/hybrid postings — are rejected even when Jev geo says the role
    mentions India (that verdict covers foreign employers hiring in India).
    """
    if _is_indian_company_name(company):
        return True, "INDIAN_SUBSIDIARY_EXCLUDED"
    loc = (location_str or "").lower()
    desc = (description or "").lower()
    comp = (comp_text or "").lower()
    combined = f"{loc} {desc} {comp}"
    if any(marker in combined for marker in _INDIA_PAYROLL_MARKERS):
        return True, "INDIAN_SUBSIDIARY_EXCLUDED"
    if _has_inr_markers(location_str, description, comp_text):
        return True, "INR_COMPENSATION_REJECTED"
    mentions_india_place = ("india" in loc) or any(city in loc for city in _INDIA_CITIES)
    if mentions_india_place:
        work_mode_india_onsite = any(
            token in combined
            for token in ("onsite", "on-site", "on site", "hybrid", "work from office", "wfo", "office in india", "india office")
        )
        city_in_location = any(city in loc for city in _INDIA_CITIES)
        # "Remote - India" / "Remote in India" for a foreign employer stays
        # allowed (worker location). A named Indian city posting tied to
        # office presence, or India-only onsite/hybrid, is India-based.
        if city_in_location and work_mode_india_onsite:
            return True, "INDIA_BASED_ROLE_EXCLUDED"
        if "india only" in combined or "only in india" in combined or "only india" in combined:
            return True, "INDIA_BASED_ROLE_EXCLUDED"
    return False, ""


def evaluate_remote_eligibility(title: str, description: str, company: str, company_hq_country: str | None, location_str: str | None, compensation: dict[str, Any], is_open: bool, geo_eligibility: dict[str, Any] | None = None, compensation_text: str | None = None, profile: dict[str, Any] | None = None, *, precomputed_verdicts: dict[str, Any] | None = None) -> dict[str, Any]:
    policy = load_remote_policy()
    geo = geo_eligibility or evaluate_geo_eligibility(description=description, location_str=location_str, posting_url="https://invalid.local", checked_at=jp.iso_now(), precomputed_verdicts=precomputed_verdicts, profile=profile)
    reasons: list[str] = []
    if policy["hard_gates"].get("require_non_india_hq") and _is_india_hq(company_hq_country): reasons.append("INDIAN_HQ_EMPLOYER_EXCLUDED")
    india_based, india_reason = _is_india_based_role(company=company, location_str=location_str, description=description, comp_text=compensation_text)
    if policy["hard_gates"].get("reject_india_based_roles") and india_based and india_reason not in reasons:
        reasons.append(india_reason)
    if policy["hard_gates"].get("reject_inr_salary") and compensation.get("currency") == "INR" and "INR_COMPENSATION_REJECTED" not in reasons: reasons.append("INR_COMPENSATION_REJECTED")
    allowed_currencies = set(policy["compensation_rules"].get("allowed_currencies", []))
    cur = compensation.get("currency")
    if cur is not None and policy["hard_gates"].get("require_foreign_currency") and cur not in allowed_currencies:
        reasons.append("FOREIGN_CURRENCY_UNVERIFIED")
    unresolved_questions = ["Confirm foreign-currency compensation with employer."] if cur is None else []
    family = classify_remote_role_family(title, description) if precomputed_verdicts is None else precomputed_verdicts.get("family") or "UNKNOWN"
    level = jp.classify_level(title, description, precomputed_verdicts=precomputed_verdicts)
    if family not in TARGET_REMOTE_FAMILIES: reasons.append(f"NON_TARGET_JOB_FAMILY:{family}")
    targets = (profile or {}).get("candidate", {}).get("employment", {}).get("target_levels") or list(TARGET_REMOTE_LEVELS)
    if level not in {jp.normalize_level(x) for x in targets} and "ALL" not in targets: reasons.append(f"SENIORITY_NOT_TARGETED:{level}")
    modes = (profile or {}).get("candidate", {}).get("search_preferences", {}).get("work_modes", [])
    if modes and "remote" not in modes: reasons.append("WORK_MODE_NOT_TARGETED")
    if geo["status"] not in set(policy["application_thresholds"]["eligible_geo_statuses"]): reasons.append("REMOTE_SCOPE_UNKNOWN" if geo["status"] == "UNKNOWN" else "REGION_RESTRICTED")
    if not is_open: reasons.append("REQUISITION_NOT_OPEN")
    foreign_employer_fail = any(r in reasons for r in ("INDIAN_HQ_EMPLOYER_EXCLUDED", "INDIAN_SUBSIDIARY_EXCLUDED", "INDIA_BASED_ROLE_EXCLUDED"))
    return {"overall": "PASS" if not reasons else "FAIL", "non_india_hq": "FAIL" if "INDIAN_HQ_EMPLOYER_EXCLUDED" in reasons else "PASS", "foreign_employer": "FAIL" if foreign_employer_fail else "PASS", "foreign_currency": "PASS" if (compensation.get("currency") in allowed_currencies or compensation.get("currency") is None) else "FAIL", "remote_eligibility": "PASS" if geo["status"] in set(policy["application_thresholds"]["eligible_geo_statuses"]) else "FAIL", "role_family": "PASS" if family in TARGET_REMOTE_FAMILIES else "FAIL", "seniority": "PASS" if level in TARGET_REMOTE_LEVELS else "FAIL", "live_requisition": "PASS" if is_open else "FAIL", "reasons": sorted(set(reasons)), "evidence": geo["evidence"], "unresolved_questions": unresolved_questions if cur is None else []}


def _freshness_score(posted_at: str | None) -> int:
    if not posted_at: return 3
    try: age = (dt.date.today() - dt.date.fromisoformat(posted_at)).days
    except ValueError: return 3
    return 10 if age <= 7 else 7 if age <= 30 else 4 if age <= 60 else 1


def score_remote_record(record: dict[str, Any], profile: dict[str, Any], policy: dict[str, Any] | None = None, use_jev: bool = True, *, precomputed_verdicts: dict[str, Any] | None = None) -> dict[str, Any]:
    text = f"{record['title']} {record.get('description_text', '')}".lower()
    matched = [term for term in jp._candidate_terms(profile) if len(term) >= 3 and term.lower() in text]
    claims = [claim["claim_id"] for claim in profile["candidate"]["verified_claims"] if any(term.lower() in text for term in claim.get("technologies", []) if len(term) >= 3)]
    jev_fit = None
    try:
        jev_fit = precomputed_verdicts.get("fit") if precomputed_verdicts is not None else (
            jp.score_role_fit_jev(record.get('title',''), record.get('description_text',''), profile) if use_jev else None
        )
    except Exception:
        jev_fit = None
    if jev_fit is not None:
        role_score, jev_reason = jev_fit
    else:
        role_score, jev_reason = 0, "Role-fit analysis unavailable."
    geo, engagement, comp = record.get("geo_eligibility") or {}, record.get("engagement") or {}, record.get("compensation_details") or {}
    geo_score = {"RESIDENCE_CONFIRMED": 18, "INDIA_CONFIRMED": 18, "GLOBAL_CONFIRMED": 18, "GLOBAL_POLICY_CONFIRMED": 14, "APAC_ELIGIBLE": 12}.get(geo.get("status"), 0)
    eng_score = {"B2B_CONFIRMED": 7, "EOR_CONFIRMED": 6, "PLATFORM_CONTRACT_CONFIRMED": 5, "DIRECT_EMPLOYMENT_CONFIRMED": 4}.get(engagement.get("status"), 0)
    annual = comp.get("annualized_usd_minimum") or 0.0
    comp_score = 0 if comp.get("is_localized_band") else (6 if comp.get("evidence_status") != "STATED" else 20 if annual >= 250000 else 17 if annual >= 180000 else 13 if annual >= 130000 else 9 if annual >= 100000 else 4)
    level = jp.normalize_level(record.get("level", "UNKNOWN"))
    targets = profile.get("candidate", {}).get("employment", {}).get("target_levels") or list(TARGET_REMOTE_LEVELS)
    seniority = 10 if level in {jp.normalize_level(x) for x in targets} or "ALL" in targets else 0
    channel = 5 if record.get("channel") in {"Employee Referral"} else 2
    freshness = _freshness_score(record.get("posted_at"))
    components = {"role_and_domain_fit": {"score": role_score, "reason": (jev_reason + f" Matched terms: {', '.join(matched[:8]) or 'none'}." if jev_reason else f"Matched terms: {', '.join(matched[:8]) or 'none'}.")}, "geographic_and_engagement_confidence": {"score": min(25, geo_score + eng_score), "reason": f"Geography: {geo.get('status', 'UNKNOWN')}; engagement: {engagement.get('status', 'UNKNOWN')}."}, "compensation_confidence_and_value": {"score": comp_score, "reason": f"Stated annual minimum: ${annual:,.0f} USD equivalent." if annual else "Compensation is unknown, localized, or not defensibly applicable."}, "seniority_fit": {"score": seniority, "reason": f"Classified level is {level}."}, "channel_advantage": {"score": channel, "reason": f"Channel: {record.get('channel', 'Direct Remote Application')}."}, "freshness": {"score": freshness, "reason": f"Posting date: {record.get('posted_at') or 'unknown'}."}}
    try:
        from resume_similarity import resume_similarity as _resume_similarity
        similarity = _resume_similarity(record.get("title", ""), record.get("description_text", ""), profile)
    except Exception:
        similarity = {"score": 0.0, "cosine": 0.0, "overlap_terms": [], "method": "unavailable"}
    return {"score": sum(item["score"] for item in components.values()), "components": components, "matched_claim_ids": sorted(set(claims)), "matched_terms": matched, "resume_similarity": similarity}


REMOTE_VERDICTS = ("seniority", "fit", "engagement", "family", "geo", "comp")


def analyze_remote_postings(leads: list[dict[str, Any]], profile: dict[str, Any], *, include_link: bool = False) -> list[dict[str, Any] | None]:
    provider = jp.analysis_provider()
    if provider == "off":
        return [{} for _ in leads]
    if provider not in jp.CLI_ANALYSIS_PROVIDERS:
        return [None for _ in leads]
    postings = []
    for lead in leads:
        description = lead.get("description") or ""
        policy = lead.get("company_global_policy")
        postings.append({
            "title": lead.get("title", "Software Engineer"), "description": description,
            "company": lead.get("company"), "location": lead.get("location", "Remote"),
            "source_name": lead.get("source_name"), "apply_url": lead.get("apply_url"),
            "comp_text": lead.get("compensation_text") or description,
            "policy_text": policy.get("text", "") if isinstance(policy, dict) else policy,
        })
    want = REMOTE_VERDICTS + (("link",) if include_link else ())
    return jp.cli_posting_verdicts(postings, profile=profile, want=want)


def make_remote_record(*, company: str, company_hq_country: str | None, requisition_id: str | None, title: str, location_str: str | None, apply_url: str, description: str, profile: dict[str, Any], source_name: str, compensation_text: str | None = None, stated_currency: str | None = None, stated_interval: str | None = None, min_amount: float | None = None, max_amount: float | None = None, is_localized_band: bool = False, posted_at: str | None = None, company_global_policy: str | dict[str, str] | None = None, audit_override: dict[str, Any] | None = None, opportunity_type: str = "EXACT_REQUISITION", platform_contract: bool = False, precomputed_verdicts: dict[str, Any] | None = None) -> dict[str, Any]:
    """Construct a canonical remote record without fabricating evidence."""
    policy = load_remote_policy(); audit = audit_override or audit_remote_url(apply_url)
    provider = jp.analysis_provider()
    if precomputed_verdicts is None and provider in jp.CLI_ANALYSIS_PROVIDERS:
        policy_text = company_global_policy.get("text", "") if isinstance(company_global_policy, dict) else company_global_policy
        precomputed_verdicts = jp.cli_posting_verdicts([{
            "title": title, "description": description, "company": company, "location": location_str,
            "source_name": source_name, "apply_url": apply_url, "comp_text": compensation_text or description,
            "policy_text": policy_text,
        }], profile=profile, want=REMOTE_VERDICTS)[0]
    elif jp.jev_enabled():
        try:
            jp.jev_verdicts(title, description, location=location_str, source_name=source_name, profile=profile, company=company, comp_text=(compensation_text or description), want=("seniority", "fit", "engagement", "family", "geo", "comp"))
        except Exception:
            pass
    checked = audit.get("checked_at") or jp.iso_now(); final_url = audit.get("final_url") or jp.canonicalize_url(apply_url)
    quality = audit.get("link_quality") or classify_link_quality(apply_url, final_url)
    if opportunity_type != "EXACT_REQUISITION": quality = "GENERIC_CAREER_PAGE" if opportunity_type == "GENERIC_CAREER_PAGE" else "UNKNOWN"
    geo = evaluate_geo_eligibility(description=description, location_str=location_str, posting_url=final_url, checked_at=checked, company_global_policy=company_global_policy, profile=profile, precomputed_verdicts=precomputed_verdicts)
    engagement = classify_engagement(description=description, location_str=location_str, posting_url=final_url, checked_at=checked, source_name=source_name, platform_contract=platform_contract, title=title, precomputed_verdicts=precomputed_verdicts)
    comp = calculate_gross_compensation(compensation_text, stated_currency, stated_interval, min_amount, max_amount, is_localized_band or geo["status"] == "REGION_RESTRICTED", geo["status"], policy, description, precomputed_verdicts=precomputed_verdicts)
    is_open = audit.get("status") == "OPEN" and quality == "EXACT_REQUISITION"
    eligibility = evaluate_remote_eligibility(title, description, company, company_hq_country, location_str, comp, is_open, geo, compensation_text, profile=profile, precomputed_verdicts=precomputed_verdicts)
    family = classify_remote_role_family(title, description) if precomputed_verdicts is None else precomputed_verdicts.get("family") or "UNKNOWN"
    level = jp.classify_level(title, description, precomputed_verdicts=precomputed_verdicts)
    if provider != "jev" and (
        audit.get("analysis_unverified")
        or not {"seniority", "fit", "family", "geo"}.issubset(precomputed_verdicts or {})
    ):
        eligibility["overall"] = "FAIL"
        eligibility["reasons"].append("POSTING_ANALYSIS_UNVERIFIED")
    record = JobRecord.observation(
        identity=remote_identity(company, company_hq_country, final_url),
        company=company, legal_employer_name=None, requisition_id=requisition_id,
        title=title, job_family=family, location=location_str or "Remote", level=level,
        channel="Direct Remote Application", exact_apply_url=jp.canonicalize_url(final_url),
        link_quality=quality, posting_status=audit.get("status", "UNVERIFIED"),
        posted_at=normalize_posted_at(posted_at), checked_at=checked,
        audit={"checked_at": checked, "result": audit.get("status", "UNVERIFIED"), "source": source_name, "final_url": final_url, "detail": audit.get("detail", "")},
        eligibility=JobRecord.remote_eligibility(eligibility),
        sponsorship={"status": "NOT_APPLICABLE_REMOTE", "visa_sponsorship": {"status": "UNKNOWN"}, "offshore_hiring": {"status": "ACCEPTS" if geo["status"] in set(policy["application_thresholds"]["eligible_geo_statuses"]) else "UNKNOWN"}, "relocation_assistance": {"status": "NOT_PROVIDED"}, "employer_capability": {"status": "UNKNOWN", "legal_employer_verified": False}, "evidence": geo["evidence"] + engagement["evidence"], "unresolved_questions": ["Confirm final contract, payroll, currency, and tax treatment before acceptance."]},
        hard_disqualifiers=eligibility["reasons"],
        salary={"currency": comp["currency"], "interval": comp["rate_interval"], "minimum": comp["min_amount"], "maximum": comp["max_amount"]},
        description=description, source={"name": source_name, "checked_at": checked},
        extensions={
            "legal_employer_country": None, "company_hq_country": company_hq_country,
            "worker_country": profile.get("candidate", {}).get("identity", {}).get("current_country") or None, "paying_entity": None, "engagement_intermediary": None,
            "track": "GLOBAL_REMOTE", "opportunity_type": opportunity_type,
            "geo_eligibility": geo, "engagement": engagement,
            "remote_details": {"remote_type": _remote_type(geo["status"], engagement["status"]), "engagement_model": _legacy_engagement(engagement["status"]), "residence_eligible": bool(profile.get("candidate", {}).get("identity", {}).get("current_country")) and geo["status"] in set(policy["application_thresholds"]["eligible_geo_statuses"]), **({"india_eligible": geo["status"] in set(policy["application_thresholds"]["eligible_geo_statuses"])} if str(profile.get("candidate", {}).get("identity", {}).get("current_country", "")).upper() in {"IN", "INDIA"} else {}), "company_hq_country": company_hq_country or "UNKNOWN", "category": classify_remote_category(title, description, company)},
            "compensation_details": comp,
        },
    )
    fit = score_remote_record(record, profile, policy, precomputed_verdicts=precomputed_verdicts)
    eligible = bool(opportunity_type == "EXACT_REQUISITION" and quality == "EXACT_REQUISITION" and record["posting_status"] == "OPEN" and eligibility["overall"] == "PASS" and not record["hard_disqualifiers"] and fit["score"] >= float(policy["application_thresholds"]["minimum_fit_score"]))
    return JobRecord.finalize(
        record, fit=fit, eligible=eligible, reasons=record["hard_disqualifiers"], source=source_name,
        decision_extra={"annualized_usd": comp.get("annualized_usd_estimate")},
    )


def verify_stage2_appends(records: list[dict[str, Any]], profile: dict[str, Any], policy: dict[str, Any] | None = None, max_workers: int = 10) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Verify Stage-2 Jev appends: live-audit, keep full text, recompute real verdicts.

    Targets eligible records WITHOUT posting text (agent claims, never audited).
    CLOSED or region-restricted roles become ineligible (factual corrections);
    the rest keep their place with real fit/geo/engagement evidence instead of
    heuristic scores. Coverage is preserved; trust is earned.
    Returns (records, stats).
    """
    import concurrent.futures as _cf
    policy = policy or load_remote_policy()
    try:
        threshold = float(policy["application_thresholds"].get("minimum_fit_score", 0))
    except (TypeError, ValueError):
        threshold = 0.0
    eligible_geo = set(policy["application_thresholds"].get("eligible_geo_statuses", []))
    targets = [r for r in records if isinstance(r, dict) and r.get("application_eligible") is True and not (r.get("description_text") or "").strip()]
    stats = {"checked": 0, "verified": 0, "closed": 0, "failed_gates": 0, "unverified": 0}
    # Idempotent schema normalization for legacy thin appends (already
    # ineligible or previously processed): ensure every record carries the
    # full schema keys so API consumers never see half-shaped records.
    for rec in records:
        if not isinstance(rec, dict):
            continue
        if not (rec.get("description_text") or "").strip() and ("geo_eligibility" not in rec or "engagement" not in rec):
            JobRecord.ensure_remote_evidence(rec)
    if not targets:
        return records, stats

    def _verify(rec: dict[str, Any], prepared_audit: dict[str, Any] | None = None, verdicts: dict[str, Any] | None = None) -> str:
        url = rec.get("exact_apply_url") or ""
        audit = prepared_audit if prepared_audit is not None else audit_remote_url(url)
        checked = audit.get("checked_at") or jp.iso_now()
        final_url = audit.get("final_url") or jp.canonicalize_url(url)
        rec["audit"] = {"checked_at": checked, "result": audit.get("status", "UNVERIFIED"), "source": "stage2-verification", "final_url": final_url, "detail": audit.get("detail", "")}
        rec["last_checked_at"] = checked
        title = rec.get("title") or "Software Engineer"
        company = rec.get("company") or "Unknown"
        location = rec.get("location") or "Remote"
        source = rec.get("channel") or "stage2-verification"
        status = audit.get("status", "UNVERIFIED")
        text = (audit.get("page_text") or "").strip() if status == "OPEN" else ""
        if status != "OPEN" or not text:
            # An inconclusive audit or absent posting text cannot establish eligibility.
            JobRecord.mark_unavailable(rec, status, checked)
            if audit.get("analysis_unverified"):
                rec["hard_disqualifiers"].append("POSTING_ANALYSIS_UNVERIFIED")
            return "closed" if status == "CLOSED" else "unverified"
        # One unified Jev call warms seniority+fit+engagement for everything below.
        if verdicts is None and jp.jev_enabled():
            try:
                jp.jev_verdicts(title, text, location=location, source_name=source, profile=profile, want=("seniority", "fit", "engagement"))
            except Exception:
                pass
        rec["description_text"] = text
        geo = evaluate_geo_eligibility(description=text, location_str=location, posting_url=final_url, checked_at=checked, precomputed_verdicts=verdicts, profile=profile)
        rec["geo_eligibility"] = geo
        engagement = classify_engagement(description=text, location_str=location, posting_url=final_url, checked_at=checked, source_name=source, title=title, precomputed_verdicts=verdicts)
        rec["engagement"] = engagement
        family = classify_remote_role_family(title, text) if verdicts is None else verdicts.get("family") or "UNKNOWN"
        level = jp.classify_level(title, text, precomputed_verdicts=verdicts)
        rec["job_family"] = family
        rec["level"] = level
        comp = rec.get("compensation_details") or {}
        quality = audit.get("link_quality") or rec.get("link_quality", "UNKNOWN")
        rec["link_quality"] = quality
        is_open = audit.get("status") == "OPEN" and quality == "EXACT_REQUISITION"
        rec["posting_status"] = "OPEN" if is_open else audit.get("status", "UNVERIFIED")
        comp_text = (rec.get("compensation_details") or {}).get("stated_rate") or ""
        eligibility = evaluate_remote_eligibility(title, text, company, rec.get("company_hq_country"), location, comp, is_open, geo, comp_text, profile=profile, precomputed_verdicts=verdicts)
        if verdicts is not None and not {"seniority", "fit", "family", "geo"}.issubset(verdicts):
            eligibility["overall"] = "FAIL"
            eligibility["reasons"].append("POSTING_ANALYSIS_UNVERIFIED")
        rec["eligibility"] = JobRecord.remote_eligibility(eligibility)
        rec["remote_details"] = {"remote_type": _remote_type(geo["status"], engagement["status"]), "engagement_model": _legacy_engagement(engagement["status"]), "india_eligible": geo["status"] in eligible_geo, "company_hq_country": rec.get("company_hq_country") or "UNKNOWN", "category": classify_remote_category(title, text, company)}
        rec["fit"] = score_remote_record(rec, profile, policy, precomputed_verdicts=verdicts)
        hard = sorted(set(eligibility["reasons"]))
        rec["hard_disqualifiers"] = hard
        eligible = bool(is_open and eligibility["overall"] == "PASS" and not hard and rec["fit"]["score"] >= threshold)
        rec["application_eligible"] = eligible
        rec.setdefault("decision_history", []).append(JobRecord.decision_event(
            rec, checked_at=checked, source="stage2-verification", reasons=hard,
            sponsorship_status="NOT_APPLICABLE_REMOTE",
            extra={"annualized_usd": comp.get("annualized_usd_estimate")},
        ))
        return "verified" if eligible else "failed_gates"

    audits = [None for _ in targets]
    assessments = [None for _ in targets]
    if jp.analysis_provider() != "jev":
        audits = audit_remote_urls([rec.get("exact_apply_url") or "" for rec in targets])
        open_rows = [index for index, audit in enumerate(audits) if audit.get("status") == "OPEN" and audit.get("page_text")]
        verdict_rows = analyze_remote_postings([
            {**targets[index], "description": audits[index]["page_text"], "apply_url": audits[index]["final_url"]}
            for index in open_rows
        ], profile)
        for index, row in zip(open_rows, verdict_rows):
            assessments[index] = row

    from contextvars import copy_context
    with _cf.ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(copy_context().run, _verify, rec, audit, verdicts): rec for rec, audit, verdicts in zip(targets, audits, assessments)}
        for fut in _cf.as_completed(futs):
            try:
                outcome = fut.result()
            except Exception:
                outcome = "unverified"
            stats["checked"] += 1
            stats[outcome] = stats.get(outcome, 0) + 1
    if jp.jev_enabled():
        jp.jev_cache_save()
    return records, stats
