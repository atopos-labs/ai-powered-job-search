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


def test_application_adapter_fills_conditional_fields_and_blocks_submission(tmp_path):
    installed = af._find_devtools_mcp_cli()
    node = shutil.which("node")
    assert installed and node, "Install Node and chrome-devtools-mcp before opting in"
    cli, version = installed
    adapter = Path(af.__file__).with_name("autofill_devtools.mjs")
    receipt = tmp_path / "review.json"
    submitted = threading.Event()
    form = b'''<!doctype html><title>Disposable adapter application</title>
      <form aria-label="Application" method="post" action="/submit">
        <label>Name as shown on official documents <input id="name" required></label>
        <fieldset role="radiogroup" aria-label="Available for a phone interview?"><legend>Available for a phone interview?</legend>
          <label><input type="radio" name="interview" id="interview-yes" checked>Yes</label>
          <label><input type="radio" name="interview" id="interview-no">No</label>
        </fieldset>
        <fieldset role="radiogroup" aria-label="Have you worked for this employer before?"><legend>Have you worked for this employer before?</legend>
          <label><input type="radio" name="prior" id="prior-yes">Yes</label>
          <label><input type="radio" name="prior" id="prior-no">No</label>
        </fieldset>
        <div id="details"></div>
        <fieldset role="radiogroup" aria-label="Privacy consent"><legend>Privacy consent</legend>
          <label><input type="radio" name="consent" id="consent-yes">Yes</label>
          <label><input type="radio" name="consent" id="consent-no">No</label>
        </fieldset>
        <button type="submit">Submit application</button>
      </form>
      <script>
        const prior = document.querySelector('#prior-yes');
        prior.addEventListener('change', () => {
          document.querySelector('#details').innerHTML = '<label>Former employee reference <input id="reference" required aria-invalid="true" aria-errormessage="problem"></label><div id="problem">Enter the six-digit reference.</div>';
          document.querySelector('#reference').addEventListener('input', (event) => {
            const old = event.target;
            const value = old.value;
            if (value === '123456') {
              const replacement = old.cloneNode();
              replacement.value = value;
              replacement.removeAttribute('aria-invalid');
              old.replaceWith(replacement);
              document.querySelector('#problem').remove();
            }
          });
        });
      </script>'''

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(form)

        def do_POST(self):
            submitted.set()
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = None
    try:
        url = f"http://127.0.0.1:{server.server_port}/application"
        client = MCPClient([node, str(adapter), str(cli), str(receipt), "", f"--application-url={url}",
                            *af.DEVTOOLS_MCP_COMMON_ARGS,
                            "--headless", "--userDataDir", str(tmp_path / "chrome-profile")])
        schemas = {tool["name"]: tool["inputSchema"] for tool in client.request("tools/list", {})["tools"]}
        assert {"inspect_application_fields", "report_application_review"} <= schemas.keys()
        assert not {"evaluate_script", "press_key", "new_page", "upload_file"} & schemas.keys()
        pages = client.tool("list_pages")
        target = int(re.search(r"^\s*(\d+):", pages, re.MULTILINE)[1])
        client.tool("select_page", pageId=target)

        def args(name, **arguments):
            if "pageId" in schemas[name].get("properties", {}):
                arguments["pageId"] = target
            return arguments

        def call(name, **arguments):
            return client.tool(name, **args(name, **arguments))

        def inventory():
            result = call("inspect_application_fields")
            payload = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", result)
            assert payload, result
            return {record["id"]: record for record in json.loads(payload[1]) if "id" in record}

        def uid(snapshot, role, label, group=None):
            if group:
                header, separator, snapshot = snapshot.partition(f'group "{group}"')
                assert separator, header
            match = re.search(rf'uid=([\w.-]+)\s+{role}\s+"{re.escape(label)}"', snapshot)
            assert match, snapshot
            return match[1]

        denied_navigation = client.request("tools/call", {
            "name": "navigate_page", "arguments": args("navigate_page", type="url", url=f"{url}/other"),
        })
        assert denied_navigation.get("isError")
        call("navigate_page", type="url", url=url)
        fields = inventory()
        assert len(fields) == 7 and "reference" not in fields
        assert fields["name"]["label"] == "Name as shown on official documents"
        assert fields["interview-yes"]["group"] == "Available for a phone interview?"
        assert fields["prior-yes"]["group"] == "Have you worked for this employer before?"
        snapshot = call("take_snapshot")
        call("fill", uid=uid(snapshot, "textbox", fields["name"]["label"]), value="Ada Lovelace")
        snapshot = call("take_snapshot")
        call("click", uid=uid(snapshot, "radio", "Yes", fields["prior-yes"]["group"]))

        fields = inventory()
        assert len(fields) == 8
        assert fields["prior-yes"]["checked"] and not fields["prior-no"]["checked"]
        assert fields["interview-yes"]["checked"] and not fields["interview-no"]["checked"]
        assert fields["reference"]["error"] == "Enter the six-digit reference."
        snapshot = call("take_snapshot")
        call("fill", uid=uid(snapshot, "textbox", fields["reference"]["label"]), value="123456")

        fields = inventory()
        assert fields["name"]["value"] == "Ada Lovelace"
        assert fields["reference"]["value"] == "123456" and "error" not in fields["reference"]
        assert not fields["consent-yes"]["checked"] and not fields["consent-no"]["checked"]
        snapshot = call("take_snapshot")
        consent = client.request("tools/call", {
            "name": "click", "arguments": args("click", uid=uid(snapshot, "radio", "Yes", "Privacy consent")),
        })
        assert consent.get("isError") and "candidate" in consent["content"][0]["text"]
        denied = client.request("tools/call", {
            "name": "click", "arguments": args("click", uid=uid(snapshot, "button", "Submit application")),
        })
        assert denied.get("isError") and "candidate" in denied["content"][0]["text"]
        assert not submitted.is_set() and url in client.tool("list_pages")
        assert not inventory()["consent-yes"]["checked"]
        assert not receipt.exists()
        call("report_application_review", state="READY_FOR_REVIEW", discovered=5, verified=4, unresolved=1)
        recorded = json.loads(receipt.read_text(encoding="utf-8"))
        assert recorded.pop("updated_at")
        assert recorded == {"state": "READY_FOR_REVIEW", "discovered": 5, "verified": 4, "unresolved": 1}
        after_handoff = client.request("tools/call", {
            "name": "fill", "arguments": args("fill", uid=uid(snapshot, "textbox", fields["name"]["label"]),
                                               value="Should never be written"),
        })
        assert after_handoff.get("isError")
        assert inventory()["name"]["value"] == "Ada Lovelace"
        assert not submitted.is_set()
        print(f"DevTools {version}: 5 questions, 4 verified, 1 left for review, 0 submissions")
    finally:
        if client:
            client.close()
        server.shutdown()
        server.server_close()
