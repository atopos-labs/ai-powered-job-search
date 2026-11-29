import json

from pipeline.scripts.scrapers import international_portals


def test_swisscom_riga_collects_only_exact_posting_urls(monkeypatch):
    base = "https://riga.swisscom.com/"
    path = "o/senior-full-stack-engineer-observability-platform"
    job_url = base + path
    posting = {
        "@type": "JobPosting",
        "title": "Senior Full Stack Engineer (Observability Platform)",
        "description": "<p>Build observability tools.</p>",
        "hiringOrganization": {"name": "Swisscom - LV"},
        "jobLocation": {
            "@type": "Place",
            "address": {"addressCountry": "LV", "addressLocality": "Rīga"},
        },
    }
    pages = {
        base: (
            f'<a href="/{path}">Senior Full Stack Engineer</a>'
            f'<a href="/{path}/apply">Apply</a>'
            '<a href="https://unrelated.example/o/devops-engineer">External vacancy</a>'
        ),
        job_url: '<script type="application/ld+json">' + json.dumps(posting) + "</script>",
    }

    def fetch(url, **_kwargs):
        return pages[url].encode(), url, None

    monkeypatch.setattr(international_portals, "fetch_url", fetch)
    leads = international_portals.fetch_career_site(
        {"company": "Swisscom", "careers_url": base}, "LV", 5
    )

    assert len(leads) == 1
    assert leads[0]["title"] == posting["title"]
    assert leads[0]["apply_url"] == job_url
    assert "Rīga" in leads[0]["location"]
