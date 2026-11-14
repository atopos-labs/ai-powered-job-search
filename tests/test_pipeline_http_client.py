"""Trusted-provider migration retains wire data and the callers' error interface."""
import gzip
import urllib.error
import urllib.request

import httpx
import pytest

from pipeline.scripts import http_client


def test_provider_post_keeps_headers_payload_and_raw_body(provider_http):
    compressed = gzip.compress(b'{"answers":{}}')
    def respond(request):
        assert request.method == 'POST'
        assert request.headers['Authorization'] == 'Bearer test-key'
        assert request.headers['Content-Type'] == 'application/json'
        assert 'Accept' not in request.headers
        assert request.content == b'{"question":"test"}'
        return httpx.Response(200, headers={'Content-Encoding': 'gzip'}, stream=httpx.ByteStream(compressed))
    request = urllib.request.Request('https://provider.example.test/questions', data=b'{"question":"test"}', headers={
        'Authorization': 'Bearer test-key', 'Content-Type': 'application/json',
    })
    provider_http.post(request.full_url).mock(side_effect=respond)
    with http_client.open_url(request, timeout=25) as response:
        assert response.read() == compressed
        assert response.geturl() == request.full_url
        assert response.getcode() == 200


def test_http_status_keeps_urllib_error_code_and_body(provider_http):
    provider_http.get('https://provider.example.test/role').mock(return_value=httpx.Response(410, stream=httpx.ByteStream(b'gone')))
    with pytest.raises(urllib.error.HTTPError) as failure:
        http_client.open_url('https://provider.example.test/role')
    assert failure.value.code == 410
    assert failure.value.read() == b'gone'


def test_provider_timeout_keeps_timeout_reason(provider_http):
    def timeout(request): raise httpx.ReadTimeout('timed out', request=request)
    provider_http.get('https://provider.example.test/role').mock(side_effect=timeout)
    with pytest.raises(urllib.error.URLError) as failure:
        http_client.open_url('https://provider.example.test/role')
    assert isinstance(failure.value.reason, TimeoutError)
