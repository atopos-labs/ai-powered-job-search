"""Shared HTTPX transport for trusted provider URLs (not user supplied links)."""
from __future__ import annotations
import io
import socket
import ssl
import sys
import urllib.error
import urllib.request

import httpx


def open_url(request: urllib.request.Request | str, timeout: float = 20):
    """Retain the provider callers' response/error interface during migration."""
    req = request if isinstance(request, urllib.request.Request) else urllib.request.Request(request)
    try:
        with httpx.Client(timeout=timeout, verify=ssl.create_default_context(), follow_redirects=True, max_redirects=10, headers={
            "User-Agent": f"Python-urllib/{sys.version_info.major}.{sys.version_info.minor}",
            "Accept-Encoding": "identity", "Connection": "close",
        }) as client:
            client.headers.pop("Accept", None)
            with client.stream(req.get_method(), req.full_url, headers=dict(req.header_items()), content=req.data) as response:
                # urllib callers consumed wire bytes, including encoded bodies.
                body = b"".join(response.iter_raw())
        if response.status_code >= 400:
            raise urllib.error.HTTPError(str(response.url), response.status_code, response.reason_phrase, response.headers, io.BytesIO(body))
        return ProviderResponse(response, body)
    except httpx.TimeoutException as exc:
        raise urllib.error.URLError(TimeoutError(str(exc))) from exc
    except httpx.HTTPError as exc:
        cause = exc
        while cause.__cause__ is not None:
            cause = cause.__cause__
        reason = cause if isinstance(cause, OSError) else socket.error(str(exc))
        raise urllib.error.URLError(reason) from exc


class ProviderResponse(io.BytesIO):
    def __init__(self, response: httpx.Response, body: bytes):
        super().__init__(body)
        self.status = self.code = response.status_code
        self.headers = response.headers
        self.url = str(response.url)

    def geturl(self):
        return self.url

    def getcode(self):
        return self.status
