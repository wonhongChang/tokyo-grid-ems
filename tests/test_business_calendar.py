"""Civil dates, isolated comparison scenarios and issue-time calendar evidence."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import json
import logging

import jpholiday
import pytest

from python.forecast import business_calendar as bc
from python.forecast import feature_builder as features
from scripts import calendar_export
from scripts import sync_business_calendar as windows


def annual(year, *entries):
    header = f"schema_version: 1\nyear: {year}\ntimezone: Asia/Tokyo\noverrides:"
    body = "".join(
        f'\n  - date: "{day}"\n    day_type: {kind}\n'
        "    name: 例外\n    reason: 比較\n    source: operator"
        for day, kind in entries
    )
    return (header + (body or " []") + "\n").encode("utf-8")


CLOSURES = annual(2026, ("2026-12-30", "shutdown"), ("2026-12-31", "shutdown"))
PARTIAL = annual(2027, ("2027-01-04", "partial_business"))


@pytest.mark.parametrize("iso,expected", [
    ("2026-12-29", "business"),
    ("2027-01-02", "weekend"),
    ("2027-01-03", "weekend"),
    ("2027-01-01", "holiday"),
    ("2025-05-06", "holiday"),  # substitute for May 4
    ("2024-02-29", "business"),
])
def test_defaults_without_annual_file(tmp_path, iso, expected):
    target = date.fromisoformat(iso)
    cal = bc.load(tmp_path / "absent")
    row = cal.day(target)
    assert not row["isOverride"] and row["application"] == "default"
    assert row["effectiveDayType"] == row["defaultDayType"] == expected
    assert row["comparisonIsBusinessDay"] == row["isBusinessDay"] == (expected == "business")
    assert row["isPublicHoliday"] == bool(row["publicHolidayName"]) == (expected == "holiday")
    assert row["weekday"] == target.weekday()
    assert row["isWeekend"] == (target.weekday() >= 5)
    assert cal.version == bc.parse({"2026.yaml": annual(2026)}).version


def test_special_business_keeps_public_holiday_and_partial_keeps_default():
    cal = bc.parse({"2027.yaml": annual(2027, ("2027-01-01", "special_business"),
                                      ("2027-01-02", "partial_business"),
                                      ("2027-01-04", "partial_business"))})
    override = cal.day(date(2027, 1, 1))
    assert override["publicHolidayName"] == "元日" and override["isPublicHoliday"]
    assert override["application"] == "evaluation_only" and override["isOverride"]
    assert override["comparisonIsBusinessDay"] and not override["isBusinessDay"]
    assert override["effectiveDayType"] == "special_business"
    assert not cal.day(date(2027, 1, 2))["comparisonIsBusinessDay"]
    assert cal.day(date(2027, 1, 4))["comparisonIsBusinessDay"]


def test_previous_day_return_across_year_and_scenario_isolation():
    closure, back = date(2026, 12, 30), date(2027, 1, 4)
    cal = bc.parse({"2026.yaml": CLOSURES, "2027.yaml": PARTIAL})
    assert features._consec_holiday_len(back) == 3
    assert features._last_biz_day(back) == date(2026, 12, 31)
    with pytest.raises(RuntimeError, match="interrupted"):
        with bc.scenario(cal):
            assert not bc.nonworking(closure - timedelta(days=1))
            assert bc.nonworking(closure) and not features._is_holiday(closure)
            assert features._consec_holiday_len(back) == 5
            assert features._last_biz_day(back) == date(2026, 12, 29)
            assert features._days_since_holiday_end(back) == 1
            assert features._days_since_holiday_end(back + timedelta(days=1)) == 2
            with bc.scenario(bc.parse({})):
                assert not bc.nonworking(closure)
            assert bc.nonworking(closure)
            with ThreadPoolExecutor(max_workers=1) as pool:
                assert not pool.submit(bc.nonworking, closure).result()
            raise RuntimeError("interrupted")
    assert not bc.nonworking(closure)
    assert features._consec_holiday_len(back) == 3


def test_all_original_predictor_flags_unchanged_outside_experiment():
    cal = bc.parse({"2026.yaml": CLOSURES, "2027.yaml": PARTIAL})
    d = date(2024, 1, 1)
    while d < date(2028, 1, 1):
        old = d.weekday() >= 5 or bool(jpholiday.is_holiday(d))
        assert bc.nonworking(d) == old
        if d not in cal.entries:
            assert cal.off(d) == old
        d += timedelta(days=1)


@pytest.mark.parametrize("bad", [
    annual(2026, ("2026-02-29", "shutdown")),
    annual(2026, ("2026-12-32", "shutdown")),
    annual(2026, ("2027-01-04", "partial_business")),
    annual(2026, ("2026-12-31", "shutdown"), ("2026-12-31", "special_business")),
    annual(2026, ("2026-12-31", "unknown")),
    CLOSURES.replace(b"source: operator", b"source: 1"),
    CLOSURES.replace(b"source: operator", b""),
    CLOSURES.replace(b"year: 2026", b"year: 2025"),
    CLOSURES.replace(b"schema_version: 1", b"schema_version: true"),
    CLOSURES.replace(b"timezone: Asia/Tokyo", b"timezone: UTC"),
    CLOSURES.replace(b"source: operator", b"source: operator\n    end_date: 2026-12-29"),
    CLOSURES.replace(b"source: operator", b"source: operator\n    source: operator"),
    CLOSURES.replace(b"source: operator", b"source: operator\n    display: {en: {name: test}}"),
    b"overrides: [",
])
def test_invalid_rejected_before_install(bad):
    with pytest.raises(ValueError, match="2026.yaml"):
        bc.parse({"2026.yaml": bad})


def test_invalid_runtime_fallback_preserves_official_holidays(tmp_path, monkeypatch, caplog):
    (tmp_path / "2026.yaml").write_bytes(b"[")
    monkeypatch.setenv("TGEMS_CALENDAR_DIR", str(tmp_path))
    bc.current.cache_clear()
    try:
        with caplog.at_level(logging.ERROR):
            cal = bc.current()
        assert cal.fallback and not cal.entries
        assert caplog.records
        assert cal.day(date(2027, 1, 1))["isPublicHoliday"]
        assert cal.day(date(2026, 12, 30))["isBusinessDay"]
        assert calendar_export.export(cal, datetime.fromisoformat("2026-12-22T00:01:00+09:00"))["fallback"]
    finally:
        bc.current.cache_clear()


def test_github_bytes_and_windows_overlay_same_calendar(tmp_path, monkeypatch):
    # Exercise the real Windows overlay reader with local blobs instead of a network fetch.
    files = {p.name: p.read_bytes().replace(b"\r\n", b"\n") for p in bc.DIRECTORY.iterdir()}
    files.setdefault("2027.yaml", PARTIAL)
    objects = {f"{i:040x}": (name, raw) for i, (name, raw) in enumerate(files.items(), 1)}
    ref = "a" * 40

    def local_git(*args):
        if args == ("ls-tree", "-r", ref, "--", "config/calendars"):
            return "".join(f"100644 blob {oid}\tconfig/calendars/{name}\n"
                           for oid, (name, _) in objects.items()).encode()
        assert args[:2] == ("cat-file", "blob")
        return objects[args[2]][1]

    monkeypatch.setattr(windows, "git", local_git)
    hosted = bc.parse(files)
    checkout = bc.parse({n: raw.replace(b"\n", b"\r\n") for n, raw in reversed(list(files.items()))})
    path = windows.sync(tmp_path, ref)
    assert windows.sync(tmp_path, ref) == path
    assert path.name == hosted.version == checkout.version
    point = datetime.fromisoformat("2026-12-22T00:01:00+09:00")
    api = calendar_export.export(hosted, point)
    assert api == calendar_export.export(bc.load(path), point)
    assert api["timezone"] == "Asia/Tokyo" and api["schemaVersion"] == 1
    assert api["generatedAt"] == point.isoformat() and not api["fallback"]
    assert api["library"] == bc.LIB == "1.0.3"
    assert api["version"] == hosted.version
    dates = [date.fromisoformat(row["date"]) for row in api["days"]]
    assert dates[0] <= date(2025, 1, 1) and dates[-1] >= date(2027, 12, 31)
    assert all(next_day - d == timedelta(days=1) for d, next_day in zip(dates, dates[1:]))
    (path / "2060.yaml").write_bytes(annual(2060, ("2060-02-29", "special_business")))
    with pytest.raises(ValueError, match="cache mismatch"):
        windows.sync(tmp_path, ref)


def test_issued_snapshot_and_replay_survive_later_calendar_edit(tmp_path, monkeypatch):
    from python.etl.run_batch import _write_forecast_snapshot
    from python.eval.operational_replay import _is_non_business_day
    from python.forecast.baseline import HourlyForecast

    folder = tmp_path / "calendars"
    folder.mkdir()
    target = date(2026, 12, 30)
    config = {"forecast_snapshots": {"enabled": True}}
    forecasts = [HourlyForecast(ts="2026-12-30T09:00:00+09:00", forecast_mw=30000,
                                p95_lower_mw=28000, p95_upper_mw=32000,
                                p99_lower_mw=27000, p99_upper_mw=33000)]
    monkeypatch.setenv("TGEMS_CALENDAR_DIR", str(folder))
    monkeypatch.delenv("TGEMS_H1_REGULAR", raising=False)

    def issue(at):
        return _write_forecast_snapshot(tmp_path / "out", target, forecasts, config,
                                        "lgbm_quantile_q50", at, "intraday", True)

    bc.current.cache_clear()
    try:
        original = bc.current()
        first = issue("2026-12-30T06:20:00+09:00")
        saved = first.read_bytes()
        (folder / "2026.yaml").write_bytes(CLOSURES)
        assert bc.current() is original  # single run cannot change calendars in flight
        bc.current.cache_clear()
        assert bc.current().version != original.version
        second = issue("2026-12-30T07:20:00+09:00")
        assert first.read_bytes() == saved
        before, after = json.loads(saved), json.loads(second.read_bytes())
        assert before["businessCalendar"] == original.receipt(target)
        assert after["businessCalendar"] == bc.current().receipt(target)
        assert before["series"] == after["series"]
        assert not _is_non_business_day(target)
        assert after["businessCalendar"]["isBusinessDay"]
        assert not after["businessCalendar"]["comparisonIsBusinessDay"]
        with bc.scenario(bc.current()):
            assert _is_non_business_day(target)
        assert not _is_non_business_day(target)
    finally:
        bc.current.cache_clear()
