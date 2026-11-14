"""Strategy registry for constructing external agent CLI invocations."""

from collections.abc import Callable
from pathlib import Path

AgentCommandBuilder = Callable[[str, str, Path, str, str], list[str]]


def _codex_command(executable: str, model: str, _workspace: Path, prompt: str, _effort: str) -> list[str]:
    return [
        executable,
        "exec",
        "--model",
        model,
        "--json",
        "--dangerously-bypass-approvals-and-sandbox",
        prompt,
    ]


def _gemini_command(executable: str, model: str, workspace: Path, prompt: str, effort: str) -> list[str]:
    return [
        executable,
        "--model",
        model,
        "--effort",
        effort,
        "--add-dir",
        str(workspace),
        "--output-format",
        "stream-json",
        "--print",
        prompt,
        "--dangerously-skip-permissions",
    ]


_COMMAND_STRATEGIES: dict[str, AgentCommandBuilder] = {
    "codex": _codex_command,
    "gemini": _gemini_command,
}


def build_agent_command(
    engine: str,
    executable: str,
    model: str,
    workspace: Path,
    prompt: str,
    effort: str = "medium",
    *,
    browser_only: bool = False,
) -> list[str]:
    """Build the CLI arguments for an agent, defaulting legacy engines to Gemini."""
    strategy = _COMMAND_STRATEGIES.get(engine, _gemini_command)
    command = strategy(executable, model, workspace, prompt, effort)
    if browser_only:
        if engine == "codex":
            index = command.index("--dangerously-bypass-approvals-and-sandbox")
            command[index:index + 1] = [
                "--sandbox", "read-only", "--skip-git-repo-check", "-c", 'approval_policy="never"',
                "-c", 'mcp_servers.jev-browser.enabled_tools=["jev_navigate"]',
                "-c", 'mcp_servers.jev-browser.tools.jev_navigate.approval_mode="approve"',
            ]
        else:
            command.extend(["--sandbox", "--disable-slash-commands"])
    return command
