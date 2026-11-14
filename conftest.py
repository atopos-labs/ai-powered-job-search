"""Opt-in test fixtures for isolated state, deterministic data, HTTP and time."""

import os
import tempfile
import atexit
import shutil

_TEST_DATA = tempfile.mkdtemp(prefix="job-search-tests-")
os.environ["JOB_SEARCH_DATA_ROOT"] = _TEST_DATA
os.environ.pop("JOB_SEARCH_DEMO", None)
atexit.register(shutil.rmtree, _TEST_DATA, ignore_errors=True)

import sys
from pathlib import Path

import pytest
import respx
from freezegun import freeze_time

SCRIPTS = Path(__file__).parent / "pipeline/scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from test_support import JobFactory, PipelineWorkspace, offline_jev


@pytest.fixture
def pipeline_workspace(tmp_path):
    from pipeline.scripts import job_pipeline
    return PipelineWorkspace(tmp_path, job_pipeline, prepare=False)


@pytest.fixture
def repository(pipeline_workspace):
    return pipeline_workspace.repository


@pytest.fixture
def job_factory():
    return JobFactory()


@pytest.fixture
def provider_http():
    with respx.mock(assert_all_mocked=True, assert_all_called=True) as router:
        yield router


@pytest.fixture
def frozen_clock():
    with freeze_time("2026-10-13T12:00:00Z", real_asyncio=True) as clock:
        yield clock


@pytest.fixture
def fake_jev():
    import job_pipeline
    with offline_jev(job_pipeline):
        yield
