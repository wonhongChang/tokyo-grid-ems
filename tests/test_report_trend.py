"""Report trend projections are optional and must not change published evidence."""
from datetime import datetime
import hashlib
import json
import sys

import pytest

from scripts import hourly_delivery, pages_release, report_trend

NOW = datetime.fromisoformat("2026-12-23T14:00:00+09:00")
FP = "sha256:" + "a" * 64


def _report(day="2026-12-21"):
    stamp = "2026-12-22T07:30:00+09:00"
    sources = {key: dict(exists=True, date=day, path=f"{prefix}/{day}.json",
                         fingerprint=FP, generatedAt=None)
               for key, prefix in (("actual", "actual"), ("forecast", "forecast"),
                                   ("operationReport", "reports/daily"))}
    return dict(reportType="ai_daily_operation_report", language="en", date=day,
                timezone="Asia/Tokyo", availability="ok", generatedAt=stamp,
                dataQuality=dict(observedHours=24, fallbackActualHours=0, comparableHours=24),
                performance=dict(comparableHours=24, modelMaeMw=1598.8),
                inputSnapshot=dict(createdAt=stamp, fingerprint=FP, sources=sources),
                operationsBrief=dict(version="tokyo-grid-ops/v8", date=day, language="en",
                                     fingerprint=FP, actualStatus="finalized", sampleHours=24,
                                     comparisonBasis="retrospective_same_target"))


def _archive(root, obj):
    path = root / "reports/ai/daily/en" / (obj["date"] + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def test_report_trend_archived_legacy_and_v8_only(tmp_path):
    root, dist = tmp_path / "public", tmp_path / "dist"
    obj = _report()
    path = _archive(root, obj)
    before = path.read_bytes()
    legacy = _report("2026-11-25")
    del legacy["operationsBrief"]
    _archive(root, legacy)
    path.with_name("2026-12-20.json").write_bytes(before)
    path.with_name("2026-12-19.json").write_text("{")
    path.with_name("index.json").write_text("{}")
    daily = root / "reports/daily"
    daily.mkdir()
    (daily / "2026-12-18.json").write_text(json.dumps(_report("2026-12-18")))
    assert report_trend.project(root, root, now=NOW) == 0
    assert report_trend.project(root, dist, now=NOW) == 2
    assert not (root / "reports/trend.json").exists()
    assert path.read_bytes() == before
    trend = json.loads((dist / "reports/trend.json").read_bytes())
    assert trend == dict(version=1, days=[
        dict(date=r["date"], mae=1598.8, createdAt=r["inputSnapshot"]["createdAt"],
             generatedAt=r["generatedAt"], fingerprint=FP) for r in (legacy, obj)])


@pytest.mark.parametrize(("field", "bad"), [
    ("language", "ko"), ("timezone", "UTC"), ("dataQuality.observedHours", 23),
    ("dataQuality.fallbackActualHours", 1), ("performance.comparableHours", 23),
    ("performance.modelMaeMw", True), ("performance.modelMaeMw", float("nan")),
    ("performance.modelMaeMw", -1), ("operationsBrief.comparisonBasis", "same_lead"),
    ("operationsBrief.actualStatus", "provisional"), ("operationsBrief.sampleHours", 22),
    ("operationsBrief.fingerprint", "sha256:" + "b" * 64),
    ("inputSnapshot.sources.actual.path", "other.json"),
    ("inputSnapshot.sources.operationReport.generatedAt", "2026-12-22T07:31:00+09:00"),
    ("inputSnapshot.sources.forecast.fingerprint", None),
    ("inputSnapshot.createdAt", "2026-12-21T14:59:00+00:00"),
    ("generatedAt", "2026-12-22T07:29:00+09:00"), ("generatedAt", "2026-12-22T07:30:00"),
    ("generatedAt", "2026-12-23T06:00:00Z"),
])
def test_invalid_comparison_is_not_indexed(tmp_path, field, bad):
    obj = _report()
    parent = obj
    *keys, leaf = field.split(".")
    for key in keys:
        parent = parent[key]
    parent[leaf] = bad
    root, dist = tmp_path / "public", tmp_path / "dist"
    _archive(root, obj)
    assert report_trend.project(root, dist, now=NOW) == 0
    assert not dist.exists()


def test_trend_failure_does_not_change_release(tmp_path, monkeypatch, capsys):
    def fail(*args):
        raise RuntimeError("never log this")

    (tmp_path / "web/dist").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(sys.modules, "hourly_delivery", hourly_delivery)
    monkeypatch.setattr(hourly_delivery, "project", lambda *_: [])
    monkeypatch.setattr(report_trend, "project", fail)
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    monkeypatch.setenv("GITHUB_RUN_ID", "1")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.delenv("GAP14_DIGEST", raising=False)
    monkeypatch.setattr(sys, "argv", ["pages_release.py", "stamp", "b" * 40])
    pages_release.main()
    log = capsys.readouterr().out
    assert "Optional report trend unavailable" in log and "never log this" not in log
    assert json.loads((tmp_path / "web/dist/ops/pages_release.json").read_bytes()) == {
        "schema": 1, "data": "b" * 40, "code": "a" * 40}


def _audit_row(h):
    day = "2026-12-21"
    stamp = f"{day}T{h:02d}:00:00+09:00"
    return dict(schemaVersion=1, targetDate=day, generatedAt=stamp,
                inputCutoff=stamp, weatherResponseAt=stamp, sealedAt=stamp, errors={},
                policy="a"*64, versions={"official":"v1"}, observations={},
                calendar=dict(date=day, isWeekend=False, isPublicHoliday=False, weekday=0,
                              isBusinessDay=True, isNonBusinessDay=False, fallback=False,
                              defaultDayType="business", isOverride=False),
                curves={"official":[dict(ts=f"{day}T{x:02d}:00:00+09:00", forecastMw=40000+h)
                                    for x in range(24)]})


@pytest.mark.parametrize("variation", ["ok", "policy", "version", "sealed_late", "observed",
                                       "target", "digest", "fallback", "bad_hour"])
def test_only_same_policy_retained_pre_hour_calculations(tmp_path, variation):
    root, dist = tmp_path / "public", tmp_path / "dist"
    obj = _report()
    obj["performance"]["modelMaxErrorHour"] = 12 if variation != "bad_hour" else 24
    _archive(root, obj)
    folder = root / "ops/forecast-audit" / obj["date"]
    folder.mkdir(parents=True)
    rows = [_audit_row(h) for h in (1, 11, 12, 13)]
    last = rows[1]
    if variation == "policy":
        last["policy"] = "b"*64
    elif variation == "version":
        last["versions"]["official"] = "other"
    elif variation == "sealed_late":
        last["sealedAt"] = rows[2]["generatedAt"]
    elif variation == "observed":
        last["observations"]["12"] = 39800
    elif variation == "target":
        last["curves"]["official"][12]["ts"] = rows[3]["generatedAt"]
    elif variation == "fallback":
        last["calendar"]["fallback"] = True
    for r in rows:
        key = datetime.fromisoformat(r["generatedAt"]).strftime("%Y%m%d-%H%M%S-%f.json")
        digest = hashlib.sha256(json.dumps(r, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        (folder / key).write_text(json.dumps(dict(record=r, sha256="bad" if variation == "digest" else digest)))
    assert report_trend.project(root, dist, now=NOW) == 1
    day = json.loads((dist / "reports/trend.json").read_bytes())["days"][0]
    if variation in ("ok", "fallback"):
        assert day["revision"] == dict(hour=12, firstAt=rows[0]["generatedAt"],
                                       lastAt=last["generatedAt"], firstMw=40001, lastMw=40011)
    else:
        assert "revision" not in day
    if variation == "ok":
        assert day["business"] is True and day["holiday"] is False
    if variation == "fallback":
        assert "business" not in day and "holiday" not in day
