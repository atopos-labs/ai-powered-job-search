#!/usr/bin/env python3
"""Unified Global Remote & High-Paying Contractor Discovery Orchestrator.

Orchestrates multi-pass discovery across Hacker News (thread 49522897 & Who Is Hiring),
Himalayas, Jobicy, Braintrust freelance contracts, We Work Remotely, and direct ATS feeds. Applies strict gating,
standardized compensation normalization, 'Very High Pay' tiering, and merges into the
central registry.
"""

from __future__ import annotations

from workspace_runtime import runtime_pipeline, initialize_workspace
initialize_workspace()

import typer
try:
    from .cli_support import run_cli, cli_error, Seniority
except ImportError:
    from cli_support import run_cli, cli_error, Seniority

import datetime as dt
import sys
from pathlib import Path
from typing import Any

# Ensure local imports work
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import job_pipeline as jp
import remote_pipeline as rp
import ingest as ingest_layer
from candidate_config import load_candidate_profile
from scrapers.hn_thread_miner import find_latest_who_is_hiring_thread, mine_hn_thread
from scrapers.global_remote_scrapers import fetch_all_global_remote_leads

# Ensure UTF-8 output on Windows
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = SCRIPT_DIR.parent.parent
CONFIG_DIR = runtime_pipeline() / "config"
DATA_DIR = runtime_pipeline()
JOBS_DIR = DATA_DIR / "jobs"
RUNS_DIR = DATA_DIR / "searches" / "runs"
REGISTRY_PATH = DATA_DIR / "jobs" / "registry" / "jobs.json"


def load_registry() -> dict[str, Any]:
    if REGISTRY_PATH.exists():
        return jp.read_json(REGISTRY_PATH)
    return {"version": "2.0.0", "updated_at": None, "records": {}}


def contract_first_sort_key(policy: dict[str, Any]):
    """Sort key putting invoice-based contracts first (policy-gated ranking).

    Contract tier comes from the Jev engagement verdict, never keywords.
    Non-contract roles (payroll, EOR, UNKNOWN) keep their existing relative
    order below contracts — they are demoted, never filtered out.
    """
    focus = policy.get("engagement_focus") or {}
    prefer = focus.get("prefer_contract", True)
    contract_statuses = set(focus.get("contract_statuses") or ["B2B_CONFIRMED", "PLATFORM_CONTRACT_CONFIRMED"])

    def sort_key(rec: dict[str, Any]) -> tuple[int, int, float, float]:
        comp = rec.get("compensation_details") or {}
        is_vhp = 1 if comp.get("is_very_high_pay") else 0
        annualized_usd = comp.get("annualized_usd_minimum") or 0.0
        fit_score = (rec.get("fit") or {}).get("score") or 0.0
        eng = (rec.get("engagement") or {}).get("status", "UNKNOWN")
        is_contract = 1 if prefer and eng in contract_statuses else 0
        return (is_contract, is_vhp, annualized_usd, fit_score)

    return sort_key


def run_remote_discovery(
    hn_thread_id: int = 49522897,
    date_str: str | None = None,
    level: str = "ALL",
    persist: bool = True,
    audit_rejections: bool = False,
    audit_id: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Discover leads, then audit only evidence-compatible exact requisitions."""
    today = date_str or dt.date.today().isoformat()
    profile = load_candidate_profile(CONFIG_DIR)
    policy = rp.load_remote_policy()
    audit_path = ingest_layer.role_audit_path("REMOTE", audit_id) if audit_rejections and persist else None
    audit_count = 0
    if audit_path is not None:
        ingest_layer.initialize_role_audit(audit_path)
        print(f"[ROLE_AUDIT] Recording every remote Stage 1 role decision: {audit_path}", flush=True)

    print(f"\n================================================================================")
    print(f"[*] STARTING GLOBAL REMOTE JOB DISCOVERY ({today})")
    print("No result target; evidence and diversity gates determine retained roles")
    print(f"Mandatory Source: HN Thread {hn_thread_id}")
    print(f"================================================================================\n")

    all_raw_leads: list[dict[str, Any]] = []

    # Accurate staged progress: 3 collect passes (HN base, HN latest, boards/ATS).
    print(f"[PLAN] COLLECT total=3", flush=True)
    print(f"[PROGRESS] COLLECT 0% (0/3)", flush=True)

    # Pass 1: Hacker News Dedicated Thread
    print(f"--- [PASS 1] Mining Hacker News Thread {hn_thread_id} ---")
    hn_leads = mine_hn_thread(hn_thread_id)
    all_raw_leads.extend(hn_leads)
    print(f"[PROGRESS] COLLECT 33% (1/3)", flush=True)
    latest_hn_thread = find_latest_who_is_hiring_thread()
    if latest_hn_thread and latest_hn_thread != hn_thread_id:
        print(f"--- [PASS 1B] Mining latest HN Who Is Hiring thread {latest_hn_thread} ---")
        all_raw_leads.extend(mine_hn_thread(latest_hn_thread))
    print(f"[PROGRESS] COLLECT 66% (2/3)", flush=True)

    # Pass 2: Global Remote Aggregators & Direct ATS
    print(f"\n--- [PASS 2] Querying Global Remote Boards & Direct ATS ---")
    board_leads = fetch_all_global_remote_leads()
    all_raw_leads.extend(board_leads)
    print(f"[PROGRESS] COLLECT 100% (3/3)", flush=True)

    print(f"\nTotal raw leads aggregated across all passes: {len(all_raw_leads)}")

    # Preliminary gates are local and cheap. They intentionally do not create
    # eligible records: only the next pass can set OPEN after a URL audit.
    print(f"\n--- [PASS 3] Preliminary Evidence Gates ---")
    preliminary_records: list[dict[str, Any]] = []
    source_coverage: dict[str, dict[str, Any]] = {}

    # 3a. Cheap structural pre-filter FIRST (no Jev, no record construction):
    # dedupe by URL, then keep only requisition-shaped links. Jev runs once
    # on survivors in 3b instead of on the full raw feed.
    _NON_ENG_TITLE_WORDS = ("designer", "paralegal", "assistant", "support specialist", "account", "sales", "marketing", "hr ", "human resources", "scheduler", "technician", "nurse", "doctor")
    candidates: list[dict[str, Any]] = []
    _seen_urls: set[str] = set()
    for lead in all_raw_leads:
        _u = (lead.get("apply_url") or "").strip()
        if not _u:
            audit_count += int(ingest_layer.append_role_audit(
                audit_path, run_id=audit_id, country_code="REMOTE", lead=lead,
                decision="DROPPED", stage="structural_gate", reasons=["missing_apply_url"],
            ))
            continue
        if _u in _seen_urls:
            audit_count += int(ingest_layer.append_role_audit(
                audit_path, run_id=audit_id, country_code="REMOTE", lead=lead,
                decision="DROPPED", stage="deduplication", reasons=["duplicate_url"],
            ))
            continue
        _seen_urls.add(_u)
        source_coverage.setdefault(lead.get("source_name", "Remote Scraper"), {
            "source": lead.get("source_name", "Remote Scraper"), "status": "SEARCHED", "raw_leads": 0,
            "exact_roles": 0, "open_roles": 0, "geo_eligible": 0,
            "b2b_confirmed": 0, "final_retained": 0, "error": None,
        })["raw_leads"] += 1
        _ti = (lead.get("title") or "").lower()
        if any(k in _ti for k in _NON_ENG_TITLE_WORDS):
            audit_count += int(ingest_layer.append_role_audit(
                audit_path, run_id=audit_id, country_code="REMOTE", lead=lead,
                decision="DROPPED", stage="structural_gate", reasons=["non_engineering_title_excluded"],
            ))
            continue
        if jp.analysis_provider() != "jev":
            candidates.append(lead)
            continue
        quality = rp.classify_link_quality(_u)
        if quality != "EXACT_REQUISITION":
            audit_count += int(ingest_layer.append_role_audit(
                audit_path, run_id=audit_id, country_code="REMOTE", lead=lead,
                decision="DROPPED", stage="structural_gate", reasons=[f"link_quality:{quality}"],
            ))
            continue
        candidates.append(lead)

    # 3b. ONE unified Jev warm over survivors (single pool, one call per role
    # for every verdict the gates need: level, fit, engagement, family, geo, pay).
    verdict_rows = rp.analyze_remote_postings(candidates, profile, include_link=True)
    if jp.jev_enabled() and candidates:
        try:
            jp.preclassify_roles_jev(
                [(lead.get("title", "Software Engineer"), lead.get("description", ""), lead.get("location", "Remote"), lead.get("source_name", "Remote Scraper"), lead.get("compensation_text")) for lead in candidates],
                profile=profile, max_workers=8, timeout_seconds=30.0,
                want=("seniority", "fit", "engagement", "family", "geo", "comp"),
            )
        except Exception as _e:
            print(f"[JEV] Preclassify skipped due to error: {_e}", flush=True)

    # 3c. Semantic gates (cache-hot: level/fit/engagement verdicts already warmed).
    _gate_total = len(candidates)
    _gate_step = max(1, _gate_total // 20)
    review_records: list[dict[str, Any]] = []
    print(f"[PLAN] GATES total={_gate_total}", flush=True)
    print(f"[PROGRESS] STAGE1_GATES 0% (0/{_gate_total})", flush=True)
    for _gidx, lead in enumerate(candidates):
        if _gidx % _gate_step == 0 or _gidx + 1 == _gate_total:
            print(f"[PROGRESS] STAGE1_GATES {int(_gidx*100/max(1,_gate_total))}% ({_gidx}/{_gate_total})", flush=True)
        apply_url = lead.get("apply_url") or ""

        company = lead.get("company", "Unknown")
        title = lead.get("title", "Software Engineer")
        loc = lead.get("location", "Remote")
        desc = lead.get("description", "")
        comp_text = lead.get("compensation_text")
        min_amt = lead.get("min_amount")
        max_amt = lead.get("max_amount")
        currency = lead.get("currency")
        source_name = lead.get("source_name", "Remote Scraper")
        req_id = lead.get("requisition_id")
        posted_at = lead.get("posted_at")

        source_row = source_coverage.setdefault(source_name, {
            "source": source_name, "status": "SEARCHED", "raw_leads": 0,
            "exact_roles": 0, "open_roles": 0, "geo_eligible": 0,
            "b2b_confirmed": 0, "final_retained": 0, "error": None,
        })
        # raw_leads already counted in the 3a structural pre-filter; no recount here.
        # URL auditing is intentionally deferred until all non-network gates pass.
        record = rp.make_remote_record(
            company=company,
            company_hq_country=lead.get("company_hq_country"),
            requisition_id=req_id,
            title=title,
            location_str=loc,
            apply_url=apply_url,
            description=desc,
            profile=profile,
            source_name=source_name,
            compensation_text=comp_text,
            stated_currency=currency,
            min_amount=min_amt,
            max_amount=max_amt,
            posted_at=posted_at,
            company_global_policy=lead.get("company_global_policy"),
            opportunity_type=lead.get("opportunity_type", "EXACT_REQUISITION"),
            platform_contract=bool(lead.get("platform_contract")),
            audit_override={
                "status": "UNVERIFIED",
                "link_quality": verdict_rows[_gidx].get("link", "UNKNOWN") if verdict_rows[_gidx] is not None else rp.classify_link_quality(apply_url),
                "checked_at": jp.iso_now(),
                "final_url": jp.canonicalize_url(apply_url),
                "detail": "Awaiting live exact-requisition audit.",
                "analysis_unverified": verdict_rows[_gidx] is not None and verdict_rows[_gidx].get("link", "UNKNOWN") == "UNKNOWN",
            },
            precomputed_verdicts=verdict_rows[_gidx],
        )

        level_matches = jp.level_matches_requested(record.get("level"), level)
        # Foreign-employer-only early skip: never audit India-based leads.
        # Worker may sit in India; employer/payroll must be foreign (B2B/EOR).
        _india_reasons = {"INDIAN_HQ_EMPLOYER_EXCLUDED", "INDIAN_SUBSIDIARY_EXCLUDED", "INDIA_BASED_ROLE_EXCLUDED", "INR_COMPENSATION_REJECTED"}
        found_india_reasons = sorted(_india_reasons.intersection(set(record.get("hard_disqualifiers") or [])))
        if found_india_reasons:
            audit_count += int(ingest_layer.append_role_audit(
                audit_path, run_id=audit_id, country_code="REMOTE", lead=lead,
                decision="DROPPED", stage="foreign-employer_gate", reasons=found_india_reasons,
                record=record,
            ))
            continue

        semantic_reasons: list[str] = []
        if record.get("link_quality") != "EXACT_REQUISITION":
            semantic_reasons.append(f"link_quality:{record.get('link_quality', 'UNKNOWN')}")
        geo_status = (record.get("geo_eligibility") or {}).get("status", "UNKNOWN")
        if geo_status not in set(policy["application_thresholds"]["eligible_geo_statuses"]):
            semantic_reasons.append(f"geo_eligibility:{geo_status}")
        if record.get("job_family") not in rp.TARGET_REMOTE_FAMILIES:
            semantic_reasons.append(f"job_family:{record.get('job_family', 'UNKNOWN')}")
        if jp.normalize_level(record.get("level")) not in rp.TARGET_REMOTE_LEVELS:
            semantic_reasons.append(f"seniority_not_targeted:{record.get('level', 'UNKNOWN')}")
        if not level_matches:
            semantic_reasons.append(f"requested_level_mismatch:{record.get('level', 'UNKNOWN')}:{level}")

        if semantic_reasons:
            needs_review = (
                "POSTING_ANALYSIS_UNVERIFIED" in (record.get("hard_disqualifiers") or [])
                and record.get("link_quality") != "GENERIC_CAREER_PAGE"
            )
            if needs_review:
                review_records.append(record)
                semantic_reasons.append("POSTING_ANALYSIS_UNVERIFIED")
            audit_count += int(ingest_layer.append_role_audit(
                audit_path, run_id=audit_id, country_code="REMOTE", lead=lead,
                decision="DEFERRED" if needs_review else "DROPPED", stage="semantic_gate", reasons=semantic_reasons,
                record=record,
            ))
        else:
            source_row["exact_roles"] += 1
            source_row["geo_eligible"] += 1
            preliminary_records.append((record, lead))

    print(f"Inspected: {len(_seen_urls)} | Preliminary exact and geo-compatible: {len(preliminary_records)}")
    print(f"[PROGRESS] STAGE1_GATES 100% ({_gate_total}/{_gate_total})", flush=True)
    print(f"[PLAN] AUDIT total={len(preliminary_records)}", flush=True)
    print(f"\n--- [PASS 4] Live URL Audit and Final Eligibility ({len(preliminary_records)} to audit) ---")
    print(f"[PROGRESS] STAGE1_AUDIT 0% (0/{max(1,len(preliminary_records))})", flush=True)
    processed_records: list[dict[str, Any]] = []
    live_audits = None
    live_verdicts = None
    if jp.analysis_provider() != "jev":
        live_audits = rp.audit_remote_urls([record["exact_apply_url"] for record, _ in preliminary_records])
        live_verdicts = rp.analyze_remote_postings([
            {**lead, "description": (audit.get("page_text") or "").strip() or lead.get("description", "")}
            for (_, lead), audit in zip(preliminary_records, live_audits)
        ], profile)
    _audit_step = max(1, len(preliminary_records) // 20)
    for _aidx, (_aprel, _alead) in enumerate(preliminary_records):
        preliminary, lead = _aprel, _alead
        if _aidx % _audit_step == 0 or _aidx + 1 == len(preliminary_records):
            print(f"[PROGRESS] STAGE1_AUDIT {int(_aidx*100/max(1,len(preliminary_records)))}% ({_aidx}/{len(preliminary_records)})", flush=True)
        audit = live_audits[_aidx] if live_audits is not None else rp.audit_remote_url(preliminary["exact_apply_url"])
        source_name = lead.get("source_name", "Remote Scraper")
        # Gate on the full audited posting text when available — scraper
        # snippets false-negative geo/family/level gates the full text passes.
        full_description = (audit.get("page_text") or "").strip() or lead.get("description", "")
        final_record = rp.make_remote_record(
            company=lead.get("company", "Unknown"), company_hq_country=lead.get("company_hq_country"),
            requisition_id=lead.get("requisition_id"), title=lead.get("title", "Software Engineer"),
            location_str=lead.get("location", "Remote"), apply_url=lead.get("apply_url", ""),
            description=full_description, profile=profile, source_name=source_name,
            compensation_text=lead.get("compensation_text"), stated_currency=lead.get("currency"),
            min_amount=lead.get("min_amount"), max_amount=lead.get("max_amount"), posted_at=lead.get("posted_at"),
            company_global_policy=lead.get("company_global_policy"), audit_override=audit,
            opportunity_type=lead.get("opportunity_type", "EXACT_REQUISITION"), platform_contract=bool(lead.get("platform_contract")),
            precomputed_verdicts=live_verdicts[_aidx] if live_verdicts is not None else None,
        )
        row = source_coverage[source_name]
        if final_record.get("posting_status") == "OPEN":
            row["open_roles"] += 1
        if final_record.get("engagement", {}).get("status") == "B2B_CONFIRMED":
            row["b2b_confirmed"] += 1
        processed_records.append(final_record)
        if final_record.get("application_eligible"):
            decision = "ELIGIBLE"
            reasons: list[str] = []
        else:
            needs_review = "POSTING_ANALYSIS_UNVERIFIED" in (final_record.get("hard_disqualifiers") or [])
            if needs_review and final_record.get("posting_status") != "CLOSED" and final_record.get("link_quality") != "GENERIC_CAREER_PAGE":
                review_records.append(final_record)
                decision = "DEFERRED"
            else:
                decision = "DROPPED"
            reasons = list((final_record.get("eligibility") or {}).get("reasons") or [])
            if final_record.get("posting_status") != "OPEN":
                reasons.append(f"posting_status:{final_record.get('posting_status', 'UNKNOWN')}")
            fit_score = (final_record.get("fit") or {}).get("score", 0)
            min_fit_score = float(policy["application_thresholds"].get("minimum_fit_score", 0))
            if fit_score < min_fit_score:
                reasons.append(f"fit_score:{fit_score}<{min_fit_score:g}")
            if not reasons:
                reasons.append("application_eligibility:FAIL")
        audit_count += int(ingest_layer.append_role_audit(
            audit_path, run_id=audit_id, country_code="REMOTE", lead=lead,
            decision=decision, stage="live_audit_and_eligibility", reasons=reasons,
            record=final_record,
        ))

    eligible_records = [r for r in processed_records if r.get("application_eligible")]
    print(f"Live audited: {len(processed_records)} | Eligible: {len(eligible_records)}")
    print(f"[PROGRESS] STAGE1_AUDIT 100% ({len(preliminary_records)}/{len(preliminary_records)})", flush=True)
    print(f"[PLAN] FINALIZE total=3", flush=True)

    # Sort hierarchy (contract-first per policy engagement_focus):
    # 1. Invoice-based contracts (B2B / platform-contract Jev verdicts)
    # 2. Very High Pay tier
    # 3. India-applicable annualized compensation minimum (descending)
    # 4. Fit score (descending)
    sorted_eligible = sorted(eligible_records, key=contract_first_sort_key(policy), reverse=True)

    # Scale company cap with eligible records so diversity is preserved without dropping roles
    effective_pool_size = len(sorted_eligible)
    company_cap = max(1, int((effective_pool_size * policy["application_thresholds"].get("company_shortlist_cap_percent", 20) + 99) // 100))
    shortlist: list[dict[str, Any]] = []
    company_counts: dict[str, int] = {}
    for record in sorted_eligible:
        company_key = record.get("canonical_employer_key") or record.get("company", "").lower()
        if company_counts.get(company_key, 0) >= company_cap:
            audit_count += int(ingest_layer.append_role_audit(
                audit_path, run_id=audit_id, country_code="REMOTE", lead={
                    "company": record.get("company"), "title": record.get("title"),
                    "location": record.get("location"), "source": record.get("source"),
                    "requisition_id": record.get("requisition_id"),
                    "apply_url": record.get("exact_apply_url"),
                },
                decision="DROPPED", stage="shortlist_diversity_cap",
                reasons=[f"company_shortlist_cap:{company_cap}"], record=record,
            ))
            continue
        shortlist.append(record)
        company_counts[company_key] = company_counts.get(company_key, 0) + 1
        source_coverage[record["source"]["name"]]["final_retained"] += 1

    # Save state only when explicitly requested. Dry runs are safe diagnostics.
    vhp_count = sum(1 for r in shortlist if (r.get("compensation_details") or {}).get("is_very_high_pay"))
    shortlist.extend(review_records)
    manifest = {
        "run_date": today,
        "track": "GLOBAL_REMOTE",
        "policy_version": policy.get("version"),
        "requested_level": level.upper(),
        "inspected_count": len(_seen_urls),
        "preliminary_compatible_count": len(preliminary_records),
        "live_audited_count": len(processed_records),
        "eligible_count": len(eligible_records),
        "analysis_review_count": len(review_records),
        "retained_count": len(shortlist),
        "very_high_pay_count": vhp_count,
        "sources_covered": list(source_coverage.values()),
        "hn_threads_attempted": sorted({hn_thread_id, latest_hn_thread} - {None}),
        "completed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "role_audit_file": str(audit_path) if audit_path else None,
        "role_audit_rows": audit_count,
    }
    if persist:
        run_paths = jp.resolve_run_paths(
            jobs_dir=JOBS_DIR,
            country_slug="remote",
            date_str=today,
            runs_dir=RUNS_DIR,
        )
        batch_file = run_paths["jobs_path"]
        manifest_file = run_paths["manifest_path"]
        run_number = run_paths["run_number"]
        manifest["run_number"] = run_number
        manifest["date_run_str"] = run_paths["date_run_str"]
        manifest["run_paths"] = {
            "jobs_path": str(batch_file),
            "manifest_path": str(manifest_file),
            "report_path": str(run_paths["report_path"]),
            "html_path": str(run_paths["html_path"]),
            "run_number": run_number,
        }

        def merge_remote_files(state: dict[Path, Any]) -> dict[Path, Any]:
            registry = state[REGISTRY_PATH]
            if not isinstance(registry, dict) or not isinstance(registry.get("records"), dict):
                raise ValueError("The job registry has an invalid structure; discovery was not committed.")
            for rec in shortlist:
                if "POSTING_ANALYSIS_UNVERIFIED" in (rec.get("hard_disqualifiers") or []):
                    jp.merge_into_registry(registry, rec)
                    continue
                key = rec["canonical_key"]
                existing = registry["records"].get(key)
                if existing:
                    existing["decision_history"].extend(rec["decision_history"])
                    existing["last_checked_at"] = rec["last_checked_at"]
                    existing["posting_status"] = rec["posting_status"]
                    existing["application_eligible"] = rec["application_eligible"]
                else:
                    registry["records"][key] = rec
            registry["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
            return {REGISTRY_PATH: registry, batch_file: shortlist, manifest_file: manifest}

        jp.transact_json_files(
            runtime_pipeline(),
            [REGISTRY_PATH],
            {REGISTRY_PATH: {"version": "2.0.0", "updated_at": None, "records": {}}},
            merge_remote_files,
        )
        registry = load_registry()
        print(f"[REGISTRY] Saved {len(registry['records'])} total records in master registry.")
        print(f"[DATA] Saved {len(shortlist)} remote records, including {len(review_records)} pending analysis review (Run {run_number}) to {batch_file}.")
        print(f"[PROGRESS] FINALIZE 33% (1/3)", flush=True)
        print(f"[MANIFEST] Saved run manifest to {manifest_file}.")
        print(f"[PROGRESS] FINALIZE 66% (2/3)", flush=True)
    else:
        print("[DRY RUN] No registry, batch, report, or manifest files were written.")

    if audit_path is not None:
        print(f"[ROLE_AUDIT] Wrote {audit_count} role decisions to {audit_path}", flush=True)

    return shortlist, manifest


def _command(
    thread_id: int = typer.Option(49522897, '--thread-id', help='HN item id to mine', show_default=False),
    date: str | None = typer.Option(None, '--date', help='Date string YYYY-MM-DD', show_default=False),
    level: Seniority = typer.Option('ALL', '--level', help='Target YOE band', show_default=False),
    dry_run: bool = typer.Option(False, '--dry-run', help='Audit and score without writing data files', show_default=False),
):

    shortlist, manifest = run_remote_discovery(
        hn_thread_id=thread_id,
        date_str=date,
        level=level,
        persist=not dry_run,
    )
    print(f"\nDiscovery complete: {len(shortlist)} roles retained.")


def main():
    return run_cli(_command, 'Discover high-paying global remote software engineering jobs.')


if __name__ == "__main__":
    main()
