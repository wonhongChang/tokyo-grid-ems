"""No network and no dependency on a wall clock or a user's public tree."""
from datetime import datetime
import io
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

from python.etl import fetch_today as today
from scripts import hosted_preview


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 25, 22, 25, tzinfo=today.JST)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(today, "datetime", Clock)
    get = Mock()
    monkeypatch.setattr(today.urllib.request, "urlopen", get)
    return get


def csv():
    return ("DATE,TIME,actual,forecast,usage,supply\n" + "".join(
        f"2026/12/25,{h}:00,{3200 if h < 22 else 0},3300,80,4000\n" for h in range(24)
    ) + "\nDATE,TIME,actual,solar\n2026/12/25,22:00,3180,0\n").encode("shift-jis")


def response(raw, status=200):
    r = io.BytesIO(raw)
    r.status = status
    return r


@pytest.mark.parametrize("error,hint", [
    (HTTPError("https://example.test/", 403, "canary", {}, None), "HTTP 403"),
    (HTTPError("https://example.test/", 429, "canary", {"Retry-After":"45"}, None), "retry_after=45s"),
    (HTTPError("https://example.test/", 503, "canary", {
        "Retry-After":"Fri, 25 Dec 2026 13:28:00 GMT"}, None), "retry_after=2026-12-25T13:28"),
    (HTTPError("https://example.test/", 500, "canary", {"Retry-After":"canary"}, None), "retry_after=invalid"),
    (TimeoutError("canary"), "transport=TimeoutError"),
    (URLError("canary"), "transport=URLError"),
])
def test_no_retry_or_stale_receipt_on_failure(offline, error, hint, capsys, monkeypatch):
    offline.side_effect = error
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(SystemExit) as exc:
        today.fetch_csv()
    assert exc.value.code == 1
    offline.assert_called_once()
    warning = capsys.readouterr().err
    assert hint in warning and "::warning::" in warning
    assert "fresh_receipt=false" in warning and "canary" not in warning


@pytest.mark.parametrize("raw,status", [
    (b"<html>access denied</html>", 200),
    (b"\x81", 200), (b"", 200), (csv(), 206),
    (csv().replace(b"2026/12/25", b"2026/12/24"), 200),
    (csv().replace(b"23:00", b"22:00"), 200),
    (csv().replace(b"3200", b"nan"), 200),
    (csv()[:300], 200), (csv() + b"0"*today._MAX_BYTES, 200),
], ids=["html", "encoding", "empty", "partial", "stale", "duplicate", "nan", "short", "huge"])
def test_bad_mirror_never_overwrites_actuals(offline, raw, status, tmp_path, monkeypatch):
    path = tmp_path / "actual/2026-12-25.json"
    path.parent.mkdir()
    path.write_bytes(b"prior")
    offline.return_value = response(raw, status)
    monkeypatch.setattr("sys.argv", ["fetch_today.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit):
        today.main()
    assert path.read_bytes() == b"prior"
    assert list(path.parent.iterdir()) == [path]
    offline.assert_called_once()


def test_preview_propagates_refusal_before_computation(offline, tmp_path, monkeypatch):
    monkeypatch.setattr(hosted_preview, "now", Clock.now)
    monkeypatch.setattr(hosted_preview.sd, "git", lambda *args: "1"*40)
    monkeypatch.setattr(hosted_preview, "site_view", lambda d: {})
    monkeypatch.setattr(hosted_preview.sd, "compute", lambda *a, **k: pytest.fail("no receipt"))
    for name in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"):
        monkeypatch.setenv(name, "1")
    offline.side_effect = HTTPError("https://example.test/", 403, "denied", {}, None)
    out = tmp_path / "preview"
    with pytest.raises(SystemExit) as exc:
        hosted_preview.run(tmp_path / "data", out)
    assert exc.value.code == 1 and not list(out.iterdir())
    offline.assert_called_once()


def test_next_scheduled_attempt_uses_unchanged_data_once(offline):
    raw = csv()
    offline.side_effect = [TimeoutError(), response(raw)]
    with pytest.raises(SystemExit):
        today.fetch_csv()
    assert offline.call_count == 1
    result = today.fetch_csv()
    assert result.encode("shift-jis") == raw and offline.call_count == 2
    req = offline.call_args.args[0]
    assert req.full_url == today._JUYO_URL and req.get_method() == "GET"
    assert req.headers["User-agent"].startswith("TokyoGridEMS")
    assert not {"Cookie", "Authorization"} & set(req.headers)
    assert today.parse_hourly(result) == today.parse_hourly(raw.decode("shift-jis"))


def test_status_only_keeps_prior_file_and_warns_on_denial(offline, monkeypatch, tmp_path, capsys):
    from python.etl import run_batch as rb
    from python.etl import fetch_weather

    monkeypatch.setattr(rb, "datetime", Clock)
    offline.side_effect = HTTPError("https://example.test/", 403, "denied", {}, None)
    day, rows = today.parse_hourly(csv().decode("shift-jis"))
    rows[-1].update(actualSource=today.TEPCO_FORECAST_FALLBACK_SOURCE, actualMw=33000)
    today.write_actual_json(day, rows, tmp_path)
    path = tmp_path / "actual" / f"{day}.json"
    before = path.read_bytes()
    monkeypatch.setattr(rb, "load_state", lambda _: {})
    monkeypatch.setattr(rb, "load_hourly_cache", lambda _: None)

    class NextStage(Exception):
        pass

    def stop_at_weather(*args):
        raise NextStage()

    monkeypatch.setattr(fetch_weather, "enrich_cache_with_weather", stop_at_weather)
    with pytest.raises(NextStage):
        rb._run_status_only(tmp_path, {})
    assert path.read_bytes() == before
    assert "last_observed_hour_start=2026-12-25T21:00+09:00" in capsys.readouterr().err
    offline.assert_called_once()
