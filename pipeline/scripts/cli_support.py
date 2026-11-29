"""Typed CLI execution with the existing help, usage errors and exit codes."""
from __future__ import annotations
import argparse
import contextvars
import inspect
import json
import os
import re
import sys
from enum import Enum
from functools import wraps
from typing import get_type_hints

import typer
from typer.main import get_command
from typer._click.exceptions import ClickException


class Seniority(str, Enum):
    ALL = "ALL"
    SDE_I = "SDE_I"
    SDE_II = "SDE_II"
    SENIOR = "SENIOR"
    STAFF = "STAFF"
    PRINCIPAL = "PRINCIPAL"


_parser = contextvars.ContextVar("cli_parser")


def emit_discovery_preview(records):
    """Send the coordinator just the fields needed to merge and count a dry run."""
    if os.environ.get("JOB_SEARCH_PREVIEW_COUNTS") != "1":
        return
    from pipeline.schemas.record_ops import is_source_observed_audit

    for record in records:
        preview = {key: record.get(key) for key in (
            "canonical_key", "job_id", "exact_apply_url", "link_quality", "canonical_employer_key",
            "legal_employer_name", "company", "requisition_id", "application_eligible", "posting_status",
            "hard_disqualifiers",
        )}
        audit = record.get("audit") or {}
        preview["audit"] = {key: audit.get(key) for key in ("checked_at", "result")}
        preview["audit"]["exact_link_checked"] = (audit.get("exact_link_checked") is not False
                                                  and not is_source_observed_audit(record)
                                                  and not audit.get("last_attempt"))
        print("[DISCOVERY_PREVIEW] " + json.dumps(preview), flush=True)


def cli_error(message: str):
    _parser.get().error(message)


def _help_parser(command, description, exclusive, optional_values):
    # argparse is retained only as the compatibility formatter/error renderer.
    # Typer owns the executable typed commands and successful argument parsing.
    parser = argparse.ArgumentParser(description=description)
    group = parser.add_mutually_exclusive_group(required=True) if exclusive else None
    annotations = get_type_hints(inspect.unwrap(command))
    for name, parameter in inspect.signature(command).parameters.items():
        info = parameter.default
        target = group if name in exclusive else parser
        options = {"help": info.help}
        annotation = annotations[name]
        if isinstance(annotation, type) and issubclass(annotation, Enum):
            options["choices"] = [member.value for member in annotation]
        elif annotation is int:
            options["type"] = int
        if info.metavar:
            options["metavar"] = info.metavar
        if isinstance(info, typer.models.ArgumentInfo):
            target.add_argument(name, **options)
            continue
        declarations = info.param_decls or ("--" + name.replace("_", "-"),)
        options["dest"] = name
        if annotation is bool:
            options["action"] = "store_true"
        else:
            if info.default is ...:
                options["required"] = True
            else:
                options["default"] = info.default
        if name in optional_values:
            options.update(nargs="?", const="")
        target.add_argument(*declarations, **options)
    return parser


def run_cli(command, description, *, exclusive=(), optional_values=(), argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    parser = _help_parser(command, description, exclusive, optional_values)
    if "--help" in args or "-h" in args:
        parser.parse_args(args)  # Exact legacy wrapping, ordering and aliases.
    original = args[:]
    declarations = [flag for action in parser._actions for flag in action.option_strings if flag.startswith('--')]
    for index, value in enumerate(args):
        flag, equals, suffix = value.partition('=')
        if flag.startswith('--') and flag not in declarations:
            matches = [candidate for candidate in declarations if candidate.startswith(flag)]
            if len(matches) == 1:
                args[index] = matches[0] + (equals + suffix if equals else '')
    for name in optional_values:
        flag = "--" + name.replace("_", "-")
        for index in range(len(args) - 1, -1, -1):
            if args[index] == flag and (index + 1 == len(args) or (args[index + 1].startswith("-") and not re.fullmatch(r'-\d+|-\d*\.\d+', args[index + 1]))):
                args.insert(index + 1, "")
    app = typer.Typer(add_completion=False, rich_markup_mode=None, pretty_exceptions_enable=False)
    @wraps(command)
    def invoke(**values):
        if exclusive and sum(values[name] is not None if not isinstance(values[name], bool) else values[name] for name in exclusive) != 1:
            parser.parse_args(original)
        return command(**{key: value.value if isinstance(value, Enum) else value for key, value in values.items()})
    app.command()(invoke)
    token = _parser.set(parser)
    try:
        return get_command(app).main(args=args, prog_name=parser.prog, standalone_mode=False)
    except ClickException:
        parser.parse_args(original)  # Preserve argparse's existing error text.
        raise
    except typer.Exit as exc:
        raise SystemExit(exc.exit_code) from None
    finally:
        _parser.reset(token)
