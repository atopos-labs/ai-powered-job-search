#!/usr/bin/env python3
"""Board catalog resolver — name a company, get candidate ATS boards.

Replaces hand-guessing board slugs (and the SerpAPI-key question) with
vendored catalog data (pipeline/data/catalog/, CC BY-NC 4.0, see
ATTRIBUTION.md): 8,333 Greenhouse + 4,368 Lever + 3,161 Ashby slugs and
12,884 Workday tenant triples.

Pure stdlib (difflib), no network, no tokens. Ranking is similarity plumbing;
any eligibility verdict still comes from Jev downstream.
"""

from __future__ import annotations

from workspace_runtime import runtime_pipeline

import typer
try:
    from .cli_support import run_cli, cli_error, Seniority
except ImportError:
    from cli_support import run_cli, cli_error, Seniority

import difflib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
CATALOG_DIR = Path(__file__).resolve().parents[1] / "catalog"

_LEGAL_SUFFIXES = (
    "limited", "ltd", "incorporated", "inc", "corporation", "corp",
    "company", "co", "llc", "plc", "pty", "bv", "nv", "gmbh", "ag",
    "se", "sas", "sarl", "aps", "ab", "oy", "technologies", "technology",
    "labs", "group", "holdings",
)

_CATALOG_CACHE: Dict[str, Any] = {}


def normalize_match_name(value: Optional[str]) -> str:
    """Lowercase alphanumeric skeleton for slug/name comparison (plumbing)."""
    lowered = "".join(c if c.isalnum() or c == " " else " " for c in (value or "").lower())
    tokens = [t for t in lowered.split() if t and t not in _LEGAL_SUFFIXES]
    return "".join(tokens)


def load_catalog(ats: str) -> Any:
    """Load one vendored catalog (greenhouse/lever/ashby/workday)."""
    if ats in _CATALOG_CACHE:
        return _CATALOG_CACHE[ats]
    path = CATALOG_DIR / f"{ats}_companies.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    _CATALOG_CACHE[ats] = data
    return data


def _workday_parts(triple: str) -> Optional[Dict[str, str]]:
    bits = triple.split("|")
    if len(bits) != 3 or not all(bits):
        return None
    return {"company": bits[0], "tenant": bits[1], "site": bits[2]}


def slug_exists(ats: str, slug: str) -> bool:
    """Exact membership check (used by the board-expander skill test-run)."""
    data = load_catalog(ats)
    if ats == "workday":
        return any(isinstance(t, str) and t.split("|")[0] == slug for t in data)
    return slug in set(data)


def resolve_company(name: str, limit: int = 5, threshold: float = 0.55) -> List[Dict[str, Any]]:
    """Rank candidate boards for a company name across all catalogs.

    Returns [{ats, slug, score, extra}] sorted by score desc. Workday entries
    carry extra={tenant, site}.
    """
    target = normalize_match_name(name)
    if not target:
        return []
    scored: List[Dict[str, Any]] = []
    for ats in ("greenhouse", "lever", "ashby"):
        for slug in load_catalog(ats):
            if not isinstance(slug, str):
                continue
            skeleton = "".join(c for c in slug.lower() if c.isalnum())
            if not skeleton:
                continue
            if skeleton == target:
                score = 1.0
            elif min(len(target), len(skeleton)) >= 4 and (target in skeleton or skeleton in target):
                score = 0.85
            else:
                score = difflib.SequenceMatcher(None, target, skeleton).ratio()
                if score < threshold:
                    continue
            scored.append({"ats": ats, "slug": slug, "score": round(score, 3), "extra": {}})
    for triple in load_catalog("workday"):
        if not isinstance(triple, str):
            continue
        parts = _workday_parts(triple)
        if not parts:
            continue
        skeleton = "".join(c for c in parts["company"].lower() if c.isalnum())
        if skeleton == target:
            score = 1.0
        elif min(len(target), len(skeleton)) >= 4 and (target in skeleton or skeleton in target):
            score = 0.85
        else:
            score = difflib.SequenceMatcher(None, target, skeleton).ratio()
            if score < threshold:
                continue
        scored.append({"ats": "workday", "slug": parts["company"], "score": round(score, 3),
                       "extra": {"tenant": parts["tenant"], "site": parts["site"]}})
    scored.sort(key=lambda item: item["score"], reverse=True)
    best: Dict[str, Dict[str, Any]] = {}
    for item in scored:
        key = (item["ats"], item["slug"])
        if key not in best:
            best[key] = item
    return list(best.values())[:limit]


def _command(
    name: str = typer.Argument(..., help='Company name, e.g. Adyen', show_default=False),
    limit: int = typer.Option(5, '--limit', show_default=False),
) -> int:
    for hit in resolve_company(name, limit=limit):
        extra = f" tenant={hit['extra']['tenant']} site={hit['extra']['site']}" if hit["extra"] else ""
        print(f"{hit['score']:.2f}  {hit['ats']:12} {hit['slug']}{extra}")
    return 0


def main():
    return run_cli(_command, 'Resolve a company name to candidate ATS boards.')


if __name__ == "__main__":
    sys.exit(main())
