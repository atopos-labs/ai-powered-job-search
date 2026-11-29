from unittest.mock import Mock

from backend.services.discovery_run_outcomes import discovery_report
from pipeline.schemas.employer_targets import ats_board
from pipeline.schemas.search_priority import SearchPriority
from pipeline.scripts import discover_country_jobs as discovery
from pipeline.scripts.ingest import collect_isolated


def test_neutral_engineering_titles_use_required_experience_before_source_cap():
    priority = SearchPriority(("Software Engineer",), "SENIOR")
    jobs = [
        {"title": "Software Engineer III", "description": "Minimum of 2 years of software development experience."},
        {"title": "Software Engineer", "description": "Preferred: 6 years of professional experience."},
        {"title": "Member of Technical Staff", "description": "6+ years of systems software engineering experience."},
    ]
    for job in jobs:
        job["location"] = "London"
    result = collect_isolated([{"fetch": lambda: jobs}], country_code="UK", max_per_source=1, search_priority=priority)
    assert [job["title"] for job in result["leads"]] == ["Member of Technical Staff"]
    staff = SearchPriority(("Software Engineer",), "STAFF")
    assert staff.rank("Member of Technical Staff")[3] is False
    assert staff.rank("Staff Member of Technical Staff")[3] is True
    assert priority.rank("Engineer III", "2 years of experience.") < priority.rank("Engineer", "6 years of experience.")
    assert priority.rank("Software Engineer", "7 years of experience or 3 with a PhD.") == priority.rank("Software Engineer")


def test_profile_order_applies_before_country_cap_and_does_not_admit_foreign_leads():
    profile = {"candidate": {"search_preferences": {"desired_roles": ["Senior Software Engineer"],
                                                     "primary_levels": ["Senior Platform Engineer"]}}}
    priority = SearchPriority.from_profile(profile, "SENIOR")
    jobs = [{"title": title, "location": place} for title, place in [
        ("Legal Counsel, Platform", "London"), ("Senior Platform Engineer", "Paris"),
        ("Platform Engineer", "London"), ("Senior Platform Engineer", "London")]]
    result = collect_isolated([{"fetch": lambda: jobs}], country_code="UK", max_per_source=1, search_priority=priority)
    assert [job["title"] for job in result["leads"]] == ["Senior Platform Engineer"]
    assert result["coverage"][0]["country_dropped"] == 1
    assert result["coverage"][0]["source_limit_skipped"] == 2
    assert SearchPriority.from_profile(profile, "ALL").rank("Senior Platform Engineer") > priority.rank("Platform Engineer")


def test_large_ashby_aggregate_preserves_secondary_location_and_exact_posting(monkeypatch):
    job = {"title": "Senior SWE", "location": "Paris", "jobUrl": "https://jobs.ashbyhq.com/mistral.ai/id",
           "applyUrl": "https://jobs.ashbyhq.com/mistral.ai/id/application",
           "secondaryLocations": [{"address": {"postalAddress": {"addressLocality": "London", "addressCountry": "GB"}}}]}
    fetch = Mock(return_value=({"jobs": [job, {**job, "isListed": False}]}, None, None))
    monkeypatch.setattr(discovery, "fetch_json", fetch)
    result = collect_isolated([{"fetch": lambda: discovery.fetch_ashby_roles("mistral.ai", "Mistral", None)}],
                              country_code="UK")
    assert [lead["apply_url"] for lead in result["leads"]] == [job["jobUrl"]]
    assert result["leads"][0]["requisition_id"] is None
    assert fetch.call_args.kwargs == {"max_bytes": discovery.BOARD_MAX_BYTES}
    assert ats_board(job["jobUrl"]) == ("ashby", "mistral.ai")
    assert ats_board("https://jobs.ashbyhq.com/../example") is None


def test_smartrecruiters_expends_detail_budget_on_profile_target(monkeypatch):
    jobs = [{"id": str(i), "name": title, "location": {"country": "gb", "city": "London"}}
            for i, title in enumerate(["Counsel (Platform)", "Senior Backend Engineer"])]
    url = "https://jobs.smartrecruiters.com/company/1-public-job"
    fetch = Mock(side_effect=[({"content": jobs}, None, None), ({"postingUrl": url, "jobAd": {
        "sections": {"jobDescription": {"text": "<p>Build APIs</p>"}}}}, None, None)])
    monkeypatch.setattr(discovery, "fetch_json", fetch)
    result = discovery.fetch_smartrecruiters_roles("company", "Company", None, "UK", 1,
                                                  search_priority=SearchPriority(("Backend Engineer",), "SENIOR"))
    assert fetch.call_args.args[0].endswith("/postings/1")
    assert result[0]["apply_url"] == url
    assert result[0]["description"] == "Build APIs"


def test_deferred_browser_sources_stay_in_report_denominator():
    run = {"status": "PARTIAL", "lines": [
        {"type": "log", "text": "[SOURCE_COVERAGE] checked=1 failed=0 total=7 browser_required=6"}]}
    report, _ = discovery_report(run, {"stages": [{"key": "collect", "status": "running"}]})
    stage = report["stages"][0]
    assert (stage["done"], stage["total"], stage["status"]) == (1, 7, "partial")
    assert "6 require browser" in stage["note"]


def test_duplicate_posting_does_not_take_second_slot():
    jobs = [{"title": "Engineer", "location": "London", "apply_url": f"https://example.test/jobs/{i}"}
            for i in [1, 1, 2]]
    result = collect_isolated([{"fetch": lambda: jobs}], country_code="UK", max_per_source=2)
    assert [job["apply_url"] for job in result["leads"]] == [jobs[0]["apply_url"], jobs[2]["apply_url"]]
    assert result["coverage"][0]["duplicate_urls"] == 1


def test_amazon_ranks_bounded_board_before_returning_selected_level(monkeypatch):
    jobs = [{"title": "Systems Engineer", "location": "London", "id_icims": i} for i in range(1, 21)]
    senior = {"title": "Senior Backend Engineer", "location": "London", "id_icims": 25}
    fetch = Mock(side_effect=[({"jobs": jobs}, None, None), ({"jobs": [senior]}, None, None)])
    monkeypatch.setattr(discovery, "fetch_json", fetch)
    result = discovery.fetch_amazon_roles("GBR", "UK", 1, SearchPriority(("Backend Engineer",), "SENIOR"))
    assert [job["requisition_id"] for job in result] == ["25"]
