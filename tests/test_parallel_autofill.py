"""Exercise parallel launch orchestration with disposable state and fake CLIs."""

import asyncio
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.services import application_autofill as af
from backend.services.autofill_mcp import register_agy_browser, remove_agy_browser


@pytest.fixture
def launches(tmp_path, monkeypatch):
    if af.os.name != "nt":
        pytest.skip("The interactive desktop launcher requires Windows")
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    shared_config = tmp_path / ".gemini/config/mcp_config.json"
    shared_config.parent.mkdir(parents=True)
    shared_config.write_text('{"mcpServers":{"unrelated":{"command":"do-not-launch"}}}')
    config = tmp_path / "pipeline/config"
    config.mkdir(parents=True)
    (config / "candidate_profile.json").write_text('{"candidate": {}}', encoding="utf-8")
    bin_dir = tmp_path / "bin"
    npm_cli = bin_dir / "node_modules/npm/bin/npx-cli.js"
    npm_cli.parent.mkdir(parents=True)
    npm_cli.touch()
    settings = {"codex_model": "test", "gemini_model": "test", "opencode_model": "fixture/test"}
    configuration = SimpleNamespace(load=lambda: {"app_settings": settings}, resolve_cli=lambda engine, settings: engine)
    service = af.ApplicationAutofillService(tmp_path / "pipeline", configuration, checkpoint_reader=lambda _: None)
    monkeypatch.setattr(service, "_resume_path", lambda: None)
    monkeypatch.setattr(service, "_verify_devtools_mcp_tools", AsyncMock(return_value=True))
    monkeypatch.setattr(service, "_verify_codex_mcp_config", AsyncMock(return_value=True))
    monkeypatch.setattr(af.shutil, "which", lambda name: str(bin_dir / name))
    monkeypatch.setattr(af, "_find_devtools_mcp_cli", lambda: (tmp_path / "mcp.js", "1.0.0"))
    monkeypatch.setattr(af, "resolve_opencode", lambda name: str(bin_dir / name))
    monkeypatch.setattr(af, "_await_process_startup", AsyncMock(return_value=True))
    spawned = []

    def spawn(command, **kwargs):
        process = SimpleNamespace(pid=1000 + len(spawned), returncode=None, env=kwargs.get("env"))
        process.poll = lambda: process.returncode
        spawned.append((command, process))
        return process

    monkeypatch.setattr(af.subprocess, "Popen", spawn)

    async def launch(engine, job_id):
        job = {"job_id": job_id, "company": "Fixture", "title": job_id,
               "country_code": "UK", "exact_apply_url": f"https://example.test/jobs/{job_id}"}
        method = {"gemini": service.launch_gemini_interactive, "codex": service.launch_codex_v2,
                  "opencode": service.launch_opencode}[engine]
        return await method(job)

    return service, spawned, launch, service.pipeline_root / "applications/autofill_agy"


def agy_servers(root):
    return {name: entry for path in root.glob("*/.gemini/config/mcp_config.json")
            for name, entry in json.loads(path.read_text())["mcpServers"].items()}


def test_opencode_preparation_uses_dedicated_chrome_and_disables_unconfirmed_uploads(launches):
    service, spawned, launch, _ = launches
    response = asyncio.run(launch("opencode", "one"))
    command, process = spawned[0]
    assert command[1:5] == ["--standalone", "mini", "--model", "fixture/test"]
    assert "read_application_context" in command[-1]
    config = json.loads((Path(process.env["XDG_CONFIG_HOME"]).parent / "opencode.json").read_text())
    assert set(config["mcp"]["servers"]) == {"chrome_devtools"}
    assert not any(rule["action"] == "read" and rule["effect"] == "allow" for rule in config["permissions"])
    assert not any(rule["resource"].startswith("read:") and rule["effect"] == "allow" for rule in config["policies"])
    assert any(
        rule["action"] == "chrome_devtools_read_application_context" and rule["effect"] == "allow"
        for rule in config["permissions"]
    )
    assert not any(rule["action"] == "chrome_devtools_upload_file" for rule in config["permissions"])
    assert response.model == "fixture/test"
    assert service.preparation_state.get(response.preparation_session_id)["engine"] == "opencode"


def test_opencode_current_tab_uses_autoconnect_and_the_original_posting_tab(launches):
    service, spawned, _launch, _config_root = launches
    target_url = "https://example.test/jobs/1/application?source=fixture"
    page_title = "Staff Engineer at Fixture"
    job = {
        "job_id": "one", "company": "Fixture", "title": "Staff Engineer", "country_code": "UK",
        "exact_apply_url": "https://example.test/jobs/1/application",
    }
    response = asyncio.run(service.launch_opencode(job, target_url=target_url, target_page_title=page_title))
    command, process = spawned[0]
    config = json.loads((Path(process.env["XDG_CONFIG_HOME"]).parent / "opencode.json").read_text())
    args = config["mcp"]["servers"]["chrome_devtools"]["command"]
    assert "--autoConnect" in args
    assert "--userDataDir" not in args and "--channel" not in args
    tools = {rule["action"] for rule in config["permissions"] if rule["effect"] == "allow"}
    assert {"chrome_devtools_list_pages", "chrome_devtools_select_page", "chrome_devtools_fill_form"} <= tools
    assert not tools & {"chrome_devtools_navigate_page", "chrome_devtools_evaluate_script", "chrome_devtools_upload_file"}
    prompt = command[-1]
    assert target_url in prompt and page_title in prompt
    assert "find exactly one page with the expected URL" in prompt
    assert "Preserve all existing answers" in prompt
    assert "Never click a final Submit" in prompt
    assert service.preparation_state.get(response.preparation_session_id)["browser_mode"] == "current_tab"


@pytest.mark.parametrize("engines", [("codex", "codex"), ("gemini", "gemini"), ("gemini", "codex"), ("gemini",) * 4])
def test_different_jobs_start_concurrently_with_distinct_browsers(launches, monkeypatch, engines):
    service, spawned, launch, config_path = launches

    async def scenario():
        both_started = asyncio.Event()
        count = 0

        async def startup(process):
            nonlocal count
            count += 1
            if count == len(engines):
                both_started.set()
            await asyncio.wait_for(both_started.wait(), 2)
            return True

        monkeypatch.setattr(af, "_await_process_startup", startup)
        results = await asyncio.gather(*(launch(engine, str(index)) for index, engine in enumerate(engines)))
        assert {result.job_id for result in results} == {str(index) for index in range(len(engines))}
        assert len({result.terminal_pid for result in results}) == len(engines)

    asyncio.run(scenario())
    assert len(service._autofill_processes) == len(engines)
    assert not service._launching_jobs
    browser_args = []
    servers = agy_servers(config_path)
    homes = []
    for command, process in spawned:
        if "--mcp-server" in command:
            name = command[command.index("--mcp-server") + 1]
            assert name in servers and name in command[-1]
            assert all(other not in command[-1] for other in servers if other != name)
            home = Path(process.env["USERPROFILE"])
            homes.append(home)
            assert process.env["HOME"] == str(home)
            assert servers[name]["env"]["USERPROFILE"] == str(config_path.parents[2])
            assert servers[name]["env"]["USERPROFILE"] != str(home)
            assert json.loads((home / ".gemini/config/mcp_config.json").read_text())["mcpServers"] == {name: servers[name]}
            assert command[command.index("--log-file") + 1] == str(home / "cli.log")
            browser_args.append(servers[name]["args"])
        else:
            browser_args.append(json.loads(next(arg.split("=", 1)[1] for arg in command if arg.startswith("mcp_servers.chrome_devtools.args="))))
    profiles = [args[args.index("--userDataDir") + 1] for args in browser_args]
    assert all("--no-usage-statistics" in args and "--no-performance-crux" in args for args in browser_args)
    assert all("--extension" not in args and "--autoConnect" not in args for args in browser_args)
    assert len(set(profiles)) == len(engines)
    assert len(set(homes)) == engines.count("gemini")
    shared = config_path.parents[2] / ".gemini/config/mcp_config.json"
    assert json.loads(shared.read_text())["mcpServers"] == {"unrelated": {"command": "do-not-launch"}}
    assert all(Path(profile).is_relative_to(service.pipeline_root / "browser-profiles/autofill") for profile in profiles)


def test_same_job_is_blocked_during_startup_and_while_running(launches, monkeypatch):
    service, spawned, launch, _ = launches

    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()

        async def startup(process):
            started.set()
            await release.wait()
            return True

        monkeypatch.setattr(af, "_await_process_startup", startup)
        first = asyncio.create_task(launch("gemini", "one"))
        await asyncio.wait_for(started.wait(), 2)
        try:
            with pytest.raises(af.ApplicationAutofillError) as duplicate:
                await launch("codex", "one")
            assert duplicate.value.code == "autofill_job_busy"
        finally:
            release.set()
            await first
        with pytest.raises(af.ApplicationAutofillError):
            await launch("gemini", "one")

    asyncio.run(scenario())
    assert len(spawned) == 1 and not service._launching_jobs


@pytest.mark.parametrize("engine", ["gemini", "codex", "opencode"])
@pytest.mark.parametrize("confirmed", [False, True])
def test_launchers_only_authorize_resume_path_after_opt_in(launches, monkeypatch, engine, confirmed):
    service, spawned, _launch, _config_root = launches
    resume = service.pipeline_root / "resumes/fixture.pdf"
    resume.parent.mkdir(parents=True)
    resume.write_bytes(b"%PDF-1.4 disposable test resume")
    monkeypatch.setattr(service, "_resume_path", lambda: resume)
    job = {"job_id": "resume-fixture", "company": "Fixture", "title": "Engineer",
           "country_code": "UK", "exact_apply_url": "https://example.test/jobs/resume"}
    method = {
        "gemini": service.launch_gemini_interactive,
        "codex": service.launch_codex_v2,
        "opencode": service.launch_opencode,
    }[engine]
    asyncio.run(method(job, attach_resume_confirmed=confirmed))
    prompt = spawned[0][0][-1]
    assert "read_application_context" in prompt
    assert (str(resume.resolve()) in prompt) is confirmed
    command, process = spawned[0]
    if engine == "gemini":
        config_path = Path(process.env["USERPROFILE"]) / ".gemini/config/mcp_config.json"
        args = next(iter(json.loads(config_path.read_text())["mcpServers"].values()))["args"]
        server_name = command[command.index("--mcp-server") + 1]
        permissions = json.loads(command[command.index("--settings") + 1])["permissions"]
        assert f"mcp({server_name}/navigate_page)" in permissions["allow"]
        assert (f"mcp({server_name}/upload_file)" in permissions["allow"]) is confirmed
        assert (f"read_file({resume.resolve().as_posix()})" in permissions["allow"]) is confirmed
    elif engine == "opencode":
        config_path = Path(process.env["XDG_CONFIG_HOME"]).parent / "opencode.json"
        config = json.loads(config_path.read_text())
        args = config["mcp"]["servers"]["chrome_devtools"]["command"]
        reads = {rule["resource"] for rule in config["permissions"] if rule["action"] == "read" and rule["effect"] == "allow"}
        assert reads == ({resume.resolve().as_posix(), "../../../../resumes/fixture.pdf"} if confirmed else set())
        assert {
            rule["resource"] for rule in config["policies"]
            if rule["resource"].startswith("read:") and rule["effect"] == "allow"
        } == {f"read:{path}" for path in reads}
        assert any(rule["action"] == "chrome_devtools_upload_file" for rule in config["permissions"]) is confirmed
    else:
        args = json.loads(next(arg.split("=", 1)[1] for arg in command if arg.startswith("mcp_servers.chrome_devtools.args=")))
        tools = json.loads(next(arg.split("=", 1)[1] for arg in command if arg.startswith("mcp_servers.chrome_devtools.enabled_tools=")))
        assert ("upload_file" in tools) is confirmed
        assert {"list_pages", "select_page", "fill_form", "report_application_review"} <= set(tools)
        assert "evaluate_script" not in tools
        assert all(f'mcp_servers.chrome_devtools.tools.{tool}.approval_mode="approve"' in command for tool in tools)
        assert command[command.index("--ask-for-approval") + 1] == "never"
        assert command[command.index("--sandbox") + 1] == "read-only"
    [context] = [argument for argument in args if argument.startswith("--candidate-context=")]
    python, config_dir, job_id, country = json.loads(context.split("=", 1)[1])
    assert Path(python).resolve() == Path(sys.executable).resolve()
    assert Path(config_dir).resolve() == service.pipeline_root / "config"
    assert (job_id, country) == ("resume-fixture", "UK")
    assert ("--workspace" in args) is confirmed
    if confirmed:
        assert args[args.index("--workspace") + 1] == str(resume.resolve().parent)
    if not confirmed:
        assert "Resume upload was not selected" in prompt
    assert service.preparation_state.list_recent()[0]["resume_attachment_confirmed"] is confirmed


def test_failed_job_releases_its_reservation_and_preserves_other_browser(launches, monkeypatch):
    service, spawned, launch, config_path = launches

    async def scenario():
        await launch("gemini", "one")
        original_servers = agy_servers(config_path)
        async def dies_during_startup(process):
            process.returncode = 1
            return False

        monkeypatch.setattr(af, "_await_process_startup", dies_during_startup)
        with pytest.raises(af.ApplicationAutofillError) as failure:
            await launch("gemini", "two")
        assert failure.value.code == "gemini_exited_early"
        assert agy_servers(config_path) == original_servers
        assert not service._launching_jobs
        monkeypatch.setattr(af, "_await_process_startup", AsyncMock(return_value=True))
        await launch("codex", "two")
        assert service._autofill_processes["one"].poll() is None

    asyncio.run(scenario())


def test_failed_spawn_removes_only_its_agy_entry_and_allows_retry(launches, monkeypatch):
    service, spawned, launch, config_path = launches

    async def scenario():
        await launch("gemini", "one")
        original = agy_servers(config_path)
        spawn = af.subprocess.Popen

        def fails(*args, **kwargs):
            raise OSError("Fixture process failed to start")

        monkeypatch.setattr(af.subprocess, "Popen", fails)
        with pytest.raises(af.ApplicationAutofillError) as failure:
            await launch("gemini", "two")
        assert failure.value.code == "gemini_launch_failed"
        assert not service._launching_jobs
        assert agy_servers(config_path) == original
        monkeypatch.setattr(af.subprocess, "Popen", spawn)
        await launch("gemini", "two")

    asyncio.run(scenario())
    assert len(spawned) == 2


def test_current_tab_uses_devtools_autoconnect_and_records_target_context(launches):
    service, spawned, _launch, config_root = launches
    job = {
        "job_id": "current-tab-job", "company": "Fixture", "title": "Staff Engineer",
        "country_code": "UK", "exact_apply_url": "https://example.test/jobs/1",
    }

    async def scenario():
        result = await service.launch_gemini_interactive(
            job,
            browser_mode="current_tab",
            target_url="https://example.test/jobs/1",
            target_page_title="Staff Engineer at Fixture",
        )
        assert result.preparation_session_id

    asyncio.run(scenario())
    command, process = spawned[0]
    server_name = command[command.index("--mcp-server") + 1]
    assert "--dangerously-skip-permissions" not in command
    config_path = Path(process.env["USERPROFILE"]) / ".gemini/config/mcp_config.json"
    server = json.loads(config_path.read_text())["mcpServers"][server_name]
    args = server["args"]
    assert Path(args[0]).is_absolute()
    assert "--autoConnect" in args
    assert "--no-usage-statistics" in args and "--no-performance-crux" in args
    assert "--extension" not in args and "--userDataDir" not in args
    assert "--agy-home" in command
    assert command[command.index("--agy-home") + 1] == process.env["USERPROFILE"]
    permissions = json.loads(command[command.index("--settings") + 1])["permissions"]
    tools = {
        f"mcp({server_name}/{tool})"
        for tool in ("list_pages", "select_page", "take_snapshot", "click", "fill", "fill_form",
                     "inspect_application_fields", "read_application_context", "report_application_review")
    }
    schema_dir = Path(process.env["USERPROFILE"]) / ".gemini/antigravity-cli/mcp" / server_name
    assert set(permissions["allow"]) == tools | {f"read_file({schema_dir.as_posix()})"}
    assert "command(*)" in permissions["deny"]
    prompt = command[-1]
    assert "https://example.test/jobs/1" in prompt
    assert "Staff Engineer at Fixture" in prompt
    assert "Do not call navigate_page" in prompt
    assert "call `list_pages`" in prompt
    assert "duplicate tabs share the expected URL" in prompt
    assert "explicitly use it on every page-scoped tool" in prompt
    assert "chrome://inspect/#remote-debugging" in prompt
    assert "pending file chooser is not required" in prompt
    assert service.preparation_state.list_recent()[0]["browser_mode"] == "current_tab"


@pytest.mark.parametrize("profile", ["Profile 1;evil", "Profile 1", "Default"])
def test_current_tab_rejects_legacy_profile_directory_before_launch(launches, profile):
    service, spawned, _launch, _config_root = launches
    job = {
        "job_id": "invalid-profile-job", "company": "Fixture", "title": "Staff Engineer",
        "country_code": "UK", "exact_apply_url": "https://example.test/jobs/1",
    }

    async def scenario():
        with pytest.raises(af.ApplicationAutofillError) as error:
            await service.launch_gemini_interactive(
                job, browser_mode="current_tab", chrome_profile_dir_name=profile,
            )
        assert error.value.code == "chrome_profile_invalid"

    asyncio.run(scenario())
    assert not spawned
    assert not service._launching_jobs


def test_cancelled_request_keeps_ownership_of_its_running_terminal(launches, monkeypatch):
    service, spawned, launch, _ = launches

    async def scenario():
        started = asyncio.Event()

        async def startup(process):
            started.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(af, "_await_process_startup", startup)
        first = asyncio.create_task(launch("codex", "one"))
        await asyncio.wait_for(started.wait(), 2)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert not service._launching_jobs
        with pytest.raises(af.ApplicationAutofillError) as duplicate:
            await launch("gemini", "one")
        assert duplicate.value.code == "autofill_job_busy"
        monkeypatch.setattr(af, "_await_process_startup", AsyncMock(return_value=True))
        await launch("gemini", "two")

    asyncio.run(scenario())
    assert len(spawned) == 2


def test_closing_one_review_does_not_release_another_job(launches):
    service, spawned, launch, _ = launches

    async def scenario():
        await asyncio.gather(launch("codex", "one"), launch("codex", "two"))
        sessions = {item["job_id"]: item for item in service.preparation_state.list_recent()}
        first_id = sessions["one"]["session_id"]
        receipt = service.preparation_state.review_path(first_id)
        receipt.parent.mkdir(parents=True, exist_ok=True)
        counts = {"discovered": 3, "verified": 2, "unresolved": 1}
        receipt.write_text(json.dumps({
            "state": "READY_FOR_REVIEW", **counts, "updated_at": datetime.now(timezone.utc).isoformat(),
        }), encoding="utf-8")
        review = service.preparation_state.get(first_id)
        assert review["state"] == "READY_FOR_REVIEW"
        assert review["review_counts"] == counts
        service._autofill_processes["one"].returncode = 0
        closed = service.close_preparation_session(first_id)
        assert closed["state"] == "CLOSED"
        assert closed["review_counts"] == counts
        assert service._autofill_processes["two"].poll() is None
        second = service.preparation_state.get(sessions["two"]["session_id"])
        assert second["state"] == "INSPECTING"
        assert not second.get("review_counts")
        await launch("codex", "one")

    asyncio.run(scenario())
    assert len(spawned) == 3


def test_agy_registration_and_cleanup_preserve_concurrent_and_unrelated_entries(tmp_path):
    path = tmp_path / "mcp_config.json"
    unrelated = {"command": "existing-tool"}
    path.write_text(json.dumps({"mcpServers": {"existing": unrelated}, "otherSetting": True}))

    def register(index):
        return register_agy_browser("node", tmp_path / "mcp.js", ["--user-data-dir", str(tmp_path / str(index))], tmp_path, config_path=path)

    with ThreadPoolExecutor(max_workers=4) as pool:
        names = list(pool.map(register, range(8)))
    assert len(set(names)) == 8
    original = json.loads(path.read_text())
    assert len(original["mcpServers"]) == 9
    remove_agy_browser(names[0], config_path=path)
    remaining = json.loads(path.read_text())
    assert set(remaining["mcpServers"]) == set(original["mcpServers"]) - {names[0]}
    assert remaining["mcpServers"]["existing"] == unrelated and remaining["otherSetting"] is True
    remove_agy_browser("existing", config_path=path)
    assert json.loads(path.read_text()) == remaining


def test_invalid_agy_configuration_is_not_overwritten(tmp_path):
    path = tmp_path / "mcp_config.json"
    path.write_text('{"mcpServers": []}')
    with pytest.raises(ValueError):
        register_agy_browser("node", tmp_path / "mcp.js", [], tmp_path, config_path=path)
    assert path.read_text() == '{"mcpServers": []}'
