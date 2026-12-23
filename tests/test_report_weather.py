from datetime import datetime, timedelta
import hashlib
import json
import shutil
import sys

import pytest

from scripts import hourly_delivery, pages_release, public_artifact_security, report_weather
from scripts.report_weather import JST, project

DAY = "2026-12-23"
NOW = datetime(2026, 12, 24, 14, tzinfo=JST)


def _issue(day=DAY, hour=13):
    stamp = datetime.fromisoformat(day).replace(tzinfo=JST, hour=hour, minute=20)
    rows = [dict(ts=stamp.replace(hour=h, minute=0).isoformat(), forecastMw=h + 35000,
                 p95UpperMw=h + 38000) for h in range(24)]
    return dict(
        schemaVersion=1, targetDate=day, generatedAt=stamp.isoformat(), errors={},
        sealedAt=(stamp + timedelta(seconds=5)).isoformat(),
        inputCutoff=(stamp - timedelta(seconds=3)).isoformat(),
        weatherResponseAt=(stamp - timedelta(seconds=4)).isoformat(),
        observations={str(h): 34567 for h in range(hour)},
        policy="fingerprint", curves=dict(official=rows, privateControl=["not-for-export"]),
        tempCFromPrevious01=[-1] * 23 + [h / 2 for h in range(24)],
        weatherHourlySources=["AMEDAS_ACTUAL" if h <= hour else
                              "JMA_FORECAST+OPEN_METEO_JMA+CONTINUITY_CORRECTED" for h in range(24)],
        amedasSun1h=dict(station="44132", unit="h", observations=[]),
    )


def _save(root, record, public=True):
    day = record["targetDate"]
    t = datetime.fromisoformat(record["generatedAt"]).astimezone(JST)
    path = root / "ops" / "forecast-audit" / day / t.strftime("%Y%m%d-%H%M%S-%f.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(json.dumps(record, separators=(",", ":"), sort_keys=True).encode()).hexdigest()
    path.write_text(json.dumps(dict(record=record, sha256=digest)))
    if public:
        (root / "forecast").mkdir(exist_ok=True)
        (root / "forecast" / f"{day}.json").write_text(json.dumps(dict(
            date=day, timezone="Asia/Tokyo", availability="ok", series=record["curves"]["official"],
            servingPolicyFingerprint="fingerprint", d0Refit=dict(issuedAt=t.isoformat()))))
    return path


def _rows(dist, day=DAY):
    data = json.loads((dist / "reports" / "weather" / f"{day}.json").read_bytes())
    assert data == {"schema": 1, "date": day, "hours": data["hours"]}
    assert [r["hour"] for r in data["hours"]] == list(range(24))
    assert all(set(r) == {"hour", "forecastC", "observedC", "sunMinutes", "issuedAt", "forecastMw"}
               for r in data["hours"])
    return data["hours"]


def test_match_unfrozen_generation_not_later_carry_or_latest_temperature(tmp_path):
    root, dist = tmp_path / "public", tmp_path / "dist"
    first = _issue(hour=12)
    first["tempCFromPrevious01"][23 + 13] = 8.62
    _save(root, first)
    _save(root, _issue(hour=14))
    before = {p: p.read_bytes() for p in root.rglob("*.json")}
    assert project(root, dist, now=NOW) == 1
    rows = _rows(dist)
    assert rows[13] == dict(hour=13, observedC=6.5, forecastC=8.62, issuedAt=first["generatedAt"],
                            forecastMw=35013, sunMinutes=None)
    assert rows[14]["forecastC"] is None  # non-frozen but its latest input was observed
    assert rows[14]["observedC"] == 7
    assert rows[0]["forecastC"] is None  # never saw its origin
    assert rows[0]["observedC"] == 0
    assert rows[16]["observedC"] is None
    assert before == {p: p.read_bytes() for p in root.rglob("*.json")}
    assert len(list(dist.rglob("*.json"))) == 1


@pytest.mark.parametrize("fault", ["point", "interval", "generation", "policy", "missing", "corrupt"])
def test_no_guessing_origin_but_keep_valid_observations(tmp_path, fault):
    root, dist = tmp_path / "public", tmp_path / "dist"
    first = _issue(hour=12)
    path = _save(root, first, public=False)
    final = _issue(hour=14)
    if fault == "point":
        final["curves"]["official"][13]["forecastMw"] += 1
    if fault == "interval":
        final["curves"]["official"][13]["p95UpperMw"] += 1
    if fault == "corrupt":
        path.write_bytes(path.read_bytes().replace(b"35013", b"35099"))
    _save(root, final, public=fault != "missing")
    if fault in {"generation", "policy"}:
        path = root / "forecast" / f"{DAY}.json"
        path.write_bytes(path.read_bytes().replace(b"14:20", b"14:21") if fault == "generation"
                         else path.read_bytes().replace(b"fingerprint", b"other"))
    assert project(root, dist, now=NOW) == 1
    assert _rows(dist)[13] == dict(hour=13, observedC=6.5, forecastC=None, sunMinutes=None,
                                  issuedAt=None, forecastMw=None)


def _sun(end, value, quality=0, received="2026-12-23T13:01:00+09:00"):
    return dict(endAt=end, value=value, quality=quality, receivedAt=received)


def test_sun_end_to_start_midnight_utc_jst_valid_zero_and_missing(tmp_path):
    root, dist = tmp_path / "public", tmp_path / "dist"
    _save(root, _issue("2026-12-22"))
    record = _issue()
    record["amedasSun1h"]["observations"] = [
        _sun("2026-12-22T15:00:00+00:00", 0),
        _sun("2026-12-23T04:00:00+00:00", 1),
        _sun("2026-12-23T12:00:00+09:00", 0.4),
        _sun("2026-12-23T11:00:00+09:00", 0.7, quality=1),
        _sun("2026-12-23T10:00:00+09:00", True),
        _sun("2026-12-23T09:00:00+09:00", 1.1),
        _sun("2026-12-23T08:00:00+09:00", 1, received="2026-12-23T07:59:59+09:00"),
        _sun("2026-12-23T07:00:00+09:00", 1, received="2026-12-23T13:20:00+09:00"),
        _sun("2026-12-23T06:00:00", 0.6),
        _sun("2026-12-23T05:01:00+09:00", 0.4),
        _sun("2026-12-23T14:00:00+09:00", 0),
        None,
    ]
    _save(root, record)
    assert project(root, dist, now=NOW) == 2
    assert [r["sunMinutes"] for r in _rows(dist, "2026-12-22")] == [None] * 23 + [0]
    assert [r["sunMinutes"] for r in _rows(dist)] == [None] * 11 + [24, 60] + [None] * 11


def test_exclude_invalid_sources_in_progress_and_unseen_future(tmp_path):
    root, dist = tmp_path / "public", tmp_path / "dist"
    record = _issue(hour=13)
    record["weatherHourlySources"][14] = "AMEDAS_ACTUAL"
    record["weatherHourlySources"][10] = "OTHER"
    record["amedasSun1h"].update(station="other", observations=[_sun("2026-12-23T13:00:00+09:00", 1)])
    _save(root, record)
    assert project(root, dist, now=datetime(2026, 12, 23, 13, 40, tzinfo=JST)) == 1
    rows = _rows(dist)
    assert rows[10]["observedC"] is None and rows[14]["observedC"] is None
    assert all(r["sunMinutes"] is None and r["forecastC"] is None for r in rows)


def test_empty_d1_bad_or_future_receipts_publish_no_empty_chart(tmp_path):
    root, dist = tmp_path / "public", tmp_path / "dist"
    assert project(root, dist, now=NOW) == 0
    d1 = _issue()
    d1["generatedAt"] = "2026-12-22T13:00:00+09:00"
    _save(root, d1)
    future = _issue()
    future["weatherResponseAt"] = "2026-12-23T13:22:00+09:00"
    _save(root, future)
    path = _save(root, _issue(hour=14))
    path.write_text("{")
    assert project(root, dist, now=NOW) == 0
    assert not dist.exists()


@pytest.mark.parametrize("mode", ["on", "off", "failure"])
def test_pages_stamp_and_final_ledger_scrub(tmp_path, monkeypatch, capsys, mode):
    root, dist = tmp_path / "web/public", tmp_path / "web/dist"
    _save(root, _issue())
    for folder in ("d0-shadow", "d0-innovation-shadow"):
        path = root / "ops" / folder / DAY / "receipt.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"v":1,"sealed":"not-for-export"}')
    shutil.copytree(root, dist)
    (dist / "index.html").write_text("<h1>Reports</h1>")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(sys.modules, "hourly_delivery", hourly_delivery)
    monkeypatch.setattr(hourly_delivery, "project", lambda *_: [{"id": "unchanged"}])
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    monkeypatch.setenv("GITHUB_RUN_ID", "1")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.delenv("GAP14_DIGEST", raising=False)
    monkeypatch.setenv("TGEMS_REPORT_WEATHER", "0" if mode == "off" else "")
    monkeypatch.setattr(sys, "argv", ["pages_release.py", "stamp", "b" * 40])

    def render(root, dist):
        if mode == "failure":
            raise RuntimeError("not-for-export")
        return project(root, dist, now=NOW)

    monkeypatch.setattr(report_weather, "project", render)
    pages_release.main()
    public_artifact_security.prepare(dist, pages=True)
    log = capsys.readouterr().out
    assert ("Optional report weather unavailable" in log) == (mode == "failure")
    assert "not-for-export" not in log
    assert [p.name for p in (dist / "ops").iterdir()] == ["pages_release.json"]
    assert json.loads((dist / "ops/pages_release.json").read_bytes()) == {
        "schema": 1, "data": "b" * 40, "code": "a" * 40, "hourlyProofs": [{"id": "unchanged"}]}
    assert (dist / "reports/weather").exists() == (mode == "on")
    if mode == "on":
        assert _rows(dist)[14]["forecastC"] == 7
    assert all("not-for-export" not in p.read_text() for p in dist.rglob("*.json"))
    assert len(list((root / "ops").rglob("*.json"))) == 3
