from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import base64
import json
import os

import pytest

from python.forecast import innovation as n

pytest.importorskip("nacl.secret")
D = n.FIRST
T = datetime.combine(D, datetime.min.time(), n.JST)
DAY = timedelta(days=1)
MINUTE = timedelta(minutes=1)


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setenv("TGEMS_INNOVATION_BASE", "")
    monkeypatch.setenv("TGEMS_INNOVATION_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("TGEMS_INNOVATION_SHA", "a"*40)
    monkeypatch.setattr(n, "limits", lambda *args: ([0]*24, [100000]*24))


def mark(t):
    return "b"*40 + ":" + str(int(t.timestamp()))


def prepare(out, t, previous, *, gap=False, active=True):
    os.environ["TGEMS_INNOVATION_BASE"] = mark(previous)
    series = [dict(forecastMw=32000, p95LowerMw=31000, p95UpperMw=33000, p99LowerMw=30000,
                   p99UpperMw=34000) for _ in range(24)]
    snap = dict(targetDate=str(t.date()), generatedAt=t.isoformat(), series=series, runType="intraday",
                forecastBuild=dict(series=[dict(forecastMwByStage=dict(raw_lgbm=31800))]*24))
    r = dict(versions=dict(official="control", J10W=n.d0_long.POLICY), longServed=active,
             generatedAt=t.isoformat(), snapshot=n.digest(snap), snapshotBlob="c"*40, tracking="ok",
             observations={str(h):32400 for h in range(t.hour) if not (gap and h == 2)},
             curves=dict(official=series,J10W=series), tempCFromPrevious01=[4.]*47,
             sealedAt=t.isoformat(), inputCutoff=t.isoformat(), policy="baseline", errors={})
    folder = out / n.issue_audit.ROOT / str(t.date())
    folder.mkdir(parents=True, exist_ok=True)
    (folder/t.strftime("%Y%m%d-%H%M%S-%f.json")).write_text(json.dumps(dict(record=r, sha256=n.digest(r))))
    (out/".etl_state.json").write_text('{"okDates":[]}')
    return snap


def publish(root, snap, weather=True):
    t = n.moment(snap["generatedAt"])
    before = n.digest(snap)
    path = n.record(root, snap, {}, weather, (snap["generatedAt"], None), t, clock=lambda:t)
    assert n.digest(snap) == before
    return path


def test_own_only_fresh_agreement_and_native_limit():
    args = (32000, 31900, dict(raw=31800,predicted=32000), dict(predicted=31000))
    assert n.revise(*args, True, 31200, 2, 31000, 32040) == (32040,100,True)
    assert n.revise(*args, False, 31200, 2, 31000, 33000)[0] == 32000
    assert n.revise(*args, True, 30900, 2, 31000, 33000)[0] == 32000
    assert n.revise(*args, True, 30000, 2, 31000, 33000)[0] == 31600
    assert n.recovery_check()


def test_order_same_batch_and_cross_writer(tmp_path, monkeypatch):
    t = T.replace(hour=6, minute=20)
    first = publish(tmp_path,prepare(tmp_path,t,t-MINUTE))
    a, b = t+70*MINUTE,t+80*MINUTE
    monkeypatch.setenv("TOKYO_GRID_EMS_D1_WRITER","windows-etl")
    second = publish(tmp_path,prepare(tmp_path,a,t+MINUTE))
    third = publish(tmp_path,prepare(tmp_path,b,t+MINUTE))
    assert n.read(third)["parent"] == first.stem == n.read(second)["parent"]
    assert n.read(second)["run"] == "windows"
    monkeypatch.setenv("TOKYO_GRID_EMS_D1_WRITER","github-intraday")
    now = T.replace(hour=8,minute=30)
    snap = prepare(tmp_path,now,b+MINUTE)
    path = publish(tmp_path,snap)
    r = n.read(path)
    assert r["run"] == "actions" and r["parent"] == third.stem and r["anchor"] == first.stem
    assert r["points"]["9"]["predicted"] == 32200
    assert r["points"]["11"]["predicted"] == 32000
    assert r["resume"] == [11] and r["innovation"] == 400
    data = path.read_bytes()
    assert set(json.loads(data)) == {"v","sealed"} and n.VERSION.encode() not in data
    assert publish(tmp_path,snap).read_bytes() == data
    later = n.read(publish(tmp_path,prepare(tmp_path,now+5*MINUTE,now+MINUTE)))
    assert not later["fresh"] and not later["points"]["9"]["changed"]
    with pytest.raises(ValueError, match="stale"):
        publish(tmp_path,prepare(tmp_path,now+2*MINUTE,now+MINUTE))
    monkeypatch.setenv("TGEMS_INNOVATION_KEY",base64.b64encode(os.urandom(32)).decode())
    with pytest.raises(ValueError):
        n.read(path)


@pytest.mark.parametrize("fault", ["damaged","foreign","missing","late","gap","weather"])
def test_recovery_or_fallback(tmp_path, fault):
    t = T.replace(hour=6,minute=20)
    p = publish(tmp_path,prepare(tmp_path,t,t-MINUTE))
    if fault == "damaged":
        p.write_bytes(b"broken")
    if fault == "foreign":
        p.write_bytes(n.pack({**n.read(p),"version":"unrelated"}))
    if fault == "missing":
        p.unlink()
    at = t+60*MINUTE
    snap = prepare(tmp_path,at,t+(42 if fault=="late" else 2)*MINUTE,gap=fault=="gap")
    q = n.read(publish(tmp_path,snap,None if fault=="weather" else True))
    point = q["points"]["9"]
    if fault == "late":  # 07:02 Git clock prevents use as an anchor for 07 in the next run.
        q = n.read(publish(tmp_path,prepare(tmp_path,at+70*MINUTE,at+MINUTE)))
        point = q["points"]["9"]
    assert point["fallback"] and point["predicted"] == point["baseline"]
    if fault in {"damaged","foreign","missing"}:
        assert q["state"] == "recovered"
        restored = n.read(publish(tmp_path,prepare(tmp_path,at+70*MINUTE,at+MINUTE)))
        assert restored["state"] == "restored"


def test_concurrent_immutable_midnight_holiday(tmp_path):
    t = T.replace(hour=8,minute=20)
    snap = prepare(tmp_path,t,t-MINUTE)
    with ThreadPoolExecutor(4) as pool:
        futures = [pool.submit(publish,tmp_path,snap) for _ in range(4)]
    assert all(f.exception() is None or isinstance(f.exception(), (ValueError, OSError)) for f in futures)
    assert len(set(f.result() for f in futures if f.exception() is None)) == 1
    paths = list((tmp_path/n.ROOT/str(D)).glob("*.json"))
    assert len(paths)==1 and n.read(paths[0])["state"]=="reset"
    holiday = t.replace(day=28)
    h = n.read(publish(tmp_path,prepare(tmp_path,holiday,holiday-MINUTE,active=False)))
    assert not h["points"] and h["status"]=="holiday"
    restart = t.replace(year=2027,month=1,day=9)
    r = n.read(publish(tmp_path,prepare(tmp_path,restart,restart-MINUTE)))
    assert r["state"]=="reset" and r["parent"] is None
    assert publish(tmp_path,prepare(tmp_path,restart+60*DAY,restart)) is None


def test_own_bands_use_only_prior_confirmed_and_prestart(tmp_path):
    days = []
    (tmp_path/"actual").mkdir()
    for i in range(11):
        t = T.replace(year=2027,month=1,day=10+i,hour=6,minute=20)
        day = str(t.date())
        days.append(day)
        for h in range(6,16):
            now = t.replace(hour=h)
            publish(tmp_path,prepare(tmp_path,now,now-50*MINUTE))
        daily = dict(date=day,availability="ok",series=[dict(ts=f"{day}T{h:02}:00:00+09:00",actualMw=32500)
                                                          for h in range(24)])
        if i==9:
            daily["provisional"]=True
        (tmp_path/"actual"/(day+".json")).write_text(json.dumps(daily))
    (tmp_path/".etl_state.json").write_text(json.dumps({"okDates":days}))
    early = n.calibration(tmp_path,t-9*DAY)
    assert early["status"]=="provisional" and early["days"]==1
    final = n.calibration(tmp_path,t)
    assert final["days"]==9 and final["rows"]==9*14 and final["status"]=="calibrated"
    assert final["radii"]==[500.,500.]
    (tmp_path/"actual"/(days[-1]+".json")).write_text("future")
    assert n.calibration(tmp_path,t)==final


def test_serving_and_four_arms_are_identical_with_and_without_receipt(tmp_path, monkeypatch):
    from functools import partial
    from python.etl import run_batch as batch
    from python.forecast import hourly_next as hourly
    from tests.test_d0_long import issue, DAY as fixture_day, AT, put
    from tests.test_d0_winter import CONFIG

    t = n.moment(AT)
    monkeypatch.setattr(n, "FIRST", t.date())
    monkeypatch.setattr(n.d0_long, "FIRST", t.date())
    monkeypatch.setenv("TGEMS_TRACK_SHADOW", "1")
    monkeypatch.setenv("TGEMS_H1_REGULAR", "1")
    monkeypatch.setenv("TGEMS_J10_MODE", "live")
    monkeypatch.setenv("TGEMS_D0_WINTER", "1")
    monkeypatch.setenv("TOKYO_GRID_EMS_D1_WRITER", "windows-etl")
    monkeypatch.setenv("TGEMS_INNOVATION_BASE", mark(t-MINUTE))
    for module in (n, n.tracking_shadow, n.issue_audit):
        monkeypatch.setattr(module, "record", partial(module.record, clock=lambda:t+MINUTE))
    monkeypatch.setattr(hourly, "regular", lambda *a, **kw: None)
    results = []
    for mode in ("off","on","failed"):
        out = tmp_path/mode
        monkeypatch.setenv("TGEMS_INNOVATION", "0" if mode == "off" else "1")
        if mode == "failed":
            monkeypatch.delenv("TGEMS_INNOVATION_KEY")
        _,_,doc,diag,_,_,_,_,df = issue(out,"live")
        diag.update(modelArtifactSha256=n.d0_long.winter.LONG)
        put(out/"reports/internal/operational-calibration"/(fixture_day+".json"),diag)
        points = list(map(n.d0_long.tw.point,doc["series"]))
        native = n.digest(doc)
        batch._write_forecast_snapshot(out,t.date(),points,CONFIG,"model",AT,"intraday",True,
                                       stage_forecasts={"raw_lgbm":points},published=doc,
                                       h1_weather=df,tracking_times=(AT,AT))
        assert native == n.digest(doc)
        control = n.tracking_shadow.read(next((out/n.tracking_shadow.ROOT).rglob("*.json")))["record"]
        assert control["status"]=="ok" and set(control["curves"])=={"T","TW","TS","TWS"}
        results.append({p.relative_to(out):p.read_bytes() for p in out.rglob("*.json")
                        if not p.is_relative_to(out/n.ROOT)})
        private = list((out/n.ROOT).rglob("*.json"))
        assert len(private) == int(mode=="on")
        if private:
            assert n.read(private[0])["status"]=="ok"
    assert results[0]==results[1]==results[2]
