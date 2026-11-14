"""Exercise the production coordinator without live providers or workspace data."""

import asyncio
import copy
import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from backend import main
from backend.schemas import RunSkillRequest
from backend.services import discovery_results as results
from backend.services.discovery_run_state import DiscoveryRunStateStore


CONTRACTS = json.loads((Path(__file__).parent / "fixtures/job_record_contracts.json").read_text(encoding="utf-8"))


class Process:
    pid = 999999

    def __init__(self, lines=(), code=0, blocked=False):
        self.stdout = asyncio.StreamReader()
        for line in lines:
            self.stdout.feed_data((line + "\n").encode())
        if not blocked:
            self.stdout.feed_eof()
        self.returncode = None if blocked else code
        self.killed = False
        self.exited = asyncio.Event()
        if not blocked:
            self.exited.set()

    def kill(self):
        self.killed = True
        self.returncode = -9
        self.stdout.feed_eof()
        self.exited.set()

    async def wait(self):
        await self.exited.wait()
        return self.returncode


@pytest.mark.parametrize("engine", ["direct", "gemini", "codex"])
@pytest.mark.parametrize("country,contract", [("UK", "relocation_uk"), ("REMOTE", "remote_open")])
@pytest.mark.parametrize("failure", [None, "malformed", "provider_error", "exit_error", "timeout"])
def test_production_coordinator_preserves_batches_and_history(tmp_path, engine, country, contract, failure):
    async def scenario():
        root = tmp_path / "pipeline"
        record = copy.deepcopy(CONTRACTS[contract])
        record["application_eligible"] = True
        date = main.dt.datetime.now(main.dt.timezone.utc).date().isoformat()
        stale = root / "data/jobs" / f"{country.lower()}_jobs_{date}_run1.json"
        target = stale.with_name(f"{country.lower()}_jobs_{date}_run2.json")
        main.write_json(stale, [{"job_id": "old-batch"}])
        old_bytes = stale.read_bytes()
        commands = []
        real_timeout = asyncio.timeout
        async def spawn(*args, **options):
            commands.append((args, options))
            if len(commands) == 1:
                main.write_json(target, [record])
                main.write_json(root / "data/registry/jobs.json", {"version": "2.0.0", "records": {record["canonical_key"]: copy.deepcopy(record)}})
                return Process(["[PROGRESS] STAGE1_COLLECT 100% (1/1)"])
            payload = {"leads": [{"company": "Example", "title": "Engineer", "apply_url": "https://example.test/jobs/1", "description": "Observed posting"}]}
            if failure:
                payload = "not JSON" if failure == "malformed" else {"leads": [], "error": "provider unavailable"}
            event = {"event": "result", "result": {"status": "SUCCESS", "response": json.dumps(payload)}} if engine == "gemini" else {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(payload)}}
            lines = [json.dumps(event)]
            if engine == "gemini":
                lines.insert(0, json.dumps({"event": "init", "conversation_id": "00000000-0000-0000-0000-000000000001"}))
            return Process(lines, code=1 if failure == "exit_error" else 0, blocked=failure == "timeout")
        settings = {
            "default_country": country, "default_engine": engine, "default_level": "ALL", "default_guidance": "",
            "max_per_source": 1, "use_jev_browser": True, "dry_run": False, "audit_rejections": False,
            "gemini_model": "test", "codex_model": "test", "gemini_effort": "medium",
        }
        configuration = Mock()
        configuration.load.return_value = {"app_settings": settings}
        configuration.resolve_cli.return_value = "test-cli"
        with (
            patch.object(main, "PIPELINE_ROOT", root), patch.object(main, "configuration_service", configuration),
            patch.object(main, "RUNS", {}), patch.object(main, "RUN_TASKS", {}),
            patch.object(main, "DISCOVERY_RUN_STATE", DiscoveryRunStateStore(root)),
            patch.object(main.asyncio, "create_subprocess_exec", side_effect=spawn),
            patch.object(main.asyncio, "timeout", side_effect=lambda deadline: real_timeout(0.001 if deadline else None)),
            patch.object(main, "_own_discovery_process"), patch.object(main, "_close_discovery_process_jobs"),
            patch.object(main, "cleanup_session_outputs", return_value=3) as cleanup_outputs,
            patch.object(results, "evaluate_browser_leads", return_value=[copy.deepcopy(record)]),
        ):
            response = await main.run_skill(RunSkillRequest(country=country, engine=engine, level="ALL"))
            await main.RUN_TASKS[response["run_id"]]
            run = main.RUNS[response["run_id"]]
            expected = "PARTIAL" if failure and engine != "direct" else "COMPLETED"
            assert run["status"] == expected, run.get("summary")
            assert run["saved_jobs"] == 1
            assert run["batch_key"] == f"{date}_run2"
            assert stale.read_bytes() == old_bytes
            assert len(main.read_json(target)) == 1
            assert len(commands) == (1 if engine == "direct" else 2)
            if engine == "gemini":
                cleanup_outputs.assert_called_once_with("00000000-0000-0000-0000-000000000001")
                assert any("[CLI_CLEANUP]" in event.get("text", "") for event in run["lines"])
            else:
                cleanup_outputs.assert_not_called()
            if engine != "direct":
                assert commands[1][1]["cwd"] != str(main.ROOT)
                assert not Path(commands[1][1]["cwd"]).exists()
                assert not any("dangerously-bypass-approvals-and-sandbox" in value for value in commands[1][0])
                registry = main.read_json(root / "data/registry/jobs.json")
                history = registry["records"][record["canonical_key"]]["decision_history"]
                assert history == record["decision_history"]
    asyncio.run(scenario())


@pytest.mark.parametrize("payload", ["", "not JSON", '{"leads":null}', '{"leads":[null]}'])
def test_browser_output_rejects_missing_or_malformed_leads(payload):
    with pytest.raises((ValueError, TypeError)):
        results.decode_browser_leads([payload])


def test_empty_and_fenced_provider_results_are_valid():
    assert results.decode_browser_leads(['{"leads":[]}']) == []
    assert results.decode_browser_leads([json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": '```json\n{"leads":[]}\n```'}})]) == []


def test_dry_run_never_uses_or_rewrites_previous_results(tmp_path):
    async def scenario():
        root = tmp_path / "pipeline"
        date = main.dt.datetime.now(main.dt.timezone.utc).date().isoformat()
        stale = root / "data/jobs" / f"uk_jobs_{date}_run1.json"
        main.write_json(stale, [{"job_id": "old-batch"}])
        before = stale.read_bytes()
        configuration = Mock()
        configuration.load.return_value = {"app_settings": {"default_country": "UK", "default_engine": "direct", "default_level": "ALL", "default_guidance": "", "max_per_source": 1, "use_jev_browser": False, "dry_run": True, "audit_rejections": True, "gemini_model": "test", "codex_model": "test"}}
        configuration.resolve_cli.return_value = "unused"
        with (
            patch.object(main, "PIPELINE_ROOT", root), patch.object(main, "configuration_service", configuration),
            patch.object(main, "RUNS", {}), patch.object(main, "RUN_TASKS", {}),
            patch.object(main, "DISCOVERY_RUN_STATE", DiscoveryRunStateStore(root)),
            patch.object(main.asyncio, "create_subprocess_exec", return_value=Process()),
            patch.object(main, "_own_discovery_process"), patch.object(main, "_close_discovery_process_jobs"),
        ):
            response = await main.run_skill(RunSkillRequest(engine="direct", dry_run=True, level="ALL"))
            await main.RUN_TASKS[response["run_id"]]
            run = main.RUNS[response["run_id"]]
            assert run["status"] == "COMPLETED"
            assert run["saved_jobs"] == 0
            assert run["batch_key"] is None
            assert stale.read_bytes() == before
            assert list((root / "data/jobs").glob("*.json")) == [stale]
            assert not (root / "data/registry/jobs.json").exists()
            assert not (root / "reports").exists()
    asyncio.run(scenario())


def test_invalid_registry_is_never_replaced(tmp_path):
    path = tmp_path / "data/registry/jobs.json"
    path.parent.mkdir(parents=True)
    path.write_text("corrupt")
    with pytest.raises(Exception):
        results.finalize_records([copy.deepcopy(CONTRACTS["relocation_uk"])], root=tmp_path, path=tmp_path / "data/jobs/batch.json", country="UK", date="2026-10-13", api=main.pipeline_api)
    assert path.read_text() == "corrupt"


@pytest.mark.parametrize("field,value", [("country", "../../outside"), ("country", "US"), ("engine", "unknown")])
def test_invalid_discovery_choices_are_rejected(field, value):
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        RunSkillRequest(**{field: value})


def test_legacy_choice_case_is_normalized():
    request = RunSkillRequest(country="uk", engine="CODEX")
    assert (request.country, request.engine) == ("UK", "codex")


@pytest.mark.parametrize("stage", [1, 2])
@pytest.mark.parametrize("stop", [False, True])
def test_cancellation_kills_owned_process_and_preserves_committed_results(tmp_path, stage, stop):
    async def scenario():
        root = tmp_path / "pipeline"
        record = copy.deepcopy(CONTRACTS["relocation_uk"])
        record["application_eligible"] = True
        date = main.dt.datetime.now(main.dt.timezone.utc).date().isoformat()
        target = root / "data/jobs" / f"uk_jobs_{date}_run1.json"
        ready, blocked = asyncio.Event(), Process(blocked=True)
        commands = []
        async def spawn(*args, **kwargs):
            if args[0] == "taskkill":
                blocked.kill()
                return Process()
            commands.append(args)
            if len(commands) == stage:
                ready.set()
                return blocked
            main.write_json(target, [record])
            return Process()
        def own(run_id, proc):
            main.RUNS[run_id]["process"] = proc
        configuration = Mock()
        configuration.load.return_value = {"app_settings": {"default_country": "UK", "default_engine": "codex", "default_level": "ALL", "default_guidance": "", "max_per_source": 1, "use_jev_browser": True, "dry_run": False, "audit_rejections": False, "gemini_model": "test", "codex_model": "test"}}
        configuration.resolve_cli.return_value = "unused"
        with (
            patch.object(main, "PIPELINE_ROOT", root), patch.object(main, "configuration_service", configuration),
            patch.object(main, "RUNS", {}), patch.object(main, "RUN_TASKS", {}),
            patch.object(main, "DISCOVERY_RUN_STATE", DiscoveryRunStateStore(root)),
            patch.object(main.asyncio, "create_subprocess_exec", side_effect=spawn),
            patch.object(main, "_own_discovery_process", side_effect=own),
            patch.object(main, "_close_discovery_process_jobs"),
        ):
            response = await main.run_skill(RunSkillRequest(engine="codex", level="ALL"))
            run_id = response["run_id"]
            await asyncio.wait_for(ready.wait(), 2)
            task = main.RUN_TASKS[run_id]
            if stop:
                await main.stop_skill_run(run_id)
            else:
                task.cancel()
            try:
                await asyncio.wait_for(task, 2)
            except asyncio.CancelledError:
                assert not stop
            run = main.RUNS[run_id]
            assert run["status"] == ("STOPPED" if stop else "INTERRUPTED")
            assert blocked.killed
            assert run.get("saved_jobs", 0) == (1 if stage == 2 else 0)
            assert target.exists() == (stage == 2)
            if stage == 2:
                assert main.read_json(target) == [record]
            assert run["process"] is None
    asyncio.run(scenario())


def test_report_failure_does_not_misreport_committed_jobs(tmp_path):
    record = copy.deepcopy(CONTRACTS["relocation_uk"])
    record["application_eligible"] = True
    target = tmp_path / "data/jobs/uk_jobs_2026-10-13_run1.json"
    warnings = []
    with patch.object(main.pipeline_api, "markdown_report", side_effect=OSError("report unavailable")):
        ranked, saved = results.finalize_records([record], root=tmp_path, path=target, country="UK", date="2026-10-13", api=main.pipeline_api, warnings=warnings)
    assert saved == 1
    assert main.read_json(target) == ranked
    assert "Jobs saved" in warnings[0]
    assert main.read_json(tmp_path / "data/registry/jobs.json")["records"]


@pytest.mark.parametrize("country", ["UK", "REMOTE"])
def test_browser_leads_use_existing_python_gates_and_independent_liveness(tmp_path, country):
    import candidate_config
    import ingest
    import remote_pipeline
    raw = [{"company": "Observed employer", "title": "Software Engineer", "location": "London, UK", "apply_url": "https://example.com/jobs/123", "description": "Agent observation", "company_hq_country": "US", "currency": "USD"}]
    record = copy.deepcopy(CONTRACTS["relocation_uk" if country == "UK" else "remote_open"])
    api = Mock()
    api.load_uk_sponsors.return_value = ({"observed employer"}, "https://gov.example/register")
    api.level_matches_requested.return_value = True
    audit = {"status": "OPEN", "page_text": "Independently fetched posting"}
    with (
        patch.object(candidate_config, "load_candidate_profile", return_value={}),
        patch.object(ingest, "gate_leads", return_value={"evaluated": [record]}) as gate,
        patch.object(ingest, "verify_liveness") as live,
        patch.object(remote_pipeline, "audit_remote_url", return_value=audit) as fetch,
        patch.object(remote_pipeline, "make_remote_record", return_value=record) as make,
    ):
        assert results.evaluate_browser_leads(raw, root=tmp_path, country=country, level="ALL", guidance="", api=api) == [record]
        if country == "UK":
            assert gate.call_args.args[0] is raw
            assert "legal_employer_name" not in gate.call_args.args[0][0]
            assert gate.call_args.kwargs["sponsor_lookup"] == {"observed employer"}
            live.assert_called_once_with([record], limit=1)
            fetch.assert_not_called()
        else:
            fetch.assert_called_once_with(raw[0]["apply_url"])
            assert make.call_args.kwargs["description"] == audit["page_text"]
            assert make.call_args.kwargs["company_hq_country"] == "US"
            assert make.call_args.kwargs["stated_currency"] == "USD"
            assert make.call_args.kwargs["audit_override"] is audit
            gate.assert_not_called()


def test_codex_navigation_permission_is_scoped_to_the_browser_tool(tmp_path):
    command = main.build_agent_command("codex", "codex.exe", "model", tmp_path, "find jobs", browser_only=True)
    assert "--dangerously-bypass-approvals-and-sandbox" not in command
    assert command[command.index("--sandbox") + 1] == "read-only"
    assert 'mcp_servers.jev-browser.enabled_tools=["jev_navigate"]' in command
    assert 'mcp_servers.jev-browser.tools.jev_navigate.approval_mode="approve"' in command


@pytest.mark.parametrize("exit_code", [0, 1])
def test_missing_stage1_output_does_not_reuse_old_batches(tmp_path, exit_code):
    async def scenario():
        root = tmp_path / "pipeline"
        stale = root / "data/jobs/uk_jobs_2026-10-12_run1.json"
        main.write_json(stale, [CONTRACTS["relocation_uk"]])
        before = stale.read_bytes()
        configuration = Mock()
        configuration.load.return_value = {"app_settings": {"default_country": "UK", "default_engine": "direct", "default_level": "ALL", "default_guidance": "", "max_per_source": 1, "use_jev_browser": False, "dry_run": False, "audit_rejections": False, "gemini_model": "test", "codex_model": "test"}}
        configuration.resolve_cli.return_value = "unused"
        with (
            patch.object(main, "PIPELINE_ROOT", root), patch.object(main, "configuration_service", configuration),
            patch.object(main, "RUNS", {}), patch.object(main, "RUN_TASKS", {}),
            patch.object(main, "DISCOVERY_RUN_STATE", DiscoveryRunStateStore(root)),
            patch.object(main.asyncio, "create_subprocess_exec", return_value=Process(code=exit_code)),
            patch.object(main, "_own_discovery_process"), patch.object(main, "_close_discovery_process_jobs"),
        ):
            response = await main.run_skill(RunSkillRequest(engine="direct", level="ALL"))
            await main.RUN_TASKS[response["run_id"]]
            run = main.RUNS[response["run_id"]]
            assert run["status"] == "FAILED"
            assert run["saved_jobs"] == 0
            assert run["batch_key"] is None
            assert stale.read_bytes() == before
            assert list((root / "data/jobs").glob("*.json")) == [stale]
            assert not (root / "data/runs").exists()
    asyncio.run(scenario())
