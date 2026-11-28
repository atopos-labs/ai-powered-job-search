"""Read public Meta London vacancies through the app's isolated Chrome DevTools server."""

import asyncio
import json
import re
from urllib.parse import urlsplit


_LONDON_JOBS = "https://www.metacareers.com/jobsearch/?q=London"
_JOB_PATH = re.compile(r"/profile/job_details/(\d+)/?")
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


async def collect_meta_london(browser: tuple[str, list[str]], *, own_process, maximum: int = 4) -> list[dict]:
    """Collect a bounded set of exact engineering postings using fixed DOM readers."""
    node, args = browser
    process = await asyncio.create_subprocess_exec(
        node, *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    request_id = 0
    page = None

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
            cards = await evaluate(_LISTINGS)
            if not cards:
                raise ValueError("Meta Careers did not expose public listing cards")
            leads = []
            used = set()
            for card in cards:
                lines = card["lines"]
                url = card["url"]
                job_id = _exact_requisition(url)
                if not job_id or job_id in used or "London, UK" not in lines[1:]:
                    continue
                if not {"Software Engineering", "Infrastructure"}.intersection(lines[2:]):
                    continue
                used.add(job_id)
                await tool("navigate_page", type="url", url=url, timeout=15000)
                detail = await evaluate(_DETAIL)
                if (detail["open"] and detail["london"] and detail["title"] == lines[0]
                        and _exact_requisition(detail["url"]) == job_id and detail["description"]):
                    leads.append({"company": "Meta", "title": lines[0], "location": "London, UK", "apply_url": detail["url"],
                                  "description": detail["description"], "requisition_id": job_id, "source_name": "Meta Careers (Chrome DevTools)"})
                if len(used) >= maximum:
                    break
            return leads
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except TimeoutError:
            if process.returncode is None:
                process.kill()
            await process.wait()
