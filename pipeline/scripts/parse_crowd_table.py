#!/usr/bin/env python3
"""SimplifyJobs-style markdown table ingestor (crowd table -> verified leads)."""
from __future__ import annotations
import typer
try:
    from .cli_support import run_cli, cli_error, Seniority
except ImportError:
    from cli_support import run_cli, cli_error, Seniority

import datetime as dt, json, sys, urllib.parse
from pathlib import Path
from typing import Any

def _cells(line: str) -> list[str]:
    return [p.strip() for p in line.strip().strip("|").split("|")]

def _is_sep(line: str) -> bool:
    s = line.strip().replace(" ", "").replace("|", "")
    return bool(s) and set(s) <= set(":-")

def _hmap(h: list[str]) -> dict[str, int]:
    m: dict[str, int] = {}
    for i, c in enumerate(h):
        v = c.lower()
        if any(k in v for k in ("compan", "employer", "org")): m.setdefault("company", i)
        elif any(k in v for k in ("role", "title", "position")): m.setdefault("title", i)
        elif "locat" in v: m.setdefault("location", i)
        elif any(k in v for k in ("appl", "link", "url")): m.setdefault("url", i)
        elif any(k in v for k in ("date", "posted")): m.setdefault("date", i)
    return m

def _url(cell: str) -> str:
    t = (cell or "").strip()
    if "](" in t: t = t.rsplit("](", 1)[-1].rstrip(")").strip()
    for tok in t.split():
        tok = tok.strip("<>(),\"'")
        if tok.lower().startswith(("http://", "https://")): return tok
    return t if t.lower().startswith(("http://", "https://")) else ""

def _exact(url: str) -> tuple[bool, str]:
    try: p = urllib.parse.urlsplit(url)
    except ValueError: return False, "UNPARSEABLE_URL"
    if p.scheme != "https" or not p.netloc: return False, "NON_HTTPS"
    low = url.lower()
    if any(m in low for m in ("greenhouse", "lever.co", "ashby", "workday", "myworkdayjobs", "smartrecruiters", "icims", "successfactors", "eightfold", "amazon.jobs", "careers.microsoft.com", "metacareers.com")):
        return True, "ATS_EXACT"
    tail = (p.path or "").rstrip("/").rsplit("/", 1)[-1]
    clean = "".join(c for c in tail if c.isalnum() or c in ("-", "_"))
    depth = len([s for s in (p.path or "").split("/") if s])
    if 3 <= len(clean) <= 64 and (p.path or "") not in ("", "/") and (depth >= 2 or p.query):
        if low.rstrip("/").endswith(("/careers", "/jobs", "/careers/", "/jobs/")):
            return False, "GENERIC_CAREER_PAGE"
        return True, "HEURISTIC_EXACT_PATH"
    if "linkedin.com/jobs" in low or "indeed.com/jobs" in low: return False, "AGGREGATOR_LISTING"
    return False, "GENERIC_OR_UNVERIFIABLE_URL"

def _date(raw: str) -> str | None:
    t = (raw or "").strip()
    if not t: return None
    for f in ("%Y-%m-%d", "%Y/%m/%d", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y"):
        try: return dt.datetime.strptime(t, f).date().isoformat()
        except ValueError: continue
    return None

def parse_markdown_table(md: str, *, source_name: str) -> dict[str, Any]:
    leads: list[dict] = []; held: list[dict] = []
    header: list[str] | None = None; mp: dict[str, int] = {}
    for line in md.splitlines():
        if not line.strip().startswith("|") or _is_sep(line): continue
        cells = _cells(line)
        if header is None:
            cand = _hmap(cells)
            if "company" in cand and "title" in cand and "url" in cand:
                header, mp = cells, cand
            continue
        if len(cells) < len(header or []): continue
        row = {k: (cells[i] if i < len(cells) else "") for k, i in mp.items()}
        co, ti = row.get("company", "").strip(), row.get("title", "").strip()
        u = _url(row.get("url", "")); loc = row.get("location", "").strip() or None
        reasons: list[str] = []
        if not co: reasons.append("missing_company")
        if not ti: reasons.append("missing_title")
        if not u: reasons.append("missing_url")
        note = ""
        if u:
            ok, note = _exact(u)
            if not ok: reasons.append(f"not_exact_requisition:{note}")
        if reasons:
            held.append({"company": co or None, "title": ti or None, "location": loc, "url": u or row.get("url", ""), "posted_at_raw": row.get("date", "") or None, "reasons": reasons, "source_name": source_name})
            continue
        leads.append({"company": co, "title": ti, "exact_apply_url": u, "description_text": "", "location": loc, "posted_at": _date(row.get("date", "")), "source_name": source_name, "needs_stage2_resolution": True, "resolution_note": f"Crowd-table lead; resolve full posting text via Stage-2 audit before Jev gating. URL shape: {note}."})
    return {"leads": leads, "held": held}

def _command(
    input: str = typer.Option(..., '--input', help='Markdown file (or - for stdin).', show_default=False),
    out: str = typer.Option(..., '--out', help='Output leads JSON path.', show_default=False),
    country: str = typer.Option('UK', '--country', show_default=False),
    source_name: str = typer.Option('Crowd table import', '--source-name', show_default=False),
) -> int:
    md = sys.stdin.read() if input == "-" else Path(input).read_text(encoding="utf-8-sig")
    res = parse_markdown_table(md, source_name=source_name)
    out = Path(out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res["leads"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    held = out.with_suffix(".held.json")
    held.write_text(json.dumps({"country_context": country.upper(), "held": res["held"], "note": "Held rows are not leads. Open each posting, capture description_text, then feed via ingest_verified_leads.py."}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"leads={len(res['leads'])} held={len(res['held'])} needs_stage2_text={sum(1 for x in res['leads'] if not x.get('description_text'))}")
    print(f"wrote {out} + {held}")
    return 0


def main():
    return run_cli(_command, 'Parse Company|Role|Location|Link|Date markdown table into leads.')

if __name__ == "__main__": sys.exit(main())
