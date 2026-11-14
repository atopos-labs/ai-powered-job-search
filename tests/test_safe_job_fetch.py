"""Unit checks for URL restrictions and bounded responses without network access."""

import io
import ssl
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from urllib.request import Request

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "pipeline" / "scripts"
for import_path in (ROOT, SCRIPTS):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

import safe_job_fetch
import audit_job_urls
from pipeline.scripts import job_pipeline as package_job_pipeline
from pipeline.scripts import safe_job_fetch as package_safe_job_fetch


class _FakeResponse:
    def __init__(self, body: bytes, url: str) -> None:
        self._body = io.BytesIO(body)
        self._url = url
        self.fp = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self, size: int) -> bytes:
        return self._body.read(size)

    def geturl(self) -> str:
        return self._url


class _FakeOpener:
    def __init__(self, response=None, error=None) -> None:
        self.response = response
        self.error = error
        self.calls = 0

    def open(self, _request, timeout):
        self.calls += 1
        if self.error:
            raise self.error
        return self.response


class SafeJobFetchTests(unittest.TestCase):
    def test_retry_count_and_backoff_are_preserved(self):
        opener = _FakeOpener(error=HTTPError('https://jobs.example.com/role', 503, 'Unavailable', {}, None))
        with patch.object(safe_job_fetch.urllib.request, 'build_opener', return_value=opener), patch.object(safe_job_fetch.time, 'sleep') as sleep:
            self.assertEqual((None, None, 'HTTP_503'), safe_job_fetch.fetch_public_url('https://jobs.example.com/role', accept='text/html'))
        self.assertEqual(3, opener.calls)
        self.assertEqual([1, 2], [call.args[0] for call in sleep.call_args_list])

    def test_closed_status_is_not_retried(self):
        for status in (404, 410):
            opener = _FakeOpener(error=HTTPError('https://jobs.example.com/role', status, 'Gone', {}, None))
            with patch.object(safe_job_fetch.urllib.request, 'build_opener', return_value=opener), patch.object(safe_job_fetch.time, 'sleep') as sleep:
                self.assertEqual((None, None, f'HTTP_{status}'), safe_job_fetch.fetch_public_url('https://jobs.example.com/role', accept='text/html'))
            self.assertEqual(1, opener.calls)
            sleep.assert_not_called()

    def test_retry_wait_cannot_extend_the_overall_deadline(self):
        clock = [0.0]
        opener = _FakeOpener(error=HTTPError('https://jobs.example.com/role', 503, 'Unavailable', {}, None))
        def sleep(delay): clock[0] += delay
        with patch.object(safe_job_fetch.urllib.request, 'build_opener', return_value=opener), patch.object(safe_job_fetch.time, 'monotonic', side_effect=lambda: clock[0]), patch.object(safe_job_fetch.time, 'sleep', side_effect=sleep):
            result = safe_job_fetch.fetch_public_url('https://jobs.example.com/role', accept='text/html', timeout_seconds=1, retries=10)
        self.assertEqual((None, None, 'HTTP_503'), result)
        self.assertEqual(1, opener.calls)
        self.assertEqual(1, clock[0])

    def test_real_https_handler_preserves_tls_validation_and_pins_dns(self):
        # Exercise urllib's real opener/handler path; mocking the opener hid
        # the Python 3.14 removed-private-attribute failure in earlier tests.
        context = ssl.create_default_context()
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        raw_socket = MagicMock()
        tls_socket = MagicMock()
        tls_socket.makefile.return_value = io.BytesIO(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nOK")
        with patch.object(safe_job_fetch.ssl, "create_default_context", return_value=context), patch.object(
            safe_job_fetch, "_public_addresses", return_value=["93.184.216.34"]
        ), patch.object(safe_job_fetch.socket, "create_connection", return_value=raw_socket) as connect, patch.object(
            context, "wrap_socket", return_value=tls_socket
        ) as wrap:
            body, final_url, error = safe_job_fetch.fetch_public_url("https://jobs.example.com/role", accept="text/html", retries=0)
        self.assertEqual((body, final_url, error), (b"OK", "https://jobs.example.com/role", None))
        self.assertEqual(connect.call_args.args[0], ("93.184.216.34", 443))
        wrap.assert_called_once_with(raw_socket, server_hostname="jobs.example.com")

    def test_url_syntax_rejects_local_addresses_credentials_and_nonstandard_ports(self):
        for url in (
            "http://127.0.0.1/job",
            "http://[::1]/job",
            "http://localhost/job",
            "https://user:secret@jobs.example.com/role",
            "https://jobs.example.com:8443/role",
            "file:///etc/passwd",
        ):
            with self.subTest(url=url), self.assertRaises(safe_job_fetch.UnsafeJobURL):
                safe_job_fetch._validate_url_syntax(url)

    def test_https_redirect_to_http_and_private_ip_is_rejected(self):
        source = Request("https://jobs.example.com/role")
        redirect = safe_job_fetch._SafeRedirectHandler()
        for target in ("http://jobs.example.com/role", "http://10.0.0.4/admin"):
            with self.subTest(target=target), self.assertRaises(safe_job_fetch.UnsafeJobURL):
                redirect.redirect_request(source, None, 302, "Found", {}, target)

    @patch.object(safe_job_fetch.socket, "getaddrinfo")
    def test_dns_results_must_all_be_public(self, getaddrinfo):
        getaddrinfo.return_value = [
            (safe_job_fetch.socket.AF_INET, safe_job_fetch.socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ]
        self.assertEqual(["93.184.216.34"], safe_job_fetch._public_addresses("jobs.example.com", 443))

        getaddrinfo.return_value = [
            (safe_job_fetch.socket.AF_INET, safe_job_fetch.socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (safe_job_fetch.socket.AF_INET, safe_job_fetch.socket.SOCK_STREAM, 6, "", ("192.168.1.4", 443)),
        ]
        with self.assertRaises(safe_job_fetch.UnsafeJobURL):
            safe_job_fetch._public_addresses("jobs.example.com", 443)

    def test_oversized_response_is_stopped_at_configured_byte_limit(self):
        opener = _FakeOpener(_FakeResponse(b"x" * 25, "https://jobs.example.com/role"))
        with patch.object(safe_job_fetch.urllib.request, "build_opener", return_value=opener):
            body, final_url, error = safe_job_fetch.fetch_public_url(
                "https://jobs.example.com/role", accept="text/html", retries=0, max_bytes=24
            )
        self.assertIsNone(body)
        self.assertEqual("https://jobs.example.com/role", final_url)
        self.assertEqual("RESPONSE_TOO_LARGE", error)

    def test_literal_private_target_is_rejected_before_any_network_call(self):
        opener = _FakeOpener(_FakeResponse(b"never fetched", "http://127.0.0.1/"))
        with patch.object(safe_job_fetch.urllib.request, "build_opener", return_value=opener):
            body, final_url, error = safe_job_fetch.fetch_public_url(
                "http://127.0.0.1/", accept="text/html", retries=0
            )
        self.assertIsNone(body)
        self.assertIsNone(final_url)
        self.assertTrue(error.startswith("UNSAFE_URL:"))
        self.assertEqual(0, opener.calls)

    def test_timeout_does_not_get_reported_as_a_closed_job(self):
        opener = _FakeOpener(error=URLError(TimeoutError("timed out")))
        with patch.object(safe_job_fetch.urllib.request, "build_opener", return_value=opener):
            body, final_url, error = safe_job_fetch.fetch_public_url(
                "https://jobs.example.com/role", accept="text/html", retries=0
            )
        self.assertIsNone(body)
        self.assertIsNone(final_url)
        self.assertEqual("TIMEOUT", error)

    def test_ats_adapters_require_domain_boundary_matches(self):
        with patch.object(audit_job_urls, "greenhouse_details", return_value=("Role", "Desc", "URL", None)) as greenhouse:
            audit_job_urls.fetch_details({"exact_apply_url": "https://boards.greenhouse.io/acme/jobs/123"})
            greenhouse.assert_called_once()

        with patch.object(audit_job_urls, "greenhouse_details") as greenhouse, patch.object(
            audit_job_urls, "general_details", return_value=("Role", "Desc", "URL", None)
        ) as general:
            audit_job_urls.fetch_details({"exact_apply_url": "https://greenhouse.io.evil.example/acme/jobs/123"})
            greenhouse.assert_not_called()
            general.assert_called_once()

    def test_pipeline_fetch_wrapper_uses_safe_fetch_for_package_imports(self):
        with patch.object(package_safe_job_fetch, "fetch_public_url", return_value=(None, None, "UNSAFE_URL:test")) as fetch:
            result = package_job_pipeline.fetch_url("https://jobs.example.com/role")
        self.assertEqual((None, None, "UNSAFE_URL:test"), result)
        fetch.assert_called_once()

    def test_http_connection_uses_the_validated_ip_instead_of_resolving_again(self):
        socket_marker = object()
        connection = safe_job_fetch._PinnedHTTPConnection(
            "jobs.example.com:443", connect_address="93.184.216.34",
            deadline=safe_job_fetch.time.monotonic() + 2, timeout=1,
        )
        with patch.object(safe_job_fetch.socket, "create_connection", return_value=socket_marker) as connect:
            connection.connect()
        self.assertEqual(socket_marker, connection.sock)
        connect.assert_called_once_with(("93.184.216.34", 443), 1, None)

    def test_dns_that_returns_after_the_deadline_never_opens_a_socket(self):
        handler = safe_job_fetch._SafeHTTPHandler(safe_job_fetch.time.monotonic() - 1)
        request = Request("http://jobs.example.com/role")
        request.timeout = 5
        with patch.object(safe_job_fetch, "_public_addresses", return_value=["93.184.216.34"]), patch.object(
            safe_job_fetch.socket, "create_connection"
        ) as connect:
            with self.assertRaises(TimeoutError):
                handler.http_open(request)
        connect.assert_not_called()

    @patch.object(safe_job_fetch.socket, "getaddrinfo")
    def test_slow_dns_resolution_is_bounded_and_kept_out_of_socket_connect(self, getaddrinfo):
        release = threading.Event()

        def slow_lookup(*_args, **_kwargs):
            release.wait(1)
            return [(safe_job_fetch.socket.AF_INET, safe_job_fetch.socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

        getaddrinfo.side_effect = slow_lookup
        started = time.monotonic()
        try:
            with self.assertRaises(TimeoutError):
                safe_job_fetch._public_addresses("jobs.example.com", 443, started + 0.05)
            self.assertLess(time.monotonic() - started, 0.5)
        finally:
            release.set()


if __name__ == "__main__":
    unittest.main()
