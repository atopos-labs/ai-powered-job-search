#!/usr/bin/env python3
"""Back up, restore, or audit local registry and application state."""

from __future__ import annotations

import typer
try:
    from .cli_support import run_cli, cli_error, Seniority
except ImportError:
    from cli_support import run_cli, cli_error, Seniority

import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.services.state_maintenance import create_backup, reconcile_state, restore_backup


def _default_backup_path() -> Path:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    return ROOT / "backups" / stamp


def _command(
    backup: str | None = typer.Option(None, '--backup', help='Create a local state backup', metavar='DIRECTORY', show_default=False),
    check: bool = typer.Option(False, '--check', help='Write a read-only reconciliation report', show_default=False),
    restore: str | None = typer.Option(None, '--restore', help='Restore a verified snapshot after creating a safety backup', metavar='SNAPSHOT', show_default=False),
    report: str | None = typer.Option(None, '--report', help='Report output path for --check (defaults to stdout)', metavar='FILE', show_default=False),
) -> int:

    try:
        if backup is not None:
            destination = Path(backup).resolve() if backup else _default_backup_path()
            result = create_backup(ROOT, destination)
            print(json.dumps({"backup": str(destination), "files": len(result["files"])}, indent=2))
            return 0
        if check:
            result = reconcile_state(ROOT)
            rendered = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
            if report:
                report_path = Path(report).resolve()
                report_path.parent.mkdir(parents=True, exist_ok=True)
                report_path.write_text(rendered, encoding="utf-8")
                print(f"Reconciliation report: {report_path}")
            else:
                print(rendered, end="")
            return 0 if result["issue_count"] == 0 else 2
        snapshot = Path(restore).resolve()
        safety_backup = _default_backup_path()
        result = restore_backup(ROOT, snapshot, safety_backup)
        print(json.dumps(result, indent=2))
        return 0
    except Exception as exc:
        print(f"State maintenance failed: {exc}", file=sys.stderr)
        return 1


def main():
    return run_cli(_command, __doc__, exclusive=('backup', 'check', 'restore'), optional_values=('backup',))


if __name__ == "__main__":
    raise SystemExit(main())
