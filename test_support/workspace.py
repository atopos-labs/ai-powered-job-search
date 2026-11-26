"""Workspace factories shared by pytest fixtures and existing unittest cases."""

from importlib import import_module
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.repositories.job_repository import JobRepository


class PipelineWorkspace:
    def __init__(self, root: Path, api=None, *, prepare=True):
        self.root = root
        self.api = api or sys.modules.get("job_pipeline") or import_module("pipeline.scripts.job_pipeline")
        self.repository = JobRepository(root, self.api)
        if prepare:
            for path in (self.repository.registry_path.parent, self.repository.checkpoints_path.parent,
                         self.repository.jobs_dir, root / "config", root / ".internal/transactions"):
                path.mkdir(parents=True, exist_ok=True)

    def write(self, relative_path, value):
        self.api.write_json(self.root / relative_path, value)

    def seed(self, records=None, applications=None):
        self.api.write_json(self.repository.registry_path, {"version": "2", "records": {} if records is None else records})
        self.api.write_json(self.repository.checkpoints_path, {"version": "2.1.0", "applications": {} if applications is None else applications})


class IsolatedTestCase(TestCase):
    """Keep standalone unittest support while sharing temporary-directory cleanup."""

    workspace_parent = None

    def setUp(self):
        self.temp_dir = TemporaryDirectory(dir=self.workspace_parent)
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)


class PipelineTestCase(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.workspace = PipelineWorkspace(self.root / "pipeline")
        self.pipeline_root = self.root = self.workspace.root
        self.repository = self.workspace.repository

    def seed_state(self, records=None, applications=None):
        self.workspace.seed(records, applications)
