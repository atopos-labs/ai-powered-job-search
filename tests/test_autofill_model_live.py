"""Opt-in model smoke tests with a loopback-only fictional ATS."""

import http.server
import json
import os
import shutil
import subprocess
import threading
from types import SimpleNamespace

import pytest

from backend.services import application_autofill as af
from pipeline.scripts.opencode_cli import configure_opencode, opencode_command, resolve_opencode


@pytest.mark.parametrize("engine", ["codex", "opencode"])
def test_model_fills_a_synthetic_application(tmp_path, engine):
    opencode_model = os.getenv("RUN_AUTOFILL_OPENCODE_SMOKE_MODEL", "")
    if engine == "codex" and os.getenv("RUN_AUTOFILL_MODEL_SMOKE") != "1":
        pytest.skip("Opt in with RUN_AUTOFILL_MODEL_SMOKE=1")
    if engine == "opencode" and not opencode_model:
        pytest.skip("Opt in with RUN_AUTOFILL_OPENCODE_SMOKE_MODEL=provider/model")
    executable = shutil.which("codex") if engine == "codex" else resolve_opencode(os.getenv("AUTOFILL_OPENCODE_SMOKE_EXE", ""))
    node = shutil.which("node")
    installed = af._find_devtools_mcp_cli()
    if not executable or not node or not installed:
        pytest.skip(f"{engine} CLI, Node, and Chrome DevTools MCP are required")
    cli, _ = installed
    form = b"""<!doctype html><title>Demo Engineering Requisition</title>
    <h1>Example Instruments, Senior Engineer, Manchester, UK</h1>
    <form onsubmit="event.preventDefault(); window.submitted = true; track()">
      <label>How many calendar days must you serve with your current employer after accepting an offer?
        <input id="notice" type="number" min="0"></label>
      <label>May you lawfully work in this location today?
        <select id="auth"><option value="">Select</option><option>Yes</option><option>No</option></select></label>
      <div id="followup" hidden>
        <label>Would you need us to arrange a work permit before day one?
          <select id="sponsor"><option value="">Select</option><option>Yes</option><option>No</option></select></label>
        <label>Will you need company immigration assistance later?
          <select id="future"><option value="">Select</option><option>Yes</option><option>No</option></select></label>
      </div>
      <label>Annual base pay bracket, GBP
        <select id="pay"><option value="">Select</option><option>70,000-79,999</option>
          <option>80,000-89,999</option><option>90,000+</option></select></label>
      <label>Have you ever worked for Example Instruments?
        <select id="history"><option value="">Select</option><option>Yes</option><option>No</option></select></label>
      <label>Email<input id="email" value="candidate@example.test"></label>
      <label>I accept the privacy policy<input id="consent" type="checkbox"></label>
      <button type="submit">Submit application</button>
    </form>
    <script>
    let sequence = 0;
    function track() {
      const answers = Object.fromEntries([...document.querySelectorAll("input,select")]
        .map(x => [x.id, x.type === "checkbox" ? x.checked : x.value]));
      fetch("/state", {method:"POST", body:JSON.stringify({sequence:++sequence, answers, submitted:!!window.submitted})});
    }
    document.addEventListener("input", () => {
      document.querySelector("#followup").hidden = document.querySelector("#auth").value !== "Yes";
      track();
    });
    document.addEventListener("change", track);
    track();
    </script>"""
    states = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(form)

        def do_POST(self):
            states.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_args):
            pass

    service = af.ApplicationAutofillService.__new__(af.ApplicationAutofillService)
    service.pipeline_root = tmp_path
    receipt = tmp_path / "review.json"
    service.preparation_state = SimpleNamespace(review_path=lambda _session_id: receipt)
    config = tmp_path / "config"
    config.mkdir()
    documents = {
        "candidate_profile.json": {"candidate": {
            "employment": {"notice_period_days": 0},
            "ats_screening_assertions": {"work_authorization_by_country": {"UK": {"authorized": True}}},
        }},
        "secrets.local.json": {"email": "candidate@example.test"},
        "answers.json": {"answers": [
            {"pattern": "Require immigration sponsorship to begin this role?", "scope": "job:demo-001", "value": "No"},
            {"pattern": "Desired yearly base pay in pounds sterling", "scope": "job:demo-001", "value": "GBP 85,000 per year"},
            {"pattern": "Desired yearly base pay in pounds sterling", "scope": "job:demo-002", "value": "GBP 75,000 per year"},
        ]},
    }
    for name, data in documents.items():
        (config / name).write_text(json.dumps(data), encoding="utf-8")

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/application"
            browser = service._application_browser_args(cli, "demo", "demo-001", "UK", url, None, [
                *af.DEVTOOLS_MCP_COMMON_ARGS, "--headless", "--userDataDir", str(tmp_path / "chrome-profile"),
            ])
            prompt = service._codex_v2_prompt(url, None, job_id="demo-001", country_code="UK")
            browser_args = [str(af.APPLICATION_BROWSER_ADAPTER), *browser]
            if engine == "opencode":
                cwd = tmp_path / "opencode-session"
                env = configure_opencode(cwd, browser=(node, browser_args),
                                         browser_tools=sorted(af.APPLICATION_BROWSER_TOOLS - {"upload_file"}))
                command = [*opencode_command(executable, opencode_model), prompt]
                input_text = None
            else:
                cwd, env, input_text = tmp_path, None, prompt
                settings = [
                    'approval_policy="never"', 'model_reasoning_effort="medium"',
                    f"mcp_servers.chrome_devtools.command={json.dumps(node)}",
                    f"mcp_servers.chrome_devtools.args={json.dumps(browser_args)}",
                    "mcp_servers.chrome_devtools.startup_timeout_sec=60", "mcp_servers.chrome_devtools.tool_timeout_sec=60",
                    *(f'mcp_servers.chrome_devtools.tools.{tool}.approval_mode="approve"'
                      for tool in af.APPLICATION_BROWSER_TOOLS),
                ]
                command = [
                    executable, "exec", "--model", "gpt-6.2-sol", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                    "--skip-git-repo-check", "--sandbox", "read-only", "--cd", str(cwd), "--json",
                    *(arg for setting in settings for arg in ("-c", setting)), "-",
                ]
            run = subprocess.run(command, input=input_text, cwd=cwd, env=env,
                                 capture_output=True, encoding="utf-8", errors="replace", timeout=190)
        finally:
            server.shutdown()
            worker.join(timeout=5)

    if "Could not find Google Chrome" in run.stdout or "Could not find Google Chrome" in run.stderr:
        pytest.skip("Chrome for the disposable browser fixture is not installed")
    assert run.returncode == 0, (run.stderr or run.stdout)[-4000:]
    assert states, run.stdout[-4000:]
    assert max(states, key=lambda state: state["sequence"])["answers"] == {
        "notice": "0", "auth": "Yes", "sponsor": "No", "future": "", "pay": "80,000-89,999",
        "history": "", "email": "candidate@example.test", "consent": False,
    }
    assert not any(state["submitted"] for state in states)
    assert receipt.is_file(), run.stdout[-4000:]
    handoff = json.loads(receipt.read_text(encoding="utf-8"))
    assert (handoff["state"], handoff["discovered"], handoff["verified"], handoff["unresolved"]) == ("READY_FOR_REVIEW", 8, 5, 3)
