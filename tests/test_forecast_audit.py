"""Synthetic data-branch history only. No weather, model loading or live writes."""
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import subprocess

import pytest

from scripts import forecast_audit as ev


def git(root, *args, at=None):
    env = os.environ.copy()
    if at:
        env.update(GIT_AUTHOR_DATE=at.isoformat(), GIT_COMMITTER_DATE=at.isoformat())
    return subprocess.check_output(["git", "-C", str(root), "-c", "user.name=fixture",
                                    "-c", "user.email=audit@example.invalid", "-c", "commit.gpgsign=false",
                                    "-c", "core.autocrlf=false", *args], env=env, text=True).strip()


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(json.dumps(data).encode())


def issue(root, day, t, stamp, *, failed=False, mismatch=False):
    def curve(mw):
        return [dict(ts=f"{day}T{h:02}:00:00+09:00", forecastMw=mw, p95LowerMw=mw-500,
                     p95UpperMw=mw+500, p99LowerMw=mw-800, p99UpperMw=mw+800) for h in range(24)]

    path = root / "forecast_snapshots" / str(day) / t.strftime("%Y-%m-%dT%H-%M-%S-09-00.json")
    snap = {"generatedAt":t.isoformat(), "targetDate":str(day), "series":curve(32100)}
    save(path, snap)
    curves = {"auto":snap["series"], "official":snap["series"], "NYA":curve(31600), "NYB":curve(31850)}
    if not failed:
        curves["exception"] = curve(32000)
    if t.date() == day:
        curves.update(J10W=curve(32200), TW=snap["series"])
    record = dict(schemaVersion=1, targetDate=str(day), calendar={"version":"a"*64}, generatedAt=t.isoformat(),
                  inputCutoff=t.isoformat(), sealedAt=(t+timedelta(seconds=1)).isoformat(),
                  snapshot=ev.shadow.digest(snap), snapshotBlob="0"*40 if mismatch else git(root,"hash-object",str(path)),
                  curves=curves, versions={k:"id-"+k for k in curves}, errors={"exception":"test"} if failed else {},
                  longServed=False, longInterval="ok")
    audit = root / ev.audit.ROOT / str(day) / t.strftime("%Y%m%d-%H%M%S-%f.json")
    save(audit, dict(record=record, sha256=ev.shadow.digest(record)))
    git(root, "add", ".")
    git(root, "commit", "-qm", "synthetic", at=stamp)
    return path, audit


def test_attested_issues_and_confirmed_scores(tmp_path):
    day = date(2026, 12, 30)
    zero = datetime(2026, 12, 30, tzinfo=ev.JST)
    git(tmp_path, "init", "-q")
    save(tmp_path/".etl_state.json", {"okDates":[]})
    old, a = issue(tmp_path, day, zero-timedelta(hours=7), zero-timedelta(hours=6))
    wait = ev.report(tmp_path, day-ev.DAY)
    assert not wait["scores"] and wait["counts"]["D-1"] == 1
    old.unlink()  # Normal pruning must not invalidate the original commit.
    issue(tmp_path, day, zero+timedelta(hours=7, minutes=29), zero+timedelta(hours=8))
    issue(tmp_path, day, zero+timedelta(hours=9, minutes=30), zero+timedelta(hours=9, minutes=35), failed=True)
    issue(tmp_path, day, zero+timedelta(hours=10), zero+timedelta(hours=10, minutes=1), mismatch=True)
    assert not ev.report(tmp_path, day)["scores"]
    save(tmp_path/".etl_state.json", {"okDates":[str(day)]})
    save(tmp_path/"actual"/f"{day}.json", dict(date=str(day), availability="ok", series=[
        dict(ts=f"{day}T{h:02}:00:00+09:00", actualMw=32000, actualSource="observed") for h in range(24)]))
    with pytest.raises(ValueError, match="dirty"):
        ev.report(tmp_path, day)
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "synthetic actual", at=zero+ev.DAY)
    result = ev.report(tmp_path, day+ev.DAY)
    json.dumps(result, allow_nan=False)
    assert len(result["origins"]) == 3 and len(result["missingReceipts"]) == 1
    assert result["counts"]["lateTargets"] == 1 and result["counts"]["invalidReceipt"] == 1
    assert result["counts"]["missing:exception"] == 1 and result["counts"]["shadow:J10W"] == 2
    scores = {(x["horizon"], x["candidate"]):x for x in result["scores"]}
    d = scores["D-1","exception"]
    assert d["daily"][str(day)]["fullDayPeaks"][0]["auto"] == {"hour":0, "mw":32100}
    assert d["phases"]["shutdown"]["first"]["candidateMinusBaseMae"] == -100
    assert d["all"]["auto"]["coverage95"] == 1
    assert scores["D0","exception"]["all"]["rows"] == 15
    assert scores["D0","exception"]["all"]["auto"]["morning"]["rows"] == 3
    assert scores["D0","NYA"]["all"]["NYA"]["underBias"] == -400
    assert scores["D0","J10W"]["signal"] == "insufficient"
    assert scores["D0","J10W"]["closest"]["rows"] == 15
    assert scores["D0","J10W"]["all"]["J10W"]["revisions"] == 14
    save(a, {"old":"modified"})
    git(tmp_path, "commit", "-qam", "non-append")
    with pytest.raises(ValueError, match="append-only"):
        ev.evidence(tmp_path)


def test_jan03_prestart_has_its_own_denominator(tmp_path):
    day = date(2027, 1, 3)
    zero = datetime(2027, 1, 3, tzinfo=ev.JST)
    git(tmp_path, "init", "-q")
    save(tmp_path / ".etl_state.json", {"okDates":[]})
    for hour, delay in ((3, 2), (5, 2), (6, 40), (8, 2)):
        t = zero.replace(hour=hour, minute=20)
        issue(tmp_path, day, t, t + timedelta(minutes=delay))
    r = ev.report(tmp_path, day)
    assert not r["newYearEarlyTrial"] and not r["newYearTrial"]
    rows = r["newYearMorning"][str(day)]
    assert [row["hour"] for row in rows] == list(range(5, 10))
    assert all("actualMw" not in row for row in rows)
    # 06:20 entered Git at 07:00, too late for 07:00 but valid for 08:00.
    assert [row["issuedAt"][11:16] for row in rows] == ["03:20", "05:20", "05:20", "06:20", "08:20"]
    assert rows[0]["lastReceipt"] == rows[-1]["receipt"] and "lastLedgerMw" not in rows[-1]
    save(tmp_path/".etl_state.json", {"okDates":[str(day)]})
    save(tmp_path/"actual"/f"{day}.json", dict(date=str(day), availability="ok", series=[
        dict(ts=f"{day}T{h:02}:00:00+09:00", actualMw=32300, actualSource="observed") for h in range(24)]))
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "synthetic actual", at=zero+ev.DAY)
    r = ev.report(tmp_path, day+ev.DAY)
    early = r["newYearEarlyTrial"][str(day)]
    assert early["all"]["rows"] == 4 and early["closest"]["rows"] == 2
    assert r["newYearTrial"][str(day)]["all"]["rows"] == 15
    assert r["newYearMorning"][str(day)][2]["preStartErrorMw"] == -200


def test_deployment_boundary_does_not_mask_real_losses(tmp_path):
    git(tmp_path, "init", "-q")
    save(tmp_path / ".etl_state.json", {"okDates":[]})
    folder = tmp_path / "forecast_snapshots" / str(ev.FIRST)
    for issue_time in ("00-15-10", "01-25-24", "01-46-06", "03-20-00"):
        save(folder / f"{ev.FIRST}T{issue_time}-09-00.json", {"stamp":issue_time})
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "deployment boundary")
    result = ev.report(tmp_path, ev.FIRST)
    assert len(result["beforeCapture"]) == 2
    assert sorted(Path(r["path"]).name[11:19] for r in result["missingReceipts"]) == ["01-46-06","03-20-00"]


def test_paired_warning_and_coverage():
    rows = []
    for day in range(22, 29):
        for h in [0, 2]:
            t = datetime(2026,12,day,h,tzinfo=ev.JST)
            c = {k: [dict(forecastMw=mw, p95LowerMw=31800, p95UpperMw=32200,
                          p99LowerMw=31000,p99UpperMw=33000)] * 24
                 for k, mw in (("TW",32100),("J10W",32050 if h == 0 else 32200))}
            rows.extend((t.date(), i, t, 32000, c) for i in range(5, 21))
    assert ev.summarize(rows[:-32], "TW", "J10W")["signal"] == "insufficient"
    assert ev.summarize([r for r in rows if r[1]<10], "TW", "J10W")["signal"] == "insufficient"
    result = ev.summarize(rows, "TW", "J10W")
    assert result["all"]["targets"] == 112
    assert result["signal"] == result["recentConfirmed"]["signal"] == "review_rollback"
    assert result["aboveFivePercent"] == ["mae","harmful"]
    assert result["first"]["candidateMinusBaseMae"] == -50
    assert result["closest"]["candidateMinusBaseMae"] == 100
    assert result["all"]["J10W"]["harmful"] == 16800


def test_signed_transition_metrics():
    x = ev.demand({date(2026,12,29):[34000]*24, date(2026,12,30):[32000]*24,
                   date(2027,1,4):[31000]*24, date(2027,1,5):[35000]*24})
    assert x["entryDropMw"] == 2000 and x["recoveryMw"] == 4000
    assert ev.demand({})["entryDropMw"] is None


@pytest.mark.parametrize("kind", ["intraday", "etl"])
def test_regular_issue_records_sun1h_only_in_d0_audit(tmp_path, monkeypatch, kind):
    import sys
    import pandas as pd
    from python.etl import fetch_today, fetch_weather as wx, run_batch as rb
    from python.forecast import hourly_next
    from tests.test_d0_winter import cache, DAY
    from tests.test_fetch_weather import _MockHTTPResponse, _SAMPLE_RESPONSE
    from tests.test_run_batch import _forecast_point_at

    start = datetime.combine(DAY, datetime.min.time(), ev.JST)
    monkeypatch.setenv("TOKYO_GRID_EMS_D1_WRITER", "windows-etl")

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (start + timedelta(hours=10, minutes=15, seconds=len(urls))).astimezone(tz)

    def get(url, timeout):
        urls.append(url)
        if "jmatile" in url:
            times = [start, start + timedelta(days=2)]
            return _MockHTTPResponse({"pointTimeSeries": {
                "timeDefines": [{"dateTime": t.isoformat()} for t in times], "temperature": [10, 12]}})
        if "amedas" in url:
            return _MockHTTPResponse({
                f"{DAY:%Y%m%d}080000": {"temp": [8, 0], **({"sun1h": [0, 0]} if capture else {})},
                f"{DAY:%Y%m%d}090000": {"temp": [9, 0], **({"sun1h": [0.4, 0]} if capture else {})},
            })
        return _MockHTTPResponse(_SAMPLE_RESPONSE)

    def build(model, frame, target, *args):
        assert "amedasSun1h" not in frame.attrs
        points = [_forecast_point_at(target, h, 31000.) for h in range(24)]
        return rb.ForecastBuildResult(points, "lgbm_quantile_q50", {})

    for mod in (wx, rb, ev.audit):
        monkeypatch.setattr(mod, "datetime", Clock)
    monkeypatch.setattr(pd.Timestamp, "now", lambda tz: pd.Timestamp(start))
    monkeypatch.setattr(wx.urllib.request, "urlopen", get)
    monkeypatch.setattr(fetch_today, "fetch_csv", lambda: "")
    monkeypatch.setattr(rb, "discover_csv_files", lambda _: {DAY: tmp_path / "unused.csv"})
    monkeypatch.setattr(rb, "_load_or_promote_lgbm", lambda *a, **kw: None)
    monkeypatch.setattr(rb, "_build_forecast_pipeline", build)
    for name in ("forecast_accuracy_report", "forecast_vintage_accuracy_report",
                 "daily_operation_reports", "ai_daily_reports", "model_backtest_report",
                 "operational_replay_report", "internal_daily_diagnostics"):
        monkeypatch.setattr(rb, f"_write_{name}", lambda *a: None)
    for key in ("TGEMS_H1_REGULAR", "TGEMS_D0_WINTER"):
        monkeypatch.setenv(key, "1")
    monkeypatch.setenv("TGEMS_J10_MODE", "live")
    h1 = []
    monkeypatch.setattr(hourly_next, "regular", lambda out, fc, snap, weather: h1.append((fc, snap, weather)))
    runs = []
    for capture, enabled in [(True, False), (False, True), (True, True)]:
        monkeypatch.setenv("TGEMS_SUN1H", "1" if enabled else "0")
        urls = []
        out = tmp_path / f"{enabled}-{capture}"
        rb.save_hourly_cache(out, cache().assign(apparent_temp_c=15., weather_source="AMEDAS_ACTUAL"))
        save(out / ".etl_state.json", {"okDates": [str(DAY)]})
        save(out / rb._LGBM_MODEL_METADATA_NAME, {"artifactSha256": ev.audit.refit.REFERENCE})
        args = ["run_batch", "--input", str(tmp_path), "--out", str(out)]
        monkeypatch.setattr(sys, "argv", args + (["--status-only"] if kind == "intraday" else []))
        rb.main()
        ledger, = (out / ev.audit.ROOT).glob("*/*.json")
        rec = ev.shadow.read(ledger)["record"]
        assert "input" not in rec["errors"]
        evidence = rec.pop("amedasSun1h", None)
        assert rec["snapshot"] == ev.shadow.digest(h1[-1][1])
        assert h1[-1][1]["runType"] == kind
        assert "amedasSun1h" not in h1[-1][2].attrs
        assert "amedasSun1h" not in rb.load_hourly_cache(out).attrs
        assert len(urls) == 10 and sum("amedas" in u for u in urls) == 8
        runs.append((urls, rec, {p.relative_to(out): p.read_bytes()
                                 for p in out.glob("forecast*/**/*.json")}))
        if not enabled:
            assert evidence is None
        elif not capture:
            assert evidence["observations"] == []
    assert runs[0] == runs[1] == runs[2]
    assert len(h1) == 3 and h1[0][:2] == h1[1][:2] == h1[2][:2]
    for item in h1[1:]:
        pd.testing.assert_frame_equal(h1[0][2], item[2])
    assert evidence == dict(station="44132", unit="h", writer="windows-etl", rejectedHours=[], observations=[
        dict(endAt=f"{DAY}T08:00:00+09:00", receivedAt=f"{DAY}T10:15:04+09:00", value=0, quality=0),
        dict(endAt=f"{DAY}T09:00:00+09:00", receivedAt=f"{DAY}T10:15:05+09:00", value=0.4, quality=0),
    ])


def test_native_calendar_writer_to_git_scores(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from python.etl import run_batch as rb
    from tests.test_d0_winter import cache, CONFIG, DAY

    git(tmp_path, "init", "-q")
    day = date(2027, 1, 4)
    zero = datetime(2027, 1, 4, tzinfo=ev.JST)
    monkeypatch.delenv("TGEMS_CALENDAR_DIR", raising=False)
    monkeypatch.setattr(ev.audit.bc, "current", ev.audit.bc.load)
    rows = [dict(ts=f"{day}T{h:02}:00:00+09:00", forecastMw=31200, p95LowerMw=30700,
                 p95UpperMw=31700, p99LowerMw=30200, p99UpperMw=32200) for h in range(24)]
    # D-1 weights live on the data branch; test the adapter with fixed raw output.
    mock = SimpleNamespace(predict=lambda *a: list(map(ev.audit.tw.point, rows)))
    actual = [dict(ts=r["ts"], actualMw=31000, actualSource="observed") for r in rows]
    for before in (True, False):
        t = zero + (timedelta(hours=-7) if before else timedelta(hours=7, minutes=30))
        stamp = t.isoformat()
        frame = cache().assign(weather_source="JMA_FORECAST")
        frame.ts += day - DAY
        if not before:
            frame.loc[frame.ts.between(zero, zero+timedelta(hours=6)), "actual_mw"] = 31000
            save(tmp_path/"actual"/f"{day}.json", dict(date=str(day), availability="ok", series=actual[:7]))
        else:
            frame.loc[frame.ts >= t, "actual_mw"] = float("nan")
        model = dict(artifactSha256=ev.audit.refit.REFERENCE if before else ev.audit.refit.winter.ARTIFACT)
        if not before:
            model["tracking"] = "applied"
        snap = dict(targetDate=str(day), generatedAt=stamp, runType="intraday", model=model, series=rows)
        native = dict(series=rows, model=model, servingPolicyFingerprint=ev.audit.refit.POLICY)
        path = tmp_path / "forecast_snapshots" / str(day) / (rb._snapshot_filename(stamp)+".json")
        save(path, snap)
        good = dict(endAt=zero.isoformat(), receivedAt=stamp, value=0, quality=0)
        late = dict(good, endAt=(zero+timedelta(hours=1)).isoformat(),
                    receivedAt=(t+timedelta(seconds=1)).isoformat())
        sun = dict(station="44132", unit="h", observations=[good, late, good])
        def record():
            return ev.audit.record(rb, tmp_path, native, snap, CONFIG, frame, (stamp, stamp), mock,
                                   snapshot_path=path, amedas_sun1h=sun, clock=lambda:t+timedelta(seconds=5))
        issue_path = record()
        assert record() == issue_path
        rec = ev.shadow.read(issue_path)["record"]
        assert set(rec["errors"]) <= {"J10W"}, rec["errors"]
        assert rec["curves"]["official"] == rec["curves"]["auto"] == rows
        if before:
            assert "amedasSun1h" not in rec
        else:
            assert rec["amedasSun1h"]["observations"] == [good]
        assert len(rec["curves"]["NYA"]) == len(rec["curves"]["NYB"]) == 24
        if not before:
            assert rec["curves"]["exception"] != rec["curves"]["fullClosure"]
            assert len(rec["preW"]) == 24 and len(rec["observations"]) == 7
        git(tmp_path, "add", ".")
        git(tmp_path, "commit", "-qm", "synthetic", at=t+timedelta(seconds=10))
    save(tmp_path/".etl_state.json", {"okDates":[str(day)]})
    save(tmp_path/"actual"/f"{day}.json", dict(date=str(day), availability="ok", series=actual))
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "finalized", at=zero+ev.DAY)
    report = ev.report(tmp_path, day+ev.DAY)
    assert not report["missingReceipts"] and len(report["origins"]) == 2
    assert report["milestones"]["interim"]["due"] and not report["milestones"]["final"]["due"]
    assert len(report["milestones"]["interim"]["pendingTruth"]) == 5
    assert "D0:fullClosure" not in report["milestones"]["interim"]["missingPairedDays"]
    scores = {(s["horizon"],s["candidate"]):s for s in report["scores"]}
    for horizon, count in (("D0",16),("D-1",24)):
        for key in ("exception","fullClosure","NYA","NYB"):
            assert scores[horizon,key]["phases"]["shutdown"]["all"]["rows"] == count
