"""Safety contract for the two-date exception to the T+W holiday baseline."""
from copy import deepcopy
from datetime import date, datetime, timedelta
import json
import pytest

from python.forecast import d0_long as jl, d0_newyear as ny, d0_refit as refit, d0_tracking as tw
from python.forecast import hourly_next as h1, issue_audit, tracking_shadow as sh
from scripts import forecast_audit, sameday_refresh
from tests import test_d0_refit as ref_fixture
from tests import test_tracking_shadow as sh_fixture
from tests import test_d0_long as jl_fixture
from tests import test_d0_winter as winter_fixture


def make_day(root, monkeypatch, number=2):
    day = date(2027, 1, number)
    t = datetime(2027, 1, number, 7, 32, tzinfo=h1.JST)
    for mod in (ref_fixture, sh_fixture, jl_fixture):
        monkeypatch.setattr(mod, "DAY", str(day))
        monkeypatch.setattr(mod, "AT", t.isoformat())
    monkeypatch.setattr(winter_fixture, "DAY", day)
    monkeypatch.setenv("TGEMS_H1_REGULAR", "1")
    monkeypatch.setenv("TGEMS_J10_MODE", "live")
    monkeypatch.setenv("TGEMS_NY_E", ny.ENABLE)
    a, b, doc, diag, prior, actual, snap, _, df = jl_fixture.issue(root, "live")
    diag.update(modelArtifactSha256=ny.winter.ARTIFACT)
    snap.update(doc)
    snap["forecastBuild"]["series"][8]["forecastMwByStage"]["pre_calibration"] = diag["hourlyDiagnostics"][8]["preCalibrationForecastMw"]
    return t, doc, diag, actual, snap, df


def valid_history(root, doc, t):
    # Emulate already published controls, issued at 03:20 and 05:20.
    prior = deepcopy(doc)
    r = t.replace(hour=5, minute=20)
    data = prior["d0Refit"]
    data["issuedAt"] = r.isoformat()
    pair = data["j10"]
    rows = pair["twSeries"]
    data["comparisonSha256"] = refit._winter_digest(data["issuedAt"], rows, data["referenceSeries"],
                                                    data["baselineSeries"], data["preservedHours"])
    data["trackingSha256"] = h1.digest([data["comparisonSha256"], data["tracking"]])
    data["longSha256"] = jl.proof(prior, pair)
    refit.reference_rows(prior)
    sh_fixture.put(root/"forecast"/f"{t.date()}.json", prior)
    receipts = []
    for s in (r.replace(hour=3), r):
        rec = dict(schemaVersion=1, targetDate=str(t.date()), generatedAt=s.isoformat(), sealedAt=s.isoformat(),
                   inputCutoff=s.isoformat(), tracking="applied", longServed=False, policy=refit.POLICY,
                   versions=dict(TW=tw.POLICY, official=ny.BASE, auto=ny.BASE),
                   curves=dict(TW=rows, official=rows, auto=rows, J10W=pair["longSeries"]))
        path = root/issue_audit.ROOT/str(s.date())/s.strftime("%Y%m%d-%H%M%S-%f.json")
        sh_fixture.put(path, dict(record=rec, sha256=h1.digest(rec)))
        receipts.append(path)
    return receipts


def run_at(root, t, native, cal, cache, **opts):
    result = list(map(tw.point, native["series"])), "T", native
    return ny.serve(root, result, cal, cache, winter_fixture.CONFIG,
                    (t.isoformat(), t.isoformat()), clock=lambda: opts.get("now", t))


@pytest.mark.parametrize("value", [None, "off", "0", "", "true", "1", "limited-202801"])
def test_switch_is_not_truthy(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("TGEMS_NY_E", raising=False)
    else:
        monkeypatch.setenv("TGEMS_NY_E", value)
    assert not ny.enabled(date(2027, 1, 2))


def test_scope_is_non_recurring(monkeypatch):
    monkeypatch.setenv("TGEMS_NY_E", ny.ENABLE)
    start = date(2026, 12, 28)
    assert [d for i in range(380) if ny.enabled(d := start+timedelta(days=i))] == [
        date(2027, 1, 2), date(2027, 1, 3)]
    assert not ny.targets(datetime(2027, 1, 3, 11))
    assert list(ny.targets(datetime(2027, 1, 2, 18))) == [19]
    assert not ny.targets(datetime(2027, 1, 2, 19))


@pytest.mark.parametrize("hour,first", [(4, 8), (5, 6), (6, 7), (7, 8), (8, 9)])
def test_early_window_and_sealed_rollback(tmp_path, monkeypatch, hour, first):
    _, doc, _, _, _, cache = make_day(tmp_path, monkeypatch, number=3)
    t = datetime(2027, 1, 3, hour, 22, tzinfo=h1.JST)
    obs = {i: 30000 for i in range(hour)}
    support = [
        dict(issuedAt=t.replace(hour=0).isoformat(), sealedAt=t.replace(hour=0, minute=23).isoformat(),
             actual=30000, tw=30400, ledger="1"*64) for _ in range(3)
    ]
    monkeypatch.setattr(ny, "history", lambda *a: (support, False, []))
    monkeypatch.setattr(ny, "raw", lambda *a: [24000.]*24)
    base = doc["series"]

    def decision():
        info = ny.decide(tmp_path, t, t.isoformat(), obs, {}, cache)
        return info, ny.projected(t, base, info)

    monkeypatch.setenv("TGEMS_NY_EARLY", ny.EARLY_ENABLE)
    info, new = decision()
    assert info["policy"] == (ny.EARLY_POLICY if first < 8 else ny.POLICY)
    assert [h for h in range(24) if new[h] != base[h]] == list(range(first, 12))
    assert all(new[h]["forecastMw"] == pytest.approx(base[h]["forecastMw"]-200) for h in range(first, 12))
    for switch in (None, "off", "", "1", "jan03-early-v2"):
        if switch is None:
            monkeypatch.delenv("TGEMS_NY_EARLY", raising=False)
        else:
            monkeypatch.setenv("TGEMS_NY_EARLY", switch)
        old_info, old = decision()
        assert old_info["policy"] == ny.POLICY
        assert old[:8] == base[:8] and old[8:] == new[8:]
        assert ny.projected(t, base, info) == new
    monkeypatch.setenv("TGEMS_NY_EARLY", ny.EARLY_ENABLE)
    monkeypatch.setenv("TGEMS_NY_E", "off")
    assert not ny.enabled(t.date()) and decision()[0]["policy"] == ny.POLICY
    with pytest.raises(ValueError):
        ny.projected(t, base, {**info, "policy": "f"*64})
    with pytest.raises(ValueError):
        ny.projected(t, base, {**info, "kRaw": [24000., *info["kRaw"]]})


@pytest.mark.parametrize("day,hour", [(2, 5), (3, 4), (3, 7), (4, 6)])
def test_early_policy_rejects_other_origins(day, hour):
    with pytest.raises(ValueError, match="ny_scope"):
        ny.targets(datetime(2027, 1, day, hour), ny.EARLY_POLICY)


def test_early_issues_cannot_latch_the_original_stop(tmp_path, monkeypatch):
    t, doc, _, _, _, _ = make_day(tmp_path, monkeypatch, number=3)
    t = t.replace(hour=5, minute=20)
    _, path = valid_history(tmp_path, doc, t)
    pub_path = tmp_path/"forecast"/f"{t.date()}.json"
    pub = json.loads(pub_path.read_bytes())
    block = sh.read(path)
    r = block["record"]
    info = dict(version=ny.VERSION, policy=ny.EARLY_POLICY, artifact=ny.ARTIFACT,
                issuedAt=t.isoformat(), cutoff=t.isoformat(), lastObserved=4, halted=False,
                recentLossDeltaMw=[], kRaw=[24000.]*6, support=[
                    dict(issuedAt=t.replace(hour=0).isoformat(), sealedAt=t.replace(hour=0).isoformat(),
                         ledger="1"*64, tw=31000, actual=30000) for _ in range(3)])
    r.update(newYear=info, observations={str(i): 30000 for i in range(5)})
    r["versions"].update(official=ny.BASE+":"+ny.EARLY_POLICY, J10W=jl.POLICY)
    r["curves"]["official"] = ny.projected(t, r["curves"]["TW"], info)
    pub["series"] = r["curves"]["official"]
    pub["model"]["newYearPolicy"] = ny.EARLY_POLICY
    pub["d0Refit"].update(newYear=info, newYearSha256=h1.digest(
        [pub["d0Refit"]["longSha256"], info, pub["series"]]))
    sh_fixture.put(pub_path, pub)
    sh_fixture.put(path, dict(record=r, sha256=h1.digest(r)))
    later = t.replace(hour=9)
    support, stopped, losses = ny.history(tmp_path, later, later, {h: 40000 for h in range(9)})
    assert losses == [500.] and not stopped  # 08 only, not 06/07/08
    assert [v["tw"] for v in support] == [r["curves"]["TW"][h]["forecastMw"] for h in (6, 7, 8)]
    r["versions"]["official"] = ny.BASE+":"+ny.POLICY
    with pytest.raises(ValueError):
        ny.verify_record(r)


@pytest.mark.parametrize("base,k,vote,expected", [
    (30000, 30200, 600, 50), (30000, 30200, -600, 0),
    (30000, 28200, -400, -200), (30000, 25000, -3000, -500),
    (30000, 35000, 3000, 500), (30000, 30000, -900, 0), (30000, 32000, 0, 0),
])
def test_signed_budget(base, k, vote, expected):
    assert ny.adjustment(base, k, vote) == expected


@pytest.mark.parametrize("number,end", [(2, 19), (3, 11)])
def test_public_scope_original_and_rollback(tmp_path, monkeypatch, number, end):
    t, doc, diag, actual, snap, cache = make_day(tmp_path, monkeypatch, number)
    valid_history(tmp_path, doc, t)
    monkeypatch.setattr(ny, "raw", lambda *args: [24000.] * 24)
    before = deepcopy((doc, diag))
    (fc, _, result), new_diag = run_at(tmp_path, t, doc, diag, cache)
    assert before == (doc, diag)
    assert fc == list(map(tw.point, result["series"]))
    assert result["peak"] == tw.peak_of_forecasts(fc)
    assert jl.control(result) == jl.control(doc)
    assert tw.winter_rows(result) == tw.winter_rows(doc)
    assert refit.reference_rows(result) == refit.reference_rows(doc)
    assert refit.baseline_rows(result) == refit.baseline_rows(doc)
    assert jl.own(result, carry=True) == jl.own(doc, carry=True)
    assert result["d0Refit"]["newYear"]["lastObserved"] == 6
    for h, (a, b) in enumerate(zip(doc["series"], result["series"], strict=True)):
        if 8 <= h <= end:
            assert 0 < a["forecastMw"] - b["forecastMw"] <= 500
            assert all(b[k]-b["forecastMw"] == pytest.approx(a[k]-a["forecastMw"]) for k in h1.BANDS)
            assert new_diag["hourlyDiagnostics"][h]["postCalibrationForecastMw"] == b["forecastMw"]
        else:
            assert a == b
    snew = {**snap, **result}
    assert refit.verified_pair(result, snew) == refit.reference_rows(doc)
    m = h1.load_model()
    old = h1.propose(doc, actual, snap, diag, m)
    now = h1.propose(result, actual, snew, new_diag, m)
    assert old["forecastMw"] == now["forecastMw"] and old["bands"] == now["bands"]
    assert now["championMw"] != old["championMw"]
    assert sameday_refresh.preview_artifact(result, 14, prestart_only=False) == ny.winter.ARTIFACT
    with pytest.raises(ValueError, match="not approved"):
        sameday_refresh.preview_artifact(result, 14, prestart_only=True)
    monkeypatch.setenv("TGEMS_NY_E", "off")
    assert run_at(tmp_path, t, doc, diag, cache)[0][2] == doc
    assert jl.control(result) == jl.control(doc)  # historical evidence still readable
    result["series"][8]["forecastMw"] += 1
    with pytest.raises(ValueError):
        refit.reference_rows(result)


@pytest.mark.parametrize("failure", ["tamper", "future", "late", "missing", "foreign"])
def test_bad_prior_cannot_authorize(tmp_path, monkeypatch, failure):
    t, doc, diag, actual, snap, cache = make_day(tmp_path, monkeypatch)
    first, last = valid_history(tmp_path, doc, t)
    block = sh.read(last)
    r = block["record"]
    if failure == "missing":
        last.unlink()
    else:
        if failure == "tamper":
            r["sealedAt"] = t.isoformat()
        if failure == "foreign":
            r["versions"]["TW"] = "other"
        if failure == "future":
            r["sealedAt"] = (t+timedelta(seconds=1)).isoformat()
        if failure == "late":
            r["targetDate"] = "2026-12-31"
        if failure != "tamper":
            block["sha256"] = h1.digest(r)
        sh_fixture.put(last, block)
    with pytest.raises((KeyError, ValueError)):
        run_at(tmp_path, t, doc, diag, cache)


def test_bad_input_and_deadline(tmp_path, monkeypatch):
    t, doc, diag, actual, snap, cache = make_day(tmp_path, monkeypatch)
    valid_history(tmp_path, doc, t)
    monkeypatch.setattr(ny, "raw", lambda *args: [float("nan")]*24)
    with pytest.raises(ValueError):
        run_at(tmp_path, t, doc, diag, cache)
    monkeypatch.setattr(ny, "raw", lambda *args: [24000]*24)
    with pytest.raises(ValueError, match="runtime_clock"):
        run_at(tmp_path, t, doc, diag, cache, now=t+timedelta(hours=1))
    info = ny.decide(tmp_path, t, t.isoformat(), {i:30000 for i in range(7)}, {}, cache)
    info["support"][0]["sealedAt"] = t.isoformat()
    with pytest.raises(ValueError, match="ny_vintage"):
        ny.projected(t, doc["series"], info)
    assert ny.decide(tmp_path, t, t.isoformat(), {i:30000 for i in range(5)}, {}, cache) is None
    with pytest.raises(ValueError, match="observation_gap"):
        ny.decide(tmp_path, t, t.isoformat(), {1:30000, 6:30000}, {}, cache)
    monkeypatch.setenv("TGEMS_J10_MODE", "shadow")
    assert run_at(tmp_path, t, doc, diag, cache)[0][2] == doc


def test_pinned_k_inputs_and_artifact(monkeypatch):
    monkeypatch.setattr(winter_fixture, "DAY", date(2027, 1, 2))
    day = winter_fixture.DAY
    cache = winter_fixture.cache()
    cols = ny.features(day, cache, winter_fixture.CONFIG)
    assert len(cols.columns) == 84 and cols.ny_phase.eq(3).all()
    assert cols.ny_rest.eq(1).all() and cols.ny_rel_return.eq(-2).all()
    assert cols.ny_md_06.eq(1).all()
    assert len(ny.raw(day, cache, winter_fixture.CONFIG)) == 24
    ny.load.cache_clear()
    monkeypatch.setattr(ny, "PACKED", "x"*64)
    with pytest.raises(ValueError, match="ny_package"):
        ny.load()


def test_loss_stop_is_daily_and_latched(tmp_path, monkeypatch):
    t, doc, diag, actual, snap, cache = make_day(tmp_path, monkeypatch)
    valid_history(tmp_path, doc, t)
    monkeypatch.setattr(ny, "raw", lambda *args: [24000.] * 24)
    (_, _, public), _ = run_at(tmp_path, t, doc, diag, cache)
    entry = public["d0Refit"]["newYear"]
    pair = public["d0Refit"]["j10"]

    def save_issue(s, decision, rows, observed):
        record = dict(schemaVersion=1, targetDate=str(s.date()), generatedAt=s.isoformat(),
                      inputCutoff=s.isoformat(), sealedAt=s.isoformat(), policy=refit.POLICY,
                      longServed=False, tracking="applied", observations={str(k):v for k,v in observed.items()},
                      versions=dict(TW=tw.POLICY, official=ny.BASE+":"+ny.POLICY, auto=ny.BASE, J10W=jl.POLICY),
                      curves=dict(official=rows, auto=pair["twSeries"], TW=pair["twSeries"],
                                  J10W=pair["longSeries"]), newYear=decision)
        ny.verify_record(record)
        path = tmp_path/issue_audit.ROOT/str(s.date())/s.strftime("%Y%m%d-%H%M%S-%f.json")
        sh_fixture.put(path, dict(record=record, sha256=h1.digest(record)))
        return record

    r = save_issue(t, entry, public["series"], {h:30000 for h in range(7)})
    sh_fixture.put(tmp_path/"forecast"/f"{t.date()}.json", public)
    ob = {h:40000 for h in range(11)}
    later = t.replace(hour=11)
    # Two completed effective targets are not yet sufficient to switch off.
    clock = t.replace(hour=10)
    early = ny.decide(tmp_path, clock, clock.isoformat(), {i:ob[i] for i in range(10)}, {}, cache)
    assert not early["halted"]
    stopped = ny.decide(tmp_path, later, later.isoformat(), ob, {}, cache)
    assert stopped["halted"] and stopped["kRaw"] == []
    assert ny.projected(later, pair["twSeries"], stopped) == pair["twSeries"]
    save_issue(later, stopped, pair["twSeries"], ob)
    # Even if revised observations would remove the loss, the seal wins.
    fresh = deepcopy(doc)
    data = fresh["d0Refit"]
    data["issuedAt"] = later.isoformat()
    data["comparisonSha256"] = refit._winter_digest(data["issuedAt"], fresh["series"], data["referenceSeries"],
                                                    data["baselineSeries"], data["preservedHours"])
    data["trackingSha256"] = h1.digest([data["comparisonSha256"], data["tracking"]])
    data["longSha256"] = jl.proof(fresh, data["j10"])
    sh_fixture.put(tmp_path/"forecast"/f"{t.date()}.json", fresh)
    now = later.replace(hour=13)
    assert ny.decide(tmp_path, now, now.isoformat(), {k:20000 for k in range(13)}, {}, cache)["halted"]
    r["curves"]["official"][10]["forecastMw"] += 1
    with pytest.raises(ValueError):
        ny.verify_record(r)


def test_confirmed_first_and_last_keep_unchanged_rows(tmp_path, monkeypatch):
    from tests.test_forecast_audit import git, save, issue
    root = tmp_path/"history"
    root.mkdir()
    git(root, "init", "-q")
    t, doc, diag, actual, snap, cache = make_day(tmp_path, monkeypatch)
    valid_history(tmp_path, doc, t)
    monkeypatch.setattr(ny, "raw", lambda *args: [24000.] * 24)
    (_, _, public), _ = run_at(tmp_path, t, doc, diag, cache)
    day = t.date()
    save(root/".etl_state.json", {"okDates":[]})
    issue(root, day, t.replace(hour=1), t.replace(hour=1, minute=40))
    shot = root/"forecast_snapshots"/str(day)/t.strftime("%Y-%m-%dT%H-%M-%S-09-00.json")
    updated = {**snap, **public}
    save(shot, updated)
    pair = public["d0Refit"]["j10"]
    record = dict(schemaVersion=1, targetDate=str(day), calendar={"version":"a"*64}, generatedAt=t.isoformat(),
                  inputCutoff=t.isoformat(), sealedAt=t.isoformat(), snapshot=h1.digest(updated),
                  snapshotBlob=git(root, "hash-object", str(shot)), longServed=False, longInterval="ok",
                  policy=refit.POLICY, observations={str(k):30000 for k in range(7)}, tracking="applied",
                  curves=dict(auto=pair["twSeries"], official=public["series"], TW=pair["twSeries"], J10W=pair["longSeries"]),
                  versions=dict(TW=tw.POLICY, auto=ny.BASE, official=ny.BASE+":"+ny.POLICY, J10W=jl.POLICY),
                  errors={}, newYear=public["d0Refit"]["newYear"])
    save(root/issue_audit.ROOT/str(day)/t.strftime("%Y%m%d-%H%M%S-%f.json"),
         dict(record=record, sha256=h1.digest(record)))
    git(root, "add", ".")
    git(root, "commit", "-qm", "trial", at=t+timedelta(minutes=2))
    assert not forecast_audit.report(root, day)["newYearTrial"]
    save(root/".etl_state.json", {"okDates":[str(day)]})
    save(root/"actual"/f"{day}.json", dict(date=str(day), availability="ok", series=[
        dict(ts=f"{day}T{h:02}:00:00+09:00", actualMw=30000, actualSource="observed") for h in range(24)]))
    git(root, "add", ".")
    git(root, "commit", "-qm", "observed", at=t+timedelta(days=1))
    report = forecast_audit.report(root, day)
    score = report["newYearTrial"][str(day)]
    assert score["all"]["rows"] == 24 and score["all"]["targets"] == 12
    assert score["first"]["candidateMinusBaseMae"] == 0
    assert score["closest"]["rows"] == 12 and report["counts"]["nyChangedRows"] == 12
