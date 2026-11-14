#!/usr/bin/env python3
"""Funded-company discovery — recently-funded startups as board targets.

Rationale: funded startups hire aggressively and disproportionately sponsor
visas, yet rarely sit in hand-curated catalogs. This module resolves them
into ATS emitters through board_resolver instead of paid discovery APIs.

v1 feed (keyless, structured, zero-token): TechCrunch WordPress JSON API.
Titles follow a rigid convention ("<Company> raises <$Amount> ..."), parsed
with plain string splits (lead-gen plumbing, not eligibility decisions).
Companies that resolve to catalog boards become emitters; the rest are
reported as unresolved (explicit, never silent).
"""

from __future__ import annotations

import typer
try:
    from .cli_support import run_cli, cli_error, Seniority
except ImportError:
    from cli_support import run_cli, cli_error, Seniority

import sys
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "scripts"))

from board_resolver import resolve_company  # noqa: E402
from job_pipeline import fetch_json  # noqa: E402

TC_POSTS_URL = "https://techcrunch.com/wp-json/wp/v2/posts"


def parse_funding_title(title: str) -> Optional[Tuple[str, str]]:
    """Split '<Company> raises <rest>' into (company, amount-ish rest).

    Returns None for non-matching titles (reported as skipped, not forced).
    """
    text = (title or "").strip()
    head, sep, rest = text.partition(" raises ")
    if not sep or not head or not rest:
        return None
    company = head.strip().rstrip(",")
    if not company or len(company) > 60:
        return None
    amount = rest.strip()
    if not amount or not amount[0] in "$€£0123456789":
        return None
    return company, amount


def _plain(value: Any) -> str:
    if isinstance(value, dict):
        rendered = value.get("rendered", "")
        return rendered if isinstance(rendered, str) else ""
    return value if isinstance(value, str) else ""


def fetch_funding_posts(limit: int = 30) -> List[Dict[str, Any]]:
    """Fetch recent TechCrunch posts (read-only GET, keyless JSON)."""
    data, _, error = fetch_json(f"{TC_POSTS_URL}?per_page={max(1, min(limit, 100))}&_fields=title,link,date")
    if error or not isinstance(data, list):
        raise RuntimeError(f"TechCrunch feed unreachable: {error or 'bad payload'}")
    return data


def recently_funded_companies(limit: int = 30) -> Dict[str, Any]:
    """Return {companies: [...], skipped: int} from the funding feed."""
    companies: List[Dict[str, Any]] = []
    skipped = 0
    for post in fetch_funding_posts(limit):
        if not isinstance(post, dict):
            skipped += 1
            continue
        parsed = parse_funding_title(_plain(post.get("title")))
        if not parsed:
            skipped += 1
            continue
        name, amount = parsed
        companies.append({
            "name": name,
            "amount_note": amount[:120],
            "announced_at": post.get("date"),
            "source_url": _plain(post.get("link")),
        })
    return {"companies": companies, "skipped": skipped}


def funded_employer_targets(limit: int = 30, boards_per_company: int = 2,
                            min_score: float = 0.85) -> Dict[str, Any]:
    """Resolve recently-funded companies to catalog ATS boards.

    Only hits at or above min_score (default 0.85 = exact/substring) become
    auto-wire targets; weaker fuzzy matches join unresolved for human review.
    This prevents misattributed company labels on auto-added emitters.
    Returns {targets: [{company, ats, slug, extra, score, funding}], unresolved: [...],
             skipped_posts: int}. Targets plug straight into emitters.
    """
    feed = recently_funded_companies(limit)
    targets: List[Dict[str, Any]] = []
    unresolved: List[Dict[str, Any]] = []
    seen: set = set()
    for company in feed["companies"]:
        hits = [h for h in resolve_company(company["name"], limit=boards_per_company)
                if h["score"] >= min_score]
        if not hits:
            unresolved.append(company)
            continue
        for hit in hits:
            key = (hit["ats"], hit["slug"])
            if key in seen:
                continue
            seen.add(key)
            targets.append({
                "company": company["name"],
                "ats": hit["ats"],
                "slug": hit["slug"],
                "extra": hit["extra"],
                "score": hit["score"],
                "funding": {k: company[k] for k in ("amount_note", "announced_at", "source_url")},
            })
    return {"targets": targets, "unresolved": unresolved, "skipped_posts": feed["skipped"]}


def _command(
    limit: int = typer.Option(20, '--limit', show_default=False),
) -> int:
    print(json.dumps(funded_employer_targets(limit), indent=1)[:4000])
    return 0


def main():
    return run_cli(_command, 'List recently-funded companies resolved to ATS boards.')


if __name__ == "__main__":
    sys.exit(main())
