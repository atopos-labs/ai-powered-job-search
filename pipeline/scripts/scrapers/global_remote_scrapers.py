#!/usr/bin/env python3
"""Global Remote & Contractor Multi-Pass Scraper.

Fetches active global-remote requisitions from Himalayas, Jobicy, Braintrust
(contract/freelance API), We Work Remotely (WWR), direct ATS feeds
(Greenhouse/Ashby/Lever), and high-paying contractor networks.
"""

from __future__ import annotations

try:
    from ..http_client import open_url
except ImportError:
    from http_client import open_url

import html
import json
import datetime as dt
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

USER_AGENT = "ForeignJobSearch/2.0 (+evidence-driven remote research)"


def _strip_tags(value: str | None) -> str:
    """Strip HTML tags without regex (scraper plumbing, never a decision)."""
    text = html.unescape(value or "")
    out: list[str] = []
    in_tag = False
    for char in text:
        if char == "<":
            in_tag = True
            out.append(" ")
        elif char == ">":
            in_tag = False
            out.append(" ")
        elif not in_tag:
            out.append(char)
    return " ".join("".join(out).split())


def fetch_himalayas_jobs(limit: int = 50) -> list[dict[str, Any]]:
    """Fetch global remote software engineering jobs from Himalayas API."""
    url = f"https://himalayas.app/jobs/api?limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    leads: list[dict[str, Any]] = []
    try:
        with open_url(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            for job in data.get("jobs", []):
                title = job.get("title", "")
                company = job.get("companyName", "Unknown")
                restrictions = job.get("locationRestrictions") or []
                location = job.get("location") or ", ".join(str(item) for item in restrictions) or "Remote"
                apply_url = job.get("applicationUrl") or job.get("applicationLink") or job.get("url") or ""
                description = job.get("description", "")

                # Check compensation
                min_sal = job.get("minSalary")
                max_sal = job.get("maxSalary")
                currency = job.get("currency", "USD")
                comp_str = None
                if min_sal and max_sal:
                    comp_str = f"{currency} {min_sal:g}–{max_sal:g}/year"
                elif min_sal:
                    comp_str = f"{currency} {min_sal:g}/year"

                leads.append({
                    "company": company,
                    "title": title,
                    "location": location,
                    "compensation_text": comp_str,
                    "min_amount": min_sal,
                    "max_amount": max_sal,
                    "currency": currency,
                    "apply_url": apply_url,
                    "description": html.unescape(description),
                    "requisition_id": f"himalayas-{job.get('slug', job.get('id', ''))}",
                    "source_name": "Himalayas API",
                    "posted_at": dt.datetime.fromtimestamp(job["pubDate"], tz=dt.timezone.utc).date().isoformat() if isinstance(job.get("pubDate"), (int, float)) else (job.get("pubDate", "")[:10] if job.get("pubDate") else None),
                    "opportunity_type": "EXACT_REQUISITION",
                })
    except Exception as e:
        print(f"[HIMALAYAS] Fetch error: {e}")
    return leads


def fetch_jobicy_jobs(limit: int = 50) -> list[dict[str, Any]]:
    """Fetch remote engineering jobs from Jobicy's free public API (no key).

    Jobicy is a remote-only job board like RemoteOK with a free JSON feed.
    Response shape: {"jobs": [{id, url, jobTitle, companyName, jobGeo,
    jobDescription, pubDate, salaryMin/Max/Currency, ...}]}.
    """
    url = f"https://jobicy.com/api/v2/remote-jobs?count={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    leads: list[dict[str, Any]] = []
    try:
        with open_url(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            items = data.get("jobs", []) if isinstance(data, dict) else []
            for job in items:
                if not isinstance(job, dict):
                    continue
                title = job.get("jobTitle", "")
                company = job.get("companyName", "Unknown")
                location = job.get("jobGeo") or "Worldwide Remote"
                apply_url = job.get("url", "")
                description = job.get("jobDescription", "")

                min_sal = job.get("salaryMin")
                max_sal = job.get("salaryMax")
                currency = job.get("salaryCurrency") or "USD"
                comp_str = None
                if min_sal and max_sal:
                    comp_str = f"{currency} {min_sal:g}–{max_sal:g}/year"
                elif min_sal:
                    comp_str = f"{currency} {min_sal:g}/year"

                leads.append({
                    "company": company,
                    "title": title,
                    "location": location,
                    "compensation_text": comp_str,
                    "min_amount": min_sal,
                    "max_amount": max_sal,
                    "currency": currency,
                    "apply_url": apply_url,
                    "description": html.unescape(description),
                    "requisition_id": f"jobicy-{job.get('id', '')}",
                    "source_name": "Jobicy API",
                    "posted_at": job.get("pubDate", "")[:10] if job.get("pubDate") else None,
                    "opportunity_type": "EXACT_REQUISITION",
                })
    except Exception as e:
        print(f"[JOBICY] Fetch error: {e}")
    return leads


def fetch_remotive_jobs() -> list[dict[str, Any]]:
    """Fetch software-development leads from Remotive's public API.

    Remotive URLs remain lead-only unless a scraper can resolve an exact employer
    requisition. They are useful for coverage, but cannot become auto-eligible.
    """
    url = "https://remotive.com/api/remote-jobs?category=software-dev"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    leads: list[dict[str, Any]] = []
    try:
        with open_url(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            for job in data.get("jobs", []):
                leads.append({
                    "company": job.get("company_name", "Unknown"),
                    "title": job.get("title", ""),
                    "location": job.get("candidate_required_location") or "Remote",
                    "compensation_text": job.get("salary") or None,
                    "apply_url": job.get("url", ""),
                    "description": html.unescape(job.get("description", "")),
                    "requisition_id": f"remotive-{job.get('id', '')}",
                    "source_name": "Remotive API",
                    "posted_at": job.get("publication_date", "")[:10] or None,
                    "opportunity_type": "EXACT_REQUISITION",
                })
    except Exception as exc:
        print(f"[REMOTIVE] Fetch error: {exc}")
    return leads


def fetch_braintrust_jobs(limit: int = 30) -> list[dict[str, Any]]:
    """Fetch engineering freelance contracts from Braintrust's free public API.

    Braintrust is a zero-fee talent network; its freelance job_type roles are
    invoice-based contractor engagements by construction. role=5 is
    Engineering; job_type=freelance keeps only contracts. Detail endpoints
    carry the full posting text Jev gates on (geo, engagement, comp).
    """
    leads: list[dict[str, Any]] = []

    def _get(url: str):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with open_url(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        seen = 0
        page_url: str | None = "https://app.usebraintrust.com/api/jobs/?role=5&job_type=freelance"
        while page_url and seen < limit:
            page = _get(page_url)
            items = page.get("results", []) if isinstance(page, dict) else []
            for job in items:
                if seen >= limit or not isinstance(job, dict):
                    continue
                job_id = job.get("id")
                if not job_id:
                    continue
                try:
                    detail = _get(f"https://app.usebraintrust.com/api/jobs/{job_id}/")
                except Exception:
                    continue
                if isinstance(detail.get("is_open"), bool) and not detail["is_open"]:
                    continue
                employer = detail.get("employer") or job.get("employer") or {}
                locs = detail.get("locations") or job.get("locations") or []
                location = ", ".join(str(item.get("location", "")) for item in locs if isinstance(item, dict) and item.get("location")) or "Worldwide Remote"
                pay_type = (detail.get("payment_type") or job.get("payment_type") or "").lower()
                interval = "hour" if pay_type == "hourly" else ("month" if pay_type == "monthly" else "hour")

                def _num(value) -> float | None:
                    try:
                        return float(value)
                    except (TypeError, ValueError):
                        return None

                min_sal = _num(detail.get("budget_minimum_usd", job.get("budget_minimum_usd")))
                max_sal = _num(detail.get("budget_maximum_usd", job.get("budget_maximum_usd")))
                comp_str = None
                if min_sal and max_sal:
                    comp_str = f"USD {min_sal:g}–{max_sal:g}/{interval}"
                elif min_sal:
                    comp_str = f"USD {min_sal:g}/{interval}"
                hours = detail.get("expected_hours_per_week") or job.get("expected_hours_per_week")
                if hours and comp_str:
                    comp_str += f" ({hours} hrs/wk)"

                raw_desc = (detail.get("introduction") or "") + "\n" + (detail.get("description") or "") + "\n" + (detail.get("requirements") or "")
                created = detail.get("published_at") or detail.get("created") or job.get("created") or ""
                leads.append({
                    "company": employer.get("name", "Unknown"),
                    "title": detail.get("title") or job.get("title", ""),
                    "location": location,
                    "compensation_text": comp_str,
                    "min_amount": min_sal,
                    "max_amount": max_sal,
                    "currency": "USD",
                    "apply_url": f"https://app.usebraintrust.com/jobs/{job_id}/",
                    "description": html.unescape(raw_desc),
                    "requisition_id": f"braintrust-{job_id}",
                    "source_name": "Braintrust API",
                    "posted_at": created[:10] if created else None,
                    "opportunity_type": "EXACT_REQUISITION",
                })
                seen += 1
            nxt = page.get("next") if isinstance(page, dict) else None
            page_url = nxt.replace("http://", "https://") if isinstance(nxt, str) and nxt else None
    except Exception as e:
        print(f"[BRAINTRUST] Fetch error: {e}")
    return leads


def fetch_wwr_jobs() -> list[dict[str, Any]]:
    """Fetch backend & devops jobs from We Work Remotely RSS feeds."""
    urls = [
        "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss",
        "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
    ]
    leads: list[dict[str, Any]] = []
    for url in urls:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with open_url(req, timeout=15) as resp:
                root = ET.fromstring(resp.read())
                for item in root.findall(".//item"):
                    full_title = item.findtext("title") or ""
                    link = item.findtext("link") or ""
                    desc = item.findtext("description") or ""
                    pub_date = item.findtext("pubDate") or ""

                    # WWR titles are usually "Company: Job Title"
                    if ":" in full_title:
                        company, title = full_title.split(":", 1)
                        company = company.strip()
                        title = title.strip()
                    else:
                        company = "Unknown"
                        title = full_title.strip()

                    # Compensation is extracted later by Jev from the full
                    # description; scrapers pass text through untouched.
                    leads.append({
                        "company": company,
                        "title": title,
                        "location": "",
                        "compensation_text": None,
                        "apply_url": link,
                        "description": _strip_tags(desc),
                        "requisition_id": f"wwr-{urllib.parse.quote_plus(link[-30:])}",
                        "source_name": "We Work Remotely",
                        "posted_at": pub_date[:16] if pub_date else None,
                    })
        except Exception as e:
            print(f"[WWR] Fetch error for {url}: {e}")
    return leads


def fetch_global_ats_jobs() -> list[dict[str, Any]]:
    """Fetch direct ATS requisitions from global-first tech companies hiring worldwide."""
    # Prominent global remote employers on Greenhouse
    # A policy may support an otherwise unrestricted exact role, but never
    # overrides a country/region restriction written on that role itself.
    gh_companies = [
        ("GitLab", "gitlab", {
            "text": "GitLab is an all-remote company and hires team members globally where it has legal entities or approved hiring partners.",
            "url": "https://handbook.gitlab.com/handbook/company/culture/all-remote/",
        }),
        ("Supabase", "supabase", None),
        ("Temporal", "temporaltechnologies", None),
        ("DuckDuckGo", "duckduckgo", None),
        ("ClickHouse", "clickhouse", None),
        ("Grafana Labs", "grafanalabs", None),
    ]
    leads: list[dict[str, Any]] = []
    for company_name, slug, global_policy in gh_companies:
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with open_url(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                for job in data.get("jobs", []):
                    title = job.get("title", "")
                    loc = (job.get("location") or {}).get("name", "Remote")
                    apply_url = job.get("absolute_url", "")
                    content = job.get("content", "")
                    plain_desc = _strip_tags(content)

                    leads.append({
                        "company": company_name,
                        "title": title,
                        "location": loc,
                        "compensation_text": None,
                        "apply_url": apply_url,
                        "description": plain_desc,
                        "requisition_id": f"gh-{slug}-{job.get('id')}",
                        "source_name": f"{company_name} Careers (Greenhouse)",
                        "posted_at": job.get("updated_at", "")[:10] if job.get("updated_at") else None,
                        "company_global_policy": global_policy,
                    })
        except Exception as e:
            # Non-blocking if an individual board times out
            continue
    return leads


def fetch_all_global_remote_leads() -> list[dict[str, Any]]:
    """Execute public lead passes. Only exact requisitions may be retained later."""
    all_leads: list[dict[str, Any]] = []

    print("[REMOTE_SCRAPERS] Fetching Himalayas jobs...")
    himalayas = fetch_himalayas_jobs(50)
    all_leads.extend(himalayas)
    print(f"[REMOTE_SCRAPERS] Himalayas: {len(himalayas)} leads.")

    print("[REMOTE_SCRAPERS] Fetching Jobicy jobs...")
    jobicy = fetch_jobicy_jobs(50)
    all_leads.extend(jobicy)
    print(f"[REMOTE_SCRAPERS] Jobicy: {len(jobicy)} leads.")

    print("[REMOTE_SCRAPERS] Fetching Braintrust freelance contracts...")
    braintrust = fetch_braintrust_jobs(60)
    all_leads.extend(braintrust)
    print(f"[REMOTE_SCRAPERS] Braintrust: {len(braintrust)} leads.")

    print("[REMOTE_SCRAPERS] Fetching Remotive jobs...")
    remotive = fetch_remotive_jobs()
    all_leads.extend(remotive)
    print(f"[REMOTE_SCRAPERS] Remotive: {len(remotive)} leads.")

    print("[REMOTE_SCRAPERS] Fetching We Work Remotely jobs...")
    wwr = fetch_wwr_jobs()
    all_leads.extend(wwr)
    print(f"[REMOTE_SCRAPERS] We Work Remotely: {len(wwr)} leads.")

    print("[REMOTE_SCRAPERS] Fetching Direct ATS jobs...")
    ats = fetch_global_ats_jobs()
    all_leads.extend(ats)
    print(f"[REMOTE_SCRAPERS] Direct ATS: {len(ats)} leads.")

    print(f"[REMOTE_SCRAPERS] Total remote leads aggregated: {len(all_leads)}.")
    return all_leads


if __name__ == "__main__":
    leads = fetch_all_global_remote_leads()
    print(f"Aggregated {len(leads)} total remote leads.")
    if leads:
        print("Sample lead:", json.dumps(leads[0], indent=2))
