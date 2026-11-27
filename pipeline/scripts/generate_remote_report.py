#!/usr/bin/env python3
"""Evidence-first Markdown reports for global remote discovery."""

from __future__ import annotations

from typing import Any


GEO_LABELS = {
    "INDIA_CONFIRMED": "India confirmed",
    "GLOBAL_CONFIRMED": "Global role confirmed",
    "GLOBAL_POLICY_CONFIRMED": "Company global policy",
    "APAC_ELIGIBLE": "APAC eligible",
    "REGION_RESTRICTED": "Region restricted",
    "UNKNOWN": "Geography unverified",
}
ENGAGEMENT_LABELS = {
    "B2B_CONFIRMED": "B2B confirmed",
    "EOR_CONFIRMED": "EOR confirmed",
    "DIRECT_EMPLOYMENT_CONFIRMED": "Direct employment",
    "PLATFORM_CONTRACT_CONFIRMED": "Platform contract",
    "ENGAGEMENT_FLEXIBLE": "Flexible engagement",
    "UNKNOWN": "Engagement unknown",
}


def _md(value: Any) -> str:
    # ASCII-only placeholders: some viewers render em-dashes as boxes,
    # which makes empty cells look like corrupt data.
    return str(value or "-").replace("|", "\\|").replace("\n", " ")


def _geo(job: dict[str, Any]) -> str:
    return GEO_LABELS.get((job.get("geo_eligibility") or {}).get("status"), "Geography unverified")


def _engagement(job: dict[str, Any]) -> str:
    return ENGAGEMENT_LABELS.get((job.get("engagement") or {}).get("status"), "Engagement unknown")


def _evidence_excerpt(job: dict[str, Any]) -> str:
    evidence = (job.get("geo_eligibility") or {}).get("evidence", []) + (job.get("engagement") or {}).get("evidence", [])
    if not evidence:
        return "No evidence excerpt recorded"
    item = evidence[0]
    return _md(item.get("excerpt") or item.get("summary"))


def format_markdown_report(jobs: list[dict[str, Any]], run_date: str, previous_keys: set[str] | None = None) -> str:
    """Report application-ready records and retain links that need analysis review."""
    verified = [job for job in jobs if job.get("application_eligible")]
    very_high = sum(bool((job.get("compensation_details") or {}).get("is_very_high_pay")) for job in verified)
    lines = [
        "# Global Remote Job Search - Evidence-Verified Roles",
        "",
        f"> **Run date:** {run_date} | **Verified application-ready roles:** {len(verified)} | **Very high pay:** {very_high}",
        "> Application-ready roles have a live exact-requisition audit and evidence compatible with the configured residence.",
        "",
        "## Application-ready roles",
        "",
        "| # | Company | Role | Level | Location | Geographic evidence | Engagement | Compensation | Fit | Exact link |",
        "|---:|---|---|---|---|---|---|---|---:|---|",
    ]
    for index, job in enumerate(verified, 1):
        comp = (job.get("compensation_details") or {}).get("formatted_compensation", "Compensation not stated")
        lines.append(
            f"| {index} | {_md(job.get('company'))} | {_md(job.get('title'))} | {_md(job.get('level'))} | "
            f"{_md(job.get('location'))} | {_md(_geo(job))} | {_md(_engagement(job))} | {_md(comp)} | "
            f"{(job.get('fit') or {}).get('score', 0)} | [Apply]({_md(job.get('exact_apply_url'))}) |"
        )
    if not verified:
        lines.extend(["| - | No role passed every evidence gate. | - | - | - | - | - | - | - | - |", "", "> No role was added merely to meet a target count."])
    needs_review = [
        job for job in jobs if "POSTING_ANALYSIS_UNVERIFIED" in (job.get("hard_disqualifiers") or [])
    ]
    if needs_review:
        lines.extend(["", f"## Pending analysis review ({len(needs_review)})", ""])
        for job in needs_review:
            lines.append(f"- {_md(job.get('company'))} · [{_md(job.get('title'))}]({_md(job.get('exact_apply_url'))})")
    lines.extend([
        "",
        "## Evidence and compliance note",
        "",
        "> Overseas contractor tax, GST/export-of-services, invoicing, and withholding treatment depend on the final contract and professional advice. Do not assume Section 44ADA, LUT, or W-8BEN eligibility.",
        "> Hourly annualization is a model, not guaranteed billable income. Regional salary bands are applicability must be confirmed.",
        "",
        "## Evidence excerpts",
        "",
    ])
    for job in verified[:10]:
        lines.append(f"- **{_md(job.get('company'))} - {_md(job.get('title'))}:** {_evidence_excerpt(job)}")
    return "\n".join(lines)
