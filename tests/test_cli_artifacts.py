from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from backend.services import cli_artifacts

CID = "a0d42e27-786f-45c7-83ce-cf2be48ef0e0"
OTHER = "8d63da3b-e045-4305-9532-18b8a5113368"
cleanup = cli_artifacts.cleanup_session_outputs


def artifact(root, session=CID, step="1", name="output.txt"):
    path = root / session / ".system_generated/steps" / step / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("tool response", encoding="utf-8")
    return path


def test_removes_only_owned_conversation_numeric_step_output(tmp_path):
    output = artifact(tmp_path)
    other = artifact(tmp_path, OTHER)
    attachment = artifact(tmp_path, name="resume.pdf")
    custom = artifact(tmp_path, step="custom")
    metadata = tmp_path / CID / "metadata.json"
    metadata.write_text("history")
    assert cli_artifacts.cleanup_session_outputs(CID, root=tmp_path) == 1
    assert not output.exists()
    assert all(path.exists() for path in [other, attachment, custom, metadata])
    assert cli_artifacts.cleanup_session_outputs(CID, root=tmp_path) == 0


@pytest.mark.parametrize("value", [None, "", "../outside", "a0d42e27-786f-45c7-83ce-cf2be48ef0e0/../../other"])
def test_invalid_session_identifiers_cannot_delete_files(tmp_path, value):
    output = artifact(tmp_path)
    assert cli_artifacts.cleanup_session_outputs(value, root=tmp_path) == 0
    assert output.exists()


def test_redirected_output_cannot_delete_another_sessions_file(tmp_path):
    outside = artifact(tmp_path, OTHER)
    redirected = artifact(tmp_path)
    # Simulate a junction/symlink resolution without requiring Windows privileges.
    original = Path.resolve
    with patch.object(Path, "resolve", lambda path, *args, **kwargs: outside if path == redirected else original(path, *args, **kwargs)):
        assert cli_artifacts.cleanup_session_outputs(CID, root=tmp_path) == 0
    assert redirected.exists() and outside.exists()


def test_locked_output_is_best_effort(tmp_path):
    output = artifact(tmp_path)
    with patch.object(Path, "unlink", side_effect=PermissionError):
        assert cli_artifacts.cleanup_session_outputs(CID, root=tmp_path) == 0
    assert output.exists()


@pytest.mark.parametrize("code", [0, 1])
def test_interactive_cleanup_waits_for_exit_and_scopes_to_private_log(tmp_path, code):
    output = artifact(tmp_path)
    log = tmp_path / "diagnostics" / "cli.log"
    process = Mock()
    def spawn(command):
        Path(command[-1]).write_text(f"Created conversation {CID}\n", encoding="utf-8")
        assert command[-2] == "--log-file"
        return process
    def wait():
        assert output.exists()
        process.poll.return_value = code
        return code
    process.wait.side_effect = wait
    with patch.object(cli_artifacts.subprocess, "Popen", side_effect=spawn), patch.object(cli_artifacts, "cleanup_session_outputs", side_effect=lambda cid, root=None: cleanup(cid, root=tmp_path)), patch.object(cli_artifacts, "remove_agy_browser") as remove:
        assert cli_artifacts.run_interactive(["agy.exe", "--prompt-interactive", "fixture"], mcp_server="job-autofill-fixture", log_path=log) == code
        remove.assert_called_once_with("job-autofill-fixture")
    assert not output.exists()
    assert log.read_text(encoding="utf-8") == f"Created conversation {CID}\n"


def test_interrupted_interactive_session_preserves_outputs_if_child_is_alive(tmp_path):
    output = artifact(tmp_path)
    process = Mock()
    process.wait.side_effect = KeyboardInterrupt
    process.poll.return_value = None
    def spawn(command):
        Path(command[-1]).write_text(f"Created conversation {CID}\n", encoding="utf-8")
        return process
    with patch.object(cli_artifacts.subprocess, "Popen", side_effect=spawn), patch.object(cli_artifacts, "cleanup_session_outputs") as clean, patch.object(cli_artifacts, "remove_agy_browser") as remove:
        with pytest.raises(KeyboardInterrupt):
            cli_artifacts.run_interactive(["agy.exe"])
        clean.assert_not_called()
        remove.assert_not_called()
    assert output.exists()


def test_failed_cli_spawn_releases_its_browser_entry():
    with patch.object(cli_artifacts.subprocess, "Popen", side_effect=OSError("missing CLI")), patch.object(cli_artifacts, "remove_agy_browser") as remove:
        with pytest.raises(OSError):
            cli_artifacts.run_interactive(["missing-agy.exe"], mcp_server="job-autofill-fixture")
        remove.assert_called_once_with("job-autofill-fixture")


def test_private_agy_home_scopes_artifact_cleanup_and_mcp_removal(tmp_path):
    private_home = tmp_path / "private-home"
    output = artifact(private_home / ".gemini" / "antigravity-cli" / "brain")
    log = private_home / "cli.log"
    process = Mock()

    def spawn(command):
        Path(command[-1]).write_text(f"Created conversation {CID}\n", encoding="utf-8")
        return process

    def wait():
        process.poll.return_value = 0
        return 0

    process.wait.side_effect = wait
    with patch.object(cli_artifacts.subprocess, "Popen", side_effect=spawn), patch.object(cli_artifacts, "remove_agy_browser") as remove:
        assert cli_artifacts.run_interactive(
            ["agy.exe"], mcp_server="job-autofill-fixture", log_path=log, agy_home=private_home,
        ) == 0
        remove.assert_called_once_with(
            "job-autofill-fixture", config_path=private_home / ".gemini" / "config" / "mcp_config.json",
        )
    assert not output.exists()
