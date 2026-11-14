"""Regression coverage for fail-closed reads of existing job/application state."""

from test_support import PipelineTestCase

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.repositories.job_repository import JobRepository, RepositoryStateError
from pipeline.scripts import job_pipeline


class JobRepositoryStateSafetyTests(PipelineTestCase):
    def setUp(self):
        super().setUp()

    def test_corrupt_checkpoint_is_not_replaced_by_read_or_write(self):
        self.repository.checkpoints_path.parent.mkdir(parents=True, exist_ok=True)
        original = b'{"applications": '
        self.repository.checkpoints_path.write_bytes(original)

        with self.assertRaises(RepositoryStateError):
            self.repository.checkpoints()
        with self.assertRaises(RepositoryStateError):
            self.repository.save_checkpoints({"applications": {}})

        self.assertEqual(original, self.repository.checkpoints_path.read_bytes())

    def test_invalid_checkpoint_shape_is_not_replaced(self):
        self.repository.checkpoints_path.parent.mkdir(parents=True, exist_ok=True)
        original = b'{"applications": []}'
        self.repository.checkpoints_path.write_bytes(original)

        with self.assertRaises(RepositoryStateError):
            self.repository.checkpoints()
        with self.assertRaises(RepositoryStateError):
            self.repository.save_checkpoints({"applications": {}})

        self.assertEqual(original, self.repository.checkpoints_path.read_bytes())

    def test_invalid_new_checkpoint_is_rejected_without_creating_file(self):
        with self.assertRaises(RepositoryStateError):
            self.repository.save_checkpoints({"applications": []})

        self.assertFalse(self.repository.checkpoints_path.exists())

    def test_malformed_existing_registry_is_not_treated_as_empty(self):
        self.repository.registry_path.parent.mkdir(parents=True, exist_ok=True)
        original = json.dumps({"records": {"bad": None}}).encode("utf-8")
        self.repository.registry_path.write_bytes(original)

        with self.assertRaises(RepositoryStateError):
            self.repository.registry()

        self.assertEqual(original, self.repository.registry_path.read_bytes())


if __name__ == "__main__":
    unittest.main()
