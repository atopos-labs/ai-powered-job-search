import multiprocessing
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pipeline.scripts.job_pipeline as job_pipeline
from pipeline.scripts.job_pipeline import edit_json, read_json, write_json, resolve_run_paths


def _increment_counter(path: str, iterations: int) -> None:
    target = Path(path)
    for _ in range(iterations):
        with edit_json(target, lambda: {"count": 0}) as value:
            value["count"] += 1


def _exit_while_locked(path: str) -> None:
    from pipeline.scripts.job_pipeline import json_file_lock
    with json_file_lock(Path(path)):
        os._exit(17)


def _reserve_run(jobs_dir: str, queue) -> None:
    paths = resolve_run_paths(Path(jobs_dir), "uk", "2099-01-02")
    queue.put(paths["run_number"])


class JsonFileTransactionTests(unittest.TestCase):
    def test_process_updates_are_not_lost_and_temps_are_unique(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            write_json(path, {"count": 0})
            workers = [
                multiprocessing.Process(target=_increment_counter, args=(str(path), 20))
                for _ in range(4)
            ]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(15)
                self.assertFalse(worker.is_alive(), "transaction worker timed out")
                self.assertEqual(worker.exitcode, 0)
            self.assertEqual(read_json(path)["count"], 80)
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_lock_releases_after_worker_exception_without_saving_partial_value(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            write_json(path, {"count": 3})
            with self.assertRaisesRegex(RuntimeError, "simulated"):
                with edit_json(path, {}) as value:
                    value["count"] = 99
                    raise RuntimeError("simulated worker failure")
            with edit_json(path, {}) as value:
                value["count"] += 1
            self.assertEqual(read_json(path)["count"], 4)

    def test_process_exit_releases_the_os_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            write_json(path, {"count": 3})
            worker = multiprocessing.Process(target=_exit_while_locked, args=(str(path),))
            worker.start()
            worker.join(15)
            self.assertEqual(worker.exitcode, 17)
            with edit_json(path, {}) as value:
                value["count"] += 1
            self.assertEqual(read_json(path)["count"], 4)

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_save_survives_a_briefly_open_reader(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            write_json(path, {"count": 1})
            with path.open("rb") as reader:
                with patch.object(job_pipeline.time, "sleep", side_effect=lambda _: reader.close()) as pause:
                    write_json(path, {"count": 2})
            pause.assert_called_once()
            self.assertEqual(read_json(path), {"count": 2})
            self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_independent_atomic_writes_use_noncolliding_temp_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = [root / f"value-{index}.json" for index in range(16)]
            workers = [
                multiprocessing.Process(target=write_json, args=(path, {"value": index}))
                for index, path in enumerate(paths)
            ]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(15)
                self.assertFalse(worker.is_alive(), "atomic writer timed out")
                self.assertEqual(worker.exitcode, 0)
            self.assertEqual([read_json(path)["value"] for path in paths], list(range(16)))
            self.assertEqual(list(root.glob("*.tmp")), [])

    def test_concurrent_discovery_runs_reserve_distinct_batch_numbers(self):
        with tempfile.TemporaryDirectory() as directory:
            jobs_dir = Path(directory) / "jobs"
            queue = multiprocessing.Queue()
            workers = [
                multiprocessing.Process(target=_reserve_run, args=(str(jobs_dir), queue))
                for _ in range(8)
            ]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(15)
                self.assertFalse(worker.is_alive(), "run reservation worker timed out")
                self.assertEqual(worker.exitcode, 0)
            reserved = [queue.get(timeout=2) for _ in workers]
            self.assertEqual(sorted(reserved), list(range(1, 9)))

    def test_interrupted_multifile_commit_is_replayed_on_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "data" / "one.json"
            second = root / "applications" / "two.json"
            write_json(first, {"value": "before-one"})
            write_json(second, {"value": "before-two"})
            original_write = job_pipeline.write_json
            failed = False

            def fail_after_first_write(path, value):
                nonlocal failed
                if Path(path) == second and not failed:
                    failed = True
                    raise OSError("simulated crash boundary")
                original_write(path, value)

            def mutate(_state):
                return {first: {"value": "after-one"}, second: {"value": "after-two"}}

            with patch.object(job_pipeline, "write_json", side_effect=fail_after_first_write):
                with self.assertRaisesRegex(OSError, "crash boundary"):
                    job_pipeline.transact_json_files(
                        root, [first, second], {}, mutate,
                    )
            self.assertEqual(read_json(first)["value"], "after-one")
            self.assertEqual(read_json(second)["value"], "before-two")
            self.assertEqual(len(list((root / ".internal" / "transactions").glob("*.pending.json"))), 1)

            self.assertEqual(job_pipeline.recover_json_transactions(root), 1)
            self.assertEqual(read_json(first)["value"], "after-one")
            self.assertEqual(read_json(second)["value"], "after-two")
            self.assertEqual(list((root / ".internal" / "transactions").glob("*.pending.json")), [])


if __name__ == "__main__":
    unittest.main()
