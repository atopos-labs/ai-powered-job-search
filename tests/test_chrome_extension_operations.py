"""Current-tab operation ownership and idempotency checks."""

import asyncio
import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import job_pipeline as pipeline_api
from backend.schemas import ChromeExtensionPreparationRequest
from backend.services.application_preparation_state import ApplicationPreparationStateStore
from backend.services.chrome_extension import ChromeExtensionService


class FakeTask:
    def add_done_callback(self, _callback):
        pass


class FakeAutofill:
    def __init__(self):
        self.live_jobs = set()
        self.submitted_jobs = set()

    def has_live_launch(self, job_id):
        return job_id in self.live_jobs

    def has_submitted_application(self, job_id):
        return job_id in self.submitted_jobs

    @staticmethod
    def _resolve_engine(engine):
        return (engine or "gemini", "fixture", {})


def request(*, client_request_id=None, tab_id=7, window_id=3, engine="gemini"):
    return ChromeExtensionPreparationRequest(
        client_request_id=client_request_id or str(uuid.uuid4()),
        country_code="UK",
        url="https://jobs.example.test/role/1",
        reviewed_apply_url="https://jobs.example.test/role/1/apply",
        company="Fixture Ltd",
        title="Staff Engineer",
        description="A sufficiently long reviewed fixture role description.",
        engine=engine,
        browser_mode="current_tab",
        chrome_profile_key="18e0b31d-2a0f-4a67-8e46-7c798cb7264f",
        chrome_tab_id=tab_id,
        chrome_window_id=window_id,
        page_title="Staff Engineer at Fixture Ltd",
        metadata_reviewed=True,
    )


def make_service(tmp_path, autofill):
    return ChromeExtensionService(
        tmp_path,
        pipeline_api,
        "fixture-extension-id",
        manual_import=object(),
        autofill=autofill,
        job_lookup=lambda _job_id: {},
        launch_application=lambda *_args, **_kwargs: None,
    )


def accept_without_running_task(service, pairing_id, payload):
    def discard_coroutine(coroutine):
        coroutine.close()
        return FakeTask()

    with patch("backend.services.chrome_extension.asyncio.create_task", side_effect=discard_coroutine):
        return service.accept_operation(pairing_id, payload)


def test_current_tab_operation_is_idempotent_and_reserves_its_tab(tmp_path):
    service = make_service(tmp_path, FakeAutofill())
    first_request = request()
    first, created = accept_without_running_task(service, "pairing-a", first_request)
    assert created is True

    repeated, created = accept_without_running_task(service, "pairing-a", first_request)
    assert created is False
    assert repeated["operation_id"] == first["operation_id"]

    with pytest.raises(ValueError, match="already reserved"):
        accept_without_running_task(service, "pairing-a", request())

    different_tab, created = accept_without_running_task(
        service, "pairing-a", request(tab_id=8),
    )
    assert created is True
    assert different_tab["operation_id"] != first["operation_id"]


def test_launched_current_tab_stays_reserved_while_agent_process_is_live(tmp_path):
    autofill = FakeAutofill()
    service = make_service(tmp_path, autofill)
    operation, _created = accept_without_running_task(service, "pairing-a", request())
    service._update_operation(
        operation["operation_id"], state="LAUNCHED", job_id="fixture-job",
    )
    autofill.live_jobs.add("fixture-job")
    pairing = {"pairing_id": "pairing-a"}
    operation_id = operation["operation_id"]
    assert service.operation_response(operation_id, pairing)["available_action"] == "check"

    with pytest.raises(ValueError, match="owned by a running agent"):
        accept_without_running_task(service, "pairing-a", request(engine="opencode"))

    autofill.live_jobs.clear()
    assert service.operation_response(operation_id, pairing)["available_action"] == "refill"
    autofill.submitted_jobs.add("fixture-job")
    assert service.operation_response(operation_id, pairing)["available_action"] == "track"


def test_paired_operation_reports_review_receipt_without_changing_launch_actions(tmp_path):
    autofill = FakeAutofill()
    autofill.preparation_state = store = ApplicationPreparationStateStore(tmp_path, pipeline_api)
    service = make_service(tmp_path, autofill)
    operation, _created = accept_without_running_task(service, "pairing-a", request())
    operation_id = operation["operation_id"]
    pairing = {"pairing_id": "pairing-a"}
    response = service.operation_response(operation_id, pairing)
    assert "preparation_state" not in response
    assert "review_counts" not in response

    job_id = "fixture-job"
    session_id = store.start(
        job_id=job_id, company="Fixture Ltd", title="Staff Engineer", country_code="UK",
        apply_url="https://jobs.example.test/role/1/apply", engine="gemini", model="fixture",
        resume_filename=None, resume_sha256=None, resume_attachment_confirmed=False, browser_mode="current_tab",
    )
    store.update(session_id, "INSPECTING")
    service._update_operation(
        operation_id, state="LAUNCHED", job_id=job_id, preparation_session_id=session_id,
    )
    autofill.live_jobs.add(job_id)
    response = service.operation_response(operation_id, pairing)
    assert response["preparation_state"] == "INSPECTING"
    assert response["state"] == "LAUNCHED" and response["available_action"] == "check"

    receipt = store.review_path(session_id)
    receipt.parent.mkdir(parents=True)
    for preparation_state, verified, unresolved in (("NEEDS_USER", 0, 0), ("READY_FOR_REVIEW", 4, 2)):
        counts = {"discovered": verified + unresolved, "verified": verified, "unresolved": unresolved}
        receipt.write_text(json.dumps({
            "state": preparation_state, "updated_at": datetime.now(timezone.utc).isoformat(), **counts,
        }), encoding="utf-8")
        response = service.operation_response(operation_id, pairing)
        assert response["preparation_state"] == preparation_state
        assert response["review_counts"] == counts
        assert response["state"] == "LAUNCHED" and response["available_action"] == "check"
    assert service.operation_response(operation_id, {"pairing_id": "pairing-b"}) is None

    autofill.live_jobs.clear()
    response = service.operation_response(operation_id, pairing)
    assert response["available_action"] == "refill" and response["preparation_state"] == "READY_FOR_REVIEW"
    autofill.submitted_jobs.add(job_id)
    response = service.operation_response(operation_id, pairing)
    assert response["available_action"] == "track"
    assert "preparation_state" not in response and "review_counts" not in response


def test_operation_reports_resolved_default_engine(tmp_path):
    service = make_service(tmp_path, FakeAutofill())
    operation, _created = accept_without_running_task(
        service, "pairing-a", request(engine=None),
    )
    assert operation["engine"] == "gemini"


def test_back_cancels_only_the_pairings_operation_even_while_agent_starts(tmp_path):
    autofill = FakeAutofill()
    autofill._resume_path = lambda: None
    service = make_service(tmp_path, autofill)
    payload = request(engine="opencode")
    service.manual_import = SimpleNamespace(
        preview_link=lambda *_: {"apply_url": payload.reviewed_apply_url},
        import_link=lambda _: {"job_id": "fixture-job"},
    )
    stopped = []
    autofill.stop_owned_launch = lambda job_id, pid, _stamp: stopped.append((job_id, pid))

    async def scenario():
        starting, ready = asyncio.Event(), asyncio.Event()

        async def launch(*_args, **_kwargs):
            starting.set()
            await ready.wait()
            return SimpleNamespace(preparation_session_id=None, terminal_pid=123, tracker_updated=True, warnings=[])

        service.launch_application = launch
        accepted, _ = service.accept_operation("pairing-a", payload)
        operation_id = accepted["operation_id"]
        task = service._tasks[operation_id]
        await asyncio.wait_for(starting.wait(), timeout=5)
        assert await service.cancel_operation(operation_id, {"pairing_id": "other"}) is None
        pairing = {"pairing_id": "pairing-a"}
        progress = await service.cancel_operation(operation_id, pairing)
        assert progress["cancel_requested"] is True
        assert not stopped
        ready.set()
        await asyncio.wait_for(task, timeout=5)
        cancelled = await service.cancel_operation(operation_id, pairing)
        assert cancelled["state"] == "CANCELLED"
        assert not cancelled["cancel_requested"]
        assert stopped == [("fixture-job", 123)]

    asyncio.run(scenario())


def test_cancelled_launch_retains_current_tab_reservation_until_checked(tmp_path):
    autofill = FakeAutofill()
    autofill._resume_path = lambda: None
    service = make_service(tmp_path, autofill)
    payload = request()
    service.manual_import = SimpleNamespace(
        preview_link=lambda *_: {"apply_url": payload.reviewed_apply_url},
        import_link=lambda _: {"job_id": "fixture-job"},
    )

    async def scenario():
        starting = asyncio.Event()

        async def launch(*_args, **_kwargs):
            starting.set()
            await asyncio.Future()

        service.launch_application = launch
        accepted, _ = service.accept_operation("pairing-a", payload)
        operation_id = accepted["operation_id"]
        task = service._tasks[operation_id]
        await asyncio.wait_for(starting.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        operation = service.operation_response(operation_id, {"pairing_id": "pairing-a"})
        assert operation["state"] == "OUTCOME_UNKNOWN"
        assert operation["available_action"] == "check"
        with pytest.raises(ValueError, match="already reserved"):
            service.accept_operation("pairing-a", request())

    asyncio.run(scenario())


@pytest.mark.parametrize(("engine", "browser_mode"), [
    ("gemini", "managed"), ("gemini", "current_tab"), ("opencode", "managed"), ("opencode", "current_tab"),
])
def test_reviewed_request_imports_once_and_reaches_shared_launcher(tmp_path, monkeypatch, engine, browser_mode):
    from backend import main
    from backend.repositories.job_repository import JobRepository
    from backend.schemas import ApplicationAutofillV2Response
    from backend.services.application_autofill import ApplicationAutofillService
    from backend.services.manual_job_import import ManualJobImportService

    repository = JobRepository(tmp_path, pipeline_api)
    configuration = SimpleNamespace(load=lambda: {
        "app_settings": {f"{engine}_model": "fixture-model"}, "candidate_profile": {},
    })
    autofill = ApplicationAutofillService(tmp_path, configuration)
    importer = ManualJobImportService(repository, pipeline_api, None, lambda _job: {
        "company": "Fixture Ltd", "title": "Staff Engineer",
        "description": "Reviewed fixture description for an exact requisition.",
        "final_url": "https://jobs.example.test/role/1/apply",
        "company_inferred": False,
    })
    launches = []

    async def launch_agent(job, attach_resume_confirmed=False, **options):
        autofill._validate_target(job)
        launches.append((job, attach_resume_confirmed, options))
        return ApplicationAutofillV2Response(
            job_id=job["job_id"], company=job["company"], title=job["title"],
            apply_url=job["exact_apply_url"], model="fixture-model", terminal_pid=123,
            preparation_session_id="fixture-session",
        )

    monkeypatch.setattr(main, "job_repository", repository)
    monkeypatch.setattr(main, "application_autofill_service", autofill)
    launch_method = {"gemini": "launch_gemini_interactive", "opencode": "launch_opencode"}[engine]
    monkeypatch.setattr(autofill, launch_method, launch_agent)

    def lookup(job_id):
        return next(record for record in repository.registry()["records"].values()
                    if record["job_id"] == job_id)

    service = ChromeExtensionService(
        tmp_path, pipeline_api, "fixture-extension-id", importer, autofill,
        lookup, main._launch_application_for_job,
    )
    payload = request(engine=engine).model_copy(update={"browser_mode": browser_mode})

    async def scenario():
        accepted, created = service.accept_operation("pairing-a", payload)
        assert created
        await service._tasks[accepted["operation_id"]]
        result = service.operation_response(accepted["operation_id"], {"pairing_id": "pairing-a"})
        assert result["state"] == "LAUNCHED", result
        assert result["tracker_updated"] is True
        assert result["browser_mode"] == browser_mode
        assert repository.checkpoints()["applications"][result["job_id"]]["status"] == "DRAFTED"

        repeated, created = service.accept_operation("pairing-a", payload)
        assert not created
        assert repeated["operation_id"] == accepted["operation_id"]
        assert len(launches) == 1
        assert len(repository.registry()["records"]) == 1

        assert result["available_action"] == "refill"
        refill = payload.model_copy(update={"client_request_id": str(uuid.uuid4())})
        accepted_refill, created = service.accept_operation("pairing-a", refill)
        assert created
        assert accepted_refill["operation_id"] != accepted["operation_id"]
        await service._tasks[accepted_refill["operation_id"]]
        refill_result = service.operation_response(accepted_refill["operation_id"], {"pairing_id": "pairing-a"})
        assert refill_result["job_id"] == result["job_id"]
        assert refill_result["state"] == "LAUNCHED"
        assert refill_result["duplicate"] is True
        assert len(repository.registry()["records"]) == 1
        assert len(launches) == 2

    asyncio.run(scenario())
    _job, attach_resume, options = launches[0]
    assert attach_resume is False
    if browser_mode == "current_tab":
        if engine == "gemini":
            assert options["browser_mode"] == "current_tab"
        assert options["target_url"] == payload.url
        assert options["target_page_title"] == payload.page_title
    else:
        assert options == {}
