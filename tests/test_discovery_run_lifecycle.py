"""Isolated persistence, recovery, SSE replay, and process ownership checks."""

from __future__ import annotations

from test_support import IsolatedTestCase

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline" / "scripts"))

from backend.services.discovery_run_state import DiscoveryRunStateStore


class DiscoveryRunStateTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.pipeline_root = self.root / "pipeline"
        self.store = DiscoveryRunStateStore(self.pipeline_root)

    def test_state_and_sequenced_events_restore_and_ignore_torn_trailing_line(self):
        events = [
            {"type": "system", "text": "start", "_sse_id": 1},
            {"type": "log", "text": "saved", "_sse_id": 2},
        ]
        self.store.initialize_events("run-1", events)
        self.store.save({
            "run_id": "run-1", "country": "UK", "status": "RUNNING",
            "started_at": "2026-10-09T00:00:00Z", "saved_jobs": 3,
            "run_metrics": {"request_limit_per_source": 50, "saved_count": 3},
            "secret": "must not persist",
        })
        event_file = self.pipeline_root / "searches" / "history" / "run-1.jsonl"
        with event_file.open("a", encoding="utf-8") as handle:
            handle.write('{"torn":')

        restored = self.store.load_recent()
        self.assertEqual(len(restored), 1)
        self.assertEqual(restored[0]["status"], "RUNNING")
        self.assertEqual([event["_sse_id"] for event in restored[0]["events"]], [1, 2])
        self.assertEqual(restored[0]["run_metrics"], {"request_limit_per_source": 50, "saved_count": 3})
        metadata_file = self.pipeline_root / "searches" / "history" / "run-1.json"
        self.assertNotIn("secret", json.loads(metadata_file.read_text(encoding="utf-8")))

    def test_startup_marks_stale_active_run_interrupted_and_persists_terminal_event(self):
        batch_path = self.pipeline_root / "jobs" / "uk_jobs_2026-10-09_run1.json"
        batch_path.parent.mkdir(parents=True, exist_ok=True)
        batch_bytes = b'[{"job_id":"saved-role"}]\n'
        batch_path.write_bytes(batch_bytes)
        self.store.initialize_events("run-2", [{"type": "system", "text": "start", "_sse_id": 1}])
        self.store.save({
            "run_id": "run-2", "country": "UK", "status": "RUNNING",
            "started_at": "2026-10-09T00:00:00Z", "saved_jobs": 2,
            "run_metrics": {"inspected_count": 4, "unique_count": 3, "saved_count": 2},
        })
        from backend import main

        with patch.object(main, "DISCOVERY_RUN_STATE", self.store), patch.object(main, "RUNS", {}):
            main._restore_discovery_runs()
            restored = main.RUNS["run-2"]
            self.assertEqual(restored["status"], "INTERRUPTED")
            self.assertEqual(restored["saved_jobs"], 2)
            self.assertEqual(restored["lines"][-1]["type"], "done")
            self.assertEqual(restored["lines"][-1]["_sse_id"], 3)
            latest = asyncio.run(main.get_latest_discovery_run())["run"]
            self.assertEqual(latest["run_id"], "run-2")
            self.assertEqual(latest["status"], "INTERRUPTED")
            self.assertEqual(latest["saved_jobs"], 2)
            self.assertEqual(latest["run_metrics"], {"inspected_count": 4, "unique_count": 3, "saved_count": 2})
        self.assertEqual(batch_path.read_bytes(), batch_bytes)
        self.assertEqual(self.store.load_recent()[0]["saved_jobs"], 2)


class DiscoverySSETests(unittest.TestCase):
    def test_stream_replay_resumes_after_cursor_and_broadcasts_to_two_subscribers(self):
        from backend import main

        async def scenario():
            run_id = "sse-test"
            queue = main._SequencedEventQueue(last_event_id=2)
            lines = [
                {"type": "system", "text": "one", "_sse_id": 1},
                {"type": "log", "text": "two", "_sse_id": 2},
            ]
            with patch.object(main, "RUNS", {
                run_id: {"run_id": run_id, "status": "RUNNING", "queue": queue, "lines": lines}
            }):
                first = main.stream_skill_logs(run_id, "2")
                second = main.stream_skill_logs(run_id, "2")
                first_live = asyncio.create_task(anext(first))
                second_live = asyncio.create_task(anext(second))
                await asyncio.sleep(0)
                live = {"type": "progress", "text": "three"}
                lines.append(live)
                queue.put_nowait(live)
                first_events = [await asyncio.wait_for(first_live, 1)]
                second_events = [await asyncio.wait_for(second_live, 1)]
                terminal = {"type": "done", "status": "COMPLETED", "text": "done"}
                lines.append(terminal)
                queue.put_nowait(terminal)
                first_events.append(await asyncio.wait_for(anext(first), 1))
                second_events.append(await asyncio.wait_for(anext(second), 1))
                reconnected = main.stream_skill_logs(run_id, "3")
                replayed_terminal = await anext(reconnected)
                await reconnected.aclose()
                await first.aclose()
                await second.aclose()
            return first_events, second_events, replayed_terminal

        first_events, second_events, replayed_terminal = asyncio.run(scenario())
        for events in (first_events, second_events):
            self.assertEqual([event.data["text"] for event in events], ["three", "done"])
            self.assertEqual([event.id for event in events], ["3", "4"])
        self.assertEqual(replayed_terminal.data["text"], "done")
        self.assertEqual(replayed_terminal.id, "4")

    def test_orderly_shutdown_cancels_worker_and_records_interruption(self):
        from backend import main

        async def scenario():
            run_id = "shutdown-test"
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-c", "import time; time.sleep(120)",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            job = main.attach_process_tree(proc)
            queue = main._SequencedEventQueue(
                on_event=lambda event: main._persist_discovery_event(run_id, event)
            )
            run_info = {
                "run_id": run_id, "status": "RUNNING", "queue": queue,
                "lines": [], "process": proc, "process_job_handles": [job] if job else [],
                "saved_jobs": 0,
            }
            async def worker():
                await proc.wait()
                await asyncio.sleep(30)

            task = asyncio.create_task(worker())
            temporary = tempfile.TemporaryDirectory()
            store = DiscoveryRunStateStore(Path(temporary.name) / "pipeline")
            with patch.object(main, "RUNS", {run_id: run_info}), \
                 patch.object(main, "RUN_TASKS", {run_id: task}), \
                 patch.object(main, "DISCOVERY_RUN_STATE", store):
                await main._stop_discovery_runs_on_shutdown()
                restored = store.load_recent()[0]
                self.assertEqual(restored["status"], "INTERRUPTED")
                self.assertEqual(restored["events"][-1]["type"], "done")
                self.assertTrue(task.cancelled())
                self.assertIsNotNone(proc.returncode)
            temporary.cleanup()

        asyncio.run(scenario())


@unittest.skipUnless(os.name == "nt", "Windows Job Objects are platform-specific")
class DiscoveryProcessOwnershipTests(unittest.TestCase):
    def test_closing_job_handle_terminates_worker_and_descendant(self):
        from backend.services.discovery_process_ownership import _assign_existing_descendants, attach_process_tree, close_job_handles

        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / "child.pid"
            parent_script = (
                "import pathlib,subprocess,sys,time; "
                "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)']); "
                f"pathlib.Path({str(pid_file)!r}).write_text(str(child.pid)); "
                "time.sleep(120)"
            )
            worker = subprocess.Popen([sys.executable, "-c", parent_script])
            handles: list[int] = []
            child_handle = None
            try:
                deadline = time.time() + 10
                while not pid_file.exists() and time.time() < deadline:
                    time.sleep(0.05)
                self.assertTrue(pid_file.exists(), "worker did not launch its child")
                child_pid = int(pid_file.read_text(encoding="utf-8"))
                import ctypes
                from ctypes import wintypes

                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
                kernel32.OpenProcess.restype = wintypes.HANDLE
                kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                kernel32.WaitForSingleObject.restype = wintypes.DWORD
                kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
                kernel32.CloseHandle.restype = wintypes.BOOL
                child_handle = kernel32.OpenProcess(0x00100000, False, child_pid)  # SYNCHRONIZE
                self.assertTrue(child_handle, "could not observe worker child process")
                job = attach_process_tree(worker)
                self.assertIsNotNone(job)
                handles.append(job)
                with patch.object(kernel32, "AssignProcessToJobObject", return_value=False) as assign:
                    _assign_existing_descendants(job, worker.pid, kernel32)
                    assign.assert_called_once()

                close_job_handles(handles)
                worker.wait(timeout=10)
                self.assertIsNotNone(worker.returncode, "worker process survived Job Object closure")
                self.assertEqual(kernel32.WaitForSingleObject(child_handle, 10_000), 0)
            finally:
                close_job_handles(handles)
                if child_handle:
                    kernel32.CloseHandle(child_handle)
                if worker.poll() is None:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(worker.pid)], capture_output=True, timeout=10)
                    worker.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
