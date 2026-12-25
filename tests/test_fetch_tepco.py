from __future__ import annotations

import urllib.error
import io
import zipfile

import pytest

from python.etl import fetch_tepco


class _MockResponse:
    def __init__(self, payload: bytes):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self) -> bytes:
        return self.payload


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://example.test/tepco.zip",
        code,
        "error",
        hdrs=None,
        fp=None,
    )


def _zip_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("20260525_power_usage.csv", "DATE,TIME,POWER\n")
    return buffer.getvalue()


def test_open_with_retry_identifies_client(monkeypatch):
    requests = []

    def fake_urlopen(request, timeout):
        requests.append((request, timeout))
        return _MockResponse(b"zip")

    monkeypatch.setattr(fetch_tepco.urllib.request, "urlopen", fake_urlopen)

    with fetch_tepco._open_with_retry("https://example.test/tepco.zip") as response:
        assert response.read() == b"zip"

    request, timeout = requests[0]
    assert timeout == fetch_tepco._HTTP_TIMEOUT_SECONDS
    assert "TokyoGridEMS" in request.headers["User-agent"]


def test_open_with_retry_retries_transient_http(monkeypatch):
    calls = []
    responses = [
        _http_error(502),
        _MockResponse(b"zip"),
    ]

    def fake_urlopen(request, timeout):
        calls.append(request)
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(fetch_tepco.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(fetch_tepco.time, "sleep", lambda seconds: None)

    with fetch_tepco._open_with_retry("https://example.test/tepco.zip") as response:
        assert response.read() == b"zip"

    assert len(calls) == 2


@pytest.mark.parametrize(("status", "headers"), [
    (403, {}), (429, {}), (503, {"Retry-After": "60"}), (502, {"Retry-After": "invalid"}),
])
def test_archive_stops_on_denial_or_server_deferral(monkeypatch, tmp_path, status, headers):
    calls = []

    def deny(*args, **kwargs):
        calls.append(1)
        raise urllib.error.HTTPError("https://example.test/month.zip", status, "error", headers, None)

    monkeypatch.setattr(fetch_tepco.urllib.request, "urlopen", deny)
    monkeypatch.setattr(fetch_tepco.time, "sleep", lambda s: pytest.fail("unexpected retry"))
    with pytest.raises(urllib.error.HTTPError) as caught:
        fetch_tepco.fetch_month("202605", tmp_path)
    assert caught.value.code == status
    assert calls == [1]
    assert not list(tmp_path.glob("**/*.csv"))


@pytest.mark.parametrize("failure", [_http_error(503), TimeoutError(), urllib.error.URLError("down")])
def test_archive_transient_failure_has_one_budget(monkeypatch, tmp_path, failure):
    sleeps = []
    calls = []

    def fail(*args, **kwargs):
        calls.append(1)
        raise failure

    monkeypatch.setattr(fetch_tepco.urllib.request, "urlopen", fail)
    monkeypatch.setattr(fetch_tepco.time, "sleep", sleeps.append)
    with pytest.raises(type(failure)):
        fetch_tepco.fetch_month("202605", tmp_path)
    assert len(calls) == 3
    assert sleeps == [1, 2]


def test_fetch_month_still_skips_not_found(monkeypatch, tmp_path):
    def fake_open_with_retry(url):
        raise _http_error(404)

    monkeypatch.setattr(fetch_tepco, "_open_with_retry", fake_open_with_retry)

    assert fetch_tepco.fetch_month("202605", tmp_path) == (0, 0)


def test_fetch_month_can_overwrite_recent_csv(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch_tepco, "_download_zip_bytes", lambda url: _zip_bytes())
    target = tmp_path / "2026" / "202605_power_usage" / "20260525_power_usage.csv"
    target.parent.mkdir(parents=True)
    target.write_text("stale", encoding="utf-8")

    assert fetch_tepco.fetch_month(
        "202605",
        tmp_path,
        overwrite_recent_days=2,
        today=fetch_tepco.date(2026, 5, 26),
    ) == (0, 1)
    assert target.read_text(encoding="utf-8") == "DATE,TIME,POWER\n"
