"""Offline SD-Departure replay: as-of inputs, horizons, fallback and isolation."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json

import numpy as np
import pandas as pd
import pytest

from python.eval import demand_departure as dp
from python.eval import replay_departure as replay


DAY = date(2026, 12, 21)
NOW = datetime(2026, 12, 21, 7, 31, tzinfo=dp.JST)


class Constant:
    def predict(self, data, *, num_threads):
        assert data.shape == (1, len(dp.COLUMNS)) and num_threads == 1
        return [0.3]  # 300 MW above the typical ramp


@pytest.fixture
def model():
    return dp.Model(date(2026, 8, 1), {j: Constant() for j in dp.HORIZONS})


@pytest.fixture
def history():
    return {day: 30000.0 + 100 * np.arange(24) for day in dp.reference_dates(DAY)}


def test_reference_days_exclude_japanese_holiday_and_current_day():
    days = dp.reference_dates(date(2026, 11, 24))
    assert days[0] == date(2026, 11, 20)
    assert len(set(days)) == 8
    assert dp.reference_dates(date(2026, 11, 29))[:3] == (
        date(2026, 11, 28), date(2026, 11, 23), date(2026, 11, 22),
    )


def test_observation_time_not_wall_time_and_no_feedback(model, history):
    obs = {3: 30500, 4: 30600, 5: 30700}
    a = {h: 30000.0 for h in range(24)}
    expected = dp.predict(model, NOW, obs, history, a)
    # At 07:31 the latest observation is still 05:00. Target 08 gets j=2,
    # not j=1. A second issue alone must not create new observations.
    assert expected[8] == round(30000 + (30700 + 300 + 300 - 30000) * 5 / 17, 1)
    assert expected[8] == dp.predict(model, NOW.replace(hour=6), obs, history, a)[8]
    assert expected[12] == round(30000 + (30700 + 700 + 300 - 30000) / 37, 1)
    assert expected[13] == a[13]
    assert all(expected[h] == a[h] for h in range(8))
    assert expected is not a and set(a.values()) == {30000}
    assert dp.predict(model, NOW.astimezone(timezone.utc), obs, history, a) == expected
    newer = dp.predict(model, NOW, {**obs, 6: 30800}, history, a)
    assert newer[8] == (30000 + 30800 + 200 + 300) / 2


def test_no_future_actual_or_current_day_history(model, history):
    obs = {4: 31000, 5: 31200, 6: 31800}
    a = {8: 30000.0}
    initial = dp.predict(model, NOW, obs, history, a)
    assert initial != a
    history[DAY] = np.full(24, 99999)
    history[DAY + timedelta(days=1)] = np.full(24, 99999)
    assert dp.predict(model, NOW, {**obs, 7: 90000, 8: 80000}, history, a) == initial
    with pytest.raises(ValueError, match="timezone"):
        dp.predict(model, NOW.replace(tzinfo=None), obs, history, a)
    with pytest.raises(ValueError, match="training cutoff"):
        dp.predict(model, NOW.replace(year=2025), obs, history, a)


def test_no_midnight_rollover_or_forward_fill(model, history):
    obs = {19: 33500, 20: 33000, 21: 32000}
    a = {23: 31000, 0: 28000, 1: 27000}
    out = dp.predict(model, NOW.replace(hour=22), obs, history, a)
    assert out[23] != a[23] and out[0] == a[0] and out[1] == a[1]
    assert dp.predict(model, NOW.replace(hour=23), obs, history, a) == a
    assert dp.predict(model, NOW.replace(hour=0), obs, history, a) == a
    assert dp.predict(model, NOW.replace(hour=22), {4: 31000, 5: 31500, 6: 32000}, history, a) == a


def test_clock_holes_do_not_shift_rows_or_drop_other_targets(model, history):
    a = {8: 30000.0, 9: 30000.0}
    obs = {4: 30200, 5: 31500, 6: 31600}
    for bad in ({3: 30300, 4: 30200, 6: 31600}, {**obs, 6: float("nan")}, {**obs, 4: 0}):
        assert dp.predict(model, NOW, bad, history, a) == a
    history[dp.reference_dates(DAY)[0]][8] = np.nan
    out = dp.predict(model, NOW, obs, history, a)
    assert out[8] == a[8] and out[9] != a[9]
    history.popitem()
    assert dp.predict(model, NOW, obs, history, a) == a


def cache_for(history):
    data = [(pd.Timestamp(d, tz=dp.JST) + pd.Timedelta(hours=h), value, "observed")
            for d, values in history.items() for h, value in enumerate(values)]
    return pd.DataFrame(data, columns=["ts", "actual_mw", "actual_source"])


def test_cache_masks_forecast_fallback_and_preserves_clock_slots(history):
    c = cache_for(history)
    c.loc[1, "actual_source"] = "tepco_forecast_fallback"
    wide = dp.daily_load(c.drop(index=2).iloc[::-1])
    first = wide[dp.reference_dates(DAY)[0]]
    assert np.isnan(first[1:3]).all() and first[3] == 30300
    with pytest.raises(ValueError, match="unique"):
        dp.daily_load(pd.concat([c, c.iloc[:1]]))


def inputs(history):
    def ts(h):
        return NOW.replace(hour=h, minute=0).isoformat()
    points = [dict(ts=ts(h), forecastMw=30000.0) for h in range(24)]
    actuals = [dict(ts=ts(h), actualSource="observed", actualMw=31000 + 100 * h) for h in range(7)]
    info = dict(model={"artifactSha256": replay.NATIVE}, servingPolicyFingerprint=replay.POLICY)
    snap = dict(generatedAt=NOW.isoformat(), targetDate=str(DAY), runType="etl",
                series=deepcopy(points), observationSummary={"lastObservedActualHour": 6}, **info)
    native = dict(date=str(DAY), availability="ok", series=points, **info)
    actual = dict(date=str(DAY), availability="ok", series=actuals)
    diag = [dict(ts=ts(h), postCalibrationForecastMw=30000.0) for h in range(24)]
    for h, x in enumerate(actuals):
        diag[h].update(x)
    cal = dict(date=str(DAY), generatedAt=NOW.isoformat(), hourlyDiagnostics=diag)
    return snap, native, actual, cal, cache_for(history)


def test_git_arrival_excludes_target_already_started(model, history):
    args = inputs(history)
    before = json.dumps(args[:-1])
    result = replay.replay(model, NOW.replace(hour=8, minute=0), *args)
    assert result["points"][0]["hour"] == 9
    assert result["points"][0]["candidateMw"] != result["points"][0]["championMw"]
    assert result["points"][-1]["candidateMw"] == 30000
    assert before == json.dumps(args[:-1])


def test_cache_publication_is_separate_from_training_cutoff(model, history):
    args = inputs(history)
    args[0]["generatedAt"] = (replay.TRAINING_AVAILABLE - timedelta(seconds=1)).isoformat()
    with pytest.raises(ValueError, match="not yet available"):
        replay.replay(model, replay.TRAINING_AVAILABLE, *args)


@pytest.mark.parametrize("problem", ["d1", "policy", "stale", "shift", "inconsistent", "mixed"])
def test_reject_mixed_or_out_of_scope_issue(problem, model, history):
    snap, native, actual, cal, cache = inputs(history)
    if problem == "d1":
        snap["targetDate"] = "2026-12-22"
    elif problem == "policy":
        snap["servingPolicyFingerprint"] = "unknown"
    elif problem == "stale":
        cal["generatedAt"] = (NOW - timedelta(seconds=181)).isoformat()
    elif problem == "shift":
        cal["hourlyDiagnostics"][8]["ts"] = cal["hourlyDiagnostics"][9]["ts"]
    elif problem == "inconsistent":
        actual["series"][-1]["actualMw"] += 1
    else:
        native["series"][10]["forecastMw"] += 10
    with pytest.raises(ValueError):
        replay.replay(model, NOW, snap, native, actual, cal, cache)


def test_training_never_reads_targets_on_or_after_cutoff():
    days = pd.date_range("2024-01-01", "2024-03-01")
    data = cache_for({d.date(): 20000 + np.arange(24) * (30 + i) for i, d in enumerate(days)})
    start, cutoff = date(2024, 1, 15), date(2024, 2, 20)
    first = dp.fit(data, start=start, cutoff=cutoff)
    data.loc[data.ts.dt.date >= cutoff, "actual_mw"] = 99999
    after = dp.fit(data, start=start, cutoff=cutoff)
    assert list(first.boosters) == list(dp.HORIZONS)
    for j, booster in first.boosters.items():
        assert booster.num_trees() > 1
        assert booster.model_to_string() == after.boosters[j].model_to_string()


def test_git_reader_rejects_ambiguous_revisions(model, monkeypatch):
    monkeypatch.setattr(replay, "_git", lambda *args: pytest.fail("unvalidated revision"))
    for value in ("HEAD", "main", "-p", "a" * 39, "0" * 40 + ":actual"):
        with pytest.raises(ValueError, match="full data commit"):
            replay.from_commit(model, value)


def test_weekly_w_separates_closest_from_revisions():
    from python.eval.weekly_departure import score
    earlier = dict(date="2026-12-19",hour=8,y=30000,legacy=30200,champion=30200,served=30100,
                   gitAt="2026-12-19T05:30:00+09:00")
    later = dict(earlier,gitAt="2026-12-19T07:45:00+09:00",legacy=30100,champion=30100,served=29700)
    stats = score([later, earlier])
    assert stats["allIssues"]["n"] == 2 and stats["closest"]["n"] == 1
    assert stats["closest"]["served"]["mae"] == 300
    assert stats["byTarget"]["8"]["wRevision"]["harmMw"] == 200
    assert stats["allIssues"]["championRevision"]["saved"] == 100
    with pytest.raises(ValueError, match="ambiguous"):
        score([earlier, earlier])


def test_partial_clone_materialization_rechecks_local_blobs(monkeypatch, tmp_path):
    from python.eval import weekly_departure as w
    import subprocess
    ids = ["a"*40, "b"*40]
    def reader(always_missing):
        fetched = False
        def run(args, **kw):
            nonlocal fetched
            if "fetch" in args:
                assert args[-1] == ids[1] and ids[0] not in args
                return subprocess.CompletedProcess(args, 1)
            if "--batch" in args:
                assert kw["input"] == ids[1]+"\n"
                fetched = True
                return subprocess.CompletedProcess(args, 0)
            lines = [x+(" missing" if x==ids[1] and (always_missing or not fetched)
                         else " blob 100") for x in kw["input"].splitlines()]
            return subprocess.CompletedProcess(args, 0, stdout="\n".join(lines))
        return run
    monkeypatch.setattr(subprocess,"run",reader(False))
    w.materialize(tmp_path,ids)
    monkeypatch.setattr(subprocess,"run",reader(True))
    with pytest.raises(RuntimeError,match="incomplete Git"):
        w.materialize(tmp_path,ids)
