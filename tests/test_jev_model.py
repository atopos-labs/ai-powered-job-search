import hashlib
import io
import json
import time

import pytest

import job_pipeline as pipeline


@pytest.fixture
def jev_requests(monkeypatch, tmp_path):
    requests = []
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setenv("JEV_DISK_CACHE", "1")
    monkeypatch.setattr(pipeline, "_jev_disk_loaded", False)
    monkeypatch.setattr(pipeline, "_jev_last_save", 0.0)
    monkeypatch.setattr(pipeline, "_JEV_DISK_PATH", tmp_path / "jev_cache.json")
    monkeypatch.setattr(pipeline, "_JEV_FAMILY_CACHE", {})
    monkeypatch.setattr(pipeline, "_JEV_MISC_CACHE", {})

    def open_url(request, *, timeout):
        payload = json.loads(request.data)
        requests.append(payload)
        answers = {
            "job_family": {"choice": "DATA_ENGINEERING"},
            "same_role": {"choice": "DIFFERENT_ROLE"},
        }
        return io.BytesIO(json.dumps({"answers": answers}).encode())

    monkeypatch.setattr(pipeline, "open_url", open_url)
    return requests


def test_semantic_model_routes_from_settings_and_reuses_legacy_default_cache(jev_requests):
    title, description = "Storage Engineer", "Maintain storage systems."
    profile = {"candidate": {}}
    context = hashlib.sha256(b"{}").hexdigest()[:16]
    legacy_key = f"{title.lower()}|{description.lower()}|candidate:{context}"
    pipeline._JEV_DISK_PATH.write_text(json.dumps({
        "family": {legacy_key: {"value": "SOFTWARE_ENGINEERING", "at": time.time()}},
    }), encoding="utf-8")

    def verdict(model):
        with pipeline.analysis_settings({
            "JOB_SEARCH_ANALYSIS_PROVIDER": "jev", "JOB_SEARCH_ANALYSIS_MODEL": model,
        }):
            return pipeline.jev_verdicts(title, description, profile=profile, want=("family",))

    assert verdict("") == {"family": "SOFTWARE_ENGINEERING"}
    assert verdict("jev-test-a") == {"family": "DATA_ENGINEERING"}
    assert verdict("jev-test-b") == {"family": "DATA_ENGINEERING"}
    assert verdict("jev-test-a") == {"family": "DATA_ENGINEERING"}
    assert verdict("jev-latest") == {"family": "SOFTWARE_ENGINEERING"}
    assert [request["model"] for request in jev_requests] == ["jev-test-a", "jev-test-b"]


def test_batch_warmup_uses_the_selected_model_in_worker_threads(jev_requests):
    profile = {"candidate": {}}
    roles = [("Storage Engineer", "Maintain storage systems.")]
    with pipeline.analysis_settings({
        "JOB_SEARCH_ANALYSIS_PROVIDER": "jev", "JOB_SEARCH_ANALYSIS_MODEL": "jev-batch-test",
    }):
        pipeline.preclassify_roles_jev(roles, profile=profile, want=("family",))
        pipeline.preclassify_roles_jev(roles, profile=profile, want=("family",))
        assert pipeline.jev_verdicts(*roles[0], profile=profile, want=("family",)) == {
            "family": "DATA_ENGINEERING",
        }
    assert [request["model"] for request in jev_requests] == ["jev-batch-test"]


def test_fuzzy_matching_keeps_pair_verdicts_separate_by_model(jev_requests):
    entries = {
        key: {"record": {"canonical_key": key, "company": "Storage Labs", "title": f"Engineer {key}"}}
        for key in ("one", "two")
    }
    legacy_key = pipeline._pair_key("one", "two")
    pipeline._JEV_DISK_PATH.write_text(json.dumps({
        "misc": {legacy_key: {"value": "SAME_ROLE", "at": time.time()}},
    }), encoding="utf-8")
    assert len(pipeline.cluster_repost_keys(entries, repost_provider="jev")) == 1
    assert len(pipeline.cluster_repost_keys(entries, repost_provider="jev", repost_model="jev-pairs")) == 2
    assert len(pipeline.cluster_repost_keys(entries, repost_provider="jev", repost_model="jev-pairs")) == 2
    assert len(pipeline.cluster_repost_keys(entries, repost_provider="off")) == 2
    assert [request["model"] for request in jev_requests] == ["jev-pairs"]
