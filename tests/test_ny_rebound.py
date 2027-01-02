"""January 3 overlay: deterministic pre-start projection, isolation and replay."""
from copy import deepcopy
from datetime import datetime, timedelta
import json

import numpy as np
import pytest

from python.forecast import d0_newyear as ny, d0_long, issue_audit, hourly_next as h1
from python.forecast import ny_rebound as ramp
from scripts import forecast_audit
from tests.test_forecast_audit import git, save


def at(hour):
    return datetime(2027, 1, 3, hour, 20, tzinfo=h1.JST)


def series():
    return [dict(ts=at(h).replace(minute=0).isoformat(), forecastMw=30000.,
                 p95LowerMw=28000., p95UpperMw=32000., p99LowerMw=27000., p99UpperMw=33000.)
            for h in range(24)]


def enable(monkeypatch):
    monkeypatch.setenv("TGEMS_NY_E", ny.ENABLE)
    monkeypatch.setenv("TGEMS_NY_EARLY", ny.EARLY_ENABLE)
    monkeypatch.setenv("TGEMS_NY_REBOUND", ramp.ENABLE)


def info(t, tail, parent=None):
    return dict(version=ramp.VERSION, policy=ny.REBOUND_POLICY, artifact=ramp.ARTIFACT, parent=parent,
                issuedAt=t.isoformat(), cutoff=t.isoformat(), lastObserved=t.hour-1,
                observedMw=tail, halted=False, recentLossDeltaMw=[])


def ledger(t, d):
    base = series()
    rows = ny.projected(t, base, d)
    obs = {str(i):30000 for i in range(t.hour)}
    obs.update({str(t.hour-3+i):v for i, v in enumerate(d["observedMw"])})
    return dict(schemaVersion=1, targetDate=str(t.date()), calendar={"version":"a"*64}, newYear=d,
                generatedAt=t.isoformat(), sealedAt=t.isoformat(), inputCutoff=t.isoformat(),
                longServed=False, longInterval="ok", tracking="applied", policy=ny.refit.POLICY,
                observations=obs, errors={}, curves=dict(auto=base, TW=base, J10W=base, official=rows),
                versions=dict(TW=ny.tw.POLICY, auto=ny.BASE, J10W=d0_long.POLICY,
                              official=ny.BASE + ":" + ny.REBOUND_POLICY))


def test_scope_and_switch_isolation(monkeypatch):
    enable(monkeypatch)
    expected = {3:(5, 6), 4:(5, 6, 7), 5:(6, 7), 6:(7,), 11:(14,), 12:(14, 15),
                13:(14, 15, 16), 14:(15, 16, 17), 15:(16, 17, 18), 16:(17, 18), 17:(18,)}
    for h in range(24):
        assert ramp.targets(at(h)) == expected.get(h, ())
        assert ny.rebound_enabled(at(h)) == (h in expected)
        for other in (at(h).replace(day=2), at(h).replace(day=4), at(h).replace(year=2028)):
            assert not ny.rebound_enabled(other) and not ramp.targets(other)
    for name in ("TGEMS_NY_E", "TGEMS_NY_EARLY", "TGEMS_NY_REBOUND"):
        with monkeypatch.context() as patch:
            patch.delenv(name)
            assert not ny.rebound_enabled(at(5))
            for value in ("off", "", "1", "jan03-rebound-v2"):
                patch.setenv(name, value)
                assert not ny.rebound_enabled(at(5))


def test_three_origin_consensus_and_clamp():
    # h=07, i=03..05: paired median changes 4555, 4670, 4085 MW.
    assert ramp.adjustment(30000, 7, 5, [26000]*3) == 42.5
    assert ramp.adjustment(30000, 7, 5, [25000]*3) == -165
    assert ramp.adjustment(30000, 7, 5, [26000, 25000, 26000]) == 0
    assert ramp.adjustment(30000, 7, 5, [26000, 26000, 25915]) == 0
    assert ramp.adjustment(30000, 7, 5, [28000]*3) == 500
    assert ramp.adjustment(30000, 7, 5, [20000]*3) == -500
    for bad in ([True]*3, [float("nan")]*3, [0]*3, [27000]*2):
        with pytest.raises(ValueError):
            ramp.adjustment(30000, 7, 5, bad)
    for h in range(24):
        for target in ramp.targets(at(h)):
            for last in (h-1, h-2):
                if last >= 2:
                    assert abs(ramp.adjustment(30000, target, last, [30000]*3)) <= 500


@pytest.mark.parametrize(("point", "hour", "expected"), [(28500.7, 14, -17.9), (29130.1, 15, -0.1)])
def test_round_trip_of_tracking_scalar(point, hour, expected):
    y = [31000., 30970., 29990.]
    live = np.float64(point)
    restored = json.loads(json.dumps(live))
    assert ramp.adjustment(live, hour, 11, y) == ramp.adjustment(restored, hour, 11, y) == expected


def test_replay_abstention_parent_and_rollback(monkeypatch):
    enable(monkeypatch)
    t = at(5)
    obs = dict.fromkeys(range(5), 33000)
    support = {h: (dict(tw=30000., actual=33000, ledger="1"*64,
                        issuedAt=at(0).isoformat(), sealedAt=at(0).isoformat()), 30000., 30000.) for h in obs}
    monkeypatch.setattr(ny, "_history", lambda *a: (support, False, [], False, []))
    # E already raises 06 by 100, but abstains on 07. Rebound may only touch 07.
    raw = [30400.]*24
    raw[7] = 29000.
    monkeypatch.setattr(ny, "raw", lambda *a: raw)
    def decide():
        return ny.decide(None, t, t.isoformat(), obs, None, None)
    trial = decide()
    r = ledger(t, trial)
    ny.verify_record(r)
    base = r["curves"]["TW"]
    parent = ny.before_rebound(t, base, trial)
    new = r["curves"]["official"]
    assert [new[h]["forecastMw"] for h in (6, 7, 8)] == [30100, 30500, 30100]
    assert [h for h in range(24) if new[h] != parent[h]] == [7]
    assert base == series() and all(new[7][k] == base[7][k]+500 for k in h1.BANDS)
    monkeypatch.setenv("TGEMS_NY_REBOUND", "off")
    assert decide() == trial["parent"]
    assert ny.projected(t, base, decide()) == parent
    assert ny.projected(t, base, trial) == new
    ny.verify_record(r)
    for change in (dict(parent=None), dict(policy="0"*64), dict(artifact="0"*64),
                   dict(lastObserved=5), dict(recentLossDeltaMw=[90, 110, 100]),
                   dict(observedMw=[33000, 33000, 32000])):
        with pytest.raises(ValueError):
            ny.projected(t, base, {**trial, **change})
    stale = deepcopy(r)
    stale["observations"]["3"] += 1
    with pytest.raises(ValueError):
        ny.verify_record(stale)
    assert ny.projected(t, base, {**trial, "halted":True}) == parent


def test_03_has_no_midnight_forecast_and_late_inputs_abstain(monkeypatch):
    enable(monkeypatch)
    t = at(3)
    history = {h: ({}, 30000., 30000.) for h in (1, 2)}
    monkeypatch.setattr(ny, "_history", lambda *a: (history, False, [], False, []))
    def run(obs):
        return ny.decide(None, t, t.isoformat(), obs, None, None)
    assert run({0:33000, 1:33000}) is None
    with pytest.raises(ValueError):
        run({0:33000, 2:33000})
    d = run({0:33000, 1:33000, 2:33000})
    assert d["parent"] is None
    r = ledger(t, d)
    ny.verify_record(r)
    assert [h for h, row in enumerate(r["curves"]["official"]) if row != series()[h]] == [5, 6]
    with pytest.raises(ValueError):
        ny.projected(t, series(), {**d, "cutoff":(t-timedelta(seconds=181)).isoformat()})
    monkeypatch.setattr(ny, "_history", lambda *a: (history, True, [100]*3, False, []))
    assert run({0:33000, 1:33000, 2:33000}) is None


def test_rebound_loss_is_separate_and_stays_halted(tmp_path, monkeypatch):
    enable(monkeypatch)
    monkeypatch.setattr(ny.refit, "reference_rows", lambda doc: None)

    def seal(t, trial):
        r = ledger(t, trial)
        ny.verify_record(r)
        save(tmp_path/issue_audit.ROOT/str(t.date())/t.strftime("%Y%m%d-%H%M%S-%f.json"),
             dict(record=r, sha256=h1.digest(r)))
        save(tmp_path/"forecast"/f"{t.date()}.json",
             dict(series=r["curves"]["official"], d0Refit=dict(issuedAt=t.isoformat(),
                  j10=dict(twSeries=r["curves"]["TW"]))))

    seal(at(13), info(at(13), [36000]*3))
    obs = dict.fromkeys(range(17), 25000)
    _, e_stop, e_loss = ny.history(tmp_path, at(17), at(17), obs)
    assert not e_stop and not e_loss
    stop = ny.decide(tmp_path, at(17), at(17).isoformat(), obs, None, None)
    assert stop["halted"] and stop["recentLossDeltaMw"] == [500]*3
    assert ny.projected(at(17), series(), stop) == series()
    seal(at(17), stop)
    # A later measurement revision cannot reopen the stopped arm.
    again = at(17)+timedelta(minutes=10)
    revised = dict.fromkeys(range(17), 35000)
    locked = ny.decide(tmp_path, again, again.isoformat(), revised, None, None)
    assert locked["halted"] and locked["recentLossDeltaMw"] == [-500]*3


def test_morning_parent_loss_vetoes_afternoon(monkeypatch):
    enable(monkeypatch)
    t = at(12)
    obs = dict.fromkeys(range(12), 32000)
    monkeypatch.setattr(ny, "_history", lambda *a: ({h: ({}, 0, 0) for h in obs},
                                                     True, [200, 0, 100], False, []))
    stop = ny.decide(None, t, t.isoformat(), obs, None, None)
    assert stop["halted"] and stop["parent"] is None
    assert ledger(t, stop)["curves"]["official"] == series()


def test_audit_reconstructs_prior_release_before_scoring(tmp_path):
    git(tmp_path, "init", "-q")
    day = at(0).date()
    save(tmp_path/".etl_state.json", {"okDates":[]})
    for hour in (3, 15):
        t = at(hour)
        r = ledger(t, info(t, [33000]*3))
        snap = tmp_path/"forecast_snapshots"/str(day)/t.strftime("%Y-%m-%dT%H-%M-%S-09-00.json")
        doc = {"generatedAt":t.isoformat(), "targetDate":str(day), "series":r["curves"]["official"]}
        save(snap, doc)
        r.update(snapshot=h1.digest(doc), snapshotBlob=git(tmp_path, "hash-object", str(snap)))
        seal = tmp_path/issue_audit.ROOT/str(day)/t.strftime("%Y%m%d-%H%M%S-%f.json")
        save(seal, dict(record=r, sha256=h1.digest(r)))
        git(tmp_path, "add", ".")
        git(tmp_path, "commit", "-qm", "trial", at=t+timedelta(minutes=2))
    wait = forecast_audit.report(tmp_path, day)
    assert not wait["newYearReboundTrial"] and not wait["newYearEarlyEOnly"]
    assert wait["counts"]["nyReboundEvaluatedIssues"] == 2
    assert wait["counts"]["nyReboundChangedRows"] == 5
    assert not wait["counts"].get("nyEvaluatedIssues")
    save(tmp_path/".etl_state.json", {"okDates":[str(day)]})
    save(tmp_path/"actual"/f"{day}.json", dict(date=str(day), availability="ok", series=[
        dict(ts=row["ts"], actualMw=33000, actualSource="observed") for row in series()]))
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "confirmed", at=at(0)+timedelta(days=1))
    report = forecast_audit.report(tmp_path, day+timedelta(days=1))
    parts = report["newYearReboundTrial"][str(day)]
    assert parts["morning"]["all"]["rows"] == 3
    assert parts["afternoon"]["all"]["rows"] == 8
    assert parts["afternoon"]["closest"]["targets"] == 5
    assert parts["afternoon"]["closest"]["candidateMinusBaseMae"] == -300
    assert report["newYearEarlyEOnly"][str(day)]["all"]["candidateMinusBaseMae"] == 0
    assert report["newYearEarlyTrial"][str(day)]["all"]["candidateMinusBaseMae"] == -250
    assert report["newYearTrial"][str(day)]["all"]["candidateMinusBaseMae"] == 0
