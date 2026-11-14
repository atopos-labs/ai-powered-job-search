#!/usr/bin/env python3
"""Hacker News Dedicated Thread & Who Is Hiring Miner.

Specifically mines https://news.ycombinator.com/item?id=49522897 and
related monthly hiring threads for high-paying international remote roles.
"""

from __future__ import annotations

try:
    from ..http_client import open_url
except ImportError:
    from http_client import open_url

import html
import json
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Any

HN_ALGOLIA_ITEM_URL = "https://hn.algolia.com/api/v1/items/{item_id}"
HN_ALGOLIA_SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date?query=Ask%20HN%3A%20Who%20is%20hiring%3F&tags=story&hitsPerPage=10"
HN_FIREBASE_ITEM_URL = "https://hacker-news.firebaseio.com/v0/item/{item_id}.json"
USER_AGENT = "ForeignJobSearch/2.0 (+evidence-driven remote research)"


def fetch_hn_thread(item_id: str | int = 49522897) -> dict[str, Any] | None:
    """Fetch all comments for an HN item using Algolia API (full nested tree)."""
    url = HN_ALGOLIA_ITEM_URL.format(item_id=item_id)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with open_url(req, timeout=25) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"[HN_MINER] Error fetching thread {item_id}: {e}")
        return None


class _HNTextExtractor(HTMLParser):
    """HN comment HTML to text, preserving link targets inline (no regex)."""

    def __init__(self) -> None:
        super().__init__()
        self.chunks: list[str] = []
        self._link_hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "p":
            self.chunks.append("\n\n")
        if tag.lower() == "a":
            for name, value in attrs:
                if name.lower() == "href" and value:
                    self._link_hrefs.append(value)
                    self.chunks.append(" " + value + " ")
                    break

    def handle_data(self, data: str) -> None:
        self.chunks.append(data)

    @property
    def text(self) -> str:
        return " ".join("".join(self.chunks).split()).strip()


def clean_html_text(raw_html: str | None) -> str:
    """Convert HN comment HTML to clean plain text."""
    if not raw_html:
        return ""
    text = raw_html.replace("<p>", "\n\n").replace("</p>", "")
    parser = _HNTextExtractor()
    try:
        parser.feed(text)
    except Exception:
        return " ".join(html.unescape(text).split())
    return html.unescape(parser.text)


def _scan_bare_urls(text: str) -> list[str]:
    """Find http(s) URLs by prefix scan (no regex)."""
    found: list[str] = []
    for prefix in ("https://", "http://"):
        start = 0
        while True:
            idx = text.find(prefix, start)
            if idx == -1:
                break
            end = idx + len(prefix)
            while end < len(text) and text[end] not in (" ", "\t", "\n", "<", ">", '"', "'", ")"):
                end += 1
            found.append(text[idx:end].rstrip(".,;:)"))
            start = end
    return found


def extract_links(text: str) -> list[str]:
    """Extract http/https URLs from text, prioritizing ATS and direct apply links."""
    urls = _scan_bare_urls(text)
    clean_urls = []
    for u in urls:
        if "ycombinator.com" not in u and "news.ycombinator.com" not in u:
            clean_urls.append(u)

    # Sort so apply/careers/job/ATS links come first
    def link_priority(url: str) -> int:
        u_low = url.lower()
        if any(ats in u_low for ats in ("lever.co", "greenhouse.io", "ashbyhq.com", "workable.com", "breezy.hr", "smartrecruiters.com", "apply")):
            return 0
        if any(term in u_low for term in ("job", "career", "position", "opening")):
            return 1
        return 2

    return sorted(clean_urls, key=link_priority)


def parse_hn_comment(comment: dict[str, Any], thread_id: str | int) -> dict[str, Any] | None:
    """Parse an individual HN comment into a structured job lead."""
    raw_text = comment.get("text")
    if not raw_text:
        return None
    plain_text = clean_html_text(raw_text)
    if not plain_text or len(plain_text) < 40:
        return None

    first_line = plain_text.split("\n")[0].strip()
    links = extract_links(plain_text)

    # Many HN posts use pipe-separated format:
    # Company | Role | Location | Type | Salary | Link
    parts = [p.strip() for p in first_line.split("|") if p.strip()]

    company = ""
    role = ""
    location = ""
    comp_str = ""

    if len(parts) >= 2:
        company = parts[0]
        role = parts[1]
        for p in parts[2:]:
            p_lower = p.lower()
            if any(k in p_lower for k in ("remote", "onsite", "hybrid", "worldwide", "anywhere", "sf", "nyc", "london", "europe", "us", "apac")):
                if not location:
                    location = p
            elif any(k in p_lower for k in ("$", "€", "£", "k", "usd", "eur", "gbp", "/hr", "year", "equity")):
                if not comp_str:
                    comp_str = p
    else:
        # Split a "Company - Role" style header on the first separator.
        header_company, header_role = "", ""
        for sep in (" – ", " — ", " - ", " | "):
            if sep in first_line:
                left, _, right = first_line.partition(sep)
                if 2 <= len(left.strip()) <= 35 and 3 <= len(right.strip()) <= 60:
                    header_company, header_role = left.strip(), right.strip()
                    break
        if header_company:
            company = header_company
            role = header_role
        else:
            words = first_line.split()
            if words:
                company = words[0].strip(":,")
                role = " ".join(words[1:6])

    # Compensation/location semantics are decided later by Jev over the full
    # comment text; the miner only preserves explicitly labeled pipe fields.
    if not location:
        location = "Remote"

    # Must have an apply URL or link
    apply_url = links[0] if links else f"https://news.ycombinator.com/item?id={comment.get('id')}"

    # Requisition / comment ID
    req_id = f"hn-{comment.get('id')}"

    return {
        "company": company or "Unknown Company",
        "title": role or "Software Engineer",
        "location": location,
        "compensation_text": comp_str or None,
        "apply_url": apply_url,
        "description": plain_text,
        "requisition_id": req_id,
        "source_name": f"Hacker News Thread {thread_id}",
        "posted_at": comment.get("created_at", "")[:10] if comment.get("created_at") else None,
        "comment_id": comment.get("id"),
        "author": comment.get("author"),
    }


def mine_hn_thread(item_id: str | int = 49522897) -> list[dict[str, Any]]:
    """Mine all job leads from an HN thread."""
    thread = fetch_hn_thread(item_id)
    if not thread:
        return []

    leads: list[dict[str, Any]] = []
    children = thread.get("children", [])
    print(f"[HN_MINER] Processing {len(children)} comments from thread {item_id}...")

    # Hiring replies can occur below a parent comment. Flatten the complete tree
    # rather than silently losing those leads.
    queue = list(children)
    while queue:
        comment = queue.pop(0)
        lead = parse_hn_comment(comment, item_id)
        if lead:
            leads.append(lead)
        queue.extend(comment.get("children", []) or [])

    print(f"[HN_MINER] Extracted {len(leads)} raw leads from thread {item_id}.")
    return leads


def find_latest_who_is_hiring_thread() -> int | None:
    """Return the latest HN monthly hiring thread ID from the public API."""
    req = urllib.request.Request(HN_ALGOLIA_SEARCH_URL, headers={"User-Agent": USER_AGENT})
    try:
        with open_url(req, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
        for hit in payload.get("hits", []):
            title = (hit.get("title") or "").lower()
            if "who is hiring" in title and hit.get("objectID"):
                return int(hit["objectID"])
    except Exception as exc:
        print(f"[HN_MINER] Latest monthly thread lookup failed: {exc}")
    return None


def mine_latest_who_is_hiring() -> list[dict[str, Any]]:
    """Mine the latest monthly thread; a failure returns no leads safely."""
    thread_id = find_latest_who_is_hiring_thread()
    return mine_hn_thread(thread_id) if thread_id else []


if __name__ == "__main__":
    leads = mine_hn_thread(49522897)
    print(f"Total leads extracted: {len(leads)}")
    if leads:
        print("Sample lead 1:", json.dumps(leads[0], indent=2))
