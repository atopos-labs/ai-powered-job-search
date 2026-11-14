"""Bounded HTTP fetching for user-supplied job links and ATS APIs."""

from __future__ import annotations

import http.client
import ipaddress
import queue
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any
import httpx
from tenacity import Retrying, RetryError, retry_if_exception_type


MAX_RESPONSE_BYTES = 2_000_000
MAX_REDIRECTS = 5
ALLOWED_PORTS = {"http": 80, "https": 443}
_DNS_LOOKUP_SLOTS = threading.BoundedSemaphore(4)


def _remaining_timeout(deadline: float, configured_timeout: Any) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("overall request deadline exceeded")
    try:
        return min(remaining, float(configured_timeout))
    except (TypeError, ValueError):
        return remaining


class UnsafeJobURL(ValueError):
    """The requested job URL cannot be fetched safely."""


def _validate_url_syntax(url: str, *, previous_url: str | None = None) -> urllib.parse.SplitResult:
    try:
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise UnsafeJobURL("The job URL is malformed.") from exc

    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_PORTS or not host or parsed.username is not None or parsed.password is not None:
        raise UnsafeJobURL("Only public HTTP(S) job URLs without embedded credentials are supported.")
    if port is not None and port != ALLOWED_PORTS[scheme]:
        raise UnsafeJobURL("The job URL uses a nonstandard port.")

    normalized_host = host.rstrip(".").lower()
    if not normalized_host or normalized_host == "localhost" or normalized_host.endswith((".localhost", ".local", ".internal")):
        raise UnsafeJobURL("Local network and internal hostnames are not allowed.")
    try:
        address = ipaddress.ip_address(normalized_host)
    except ValueError:
        try:
            normalized_host.encode("idna")
        except UnicodeError as exc:
            raise UnsafeJobURL("The job URL hostname is invalid.") from exc
    else:
        if not address.is_global:
            raise UnsafeJobURL("Private and non-public IP addresses are not allowed.")

    if previous_url:
        previous = urllib.parse.urlsplit(previous_url)
        if previous.scheme.lower() == "https" and scheme != "https":
            raise UnsafeJobURL("An HTTPS job page cannot redirect to an insecure HTTP page.")
    return parsed


def _resolve_dns(host: str, port: int, deadline: float):
    remaining = _remaining_timeout(deadline, deadline - time.monotonic())
    if not _DNS_LOOKUP_SLOTS.acquire(blocking=False):
        raise TimeoutError("DNS lookup capacity is exhausted")
    result_queue: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)

    def lookup() -> None:
        try:
            result_queue.put_nowait((True, socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
        except Exception as exc:
            try:
                result_queue.put_nowait((False, exc))
            except queue.Full:
                pass
        finally:
            _DNS_LOOKUP_SLOTS.release()

    try:
        threading.Thread(target=lookup, name="job-url-dns", daemon=True).start()
    except Exception:
        _DNS_LOOKUP_SLOTS.release()
        raise
    try:
        succeeded, value = result_queue.get(timeout=remaining)
    except queue.Empty as exc:
        raise TimeoutError("DNS lookup exceeded the request deadline") from exc
    if not succeeded:
        raise UnsafeJobURL("The job URL hostname could not be resolved.") from value
    return value


def _public_addresses(host: str, port: int, deadline: float | None = None) -> list[str]:
    parsed_host = host.rstrip(".").lower()
    try:
        literal = ipaddress.ip_address(parsed_host)
    except ValueError:
        try:
            answers = _resolve_dns(
                parsed_host.encode("idna").decode("ascii"),
                port,
                deadline if deadline is not None else time.monotonic() + 10,
            )
        except TimeoutError:
            raise
        except (OSError, UnsafeJobURL) as exc:
            if isinstance(exc, UnsafeJobURL):
                raise
            raise UnsafeJobURL("The job URL hostname could not be resolved.") from exc
        addresses = list(dict.fromkeys(str(answer[4][0]).split("%", 1)[0] for answer in answers))
    else:
        addresses = [str(literal)]

    if not addresses:
        raise UnsafeJobURL("The job URL hostname did not resolve to a public address.")
    for candidate in addresses:
        try:
            parsed_address = ipaddress.ip_address(candidate)
        except ValueError as exc:
            raise UnsafeJobURL("The job URL resolved to an invalid network address.") from exc
        if not parsed_address.is_global:
            raise UnsafeJobURL("The job URL resolved to a private or non-public address.")
    return addresses


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, *, connect_address: str, deadline: float, **kwargs: Any) -> None:
        super().__init__(host, **kwargs)
        self._connect_address = connect_address
        self._deadline = deadline

    def connect(self) -> None:
        timeout = _remaining_timeout(self._deadline, self.timeout)
        self.sock = socket.create_connection((self._connect_address, self.port), timeout, self.source_address)
        if self._tunnel_host:
            self._tunnel()


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, *, connect_address: str, deadline: float, **kwargs: Any) -> None:
        super().__init__(host, **kwargs)
        self._connect_address = connect_address
        self._deadline = deadline

    def connect(self) -> None:
        timeout = _remaining_timeout(self._deadline, self.timeout)
        sock = socket.create_connection((self._connect_address, self.port), timeout, self.source_address)
        if self._tunnel_host:
            self.sock = sock
            self._tunnel()
            sock = self.sock
        sock.settimeout(_remaining_timeout(self._deadline, self.timeout))
        self.sock = self._context.wrap_socket(
            sock,
            server_hostname=self.host if self._context.check_hostname else None,
        )


class _SafeHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, deadline: float) -> None:
        super().__init__()
        self._deadline = deadline

    def http_open(self, request: urllib.request.Request):
        parsed = _validate_url_syntax(request.full_url)
        addresses = _public_addresses(parsed.hostname or "", parsed.port or ALLOWED_PORTS[parsed.scheme.lower()], self._deadline)
        address = addresses[0]
        def make_connection(host: str, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, **kwargs: Any):
            bounded_timeout = _remaining_timeout(self._deadline, timeout)
            return _PinnedHTTPConnection(
                host, connect_address=address, deadline=self._deadline,
                timeout=bounded_timeout, **kwargs,
            )
        return self.do_open(
            make_connection,
            request,
        )


class _SafeHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, deadline: float) -> None:
        super().__init__(context=ssl.create_default_context())
        self._deadline = deadline

    def https_open(self, request: urllib.request.Request):
        parsed = _validate_url_syntax(request.full_url)
        addresses = _public_addresses(parsed.hostname or "", parsed.port or ALLOWED_PORTS[parsed.scheme.lower()], self._deadline)
        address = addresses[0]
        def make_connection(host: str, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, **kwargs: Any):
            bounded_timeout = _remaining_timeout(self._deadline, timeout)
            return _PinnedHTTPSConnection(
                host, connect_address=address, deadline=self._deadline,
                timeout=bounded_timeout, **kwargs,
            )
        return self.do_open(
            make_connection,
            request,
            context=self._context,
        )


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS
    max_repeats = MAX_REDIRECTS

    def redirect_request(self, request, fp, code, message, headers, newurl):
        redirected = super().redirect_request(request, fp, code, message, headers, newurl)
        if redirected is not None:
            _validate_url_syntax(redirected.full_url, previous_url=request.full_url)
        return redirected


class _PinnedTransport(httpx.BaseTransport):
    """HTTPX transport retaining the audited DNS/TLS/redirect/byte bounds."""
    def __init__(self, deadline: float, max_bytes: int):
        self.deadline, self.max_bytes = deadline, max_bytes

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        remaining = _remaining_timeout(self.deadline, self.deadline - time.monotonic())
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _SafeHTTPHandler(self.deadline),
            _SafeHTTPSHandler(self.deadline), _SafeRedirectHandler(),
        )
        req = urllib.request.Request(str(request.url), headers={
            "User-Agent": request.headers["User-Agent"], "Accept": request.headers["Accept"],
        })
        with opener.open(req, timeout=remaining) as response:
            chunks = bytearray()
            read_chunk = getattr(response, "read1", response.read)
            while len(chunks) <= self.max_bytes:
                remaining = _remaining_timeout(self.deadline, remaining)
                raw_socket = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
                if raw_socket is not None:
                    raw_socket.settimeout(remaining)
                chunk = read_chunk(min(65536, self.max_bytes + 1 - len(chunks)))
                if not chunk:
                    break
                chunks.extend(chunk)
            return httpx.Response(200, content=bytes(chunks), extensions={
                "final_url": response.geturl(), "too_large": len(chunks) > self.max_bytes,
            })


class _RetryableFetch(Exception):
    pass


def fetch_public_url(
    url: str,
    *,
    accept: str,
    retries: int = 2,
    timeout_seconds: int = 20,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> tuple[bytes | None, str | None, str | None]:
    """Fetch public HTTP(S) content, pin DNS results, and cap time, redirects and bytes."""
    try:
        _validate_url_syntax(url)
    except UnsafeJobURL as exc:
        return None, None, f"UNSAFE_URL:{exc}"

    deadline = time.monotonic() + max(1, timeout_seconds)
    error: str | None = None
    retrying = Retrying(
        retry=retry_if_exception_type(_RetryableFetch),
        stop=lambda state: state.attempt_number >= max(0, retries) + 1 or time.monotonic() >= deadline,
        wait=lambda state: min(state.attempt_number, max(0, deadline - time.monotonic())),
        sleep=time.sleep,
    )
    try:
        for attempt in retrying:
            with attempt:
                if time.monotonic() >= deadline:
                    return None, None, error or "TIMEOUT"
                try:
                    with httpx.Client(transport=_PinnedTransport(deadline, max_bytes), trust_env=False) as client:
                        response = client.get(url, headers={"User-Agent": "ForeignJobSearch/2.0 (+local evidence-driven job research)", "Accept": accept})
                    if response.extensions["too_large"]:
                        return None, response.extensions["final_url"], "RESPONSE_TOO_LARGE"
                    return response.content, response.extensions["final_url"], None
                except urllib.error.HTTPError as exc:
                    if exc.code in {404, 410}:
                        return None, None, f"HTTP_{exc.code}"
                    error = f"HTTP_{exc.code}"
                except UnsafeJobURL as exc:
                    return None, None, f"UNSAFE_URL:{exc}"
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    reason = getattr(exc, "reason", exc)
                    if isinstance(reason, UnsafeJobURL):
                        return None, None, f"UNSAFE_URL:{reason}"
                    error = "TIMEOUT" if isinstance(reason, TimeoutError) else f"NETWORK_ERROR:{type(reason).__name__}"
                raise _RetryableFetch(error)
    except RetryError:
        pass
    return None, None, error or "NETWORK_ERROR"
