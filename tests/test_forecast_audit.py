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
        def record():
            return ev.audit.record(rb, tmp_path, native, snap, CONFIG, frame, (stamp, stamp), mock,
                                   snapshot_path=path, clock=lambda:t+timedelta(seconds=5))
        issue_path = record()
        assert record() == issue_path
        rec = ev.shadow.read(issue_path)["record"]
        assert set(rec["errors"]) <= {"J10W"}, rec["errors"]
        assert rec["curves"]["official"] == rec["curves"]["auto"] == rows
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
