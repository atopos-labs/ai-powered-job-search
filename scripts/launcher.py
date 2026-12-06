"""Launch a local workspace or an explicitly isolated fictional demo."""
from __future__ import annotations

import argparse
import csv
from datetime import date, timedelta
import io
import json
import os
from pathlib import Path
import shutil
import sys
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline/scripts"))


def seed_demo(pipeline: Path) -> None:
    from backend.repositories.job_repository import JobRepository
    from backend.schemas import ManualJobImportRequest
    from backend.services.manual_job_import import ManualJobImportService
    import job_pipeline as api
    marker = pipeline / "fictional-demo.json"
    if marker.exists():
        if json.loads(marker.read_text()) != {"fictional": True, "version": 1}:
            raise RuntimeError("Demo marker is invalid; refusing to overwrite state.")
        return
    repository = JobRepository(pipeline, api)
    if repository.registry_path.exists() or repository.checkpoints_path.exists():
        raise RuntimeError("Demo directory already has state without a demo marker; refusing to overwrite it.")
    service = ManualJobImportService(repository, api, None)
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(["company", "title", "apply_url", "description", "location", "seniority"])
    for number, (company, title, level) in enumerate([
        ("Fable Orchard (fictional)", "Software Engineer", "SDE_II"),
        ("Paper Comet (fictional)", "Platform Engineer", "SENIOR"),
        ("Lantern Finch (fictional)", "Data Engineer", "SDE_II"),
        ("Cloud Kestrel (fictional)", "Staff Engineer", "STAFF"),
        ("Maple Moon (fictional)", "Backend Engineer", "SENIOR"),
    ], 1):
        writer.writerow([company, title, f"https://jobs.example.com/fictional/{number}",
                         "Fictional, unverified demo posting. Practice reviewing, saving, tracking and follow-ups. This is not a live vacancy.", "Example City, UK", level])
    service.import_jobs(ManualJobImportRequest(country_code="UK", filename="fictional-demo.csv", csv_text=stream.getvalue()))
    registry = repository.registry()
    applications = {}
    for number, record in enumerate(registry["records"].values()):
        record["fictional_demo"] = True
        record["application_eligible"] = False
        record["posting_status"] = "UNVERIFIED"
        applications[record["job_id"]] = {
            "job_id": record["job_id"], "company": record["company"], "title": record["title"],
            "country_code": "UK", "status": ["SHORTLISTED", "DRAFTED", "APPLIED", "INTERVIEWING", "SHORTLISTED"][number],
            "exact_apply_url": record["exact_apply_url"], "fictional_demo": True,
            "status_history": [], "notes": [{"text": "Fictional demo activity; no application was sent.", "at": api.iso_now()}],
            "next_action": ["Review posting", "Review draft", "Follow up (fictional)", "Prepare interview", None][number],
            "next_action_due_at": (date.today() + timedelta(days=number - 2)).isoformat() if number < 4 else None,
        }
    api.write_json(repository.registry_path, registry)
    # Presentation copies remain explicitly unverified, just like the registry.
    for batch in repository.jobs_dir.glob("*.json"):
        api.write_json(batch, list(registry["records"].values()))
    api.write_json(repository.checkpoints_path, {"version": "2.1.0", "applications": applications})
    profile = api.read_json(pipeline / "config/candidate_profile.json")
    profile["candidate"]["identity"].update(full_name="Alex Example (fictional)", current_country="UK")
    profile["candidate"]["search_preferences"]["setup_completed"] = True
    profile["candidate"]["fictional_demo"] = True
    api.write_json(pipeline / "config/candidate_profile.json", profile)
    api.write_json(marker, {"fictional": True, "version": 1})


def reset_demo() -> None:
    target = (ROOT / "demo-workspace").resolve()
    if target != ROOT / "demo-workspace" or not target.is_relative_to(ROOT):
        raise RuntimeError("Unsafe demo directory; refusing cleanup.")
    if not target.exists():
        return
    marker = target / "fictional-demo.json"
    if not marker.is_file() or json.loads(marker.read_text()) != {"fictional": True, "version": 1}:
        raise RuntimeError("No valid demo marker; refusing cleanup.")
    if any(p.is_symlink() or p.is_junction() for p in [target, *target.rglob("*")]):
        raise RuntimeError("Demo contains filesystem links; refusing recursive cleanup.")
    shutil.rmtree(target)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Use dedicated fictional offline demo state")
    parser.add_argument("--reset-demo", action="store_true", help="Remove only the marked dedicated demo directory, then exit")
    parser.add_argument("--init", action="store_true", help="Initialize state, then exit")
    parser.add_argument("--port", type=int, default=8050)
    parser.add_argument("--desktop", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.reset_demo:
        reset_demo()
        print("Dedicated fictional demo removed.")
        return
    if args.desktop:
        data_home = Path(os.environ["LOCALAPPDATA"]) / "Job Search"
    if args.demo:
        demo_root = data_home / "demo-workspace" if args.desktop else ROOT / "demo-workspace"
        if demo_root.resolve() != demo_root or any(
            item.is_symlink() or item.is_junction() for item in [demo_root, *demo_root.rglob("*")]
        ):
            parser.error("The dedicated demo directory contains filesystem links; refusing to start.")
        os.environ["JOB_SEARCH_DEMO"] = "1"
        os.environ["JOB_SEARCH_DATA_ROOT"] = str(demo_root)
    elif os.environ.get("JOB_SEARCH_DEMO") == "1" and not args.desktop:
        parser.error("Use --demo explicitly; JOB_SEARCH_DEMO alone is not supported by this launcher.")
    elif args.desktop:
        os.environ.pop("JOB_SEARCH_DEMO", None)
        os.environ["JOB_SEARCH_DATA_ROOT"] = str(data_home / "workspace")
    os.environ["PORT"] = str(args.port)
    from workspace_runtime import initialize_workspace
    pipeline = initialize_workspace()
    if args.demo:
        seed_demo(pipeline)
    print("Job Search" + (" · Fictional offline demo; external actions disabled." if args.demo else " · Local workspace."))
    if args.init:
        return
    if not (ROOT / "frontend/dist/index.html").exists():
        parser.error("Build the interface first: cd frontend; npm ci; npm run build")
    import uvicorn
    if args.desktop:
        # The native launcher opens the browser only after this particular child
        # has bound its socket. EOF also stops the server if the launcher exits.
        class DesktopServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    print("JOB_SEARCH_READY", flush=True)

        server = DesktopServer(uvicorn.Config("backend.main:app", host="127.0.0.1", port=args.port))

        def wait_for_launcher():
            sys.stdin.readline()
            server.should_exit = True

        Thread(target=wait_for_launcher, daemon=True).start()
        server.run()
    else:
        uvicorn.run("backend.main:app", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
