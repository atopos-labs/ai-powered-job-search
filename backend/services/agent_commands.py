"""Strategy registry for constructing external agent CLI invocations."""

from collections.abc import Callable
import json
from pathlib import Path

AgentCommandBuilder = Callable[[str, str, Path, str, str], list[str]]
CODEX_DISCOVERY_BROWSER_TOOLS = ("list_pages", "select_page", "navigate_page", "take_snapshot", "click", "wait_for")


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
    browser_mcp: tuple[str, list[str]] | None = None,
) -> list[str]:
    """Build the CLI arguments for an agent, defaulting legacy engines to Gemini."""
    strategy = _COMMAND_STRATEGIES.get(engine, _gemini_command)
    command = strategy(executable, model, workspace, prompt, effort)
    if browser_only:
        if engine == "codex":
            if browser_mcp is None:
                raise ValueError("Codex browser discovery requires Chrome DevTools MCP.")
            browser_executable, browser_args = browser_mcp
            index = command.index("--dangerously-bypass-approvals-and-sandbox")
            options = [
                "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config",
                "--ignore-rules", "--disable", "shell_tool", "--disable", "unified_exec",
                "--disable", "plugins", "--disable", "skill_search", "--disable", "skill_mcp_dependency_install",
                "--enable", "skip_host_skill_discovery",
                "-c", 'approval_policy="never"', "-c", 'web_search="disabled"',
                "-c", "project_doc_max_bytes=0", "-c", "suppress_unstable_features_warning=true",
                "-c", "mcp_servers={}",
                "-c", f"mcp_servers.chrome_devtools.command={json.dumps(browser_executable, ensure_ascii=False)}",
                "-c", f"mcp_servers.chrome_devtools.args={json.dumps(browser_args, ensure_ascii=False)}",
                "-c", "mcp_servers.chrome_devtools.required=true",
                "-c", "mcp_servers.chrome_devtools.startup_timeout_sec=60",
                "-c", f"mcp_servers.chrome_devtools.enabled_tools={json.dumps(CODEX_DISCOVERY_BROWSER_TOOLS)}",
            ]
            for tool in CODEX_DISCOVERY_BROWSER_TOOLS:
                options.extend(["-c", f'mcp_servers.chrome_devtools.tools.{tool}.approval_mode="approve"'])
            command[index:index + 1] = options
        else:
            command.extend(["--sandbox", "--disable-slash-commands"])
    return command
