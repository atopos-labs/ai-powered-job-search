#!/usr/bin/env python3
"""Backfill Jev engagement classification for stored remote records.

Only records WITH posting text (description_text) can be classified — Jev
decides from whole-posting context, never keywords. Text-less records are
skipped and reported; they need live URL re-audit (verify_stage2_appends),
not guessing.

Updates engagement.status, remote_details.engagement_model and remote_type
in every dated batch file containing the role. One Jev call per unique role;
results are disk-cached (48h) so reruns are cheap. Resumable: classified
roles are skipped.

Usage:
    python pipeline/scripts/backfill_engagement.py --country REMOTE --limit 50
    python pipeline/scripts/backfill_engagement.py --country REMOTE --dry-run
"""

from __future__ import annotations

from workspace_runtime import runtime_pipeline

import typer
try:
    from .cli_support import run_cli, cli_error, Seniority
except ImportError:
    from cli_support import run_cli, cli_error, Seniority

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "scrapers"))

import job_pipeline as jp  # noqa: E402
import remote_pipeline as rp  # noqa: E402


def _read_json(path: Path):
    try:
        return jp.read_json(path)
    except Exception as exc:
        print(f"[BACKFILL] Skip unreadable {path.name}: {exc}")
        return None


def _command(
    country: str = typer.Option('REMOTE', '--country', show_default=False),
    limit: int = typer.Option(50, '--limit', help='Max Jev classifications this run.', show_default=False),
    dry_run: bool = typer.Option(False, '--dry-run', help='Report candidates without calling Jev or writing.', show_default=False),
) -> int:

    slug = country.lower()
    jobs_dir = runtime_pipeline() / "data" / "jobs"
    files = sorted(jobs_dir.glob(f"{slug}_jobs_*.json"))
    if not files:
        print(f"[BACKFILL] No batch files for {country}.")
        return 1

    # Newest record wins per canonical key (files sorted oldest->newest by name).
    newest: dict[str, dict] = {}
    occurrences: dict[str, list[tuple[Path, int]]] = {}
    for path in files:
        data = _read_json(path)
        if not isinstance(data, list):
            continue
        for idx, rec in enumerate(data):
            if not isinstance(rec, dict):
                continue
            key = rec.get("canonical_key") or rec.get("job_id")
            if not key:
                continue
            newest[key] = rec
            occurrences.setdefault(key, []).append((path, idx))

    candidates: list[tuple[str, dict]] = []
    skipped_no_text = 0
    already_done = 0
    for key, rec in newest.items():
        status = (rec.get("engagement") or {}).get("status") or "MISSING"
        if status not in ("UNKNOWN", "MISSING"):
            already_done += 1
            continue
        if not (rec.get("description_text") or "").strip():
            skipped_no_text += 1
            continue
        candidates.append((key, rec))

    print(f"[BACKFILL] {len(newest)} unique roles: {already_done} classified, "
          f"{len(candidates)} classifiable (have text), {skipped_no_text} text-less (need live re-audit).")
    if dry_run:
        for key, rec in candidates[: limit]:
            print(f"  WOULD-CLASSIFY {rec.get('company', '')} | {rec.get('title', '')} | {key}")
        return 0

    checked = dt.datetime.now(dt.timezone.utc).isoformat()
    counts: dict[str, int] = {}
    dirty: set[Path] = set()
    file_cache: dict[Path, list] = {}
    classified = 0
    for key, rec in candidates:
        if classified >= limit:
            break
        try:
            eng = rp.classify_engagement(
                description=rec.get("description_text") or "",
                location_str=rec.get("location"),
                posting_url=rec.get("exact_apply_url") or rec.get("apply_url") or "",
                checked_at=checked,
                source_name="engagement-backfill",
                title=rec.get("title", ""),
            )
        except Exception as exc:
            print(f"[BACKFILL] Jev error for {key}: {exc}")
            continue
        status = eng.get("status", "UNKNOWN")
        counts[status] = counts.get(status, 0) + 1
        classified += 1
        for path, idx in occurrences.get(key, []):
            if path not in file_cache:
                data = _read_json(path)
                if not isinstance(data, list):
                    continue
                file_cache[path] = data
            data = file_cache[path]
            if idx >= len(data) or not isinstance(data[idx], dict):
                continue
            target = data[idx]
            target["engagement"] = eng
            rd = target.get("remote_details") or {}
            rd["engagement_model"] = rp._legacy_engagement(status)
            try:
                geo_status = (target.get("geo_eligibility") or {}).get("status", "UNKNOWN")
                rd["remote_type"] = rp._remote_type(geo_status, status)
            except Exception:
                pass
            target["remote_details"] = rd
            dirty.add(path)

    for path in dirty:
        jp.write_json(path, file_cache[path])
    jp.jev_cache_save()
    print(f"[BACKFILL] Classified {classified} roles: {counts}. Wrote {len(dirty)} files.")
    return 0


def main():
    return run_cli(_command, 'Backfill engagement via Jev (text-bearing records only).')


if __name__ == "__main__":
    raise SystemExit(main())
