"""Opt-in real MCP form test. Uses only a new headless disposable Chrome profile.

RUN_DEVTOOLS_MCP_SMOKE=1 enables this test; no employer pages or user tabs are read.
"""

import contextlib
import http.server
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading
import time

import pytest

from backend.services import application_autofill as af


pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_DEVTOOLS_MCP_SMOKE") != "1",
    reason="Opt in to a disposable local Chrome integration with RUN_DEVTOOLS_MCP_SMOKE=1",
)


class MCPClient:
    def __init__(self, command):
        self.process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", bufsize=1,
            **af._hidden_subprocess_kwargs(),
        )
        self.lines = queue.Queue()
        self.request_id = 0
        threading.Thread(target=self._read, daemon=True).start()
        self.request("initialize", {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "mission-control-disposable-fixture", "version": "1"},
        })
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _read(self):
        try:
            for line in self.process.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def _send(self, value):
        self.process.stdin.write(json.dumps(value) + "\n")
        self.process.stdin.flush()

    def request(self, method, params):
        self.request_id += 1
        self._send({"jsonrpc": "2.0", "id": self.request_id, "method": method, "params": params})
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            line = self.lines.get(timeout=max(.01, deadline - time.monotonic()))
            assert line is not None, "Fixture MCP server exited"
            try:
                response = json.loads(line)
            except json.JSONDecodeError:
                continue
            if response.get("id") != self.request_id:
                continue
            assert "error" not in response, response
            return response["result"]
        raise AssertionError("Fixture MCP request timed out")

    def tool(self, name, **arguments):
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        assert not result.get("isError"), result
        return "\n".join(item.get("text", "") for item in result.get("content", []) if item.get("type") == "text")

    def close(self):
        with contextlib.suppress(OSError):
            self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            # Only this owned fixture server and its headless Chrome children.
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.process.pid)],
                               capture_output=True, timeout=10, **af._hidden_subprocess_kwargs())
            else:
                self.process.terminate()
            self.process.wait(timeout=5)


def test_real_devtools_fills_uploads_and_preserves_other_pages(tmp_path):
    installed = af._find_devtools_mcp_cli()
    node = shutil.which("node")
    assert installed and node, "Install Node and chrome-devtools-mcp before opting in"
    cli, _version = installed
    form = b'''<!doctype html><title>Disposable job application</title>
      <form onsubmit="event.preventDefault(); window.fixtureSubmitted=true">
        <label>Full name<input id="name" aria-label="Full name"></label>
        <label>Email<input id="email" type="email" aria-label="Email"></label>
        <label>Location<select id="location" aria-label="Location">
          <option value="">Choose</option><option value="London">London</option></select></label>
        <label>Existing answer<input id="existing" aria-label="Existing answer" value="Keep this answer"></label>
        <label>Resume<input id="resume" type="file" aria-label="Resume"></label>
        <label>Privacy consent<input id="consent" type="checkbox"></label>
        <button>Submit application</button>
      </form>'''

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(form)

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = None
    try:
        client = MCPClient([node, str(cli), *af.DEVTOOLS_MCP_COMMON_ARGS,
                            "--headless", "--userDataDir", str(tmp_path / "chrome-profile")])
        schemas = {tool["name"]: tool["inputSchema"] for tool in client.request("tools/list", {})["tools"]}
        assert af.DEVTOOLS_REQUIRED_TOOLS <= schemas.keys()
        target_url = f"http://127.0.0.1:{server.server_port}/application"
        client.tool("new_page", url=target_url)
        pages = client.tool("list_pages")
        match = re.search(r"^\s*(\d+):[^\n]*" + re.escape(target_url), pages, re.MULTILINE)
        assert match, pages
        target = int(match[1])
        other_url = f"http://127.0.0.1:{server.server_port}/untouched"
        client.tool("new_page", url=other_url)
        pages = client.tool("list_pages")
        other = int(re.search(r"^\s*(\d+):[^\n]*" + re.escape(other_url), pages, re.MULTILINE)[1])
        client.tool("select_page", pageId=target)

        def call(name, page_id=target, **arguments):
            # The installed version may use selected-page context or explicit routing.
            if "pageId" in schemas[name].get("properties", {}):
                arguments["pageId"] = page_id
            return client.tool(name, **arguments)

        snapshot = call("take_snapshot")
        def uid(label):
            match = re.search(r'uid=([\w.-]+)\s+(?:textbox|combobox|button)\s+"' + re.escape(label) + r'"', snapshot)
            assert match, snapshot
            return match[1]

        call("fill_form", elements=[{"uid": uid("Full name"), "value": "Fixture Candidate"},
                                    {"uid": uid("Email"), "value": "fixture@example.test"},
                                    {"uid": uid("Location"), "value": "London"}])
        resume = tmp_path / "fixture-resume.txt"
        resume.write_text("Disposable resume upload fixture", encoding="utf-8")
        snapshot = call("take_snapshot")
        upload_schema = schemas["upload_file"]["properties"]
        file_args = {"filePaths": [str(resume)]} if "filePaths" in upload_schema else {"filePath": str(resume)}
        call("upload_file", uid=uid("Resume"), **file_args)
        state = call("evaluate_script", function="""() => JSON.stringify({
            name: document.querySelector('#name').value,
            email: document.querySelector('#email').value,
            location: document.querySelector('#location').value,
            existing: document.querySelector('#existing').value,
            file: document.querySelector('#resume').files[0]?.name,
            consent: document.querySelector('#consent').checked,
            submitted: !!window.fixtureSubmitted
        })""")
        for value in ("Fixture Candidate", "fixture@example.test", "London", "Keep this answer", "fixture-resume.txt"):
            assert value in state, state
        assert '\\"consent\\":false' in state or '"consent":false' in state, state
        assert '\\"submitted\\":false' in state or '"submitted":false' in state, state
        # Confirm a second page that existed throughout the fill was not changed.
        client.tool("select_page", pageId=other)
        unchanged = call("evaluate_script", page_id=other, function="""() =>
            document.querySelector('#name').value === '' &&
            document.querySelector('#email').value === '' &&
            document.querySelector('#location').value === '' &&
            document.querySelector('#resume').files.length === 0 &&
            !document.querySelector('#consent').checked && !window.fixtureSubmitted
            ? 'UNCHANGED' : 'CHANGED'""")
        assert 'UNCHANGED' in unchanged, unchanged
        assert other_url in client.tool("list_pages")
        print(f"DevTools {_version}: form fill, select, file upload, existing answer, consent, submission and second-page checks passed")
    finally:
        if client:
            client.close()
        server.shutdown()
        server.server_close()
