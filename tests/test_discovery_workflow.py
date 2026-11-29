"""Exercise the production coordinator without live providers or workspace data."""

import asyncio
import copy
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest

from backend import main
from backend.schemas import RunSkillRequest
from backend.services import discovery_results as results
from backend.services.discovery_run_state import DiscoveryRunStateStore
from backend.services.meta_discovery import _london_engineering_cards


CONTRACTS = json.loads((Path(__file__).parent / "fixtures/job_record_contracts.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def installed_browser(monkeypatch, tmp_path):
    prepare = AsyncMock(return_value=("node", tmp_path / "chrome-mcp.js", "1.0.0"))
    monkeypatch.setattr(main, "prepare_devtools_mcp", prepare)
    monkeypatch.setattr(main, "resolve_opencode", lambda executable: executable)
    return prepare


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


@pytest.mark.parametrize("engine", ["direct", "gemini", "codex", "opencode"])
@pytest.mark.parametrize("country,contract", [("UK", "relocation_uk"), ("REMOTE", "remote_open")])
@pytest.mark.parametrize("failure", [None, "malformed", "provider_error", "exit_error", "timeout"])
def test_production_coordinator_preserves_batches_and_history(tmp_path, engine, country, contract, failure, installed_browser):
    async def scenario():
        root = tmp_path / "pipeline"
        record = copy.deepcopy(CONTRACTS[contract])
        record["application_eligible"] = True
        date = main.dt.datetime.now(main.dt.timezone.utc).date().isoformat()
        stale = root / "jobs" / f"{country.lower()}_jobs_{date}_run1.json"
        target = stale.with_name(f"{country.lower()}_jobs_{date}_run2.json")
        manifest = root / "searches" / "runs" / f"{country.lower()}_{date}_run2_discovery.json"
        main.write_json(stale, [{"job_id": "old-batch"}])
        old_bytes = stale.read_bytes()
        commands = []
        use_meta = country == "UK" and engine == "opencode" and failure in (None, "timeout")
        meta_lead = {"company": "Meta", "apply_url": "https://www.metacareers.com/profile/job_details/123/"}
        real_timeout = asyncio.timeout
        async def spawn(*args, **options):
            commands.append((args, options))
            if len(commands) == 1:
                current, = main.RUNS.values()
                assert current["stage_outcomes"]["stage2"]["status"] == ("SKIPPED" if engine == "direct" else "PENDING")
                main.write_json(target, [record])
                main.write_json(manifest, {"reject_histogram": {"missing evidence": 2}})
                main.write_json(root / "jobs/registry/jobs.json", {"version": "2.0.0", "records": {record["canonical_key"]: copy.deepcopy(record)}})
                lines = [
                    "[PROGRESS] STAGE1_COLLECT 100% (1/1)",
                    "[PLAN] FINALIZE total=3",
                    "[PROGRESS] FINALIZE 100% (3/3)",
                ]
                if use_meta:
                    lines.append("Meta Careers redirected to its browser-rendered job search [META_BROWSER_REQUIRED]")
                return Process(lines)
            current, = main.RUNS.values()
            assert current["stage_outcomes"]["stage2"]["status"] == "RUNNING"
            during_browser = {stage["key"]: stage for stage in current["progress_snapshot"]["stages"]}
            assert during_browser["agent"]["status"] == "running"
            assert during_browser["finalize"]["status"] == "pending"
            payload = {"leads": [{"company": "Example", "title": "Engineer", "apply_url": "https://example.test/jobs/1", "description": "Observed posting"}]}
            if failure:
                payload = "not JSON" if failure == "malformed" else {"leads": [], "error": "provider unavailable"}
            event = {"event": "result", "result": {"status": "SUCCESS", "response": json.dumps(payload)}} if engine == "gemini" else {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(payload)}}
            lines = [json.dumps(event)]
            if engine == "gemini":
                lines.insert(0, json.dumps({"event": "init", "conversation_id": "00000000-0000-0000-0000-000000000001"}))
            if engine == "opencode":
                config = json.loads((Path(options["cwd"]) / "opencode.json").read_text())
                assert set(config["mcp"]["servers"]) == {"chrome_devtools"}
                assert "--headless" in config["mcp"]["servers"]["chrome_devtools"]["command"]
                text = json.dumps(payload)
                if not failure:
                    text = f"I found an exact posting.\n\n```json\n{text}\n```"
                lines = [json.dumps(row) for row in (
                    {"type": "tool_use", "part": {"tool": "chrome_devtools_navigate_page", "state": {"status": "error"}}},
                    {"type": "text", "part": {"text": text}},
                    {"type": "step_finish", "part": {"reason": "stop"}},
                )]
            return Process(lines, code=1 if failure == "exit_error" else 0, blocked=failure == "timeout")
        settings = {
            "default_country": country, "default_engine": engine, "default_level": "ALL", "default_guidance": "",
            "max_per_source": 1, "use_jev_browser": True, "dry_run": False, "audit_rejections": False,
            "gemini_model": "test", "codex_model": "test", "opencode_model": "fixture/test", "gemini_effort": "medium",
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
            patch("backend.services.meta_discovery.collect_meta_london", new_callable=AsyncMock, return_value=[meta_lead]) as collect_meta,
            patch.object(results, "evaluate_browser_leads", return_value=[copy.deepcopy(record)]) as evaluate,
        ):
            response = await main.run_skill(RunSkillRequest(country=country, engine=engine, level="ALL"))
            await main.RUN_TASKS[response["run_id"]]
            run = main.RUNS[response["run_id"]]
            expected = "PARTIAL" if failure and engine != "direct" else "COMPLETED"
            assert run["status"] == expected, run.get("summary")
            stages = {stage["key"]: stage for stage in run["progress_snapshot"]["stages"]}
            assert stages["finalize"]["status"] == "complete"
            assert stages["finalize"]["done"] == stages["finalize"]["total"] == 1
            assert stages["agent"]["status"] == ("skipped" if engine == "direct" else "failed" if failure else "complete")
            assert run["saved_jobs"] == 1
            assert run["batch_key"] == f"{date}_run2"
            assert stale.read_bytes() == old_bytes
            assert len(main.read_json(target)) == 1
            saved_manifest = main.read_json(manifest)
            assert saved_manifest["reject_histogram"] == {"missing evidence": 2}
            assert saved_manifest["status"] == expected
            assert len(commands) == (1 if engine == "direct" else 2)
            if use_meta:
                collect_meta.assert_awaited_once()
                assert collect_meta.call_args.kwargs["requested_level"] == "ALL"
                assert evaluate.call_args.args[0][0] == meta_lead
                assert evaluate.call_args.kwargs["browser_verified_urls"] == [meta_lead["apply_url"]]
            else:
                collect_meta.assert_not_called()
            if engine in {"codex", "opencode"}:
                installed_browser.assert_awaited_once()
                assert "Chrome DevTools MCP" in commands[1][0][-1]
                assert "jev_navigate" not in commands[1][0][-1]
                if engine == "codex":
                    assert "--headless" in " ".join(commands[1][0])
                else:
                    assert commands[1][0][1:4] == ("--standalone", "run", "--archived")
                    assert "at most 16 browser tool calls" in commands[1][0][-1]
                    assert any(event.get("state") == "ERROR" and event.get("tool_name") == "navigate_page" for event in run["lines"])
                assert "TYPESAFE_API_KEY" not in commands[1][1]["env"]
            else:
                installed_browser.assert_not_awaited()
            if engine == "gemini":
                cleanup_outputs.assert_called_once_with("00000000-0000-0000-0000-000000000001")
                assert any("[CLI_CLEANUP]" in event.get("text", "") for event in run["lines"])
            else:
                cleanup_outputs.assert_not_called()
            if engine != "direct":
                assert commands[1][1]["cwd"] != str(main.ROOT)
                assert not Path(commands[1][1]["cwd"]).exists()
                assert not any("dangerously-bypass-approvals-and-sandbox" in value for value in commands[1][0])
                registry = main.read_json(root / "jobs/registry/jobs.json")
                history = registry["records"][record["canonical_key"]]["decision_history"]
                assert history == record["decision_history"]
                if failure == "timeout":
                    limit = 420 if engine == "opencode" else 300
                    assert f"browser discovery exceeded its {limit}-second limit" in run["stage_outcomes"]["stage2"]["error"]
    asyncio.run(scenario())


@pytest.mark.parametrize("payload", ["", "not JSON", '{"leads":null}', '{"leads":[null]}'])
def test_browser_output_rejects_missing_or_malformed_leads(payload):
    with pytest.raises((ValueError, TypeError)):
        results.decode_browser_leads([payload])


def test_empty_and_fenced_provider_results_are_valid():
    assert results.decode_browser_leads(['{"leads":[]}']) == []
    assert results.decode_browser_leads([json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": '```json\n{"leads":[]}\n```'}})]) == []


def test_browser_output_accepts_one_fenced_payload_with_commentary():
    payload = 'I found one role.\r\n\r\n```JSON\r\n{"leads":[{"title":"Engineer"}]}\r\n```\r\nEnd of search.'
    assert results.decode_browser_leads([payload]) == [{"title": "Engineer"}]


@pytest.mark.parametrize("payload", [
    '```json\n{"leads":[]}\n```\n```json\n{"leads":[]}\n```',
    'Found one.\n```json\n{"leads":[}\n```',
    '```json\n{"leads":[null]}\n```',
    '```python\n{"leads":[]}\n```',
])
def test_browser_output_rejects_ambiguous_or_invalid_fenced_payloads(payload):
    with pytest.raises(ValueError):
        results.decode_browser_leads([payload])


@pytest.mark.parametrize("browser_enabled", [False, True])
def test_posting_analysis_is_independent_and_persists_degradation(tmp_path, browser_enabled):
    async def scenario():
        root = tmp_path / "pipeline"
        date = main.dt.datetime.now(main.dt.timezone.utc).date().isoformat()
        target = root / "jobs" / f"uk_jobs_{date}_run1.json"
        manifest = root / "searches" / "runs" / f"uk_{date}_run1_discovery.json"
        eligible = copy.deepcopy(CONTRACTS["relocation_uk"])
        eligible["application_eligible"] = True
        review = copy.deepcopy(eligible)
        review.update(job_id="review-posting", canonical_key="review-posting", application_eligible=False,
                      exact_apply_url="https://example.com/careers/review-posting", requisition_id="review-posting",
                      hard_disqualifiers=["POSTING_ANALYSIS_UNVERIFIED"])
        browser_review = {**review, "job_id": "browser-review", "canonical_key": "browser-review",
                          "exact_apply_url": "https://example.com/careers/browser-review", "requisition_id": "browser-review"}
        state = DiscoveryRunStateStore(root)
        launches = []

        async def spawn(*args, **options):
            launches.append((args, options))
            if len(launches) == 1:
                assert options["env"]["JOB_SEARCH_ANALYSIS_PROVIDER"] == "gemini"
                assert options["env"]["JOB_SEARCH_ANALYSIS_EXECUTABLE"] == (
                    "configured-gemini" if browser_enabled else "fictional-gemini"
                )
                assert options["env"]["JOB_SEARCH_ANALYSIS_MODEL"] == ("configured-model" if browser_enabled else "")
                assert main.os.environ["JOB_SEARCH_ANALYSIS_PROVIDER"] == "off"
                main.write_json(target, [eligible, review])
                reason = "unsupported_client" if browser_enabled else "authentication_failed"
                return Process([f"[ANALYSIS] provider=gemini status=DEGRADED missing=1 total=2 reason={reason}"])
            assert options["env"]["JOB_SEARCH_ANALYSIS_PROVIDER"] == "off"
            assert "TYPESAFE_API_KEY" not in options["env"]
            assert main.os.environ["TYPESAFE_API_KEY"] == "test-key"
            return Process(['{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":5}}', '{"leads":[]}'])

        def evaluate(*args, **kwargs):
            assert main.pipeline_api.analysis_provider() == "gemini"
            return [copy.deepcopy(browser_review)]

        configuration = Mock()
        configuration.load.return_value = {"app_settings": {
            "default_engine": "codex", "default_analysis_engine": "gemini",
            "gemini_cli_path": "fictional-antigravity", "gemini_model": "fictional-antigravity-model",
            "codex_model": "fictional-codex-model", "use_jev_browser": browser_enabled,
        }}
        if browser_enabled:
            configuration.load.return_value["app_settings"].update(
                gemini_analysis_cli_path="configured-gemini", gemini_analysis_model="configured-model",
            )
        configuration.resolve_cli.side_effect = lambda engine, settings: (
            settings["gemini_cli_path"] if engine == "gemini" else "fictional-codex"
        )
        with (
            patch.object(main, "PIPELINE_ROOT", root), patch.object(main, "configuration_service", configuration),
            patch.object(main, "RUNS", {}), patch.object(main, "RUN_TASKS", {}),
            patch.object(main, "DISCOVERY_RUN_STATE", state),
            patch.object(main.shutil, "which", return_value="fictional-gemini"),
            patch.dict(main.os.environ, {"JOB_SEARCH_ANALYSIS_PROVIDER": "off", "TYPESAFE_API_KEY": "test-key"}),
            patch.object(main.asyncio, "create_subprocess_exec", side_effect=spawn),
            patch.object(main, "_own_discovery_process"), patch.object(main, "_close_discovery_process_jobs"),
            patch.object(results, "evaluate_browser_leads", side_effect=evaluate) as browser_evaluation,
        ):
            response = await main.run_skill(RunSkillRequest(level="ALL"))
            assert response["agent_cli"] == ("Codex CLI" if browser_enabled else "Google Gemini CLI")
            await main.RUN_TASKS[response["run_id"]]
            latest = (await main.get_latest_discovery_run())["run"]
            analysis_events = [event for event in latest["events"] if event.get("text", "").startswith("[ANALYSIS] ")]
            assert [event["type"] for event in analysis_events] == ["analysis"]
            terminal = next(event for event in latest["events"] if event["type"] == "done")
            for payload in (latest, terminal, state.load_recent()[0], main.read_json(manifest)):
                assert payload["analysis_engine"] == "gemini"
                assert payload["analysis_review_count"] == 1 + int(browser_enabled)
                assert payload["analysis_missing"] == 1
                assert payload["analysis_total"] == 2
                assert "could not complete 1 of 2 evidence checks" in payload["analysis_warning"]
                assert payload["saved_jobs"] == 1
                assert payload["saved_count"] == 2 + int(browser_enabled)
                assert payload["eligible_count"] == 1
                assert payload["status"] == "PARTIAL"
                if "exit_code" in payload:
                    assert payload["exit_code"] == 3
                usage = payload["run_metrics"]["usage_metadata"]
                if browser_enabled:
                    assert payload["analysis_failure_reasons"] == ["unsupported_client"]
                    assert "standard Google Gemini CLI with a supported sign-in" in payload["analysis_warning"]
                    assert "choose Codex" in payload["analysis_warning"]
                    assert usage["source"].startswith("Browser discovery only")
                    assert usage["total_tokens"] == 15
                else:
                    assert payload["analysis_failure_reasons"] == ["authentication_failed"]
                    assert "signed into a supported account" in payload["analysis_warning"]
                    assert usage is None
            expected_keys = {eligible["canonical_key"], "review-posting"}
            if browser_enabled:
                expected_keys.add("browser-review")
            assert {record["canonical_key"] for record in main.read_json(target)} == expected_keys
            assert len(launches) == (2 if browser_enabled else 1)
            assert browser_evaluation.call_count == int(browser_enabled)
    asyncio.run(scenario())


@pytest.mark.parametrize("audit_default", [None, "gemini"])
def test_standalone_audit_uses_saved_provider_or_explicit_override(tmp_path, audit_default):
    async def scenario():
        configuration = Mock()
        settings = {"default_analysis_engine": "codex", "gemini_analysis_cli_path": "configured-gemini"}
        if audit_default:
            settings["default_url_audit_engine"] = audit_default
        configuration.load.return_value = {"app_settings": settings}
        with (
            patch.object(main, "PIPELINE_ROOT", tmp_path), patch.object(main, "configuration_service", configuration),
            patch.object(main, "RUNS", {}), patch.object(main, "RUN_TASKS", {}),
            patch.object(main, "DISCOVERY_RUN_STATE", DiscoveryRunStateStore(tmp_path)),
            patch.object(main.asyncio, "create_subprocess_exec", return_value=Process()) as spawn,
            patch.object(main, "_own_discovery_process"), patch.object(main, "_close_discovery_process_jobs"),
        ):
            response = await main.run_skill(RunSkillRequest(skill="audit_job_urls"))
            await main.RUN_TASKS[response["run_id"]]
            assert response["analysis_engine"] == (audit_default or "jev")
            assert spawn.call_args.kwargs["env"]["JOB_SEARCH_ANALYSIS_PROVIDER"] == (audit_default or "jev")
            if audit_default:
                assert spawn.call_args.kwargs["env"]["JOB_SEARCH_ANALYSIS_EXECUTABLE"] == "configured-gemini"
            response = await main.run_skill(RunSkillRequest(skill="audit_job_urls", analysis_engine="off"))
            await main.RUN_TASKS[response["run_id"]]
            assert response["analysis_engine"] == "off"
            assert spawn.call_args.kwargs["env"]["JOB_SEARCH_ANALYSIS_PROVIDER"] == "off"
            assert spawn.call_count == 2
    asyncio.run(scenario())


def test_dry_run_never_uses_or_rewrites_previous_results(tmp_path):
    async def scenario():
        root = tmp_path / "pipeline"
        date = main.dt.datetime.now(main.dt.timezone.utc).date().isoformat()
        stale = root / "jobs" / f"uk_jobs_{date}_run1.json"
        main.write_json(stale, [{"job_id": "old-batch"}])
        before = stale.read_bytes()
        configuration = Mock()
        configuration.load.return_value = {"app_settings": {"default_country": "UK", "default_engine": "direct", "default_level": "ALL", "default_guidance": "", "max_per_source": 1, "use_jev_browser": False, "dry_run": True, "audit_rejections": True, "gemini_model": "test", "codex_model": "test"}}
        configuration.load.return_value["app_settings"]["jev_model"] = "jev-test-override"
        configuration.resolve_cli.return_value = "unused"
        with (
            patch.object(main, "PIPELINE_ROOT", root), patch.object(main, "configuration_service", configuration),
            patch.object(main, "RUNS", {}), patch.object(main, "RUN_TASKS", {}),
            patch.object(main, "DISCOVERY_RUN_STATE", DiscoveryRunStateStore(root)),
            patch.object(main.asyncio, "create_subprocess_exec", return_value=Process([
                '[DISCOVERY_PREVIEW] {"canonical_key":"a","application_eligible":true}',
                '[DISCOVERY_PREVIEW] {"canonical_key":"a","application_eligible":true}',
                '[DISCOVERY_PREVIEW] {"canonical_key":"b","hard_disqualifiers":["POSTING_ANALYSIS_UNVERIFIED"]}',
            ])) as subprocess,
            patch.object(main, "_own_discovery_process"), patch.object(main, "_close_discovery_process_jobs"),
        ):
            response = await main.run_skill(RunSkillRequest(engine="direct", dry_run=True, level="ALL"))
            await main.RUN_TASKS[response["run_id"]]
            run = main.RUNS[response["run_id"]]
            assert run["analysis_model"] == "jev-test-override"
            assert run["model"] == "jev-test-override"
            assert subprocess.call_args.kwargs["env"]["JOB_SEARCH_ANALYSIS_MODEL"] == "jev-test-override"
            assert run["status"] == "COMPLETED"
            assert run["saved_jobs"] == 0
            assert run["run_metrics"]["preview"] == {"eligible": 1, "needs_review": 1}
            assert run["run_metrics"]["unique_count"] == 2
            assert not any("[DISCOVERY_PREVIEW]" in str(event) for event in run["lines"])
            assert run["batch_key"] is None
            assert stale.read_bytes() == before
            assert list((root / "jobs").glob("*.json")) == [stale]
            assert not (root / "jobs/registry/jobs.json").exists()
            assert not (root / "reports").exists()
    asyncio.run(scenario())


def test_invalid_registry_is_never_replaced(tmp_path):
    path = tmp_path / "jobs/registry/jobs.json"
    path.parent.mkdir(parents=True)
    path.write_text("corrupt")
    with pytest.raises(Exception):
        results.finalize_records([copy.deepcopy(CONTRACTS["relocation_uk"])], root=tmp_path, path=tmp_path / "jobs/batch.json", country="UK", date="2026-10-13", api=main.pipeline_api)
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
        target = root / "jobs" / f"uk_jobs_{date}_run1.json"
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
    target = tmp_path / "jobs/uk_jobs_2026-10-13_run1.json"
    warnings = []
    with patch.object(main.pipeline_api, "markdown_report", side_effect=OSError("report unavailable")):
        ranked, saved = results.finalize_records([record], root=tmp_path, path=target, country="UK", date="2026-10-13", api=main.pipeline_api, warnings=warnings)
    assert saved == 1
    assert main.read_json(target) == ranked
    assert "Jobs saved" in warnings[0]
    assert main.read_json(tmp_path / "jobs/registry/jobs.json")["records"]


def test_meta_senior_search_prioritizes_relevant_cards_without_using_titles_as_gates():
    def card(job_id, title, *tags, location="London, UK"):
        return {"url": f"https://www.metacareers.com/profile/job_details/{job_id}",
                "lines": [title, location, "Software Engineering", *tags]}

    sales = card(1, "Applied AI Architect", "Sales & Marketing")
    leadership = card(2, "Backend Engineer (Technical Leadership)")
    product = card(3, "Software Engineer, Product")
    senior = card(4, "Senior Backend Engineer")
    foreign = card(5, "Senior Engineer", location="Paris, France")
    listings = [sales, leadership, product, senior, product, foreign]

    assert _london_engineering_cards(listings, "SENIOR") == [senior, product, leadership, sales]
    assert _london_engineering_cards(listings, "ALL") == [sales, leadership, product, senior]


def test_browser_senior_filter_reports_verified_levels_before_excluding_other_bands(tmp_path):
    import candidate_config
    import ingest

    senior = {"exact_apply_url": "https://example.test/jobs/1", "level": "SENIOR", "application_eligible": True}
    staff = {"exact_apply_url": "https://example.test/jobs/2", "level": "STAFF", "application_eligible": False}
    unknown = {"exact_apply_url": "https://example.test/jobs/3", "level": "UNKNOWN", "application_eligible": False,
               "hard_disqualifiers": ["POSTING_ANALYSIS_UNVERIFIED"]}
    report = Mock()
    api = Mock(wraps=main.pipeline_api)
    api.load_uk_sponsors.return_value = (set(), None)
    api.read_json.return_value = {}
    with (
        patch.object(candidate_config, "load_candidate_profile", return_value={}),
        patch.object(ingest, "gate_leads", return_value={"evaluated": [senior, staff, unknown]}),
        patch.object(ingest, "verify_liveness") as liveness,
    ):
        shortlisted = results.evaluate_browser_leads(
            [{"company": "Test employer"}], root=tmp_path, country="UK", level="SENIOR", guidance="", api=api,
            browser_verified_urls=[senior["exact_apply_url"], staff["exact_apply_url"]], report_verified_levels=report,
        )

    assert shortlisted == [senior, unknown]
    assert senior["audit"]["result"] == "OPEN"
    assert senior["audit"]["final_url"] == senior["exact_apply_url"]
    report.assert_called_once_with({"SENIOR": 1, "STAFF": 1})
    liveness.assert_called_once_with([unknown], limit=1)


@pytest.mark.parametrize("country", ["UK", "REMOTE"])
def test_browser_leads_use_existing_python_gates_and_independent_liveness(tmp_path, country):
    import candidate_config
    import ingest
    import remote_pipeline
    raw = [{"company": "Observed employer", "title": "Software Engineer", "location": "London, UK", "apply_url": "https://example.com/jobs/123", "description": "Agent observation", "company_hq_country": "US", "currency": "USD"}]
    record = copy.deepcopy(CONTRACTS["relocation_uk" if country == "UK" else "remote_open"])
    rejected = {**record, "application_eligible": False, "hard_disqualifiers": ["EXISTING_WORK_RIGHTS_REQUIRED"]}
    api = Mock()
    api.load_uk_sponsors.return_value = ({"observed employer"}, "https://gov.example/register")
    api.level_matches_requested.return_value = True
    audit = {"status": "OPEN", "page_text": "Independently fetched posting"}
    with (
        patch.object(candidate_config, "load_candidate_profile", return_value={}),
        patch.object(ingest, "gate_leads", return_value={"evaluated": [record, rejected]}) as gate,
        patch.object(ingest, "verify_liveness") as live,
        patch.object(remote_pipeline, "audit_remote_urls", return_value=[audit]) as fetch,
        patch.object(remote_pipeline, "make_remote_record", return_value=record) as make,
    ):
        evaluated = results.evaluate_browser_leads(raw, root=tmp_path, country=country, level="ALL", guidance="", api=api)
        if country == "UK":
            assert evaluated == [record, rejected]
            assert gate.call_args.args[0] is raw
            assert gate.call_args.kwargs["requested_level"] == "ALL"
            assert "legal_employer_name" not in gate.call_args.args[0][0]
            assert gate.call_args.kwargs["sponsor_lookup"] == {"observed employer"}
            live.assert_called_once_with([record], limit=1)
            fetch.assert_not_called()
        else:
            assert evaluated == [record]
            fetch.assert_called_once_with([raw[0]["apply_url"]])
            assert make.call_args.kwargs["description"] == audit["page_text"]
            assert make.call_args.kwargs["company_hq_country"] == "US"
            assert make.call_args.kwargs["stated_currency"] == "USD"
            assert make.call_args.kwargs["audit_override"] is audit
            gate.assert_not_called()


def test_codex_navigation_permission_is_scoped_to_chrome_devtools(tmp_path):
    command = main.build_agent_command(
        "codex", "codex.exe", "model", tmp_path, "find jobs", browser_only=True,
        browser_mcp=("node", ["chrome-mcp.js", "--headless", "--isolated"]),
    )
    assert "--dangerously-bypass-approvals-and-sandbox" not in command
    assert command[command.index("--sandbox") + 1] == "read-only"
    assert "--ignore-user-config" in command
    assert "mcp_servers={}" in command
    assert 'mcp_servers.chrome_devtools.command="node"' in command
    allowlist = next(value for value in command if value.startswith("mcp_servers.chrome_devtools.enabled_tools="))
    assert set(json.loads(allowlist.partition("=")[2])) == {
        "list_pages", "select_page", "navigate_page", "take_snapshot", "click", "wait_for",
    }
    for tool in json.loads(allowlist.partition("=")[2]):
        assert command.index(f'mcp_servers.chrome_devtools.tools.{tool}.approval_mode="approve"') > command.index("mcp_servers={}")
    assert not any("jev" in value.lower() for value in command)


@pytest.mark.parametrize("exit_code", [0, 1])
def test_missing_stage1_output_does_not_reuse_old_batches(tmp_path, exit_code):
    async def scenario():
        root = tmp_path / "pipeline"
        stale = root / "jobs/uk_jobs_2026-10-12_run1.json"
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
            assert list((root / "jobs").glob("*.json")) == [stale]
            assert not (root / "searches/runs").exists()
    asyncio.run(scenario())


@pytest.mark.parametrize("explicit_engine, expected", [(None, "codex"), ("gemini", "gemini")])
def test_application_preparation_uses_app_default_only_when_engine_is_omitted(explicit_engine, expected):
    async def scenario():
        job = {"job_id": "saved-role"}
        with (
            patch.object(main, "get_job", return_value=job),
            patch.object(main.application_autofill_service, "_load_settings", return_value={
                "default_autofill_engine": "codex", "codex_model": "model",
            }),
            patch.object(main, "_launch_application_for_job") as launch,
        ):
            from backend.schemas import ApplicationAutofillV2Request
            request = ApplicationAutofillV2Request(job_id="saved-role", engine=explicit_engine)
            await main.start_application_autofill_v2(request)
            launch.assert_awaited_once_with(job, expected, False)

    asyncio.run(scenario())


@pytest.mark.parametrize("requested, demo, effective", [
    (False, False, None),
    (True, True, "off"),
    (True, False, "gemini"),
])
def test_repost_provider_only_runs_on_explicit_request(requested, demo, effective):
    settings = {"repost_matching_engine": "gemini", "gemini_analysis_cli_path": "standard-gemini", "gemini_analysis_model": "text-model"}
    with (
        patch.object(main, "is_demo", return_value=demo),
        patch.object(main.configuration_service, "load", return_value={"app_settings": settings}) as load,
        patch.object(main.job_repository, "checkpoints", return_value={}),
        patch.object(main.pipeline_api, "build_deduped_view", return_value={"records": {}, "batches": []}) as dedupe,
    ):
        result = main.get_deduped_view(country="UK", fuzzy=requested)
    assert result["repost_matching_engine"] == effective
    assert result["fuzzy"] == (effective == "gemini")
    if effective == "gemini":
        load.assert_called_once()
        assert dedupe.call_args.kwargs == {
            "fuzzy": True, "repost_provider": "gemini",
            "repost_model": "text-model", "repost_executable": "standard-gemini",
        }
    else:
        load.assert_not_called()
        assert not dedupe.call_args.kwargs


def test_browser_batch_excludes_definitive_rejections_even_if_no_role_is_eligible(tmp_path):
    record = copy.deepcopy(CONTRACTS["relocation_uk"])
    record["application_eligible"] = False
    record["hard_disqualifiers"] = ["EXPLICIT_NO_SPONSORSHIP"]
    target = tmp_path / "jobs/uk_jobs_2026-10-13_run1.json"
    ranked, eligible = results.finalize_records([record], root=tmp_path, path=target,
                                               country="UK", date="2026-10-13", api=main.pipeline_api)
    assert len(ranked) == 1 and eligible == 0
    assert main.read_json(target) == []
    assert record["canonical_key"] in main.read_json(tmp_path / "jobs/registry/jobs.json")["records"]
