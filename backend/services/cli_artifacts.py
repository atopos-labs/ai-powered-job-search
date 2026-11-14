"""Remove a finished AGY conversation's oversized tool-output files."""

import argparse
import logging
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from backend.services.autofill_mcp import remove_agy_browser

logger = logging.getLogger(__name__)
_CONVERSATION = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"


def cleanup_session_outputs(conversation_id, *, root=None):
    if not isinstance(conversation_id, str) or not re.fullmatch(_CONVERSATION, conversation_id):
        return 0
    base = Path(root) if root is not None else Path.home() / ".gemini/antigravity-cli/brain"
    session = base / conversation_id
    # Reject redirected paths, including Windows junctions. Never follow a CLI
    # artifact into another conversation or outside the expected cache directory.
    if session.resolve() != session.absolute():
        return 0
    removed = 0
    for output in session.glob(".system_generated/steps/*/output.txt"):
        try:
            if output.parent.name.isdecimal() and output.resolve() == output.absolute() and output.is_file():
                output.unlink()
                removed += 1
        except OSError as exc:
            logger.warning("Could not clean AGY output for %s: %s", conversation_id, type(exc).__name__)
    return removed


def run_interactive(command, *, mcp_server=None, log_path=None, agy_home=None):
    """Keep the visible CLI interactive, then clean only its newly created IDs.

    This wrapper stays with the CLI even when the backend reloads. The private
    log identifies its conversations without scanning other users' CLI sessions.
    """
    with tempfile.TemporaryDirectory(prefix="agy-session-", ignore_cleanup_errors=True) as folder:
        log = Path(log_path) if log_path else Path(folder) / "cli.log"
        private_home = Path(agy_home) if agy_home else None
        mcp_config = private_home / ".gemini" / "config" / "mcp_config.json" if private_home else None

        def remove_browser_registration():
            if not mcp_server:
                return
            if mcp_config:
                remove_agy_browser(mcp_server, config_path=mcp_config)
            else:
                remove_agy_browser(mcp_server)

        log.parent.mkdir(parents=True, exist_ok=True)
        try:
            process = subprocess.Popen([*command, "--log-file", str(log)])
        except (OSError, ValueError):
            remove_browser_registration()
            raise
        try:
            return process.wait()
        finally:
            # Ctrl+C/forced interruption may leave a child running. Its files
            # must remain available until it has actually exited.
            if process.poll() is not None:
                remove_browser_registration()
            if process.poll() is not None and log.is_file():
                try:
                    artifact_root = (
                        private_home / ".gemini" / "antigravity-cli" / "brain"
                        if private_home else None
                    )
                    with log.open(encoding="utf-8", errors="replace") as stream:
                        for line in stream:
                            match = re.search(r"Created conversation (" + _CONVERSATION + r")\b", line)
                            if match:
                                cleanup_session_outputs(match[1], root=artifact_root)
                except OSError as exc:
                    logger.warning("Could not clean completed AGY session: %s", type(exc).__name__)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mcp-server")
    parser.add_argument("--log-file")
    parser.add_argument("--agy-home")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    sys.exit(run_interactive(args.command, mcp_server=args.mcp_server, log_path=args.log_file, agy_home=args.agy_home))
