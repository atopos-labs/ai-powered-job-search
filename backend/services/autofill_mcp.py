"""Register independent AGY browser connections without replacing other runs."""

import json
import logging
import os
import re
import uuid
from pathlib import Path

from pipeline.scripts.job_pipeline import json_file_lock

LOGGER = logging.getLogger(__name__)
SERVER_PREFIX = "job-autofill-"


def copy_agy_preferences(session_home):
    """Copy saved setup and existing workspace trust into private session files."""
    relative = Path(".gemini/antigravity-cli")
    native_root = Path(os.environ.get("USERPROFILE") or Path.home()) / relative
    for filename, keys in [("cache/onboarding.json", None), ("settings.json", ("colorScheme", "trustedWorkspaces"))]:
        try:
            state = json.loads((native_root / filename).read_text(encoding="utf-8-sig"))
            if not isinstance(state, dict):
                raise ValueError("Invalid AGY preferences")
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            LOGGER.warning("Could not read saved AGY preferences (%s); using first-run defaults", filename)
            continue
        inherited = state if keys is None else {key: state[key] for key in keys if key in state}
        if inherited:
            target = Path(session_home) / relative / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(inherited, indent=2) + "\n", encoding="utf-8")


def _update_server(name, entry, config_path=None):
    path = Path(config_path) if config_path else Path(os.environ.get("USERPROFILE") or Path.home()) / ".gemini/config/mcp_config.json"
    with json_file_lock(path):
        config = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        if not isinstance(config, dict) or not isinstance(config.setdefault("mcpServers", {}), dict):
            raise ValueError("AGY MCP configuration must contain an mcpServers object")
        if entry is None:
            if name not in config["mcpServers"]:
                return
            del config["mcpServers"][name]
        else:
            config["mcpServers"][name] = entry
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def register_agy_browser(node, devtools_cli, server_args, workspace, *, config_path=None):
    name = SERVER_PREFIX + uuid.uuid4().hex[:16]
    # Only AGY uses the private home. Chrome on Windows cannot enable remote
    # debugging when USERPROFILE points outside the native account profile.
    native_home = str(Path.home())
    entry = {"command": node, "args": [str(devtools_cli), *server_args], "cwd": str(workspace),
             "env": {"USERPROFILE": os.environ.get("USERPROFILE") or native_home,
                     "HOME": os.environ.get("HOME") or native_home}}
    _update_server(name, entry, config_path)
    return name


def remove_agy_browser(name, *, config_path=None):
    if not isinstance(name, str) or not re.fullmatch(SERVER_PREFIX + r"[0-9a-f]{16}", name):
        return
    try:
        _update_server(name, None, config_path)
    except (OSError, ValueError):
        LOGGER.warning("Could not remove the completed autofill browser connection %s", name)
