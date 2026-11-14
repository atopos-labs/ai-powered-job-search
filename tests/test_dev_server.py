"""Real development-worker startup, reload and graceful shutdown without user data."""

import json
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

import uvicorn

from backend.dev_server import run_reloader


def test_worker_reloads_python_source_and_shuts_down_cleanly(tmp_path):
    module = tmp_path / "isolated_reload_app.py"
    shutdown_log = tmp_path / "shutdown.txt"
    template = '''
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
@asynccontextmanager
async def lifespan(app):
    yield
    with Path({log!r}).open("a") as stream:
        stream.write("shutdown\\n")
app = FastAPI(lifespan=lifespan)
@app.get("/")
async def version():
    return {{"version": {version}}}
'''
    module.write_text(template.format(log=str(shutdown_log), version=1), encoding="utf-8")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config = uvicorn.Config("isolated_reload_app:app", host="127.0.0.1", port=port,
                            log_level="warning", timeout_graceful_shutdown=2)
    stop = threading.Event()
    failures = []
    def supervise():
        try:
            run_reloader(config, [tmp_path], stop)
        except BaseException as exc:
            failures.append(exc)
    thread = threading.Thread(target=supervise)
    sys.path.insert(0, str(tmp_path))

    def wait_version(expected):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if failures:
                raise failures[0]
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=0.5) as response:
                    if json.load(response)["version"] == expected:
                        return
            except (OSError, urllib.error.URLError):
                pass
            time.sleep(0.1)
        raise AssertionError(f"Worker did not serve version {expected}")

    try:
        thread.start()
        wait_version(1)
        # Different length avoids timestamp/size bytecode-cache reuse.
        module.write_text(template.format(log=str(shutdown_log), version=222), encoding="utf-8")
        wait_version(222)
    finally:
        stop.set()
        thread.join(timeout=25)
        sys.path.remove(str(tmp_path))
    assert not thread.is_alive()
    assert not failures
    assert shutdown_log.read_text().splitlines() == ["shutdown", "shutdown"]
