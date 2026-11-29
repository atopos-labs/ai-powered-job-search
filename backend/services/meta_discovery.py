"""Read public Meta London vacancies through the app's isolated Chrome DevTools server."""

import asyncio
import json
import re
from urllib.parse import urlsplit

from backend.services.discovery_process_ownership import DISCOVERY_CREATION_FLAGS


_LONDON_JOBS = "https://www.metacareers.com/jobsearch/?q=London"
_JOB_PATH = re.compile(r"/profile/job_details/(\d+)/?")
_SENIOR_TITLE = re.compile(r"\b(?:senior|sr)\b", re.IGNORECASE)
_OTHER_LEVEL_TITLE = re.compile(r"\b(?:staff|principal|intern|graduate|technical leadership)\b", re.IGNORECASE)
_LISTINGS = """async () => {
    const links = () => [...document.querySelectorAll('a[href*="/profile/job_details/"]')]
        .filter(link => link.getClientRects().length);
    for (let i = 0; i < 24 && !links().length; i++) await new Promise(resolve => setTimeout(resolve, 250));
    return links().map(link => ({url: link.href, lines: link.innerText.split('\\n').map(line => line.trim()).filter(Boolean)}));
}"""
_DETAIL = """async () => {
    const text = () => (document.body?.innerText || '').split('\\n').map(line => line.trim());
    for (let i = 0; i < 24 && !text().includes('Apply now'); i++) await new Promise(resolve => setTimeout(resolve, 250));
    const lines = text();
    const apply = lines.indexOf('Apply now');
    const footer = lines.indexOf('About Meta', apply + 1);
    return {url: location.href, title: document.querySelector('h1')?.innerText.trim(), open: apply >= 0,
        london: apply >= 0 && lines.slice(0, apply).includes('London, UK'),
        description: apply >= 0 ? lines.slice(apply + 1, footer > apply ? footer : undefined).join('\\n').trim().slice(0, 16000) : ''};
}"""


def _exact_requisition(url: str) -> str | None:
    address = urlsplit(url)
    if address.scheme == "https" and address.netloc == "www.metacareers.com":
        match = _JOB_PATH.fullmatch(address.path)
        if match:
            return match[1]
    return None


def _london_engineering_cards(cards: list[dict], requested_level: str) -> list[dict]:
    by_id = {}
    for card in cards:
        lines = card["lines"]
        job_id = _exact_requisition(card["url"])
        if job_id and "London, UK" in lines[1:] and {"Software Engineering", "Infrastructure"}.intersection(lines[2:]):
            by_id.setdefault(job_id, card)

    def senior_search_order(card):
        title, _, *tags = card["lines"]
        # Order page visits only. The posting evidence still decides the level.
        return (
            "Sales & Marketing" in tags,
            bool(_OTHER_LEVEL_TITLE.search(title)),
            not _SENIOR_TITLE.search(title),
            "Machine Learning" in tags,
        )

    candidates = list(by_id.values())
    return sorted(candidates, key=senior_search_order) if requested_level == "SENIOR" else candidates


async def collect_meta_london(browser: tuple[str, list[str]], *, own_process, requested_level: str = "ALL") -> list[dict]:
    """Collect a bounded set of exact engineering postings using fixed DOM readers."""
    node, args = browser
    process = await asyncio.create_subprocess_exec(
        node, *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, **DISCOVERY_CREATION_FLAGS,
    )
    request_id = 0
    page = None
    leads = []

    async def request(method, params, *, notify=False):
        nonlocal request_id
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            request_id += 1
            message["id"] = request_id
        process.stdin.write(json.dumps(message).encode() + b"\n")
        await process.stdin.drain()
        if notify:
            return
        while line := await process.stdout.readline():
            response = json.loads(line)
            if response.get("id") == request_id:
                if "error" in response:
                    raise ValueError(f"Chrome DevTools rejected {method}")
                return response["result"]
        raise ValueError("Chrome DevTools closed before returning Meta Careers results")

    async def tool(name, **arguments):
        properties = schemas[name].get("properties", {})
        if page is not None and "pageId" in properties:
            arguments["pageId"] = page
        result = await request("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise ValueError(f"Chrome DevTools could not complete {name} for Meta Careers")
        return "\n".join(item["text"] for item in result["content"] if item["type"] == "text")

    async def evaluate(script):
        result = await tool("evaluate_script", function=script)
        _, fence, value = result.partition("```json\n")
        if not fence:
            raise ValueError("Chrome DevTools returned no Meta page data")
        return json.loads(value.split("\n```", 1)[0])

    try:
        own_process(process)
        async with asyncio.timeout(75):
            await request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                         "clientInfo": {"name": "job-search-meta", "version": "1"}})
            await request("notifications/initialized", {}, notify=True)
            schemas = {item["name"]: item["inputSchema"] for item in (await request("tools/list", {}))["tools"]}
            initial = re.search(r"(?m)^\s*(\d+):", await tool("list_pages"))
            if initial is None:
                raise ValueError("Chrome DevTools did not expose an initial page")
            page = int(initial[1])
            await tool("navigate_page", type="url", url=_LONDON_JOBS, timeout=15000)
            first_page = await evaluate(_LISTINGS)
            if not first_page:
                raise ValueError("Meta Careers did not expose public listing cards")
            cards = first_page
            if requested_level == "SENIOR":
                try:
                    await tool("navigate_page", type="url", url=f"{_LONDON_JOBS}&page=2", timeout=15000)
                    cards = [*first_page, *(await evaluate(_LISTINGS))]
                except ValueError:
                    pass
            maximum = 6 if requested_level == "SENIOR" else 4
            for card in _london_engineering_cards(cards, requested_level)[:maximum]:
                lines = card["lines"]
                job_id = _exact_requisition(card["url"])
                url = f"https://www.metacareers.com/profile/job_details/{job_id}/"
                try:
                    await tool("navigate_page", type="url", url=url, timeout=15000)
                    detail = await evaluate(_DETAIL)
                except ValueError:
                    continue
                if (detail["open"] and detail["london"] and detail["title"] == lines[0]
                        and _exact_requisition(detail["url"]) == job_id and detail["description"]):
                    leads.append({"company": "Meta", "title": lines[0], "location": "London, UK", "apply_url": detail["url"],
                                  "description": detail["description"], "requisition_id": job_id, "source_name": "Meta Careers (Chrome DevTools)"})
            return leads
    except TimeoutError:
        if leads:
            return leads
        raise
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except TimeoutError:
            if process.returncode is None:
                process.kill()
            await process.wait()
