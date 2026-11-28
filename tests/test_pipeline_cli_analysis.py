from pathlib import Path

import pytest

import audit_job_urls
import cli_job_analysis
import discover_remote_jobs
import ingest
import job_pipeline as jp


DEFAULTS = Path(__file__).resolve().parents[1] / "pipeline" / "defaults"
PROFILE = {"candidate": {"identity": {"current_country": "IN"}, "technical_stack": {}, "verified_claims": []}}


@pytest.fixture
def forbid_jev(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "legacy-key-must-not-be-used")
    monkeypatch.setattr(cli_job_analysis, "analysis_failure", lambda: None)

    def unexpected(*args, **kwargs):
        pytest.fail("Selected analysis provider must not fall back to Typesafe")

    monkeypatch.setattr(jp, "_jev_post", unexpected)


def test_country_batches_after_country_gate_and_keeps_unverified_role(monkeypatch, forbid_jev):
    lead = {
        "company": "Test employer", "title": "Senior Backend Engineer",
        "location": "London, United Kingdom", "apply_url": "https://jobs.example.test/jobs/123",
        "description": "Build distributed backend services.",
    }
    calls, logs = [], []

    def cli(postings, **settings):
        calls.append((postings, settings))
        return [{}]

    monkeypatch.setattr(cli_job_analysis, "analyze_postings", cli)
    with jp.analysis_settings({"JOB_SEARCH_ANALYSIS_PROVIDER": "codex"}, notify=logs.append):
        result = ingest.gate_leads(
            [lead, {**lead, "location": "Toronto, Canada", "apply_url": "https://jobs.example.test/jobs/456"}],
            country_code="UK", profile=PROFILE,
            policy=jp.read_json(DEFAULTS / "search_policy.json"), visa_rules=jp.read_json(DEFAULTS / "visa_rules.json"),
            sponsor_lookup=set(), sponsor_source=None,
        )
    assert [post["apply_url"] for post in calls[0][0]] == [lead["apply_url"]]
    assert calls[0][1]["provider"] == "codex"
    assert logs == ["[ANALYSIS] provider=codex status=DEGRADED missing=1 total=1"]
    assert result["eligible"] == []
    record, = result["evaluated"]
    assert record["level"] == "UNKNOWN"
    assert record["application_eligible"] is False
    assert "POSTING_ANALYSIS_UNVERIFIED" in record["hard_disqualifiers"]
    assert any("seniority" in item for item in record["eligibility"]["unresolved_questions"])
    assert result["resolution_queue"][0]["apply_url"] == lead["apply_url"]


def test_missing_evidence_queues_only_roles_with_no_decisive_rejection(monkeypatch, forbid_jev):
    rows = [
        ("Backend Engineer", "Build distributed services."),
        ("Recruiter", "Interview candidates."),
        ("Software Engineer II", "Two years of experience required."),
        ("Site Reliability Engineer", "We cannot sponsor visas."),
        ("General Application", "Upload a CV to our talent network for future opportunities."),
    ]
    leads = [{"company": "Test employer", "title": title, "description": description,
              "location": "London, United Kingdom", "apply_url": f"https://jobs.example.test/jobs/{i}"}
             for i, (title, description) in enumerate(rows)]

    def analyze(postings, **_settings):
        assert [posting["title"] for posting in postings] == [title for title, _ in rows[:4]]
        blocks = dict.fromkeys(("visa", "work", "clearance", "location"), False)
        return [
            {"seniority": "UNKNOWN", "family": "UNKNOWN", "blocks": blocks, "fit": (22, "Supported fit")},
            {"family": "NON_ENGINEERING", "blocks": blocks},
            {"seniority": "SDE_II", "family": "SOFTWARE_ENGINEERING", "blocks": blocks},
            {"family": "PLATFORM_RELIABILITY", "blocks": {**blocks, "visa": True}},
        ]

    monkeypatch.setattr(cli_job_analysis, "analyze_postings", analyze)
    with jp.analysis_settings({"JOB_SEARCH_ANALYSIS_PROVIDER": "opencode"}, notify=lambda _: None):
        result = ingest.gate_leads(
            leads, country_code="UK", profile=PROFILE, requested_level="SENIOR",
            policy=jp.read_json(DEFAULTS / "search_policy.json"), visa_rules=jp.read_json(DEFAULTS / "visa_rules.json"),
            sponsor_lookup=set(), sponsor_source=None,
        )

    record, *rejected_records = result["evaluated"]
    assert "POSTING_ANALYSIS_UNVERIFIED" in record["hard_disqualifiers"]
    assert len(record["eligibility"]["unresolved_questions"]) == 2
    assert [row["title"] for row in result["resolution_queue"]] == ["Backend Engineer"]
    assert {row["title"] for row in result["rejected"]} == {title for title, _ in rows[1:]}
    assert all("POSTING_ANALYSIS_UNVERIFIED" not in row["hard_disqualifiers"] for row in rejected_records)
    assert not result["eligible"]


@pytest.mark.parametrize(("requested_level", "expected_gate"), [("SENIOR", "PASS"), ("STAFF", "FAIL"), ("ALL", "PASS"), (None, "FAIL")])
def test_country_gate_uses_the_requested_seniority_without_changing_profile(monkeypatch, forbid_jev, requested_level, expected_gate):
    lead = {
        "company": "Test employer", "title": "Senior Backend Engineer",
        "location": "London, United Kingdom", "apply_url": "https://jobs.example.test/jobs/123",
        "description": "Build distributed backend services.",
    }
    profile = {"candidate": {**PROFILE["candidate"], "employment": {"target_levels": ["Staff Software Engineer (L6)"]}}}

    def analyze(_postings, **settings):
        return [{**dict.fromkeys(settings["want"], {"verdict": "UNKNOWN"}),
                 "seniority": "SENIOR", "family": "SOFTWARE_ENGINEERING", "fit": (22, "Supported fit"),
                 "blocks": dict.fromkeys(("visa", "work", "clearance", "location"), False)}]

    monkeypatch.setattr(cli_job_analysis, "analyze_postings", analyze)
    with jp.analysis_settings({"JOB_SEARCH_ANALYSIS_PROVIDER": "opencode"}, notify=lambda _: None):
        result = ingest.gate_leads(
            [lead], country_code="UK", profile=profile, requested_level=requested_level,
            policy=jp.read_json(DEFAULTS / "search_policy.json"), visa_rules=jp.read_json(DEFAULTS / "visa_rules.json"),
            sponsor_lookup=set(), sponsor_source=None,
        )

    record, = result["evaluated"]
    assert record["eligibility"]["seniority"] == expected_gate
    assert profile["candidate"]["employment"]["target_levels"] == ["Staff Software Engineer (L6)"]


@pytest.mark.parametrize("provider", ["gemini", "off"])
def test_remote_discovery_retains_review_after_missing_classification(monkeypatch, forbid_jev, provider):
    lead = {
        "company": "Test employer", "title": "Senior Backend Engineer", "location": "Worldwide Remote",
        "company_hq_country": "US", "apply_url": "https://jobs.example.test/jobs/123",
        "description": "Build worldwide distributed backend services.",
    }
    calls, logs = [], []

    def cli(postings, **settings):
        calls.append((postings, settings))
        return [{}]

    monkeypatch.setattr(cli_job_analysis, "analyze_postings", cli)
    monkeypatch.setattr(discover_remote_jobs, "load_candidate_profile", lambda *_: PROFILE)
    monkeypatch.setattr(discover_remote_jobs, "mine_hn_thread", lambda *_: [])
    monkeypatch.setattr(discover_remote_jobs, "find_latest_who_is_hiring_thread", lambda: None)
    monkeypatch.setattr(discover_remote_jobs, "fetch_all_global_remote_leads", lambda: [lead])
    monkeypatch.setattr(discover_remote_jobs.rp, "load_remote_policy", lambda: jp.read_json(DEFAULTS / "remote_search_policy.json"))
    with jp.analysis_settings({"JOB_SEARCH_ANALYSIS_PROVIDER": provider}, notify=logs.append):
        records, manifest = discover_remote_jobs.run_remote_discovery(persist=False)
    assert len(calls) == (1 if provider == "gemini" else 0)
    assert manifest["eligible_count"] == 0
    assert manifest["analysis_review_count"] == 1
    record, = records
    assert record["exact_apply_url"] == lead["apply_url"]
    assert record["geo_eligibility"]["status"] == "UNKNOWN"
    assert record["posting_status"] == "UNVERIFIED"
    assert record["application_eligible"] is False


def test_remote_http_success_needs_open_verdict(monkeypatch, forbid_jev):
    requests = []

    def cli(postings, **settings):
        requests.extend(postings)
        return [{"link": "EXACT_REQUISITION"} for _ in postings]

    monkeypatch.setattr(cli_job_analysis, "analyze_postings", cli)
    monkeypatch.setattr(jp, "fetch_url", lambda url, **kwargs: (b"<h1>Senior Engineer</h1>", url, None))
    urls = ["https://jobs.example.test/jobs/123", "https://jobs.example.test/jobs/456"]
    with jp.analysis_settings({"JOB_SEARCH_ANALYSIS_PROVIDER": "gemini"}):
        audits = discover_remote_jobs.rp.audit_remote_urls(urls)
    assert [row["final_url"] for row in requests] == urls
    assert all(row["status"] == "UNVERIFIED" and row["analysis_unverified"] for row in audits)


def test_remote_uses_live_posting_with_selected_provider(monkeypatch, forbid_jev):
    remote = discover_remote_jobs.rp
    monkeypatch.setattr(remote, "load_remote_policy", lambda: jp.read_json(DEFAULTS / "remote_search_policy.json"))
    monkeypatch.setattr(jp, "fetch_url", lambda url, **kwargs: (
        b"<h1>Senior Backend Engineer</h1><p>Work remotely worldwide as an independent contractor.</p>",
        url, None,
    ))
    calls = []

    def cli(postings, **settings):
        calls.append((postings, settings))
        if settings["want"] == ("link", "page_status"):
            return [{"link": "EXACT_REQUISITION", "page_status": "OPEN"}]
        return [{
            "seniority": "SENIOR", "family": "SOFTWARE_ENGINEERING", "fit": (28, "Codex: backend engineering"),
            "geo": {"status": "GLOBAL_CONFIRMED", "reason": "remotely worldwide"},
            "engagement": ("B2B_CONFIRMED", "HIGH", "independent contractor"), "comp": {"interval": "UNKNOWN"},
        }]

    monkeypatch.setattr(cli_job_analysis, "analyze_postings", cli)
    with jp.analysis_settings({"JOB_SEARCH_ANALYSIS_PROVIDER": "codex"}):
        (audit,) = remote.audit_remote_urls(["https://jobs.example.test/jobs/123"])
        record = remote.make_remote_record(
            company="Test employer", company_hq_country="US", requisition_id="123", title="Senior Backend Engineer",
            location_str="Remote", apply_url=audit["final_url"], description=audit["page_text"],
            profile=PROFILE, source_name="Fixture", audit_override=audit,
        )
    assert len(calls) == 2
    assert "independent contractor" in calls[1][0][0]["description"]
    assert record["posting_status"] == "OPEN"
    assert record["geo_eligibility"]["status"] == "GLOBAL_CONFIRMED"
    assert record["engagement"]["status"] == "B2B_CONFIRMED"
    assert record["fit"]["components"]["role_and_domain_fit"]["score"] == 28
    assert record["application_eligible"] is True


def test_country_generic_liveness_uses_one_batch_and_keeps_uncertain_row(monkeypatch, forbid_jev):
    calls = []

    def cli(postings, **settings):
        calls.append((postings, settings))
        return [{"link": "EXACT_REQUISITION", "page_status": "OPEN"}, {}]

    monkeypatch.setattr(cli_job_analysis, "analyze_postings", cli)
    monkeypatch.setattr(audit_job_urls, "fetch_url", lambda url, **kwargs: (b"<title>Engineer</title>", url, None))
    records = [
        {"exact_apply_url": f"https://jobs.example.test/jobs/{index}", "application_eligible": True, "eligibility": {}}
        for index in range(2)
    ]
    with jp.analysis_settings({"JOB_SEARCH_ANALYSIS_PROVIDER": "codex"}):
        result = ingest.verify_liveness(records)
    assert len(calls) == 1
    assert len(calls[0][0]) == 2
    assert result["verified"] == result["check_failed"] == 1
    assert records[0]["application_eligible"] is True
    assert records[1]["application_eligible"] is False
    assert records[1]["posting_status"] == "UNVERIFIED"
    assert len(records[1]["eligibility"]["unresolved_questions"]) == 2


def test_provider_failure_stops_new_cli_calls_in_same_run(monkeypatch, forbid_jev):
    submitted = []
    logs = []

    def cli(postings, **settings):
        submitted.extend(postings)
        return [{}]

    monkeypatch.setattr(cli_job_analysis, "analyze_postings", cli)
    monkeypatch.setattr(cli_job_analysis, "analysis_failure", lambda: "timeout")
    with jp.analysis_settings({"JOB_SEARCH_ANALYSIS_PROVIDER": "codex"}, notify=logs.append):
        jp.cli_posting_verdicts([{"title": "First"}], want=("family",), profile=None)
        jp.cli_posting_verdicts([{"title": "Second"}], want=("family",), profile=None)
    assert [posting["title"] for posting in submitted] == ["First"]
    assert logs == ["[ANALYSIS] provider=codex status=DEGRADED missing=1 total=1 reason=timeout"]


def test_saved_audit_preserves_evidence_on_provider_failure_or_off(monkeypatch):
    record = {
        "job_id": "saved-role", "title": "Senior Engineer", "country_code": "UK",
        "exact_apply_url": "https://jobs.example.org/role/1", "posting_status": "OPEN",
        "description_text": "Previously verified posting.", "application_eligible": True,
        "sponsorship": {"status": "ROLE_CONFIRMED", "evidence": [{"summary": "Previously verified evidence."}]},
        "fit": {"score": 88}, "last_checked_at": "2026-10-05T12:00:00Z",
    }
    calls = []
    monkeypatch.setattr(audit_job_urls, "cli_posting_verdicts", lambda *args, **kwargs: calls.append(kwargs) or [{}])
    metadata = {"title": "Updated Engineer", "description": "Live exact requisition."}
    for provider, expected in [("codex", "CHECK_FAILED"), ("off", "REACHABLE")]:
        with jp.analysis_settings({"JOB_SEARCH_ANALYSIS_PROVIDER": provider}):
            updated, result = audit_job_urls.audit_record(record, {}, {}, {}, set(), None, fetched_metadata=metadata)
        assert result == expected
        assert updated["audit"]["result"] == expected
        for key in ("title", "posting_status", "sponsorship", "fit", "last_checked_at", "application_eligible"):
            assert updated[key] == record[key]
    assert len(calls) == 1
    assert "blocks" in calls[0]["want"]


def test_saved_audit_recomputes_meta_sponsor_affiliate_from_current_register_and_gates(monkeypatch):
    record = {
        "title": "Senior Backend Engineer", "company": "Meta", "country_code": "UK",
        "exact_apply_url": "https://www.metacareers.com/profile/job_details/123/",
        "sponsorship": {"status": "UNKNOWN", "sponsor_affiliate": {"licence_holder": "Stale holder"}, "evidence": []},
    }
    metadata = {"description": "Build distributed backend services."}
    policy = {"application_thresholds": {"allowed_sponsorship_statuses": ["ROLE_CONFIRMED"], "minimum_fit_score": 0}}
    source = "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers"
    sponsor_names = {jp.normalize_entity_name("Facebook UK")}
    verdicts = {
        "seniority": "SENIOR", "family": "BACKEND", "fit": (30, "Backend work"),
        "blocks": {"visa": False, "work": False, "clearance": False, "location": False},
        "visa_signal": {}, "offshore_signal": {}, "relocation_signal": {},
    }
    monkeypatch.setattr(audit_job_urls, "cli_posting_verdicts", lambda *args, **kwargs: [verdicts])
    with jp.analysis_settings({"JOB_SEARCH_ANALYSIS_PROVIDER": "codex"}):
        refreshed, _ = audit_job_urls.audit_record(record, PROFILE, policy, {}, sponsor_names, source, fetched_metadata=metadata)
        assert refreshed["sponsorship"]["sponsor_affiliate"]["licence_holder"] == "Facebook UK"
        assert refreshed["sponsorship"]["status"] == "UNKNOWN"
        assert refreshed["application_eligible"] is False
        unlisted, _ = audit_job_urls.audit_record(refreshed, PROFILE, policy, {}, set(), source, fetched_metadata=metadata)
        assert "sponsor_affiliate" not in unlisted["sponsorship"]
        verdicts["blocks"]["work"] = True
        restricted, _ = audit_job_urls.audit_record(refreshed, PROFILE, policy, {}, sponsor_names, source, fetched_metadata=metadata)
        assert "EXISTING_WORK_RIGHTS_REQUIRED" in restricted["hard_disqualifiers"]
        assert "sponsor_affiliate" not in restricted["sponsorship"]
