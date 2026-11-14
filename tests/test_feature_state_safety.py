"""Regressions for feature-state corruption, concurrent writers and evidence truth."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.repositories.job_repository import RepositoryStateError
from backend.services.saved_search_presets import SavedSearchPresetsService
from backend.services.search_diff import SearchDiffService
from backend.services.source_health import SourceHealthService, extract_source_host
from pipeline.scripts import job_pipeline


def feature(root, name):
    if name == "presets":
        service = SavedSearchPresetsService(root)
        return service.state_file, lambda i: service.save_preset({"label": f"Search {i}"}), lambda: len(service._read_custom_presets())
    if name == "events":
        service = SourceHealthService(root)
        return service.events_file, lambda i: service.record_fetch_event(f"host-{i}.example.com", status_code=200), lambda: len(service._read_events())
    service = SearchDiffService(root)
    return service.cursors_file, lambda i: service.mark_reviewed(f"search-{i}", []), lambda: len(service._read_cursors())


@pytest.mark.parametrize("name", ["presets", "events", "cursors"])
@pytest.mark.parametrize("payload", [b"{broken", b"[]"])
def test_corrupt_state_is_never_replaced(tmp_path, name, payload):
    path, mutate, _count = feature(tmp_path, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    with pytest.raises(RepositoryStateError):
        mutate(0)
    assert path.read_bytes() == payload


@pytest.mark.parametrize("name", ["presets", "events", "cursors"])
def test_concurrent_feature_updates_preserve_every_entry(tmp_path, name):
    _path, mutate, count = feature(tmp_path, name)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(mutate, range(32)))
    assert count() == 32


def test_market_cursors_are_independent_and_missing_roles_stay_known(tmp_path):
    service = SearchDiffService(tmp_path)
    uk = [{"job_id": "uk-1", "country_code": "UK", "posting_status": "OPEN"}]
    ca = [{"job_id": "ca-1", "country_code": "CA", "posting_status": "OPEN"}]
    service.mark_reviewed("DEFAULT", uk, "UK")
    service.mark_reviewed("DEFAULT", ca, "CA")
    assert service.compute_diff("DEFAULT", uk, "UK")["new_count"] == 0
    service.mark_reviewed("DEFAULT", [], "UK")
    assert service.compute_diff("DEFAULT", uk, "UK")["new_count"] == 0
    assert service.compute_diff("DEFAULT", [], "UK")["last_reviewed_at"] is not None


def test_country_diff_uses_whole_registry_not_latest_discovery_batch(tmp_path, repository):
    job_pipeline.write_json(repository.registry_path, {"records": {
        "saved": {"job_id": "saved", "country_code": "UK"},
        "other": {"job_id": "other", "country_code": "CA"},
    }})
    job_pipeline.write_json(repository.jobs_dir / "uk_jobs_2026-10-10.json", [{"job_id": "batch-only", "country_code": "UK"}])
    diff = SearchDiffService(tmp_path, repository).compute_diff("DEFAULT", country="UK")
    assert [role["job_id"] for role in diff["new_roles"]] == ["saved"]


def test_source_host_uses_canonical_exact_posting():
    assert extract_source_host({"exact_apply_url": "https://jobs.smartrecruiters.com/wise/123"}) == "jobs.smartrecruiters.com"
