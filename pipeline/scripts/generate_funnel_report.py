"""Generate the existing cumulative application report from the local ledger."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import typer

from backend.services.application_status import FUNNEL_STATUS_MAP, valid_application_events
from .cli_support import run_cli
from .maintenance_support import ROOT, equal, read_json, run, text, timestamp, values

STAGES = tuple(FUNNEL_STATUS_MAP.values())[:7]


def history(application: dict) -> list[dict]:
    raw = application.get("status_history")
    # Only an explicitly empty history uses the legacy current-stage fallback.
    # Missing or null history does not prove that the recorded stage occurred.
    events = [{"status": application["status"], "at": application.get("updated_at")}] if raw == [] and application.get("status") else values(raw)
    normalized = [{**event, "event": text(event.get("event")).lower(), "event_type": text(event.get("event_type")).lower()}
                  for event in events if isinstance(event, dict)]
    return [event for event in valid_application_events(normalized)
            if event["event_type"] != "correction" or event.get("counts_as_status_event") is True]


def reached(application: dict, stage: str) -> bool:
    return any(equal(event.get("status"), stage) for event in history(application))


def stage_time(application: dict, stage: str) -> dt.datetime | None:
    events = sorted((event for event in history(application) if equal(event.get("status"), stage)), key=lambda event: text(event.get("at")))
    try:
        return timestamp(events[0].get("at")) if events else None
    except (ValueError, TypeError):
        return None


def rate(numerator: int, denominator: int) -> str:
    return f"{round(100 * numerator / denominator, 1):g}%" if denominator else "n/a"


def render_report(state: dict, *, now: dt.datetime | None = None) -> str:
    applications = list((state.get("applications") or {}).values())
    counts = {stage: sum(reached(application, stage) for application in applications) for stage in STAGES}
    response_hours = []
    for application in applications:
        submitted, response = stage_time(application, "SUBMITTED"), stage_time(application, "RECRUITER_RESPONSE")
        if submitted is not None and response is not None and response >= submitted:
            response_hours.append((response - submitted).total_seconds() / 3600)
    median = f"{round(sorted(response_hours)[(len(response_hours) - 1) // 2], 1):g} hours" if response_hours else "n/a"
    generated = (now or dt.datetime.now().astimezone()).strftime("%Y-%m-%d %H:%M %z")
    generated = generated[:-2] + ":" + generated[-2:]
    lines = ["# Application Funnel", "", f"**Generated:** {generated}", f"**Tracked applications:** {len(applications)}",
             f"**Median submitted-to-recruiter-response time:** {median}", "", "## Cumulative stages", "",
             "| Stage reached | Applications | Conversion from previous stage |", "|---|---:|---:|"]
    previous = None
    for stage in STAGES:
        lines.append(f"| {stage} | {counts[stage]} | {rate(counts[stage], counts[previous]) if previous else 'n/a'} |")
        previous = stage
    for stage in ("REJECTED", "WITHDRAWN", "ARCHIVED"):
        aliases = ("ARCHIVED", "NOT_INTERESTED", "PASS", "CLOSED") if stage == "ARCHIVED" else (stage,)
        count = sum(any(reached(application, alias) for alias in aliases) for application in applications)
        lines.append(f"| {stage} (ever) | {count} | n/a |")
    if applications:
        for heading, field in (("country", "country_code"), ("channel", "channel"), ("role level", "level"),
                               ("sponsorship status", "sponsorship_status"), ("resume variant", "resume_variant")):
            lines.extend(["", f"## Outcomes by {heading}", "",
                          "| Segment | Submitted | Recruiter responses | Technical screens | Onsites | Offers |",
                          "|---|---:|---:|---:|---:|---:|"])
            groups = {}
            for application in applications:
                name = text(application.get(field))
                name = name if name.strip() else "Not recorded"
                label, members = groups.setdefault(name.casefold(), (name, []))
                members.append(application)
            for label, members in (groups[key] for key in sorted(groups)):
                totals = [sum(reached(application, stage) for application in members) for stage in STAGES[2:]]
                lines.append("| " + " | ".join([label, *map(str, totals)]) + " |")
        lines.extend(["", "## Applications", "", "| Job ID | Company | Role | Country | Channel | Current status | Next action | Updated |",
                      "|---|---|---|:---:|---|---|---|---|"])
        for application in sorted(applications, key=lambda app: text(app.get("updated_at")), reverse=True):
            lines.append("| " + " | ".join(text(application.get(field)) for field in
                         ("job_id", "company", "title", "country_code", "channel", "status", "next_action", "updated_at")) + " |")
    lines.extend(["", "## Data quality", ""])
    lines.append(f"Only {counts['SUBMITTED']} submitted applications are tracked. Do not infer channel, country, company, or resume strategy from this sample."
                 if counts["SUBMITTED"] < 10 else "Interpret segment differences only with adequate volume and complete timestamps.")
    return "\n".join(lines) + "\n"


def generate_report(workspace_root: Path, output_path: Path | None = None) -> str:
    destination = output_path or workspace_root / "reports/_operations/application_funnel.md"
    report = render_report(read_json(workspace_root / "applications/application_checkpoints.json"))
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(report, encoding="utf-8-sig")
    return f"Generated {destination}"


def _command(workspace_root: str = typer.Option(str(ROOT)), output_path: str | None = typer.Option(None)) -> int:
    return run(lambda: generate_report(Path(workspace_root), Path(output_path) if output_path and output_path.strip() else None))


def main():
    return run_cli(_command, "Generate the cumulative local application funnel report.")


if __name__ == "__main__":
    sys.exit(main())
