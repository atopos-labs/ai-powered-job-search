#!/usr/bin/env python3
"""Run remote discovery and write local reports. No automatic outreach or submission."""

from __future__ import annotations

from workspace_runtime import runtime_pipeline, initialize_workspace
initialize_workspace()

import typer
try:
    from .cli_support import run_cli, cli_error, Seniority, emit_discovery_preview
except ImportError:
    from cli_support import run_cli, cli_error, Seniority, emit_discovery_preview

import datetime as dt
import sys
from pathlib import Path

# Local imports
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import job_pipeline as jp
from discover_remote_jobs import run_remote_discovery
from generate_remote_report import format_markdown_report

ROOT = SCRIPT_DIR.parent.parent
REPORTS_DIR = runtime_pipeline() / "reports" / "remote"

# Ensure UTF-8 output on Windows
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _command(
    thread_id: int = typer.Option(49522897, '--thread-id', help='Hacker News item id', show_default=False),
    date: str | None = typer.Option(None, '--date', help='Date YYYY-MM-DD', show_default=False),
    level: Seniority = typer.Option('ALL', '--level', help='Target YOE band', show_default=False),
    dry_run: bool = typer.Option(False, '--dry-run', help='Audit and score without writing reports or data', show_default=False),
    audit_rejections: bool = typer.Option(False, '--audit-rejections', help='Write a JSONL decision row for every discovered role', show_default=False),
    audit_id: str | None = typer.Option(None, '--audit-id', help='Unique ID used to name the role-decision audit file', show_default=False),
) -> None:

    today = date or dt.date.today().isoformat()

    # 1. Run discovery
    shortlist, manifest = run_remote_discovery(
        hn_thread_id=thread_id,
        date_str=today,
        level=level,
        persist=not dry_run,
        audit_rejections=audit_rejections,
        audit_id=audit_id,
    )

    if dry_run:
        emit_discovery_preview(shortlist)
        print("[DRY RUN] Skipping report writes.")
        return

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    # 2. Generate report (Markdown only)
    md_report = format_markdown_report(shortlist, today)

    if manifest.get("run_paths"):
        md_file = Path(manifest["run_paths"]["report_path"])
    else:
        run_paths = jp.resolve_run_paths(
            jobs_dir=runtime_pipeline() / "jobs",
            country_slug="remote",
            date_str=today,
            reports_dir=REPORTS_DIR,
        )
        md_file = run_paths["report_path"]

    with md_file.open("w", encoding="utf-8") as f:
        f.write(md_report)
    print(f"\n[REPORT] Saved Markdown report to {md_file}")
    print(f"[PROGRESS] FINALIZE 100% (3/3)", flush=True)

    # 3. Print the compact table to terminal
    print("\n" + "="*80)
    print(md_report)
    print("="*80 + "\n")
    eligible_count = sum(record.get("application_eligible") is True for record in shortlist)
    review_count = manifest.get("analysis_review_count", 0)
    print(f"✅ [SUCCESS] {eligible_count} verified remote jobs are now tracked in the webapp.")
    if review_count:
        print(f"[DATA] {review_count} additional remote postings retained for analysis review.")


def main():
    return run_cli(_command, 'Run complete global remote job discovery and webapp update.')


if __name__ == "__main__":
    main()
