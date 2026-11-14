"""Development reload with cooperative worker shutdown on Windows.

Windows console events are unreliable for hidden, redirected desktop processes.
Use an IPC event to request Uvicorn's normal shutdown before replacing its worker.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import multiprocessing
import signal
import sys
import threading
from pathlib import Path

import uvicorn
from watchfiles import PythonFilter, watch

LOGGER = logging.getLogger("mission_control.reload")


def _serve(config: uvicorn.Config, stop_event) -> None:
    config.configure_logging()
    async def serve() -> None:
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve())
        try:
            while not task.done() and not stop_event.is_set():
                await asyncio.sleep(0.1)
            if stop_event.is_set():
                server.should_exit = True
            await task
        finally:
            if not task.done():
                server.should_exit = True
                await task

    asyncio.run(serve())


def run_reloader(config: uvicorn.Config, roots: list[Path], stop: threading.Event) -> None:
    context = multiprocessing.get_context("spawn")
    worker_stop = context.Event()
    worker = None

    def start_worker() -> None:
        nonlocal worker, worker_stop
        worker_stop = context.Event()
        worker = context.Process(target=_serve, args=(config, worker_stop))
        worker.start()
        LOGGER.info("Started development worker %s", worker.pid)

    def stop_worker() -> None:
        if worker is None:
            return
        worker_stop.set()
        worker.join(timeout=20)
        if worker.is_alive():
            # Never silently resume if a graceful shutdown could not complete.
            worker.terminate()
            worker.join(timeout=5)
            raise RuntimeError("Backend shutdown exceeded 20 seconds; inspect logs before restarting.")

    try:
        start_worker()
        for changes in watch(*roots, watch_filter=PythonFilter(), stop_event=stop,
                             force_polling=True, rust_timeout=1000, yield_on_timeout=True):
            if stop.is_set():
                break
            if worker is not None and not worker.is_alive():
                raise RuntimeError(f"Backend worker exited unexpectedly ({worker.exitcode}).")
            if changes:
                LOGGER.info("Python source changed; restarting backend gracefully")
                stop_worker()
                start_worker()
    finally:
        stop_worker()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8050)
    parser.add_argument("--app-dir", type=Path, default=Path.cwd())
    parser.add_argument("--reload-dir", type=Path, action="append", required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.app_dir.resolve()))
    logging.basicConfig(level=logging.INFO)
    stop = threading.Event()
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        handled = getattr(signal, name, None)
        if handled is not None:
            signal.signal(handled, lambda *_: stop.set())
    config = uvicorn.Config("backend.main:app", host=args.host, port=args.port,
                            timeout_graceful_shutdown=10)
    run_reloader(config, args.reload_dir, stop)


if __name__ == "__main__":
    main()
