"""Isolated OpenCode v2 runs for Job Search."""

import json
import os
from pathlib import Path
import re
import shutil
from collections.abc import Iterable


def valid_model(model: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_./:@+-]*(?:#[A-Za-z0-9_.-]+)?", model))


def resolve_opencode(executable: str = "") -> str | None:
    if not executable:
        executable = (shutil.which("opencode.cmd") if os.name == "nt" else None) or "opencode"
    resolved = shutil.which(executable)
    if not resolved and Path(executable).is_absolute() and Path(executable).is_file():
        resolved = executable
    if not resolved:
        return None
    path = Path(resolved)
    if os.name == "nt" and path.suffix.lower() in {".cmd", ".bat", ".ps1", ""}:
        # Use the native executable behind the npm shim. This avoids shell
        # interpretation of prompts and keeps subprocess ownership direct.
        native = path.parent / "node_modules/@opencode/cli/bin/opencode.exe"
        return str(native) if native.is_file() else None
    return resolved


def configure_opencode(workspace: Path, *, browser: tuple[str, list[str]] | None = None,
                       browser_tools: Iterable[str] = (), read_paths: Iterable[Path] = ()) -> dict[str, str]:
    """Prepare a private workspace using the user's existing provider sign-in."""
    workspace = workspace.resolve()
    permissions = [{"action": "*", "resource": "*", "effect": "deny"}]
    policies = [
        {"action": "mcp.use", "resource": "*", "effect": "deny"},
        {"action": "skill.use", "resource": "*", "effect": "deny"},
        {"action": "tool.use", "resource": "*", "effect": "deny"},
    ]
    config: dict = {"permissions": permissions, "policies": policies}
    if browser:
        executable, args = browser
        config["mcp"] = {"servers": {"chrome_devtools": {
            "type": "local", "command": [executable, *args], "codemode": False, "timeout": 60_000,
        }}}
        policies.append({"action": "mcp.use", "resource": "chrome_devtools", "effect": "allow"})
        for tool in browser_tools:
            action = f"chrome_devtools_{tool}"
            permissions.append({"action": action, "resource": "*", "effect": "allow"})
            policies.append({"action": "tool.use", "resource": f"{action}:*", "effect": "allow"})
    for path in read_paths:
        path = path.resolve()
        resources = [("external_directory", f"{path.parent.as_posix()}/*"), ("read", path.as_posix())]
        # OpenCode authorizes files in the same Git worktree relative to the session directory.
        if path.anchor.casefold() == workspace.anchor.casefold():
            relative = Path(os.path.relpath(path, workspace)).as_posix()
            resources.append(("read", relative))
        for action, resource in resources:
            permissions.append({"action": action, "resource": resource, "effect": "allow"})
            policies.append({"action": "tool.use", "resource": f"{action}:{resource}", "effect": "allow"})
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "opencode.json").write_text(json.dumps(config), encoding="utf-8")
    env = os.environ.copy()
    env["XDG_CONFIG_HOME"] = str(workspace / ".config")
    env.pop("TYPESAFE_API_KEY", None)
    return env


def opencode_command(executable: str, model: str, *, interactive: bool = False) -> list[str]:
    options = ["mini"] if interactive else ["run", "--archived", "--format", "json"]
    if model:
        options.extend(["--model", model])
    return [executable, "--standalone", *options]


def result_text(lines: Iterable[str], *, allow_browser_tools: bool = False) -> str:
    """Extract the final successful text from OpenCode's JSON event stream."""
    text = []
    finished = False
    for line in lines:
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        part = event.get("part")
        part = part if isinstance(part, dict) else {}
        if kind == "error":
            error = event.get("error")
            raise ValueError(error.get("message", "OpenCode reported an error") if isinstance(error, dict) else "OpenCode reported an error")
        if kind == "tool_use" and (not allow_browser_tools or not str(part.get("tool", "")).startswith("chrome_devtools_")):
            raise ValueError("OpenCode used an unexpected tool")
        if kind == "step_start":
            text.clear()
            finished = False
        if kind == "text" and isinstance(part.get("text"), str):
            text.append(part["text"])
        if kind == "step_finish":
            finished = part.get("reason") == "stop"
    if not finished or not text:
        raise ValueError("OpenCode returned no complete response")
    return "".join(text)
