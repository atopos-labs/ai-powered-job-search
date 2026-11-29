"""Cross-stage identity matching for discovery batches and dry-run previews."""

import json
from pathlib import Path

import pytest

from backend.services.discovery_results import finalize_records
from pipeline.schemas.identity import relocation_identity
from pipeline.scripts import job_pipeline
from pipeline.scripts.cli_support import emit_discovery_preview


DATE = "2026-10-13"
EXACT_URL = "https://www.metacareers.com/profile/job_details/123456789/"
CONTRACTS = Path(__file__).parent / "fixtures/job_record_contracts.json"


def observation(req_id, *, source, company="Meta", url=EXACT_URL):
    record = json.loads(CONTRACTS.read_text(encoding="utf-8"))["relocation_uk"]
    return {
        **record, **relocation_identity("UK", company, req_id, url),
        "exact_apply_url": url, "link_quality": "EXACT_REQUISITION", "requisition_id": req_id,
        "company": company, "legal_employer_name": company,
        "application_eligible": True, "posting_status": "OPEN", "hard_disqualifiers": [],
        "decision_history": [{"source": source}],
    }


def finalize(tmp_path, records, *, dry_run=False):
    batch = tmp_path / f"jobs/uk_jobs_{DATE}_run1.json"
    ranked, saved = finalize_records(
        records, root=tmp_path, path=batch, country="UK", date=DATE, api=job_pipeline, dry_run=dry_run,
    )
    return ranked, saved, batch


def test_exact_url_alias_retains_registered_id_and_both_decisions(tmp_path):
    direct = observation(None, source="direct")
    browser = observation("123456789", source="browser", url=EXACT_URL + "?utm_source=browser")
    assert direct["canonical_key"] != browser["canonical_key"]
    registry = tmp_path / "jobs/registry/jobs.json"
    registry.parent.mkdir(parents=True)
    job_pipeline.write_json(registry, {"version": "2.0.0", "records": {direct["canonical_key"]: direct}})

    ranked, saved, batch = finalize(tmp_path, [direct, browser])

    assert len(ranked) == saved == 1
    saved_row, = job_pipeline.read_json(batch)
    assert saved_row["job_id"] == direct["job_id"]
    assert saved_row["requisition_id"] == browser["requisition_id"]
    registered = job_pipeline.read_json(registry)["records"]
    assert list(registered) == [direct["canonical_key"]]
    assert registered[direct["canonical_key"]]["decision_history"] == [
        {"source": "direct"}, {"source": "browser"},
    ]


def test_preview_emits_enough_identity_to_match_browser_record(tmp_path, monkeypatch, capsys):
    direct = observation(None, source="direct")
    browser = observation("123456789", source="browser")
    monkeypatch.setenv("JOB_SEARCH_PREVIEW_COUNTS", "1")
    emit_discovery_preview([direct])
    preview = json.loads(capsys.readouterr().out.removeprefix("[DISCOVERY_PREVIEW] "))

    ranked, saved, batch = finalize(tmp_path, [preview, browser], dry_run=True)

    assert len(ranked) == 1 and ranked[0]["job_id"] == direct["job_id"]
    assert saved == 0
    assert not batch.exists()
    assert not (tmp_path / "jobs/registry/jobs.json").exists()


@pytest.mark.parametrize("conflict", ["different_requisitions", "different_employers", "generic_listing"])
def test_shared_url_preserves_distinct_identity(tmp_path, conflict):
    direct = observation("stage-one" if conflict == "different_requisitions" else None, source="direct")
    browser = observation(
        "stage-two", source="browser", company="Other Employer" if conflict == "different_employers" else "Meta",
    )
    if conflict == "generic_listing":
        direct["link_quality"] = "GENERIC_CAREER_PAGE"
    ranked, _, _ = finalize(tmp_path, [direct, browser], dry_run=True)

    assert {row["job_id"] for row in ranked} == {direct["job_id"], browser["job_id"]}


def test_observation_without_requisition_cannot_bridge_conflicting_ids(tmp_path):
    direct = observation(None, source="direct")
    first_browser = observation("first", source="browser")
    second_browser = observation("second", source="browser")
    ranked, _, _ = finalize(tmp_path, [first_browser, direct, second_browser], dry_run=True)

    assert len(ranked) == 3
