import json
from copy import deepcopy
from datetime import timedelta

import pytest

from python.forecast import tracking_shadow as sh, hourly_next as h, d0_tracking as tw
from scripts import tracking_monitor as monitor
from scripts.public_artifact_security import prepare
from tests.test_d0_refit import winter_issue, DAY, AT
from tests.test_d0_winter import cache


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf8")


def fixture(root):
    a,b,t,s,actual = winter_issue()
    actual["series"]=actual["series"][:7]
    put(root/"actual"/(DAY+".json"),actual)
    diag = dict(date=DAY,generatedAt=AT, modelArtifactSha256=sh.refit.winter.ARTIFACT,
                hourlyDiagnostics=[dict(ts=r["ts"],postCalibrationForecastMw=30500,preCalibrationForecastMw=30200,
                                        forecastMwByStage=dict(raw_lgbm=30100)) for r in t["series"]])
    for r,x in zip(diag["hourlyDiagnostics"],actual["series"]):
        r.update(x)
    result = (list(map(tw.point,t["series"])),"model",t)
    return a,b,result,s,actual,diag,cache().assign(weather_source="JMA_FORECAST")


def test_tracking_control_and_interval_integrity(tmp_path):
    a,b,r,s,actual,diag,df = fixture(tmp_path)
    t=deepcopy(r[2])
    (fc,_,doc),new=tw.serve(tmp_path,r,diag,df,enabled=True)
    assert doc["model"]["tracking"]=="applied" and r[2]==t
    assert doc["series"][:8]==t["series"][:8] and doc["series"][14:]==t["series"][14:]
    assert doc["series"][8]!=t["series"][8]
    assert tw.winter_rows(doc)==t["series"]
    assert sh.refit.baseline_rows(doc)==b["series"] and sh.refit.legacy_rows(doc)==a["series"]
    for p,q in zip(doc["series"],t["series"]):
        for k in h.BANDS:
            assert p[k]-p["forecastMw"]==pytest.approx(q[k]-q["forecastMw"])
    assert doc["peak"]==tw.peak_of_forecasts(fc)
    m=h.load_model()
    x=h.propose(t,actual,s,diag,m)
    y=h.propose(doc,actual,{**s,**doc},new,m)
    assert x["forecastMw"]==y["forecastMw"] and x["bands"]==y["bands"]
    assert x["championMw"]!=y["championMw"]==fc[8].forecast_mw
    from python.eval import replay_departure
    replay=replay_departure.replay(tw.load(),h.moment(AT),{**s,**doc},doc,actual,new,df)
    assert replay["points"][0]["controlMw"]==30500
    assert replay["points"][0]["championMw"]==replay["points"][0]["candidateMw"]
    put(tmp_path/".etl_state.json",dict(okDates=[DAY]))
    put(tmp_path/f"forecast_snapshots/{DAY}/tracked.json",{**s,**doc})
    pair=sh.refit.retained_comparison(tmp_path,DAY,winter_issue()[-1])
    assert (pair["refitMaeMw"],pair["referenceMaeMw"])==(500,200)
    put(tmp_path/"forecast"/(DAY+".json"),doc)
    assert tw.serve(tmp_path,r,diag,df,enabled=False)[0][2]==t
    doc["d0Refit"]["tracking"]["winterSeries"][8]["forecastMw"]+=1
    with pytest.raises(ValueError):
        sh.refit.reference_rows(doc)


def test_fallbacks_and_no_future(tmp_path,monkeypatch):
    _,_,r,_,actual,diag,df=fixture(tmp_path)
    monkeypatch.setattr(tw,"load",lambda:1/0)
    out=tw.serve(tmp_path,r,diag,df,enabled=True)[0][2]
    assert out["series"]==r[2]["series"] and out["model"]["tracking"]=="fallback_ZeroDivisionError"
    actual["series"][-1]["ts"]=AT
    put(tmp_path/"actual"/(DAY+".json"),actual)
    assert tw.serve(tmp_path,r,diag,df,enabled=True)[0][2]["model"]["tracking"]=="fallback_ValueError"
    with pytest.raises(ValueError):
        tw.package("departure-w.json.gz","0"*64)


def test_pulse_and_real_previous_only():
    t=h.moment(AT)
    sub=dict(receivedAt=AT,latestAt=AT.replace("32:","25:"),latestMw=35100,partialMeanMw=34200,sampleCount=6)
    obs={6:33000,5:32000}
    y,why=sh.pulse(t,obs,sub)
    assert why=="valid" and 1000<=y<=100000
    assert sh.pulse(t,obs,dict(sub,sampleCount=7))[0] is None
    assert sh.pulse(t,obs,dict(sub,receivedAt=(t+timedelta(seconds=1)).isoformat()))[0] is None
    assert sh.pulse(t,obs,None)[0] is None
    curves=dict(T=[30000.]*24,TW=[30800.]*24)
    assert sh.mix(curves,7,y,None)["TWS"]==curves["TW"]
    out=sh.mix(curves,7,y,dict(record=dict(curves=curves)))
    assert out["TS"][:8]==curves["T"][:8] and out["TWS"][8]!=curves["TW"][8]


def test_issue_commit_cutoff_and_pages_filter(tmp_path,monkeypatch):
    root=tmp_path/"web/dist"
    _,_,r,s,actual,diag,df=fixture(root)
    (_,_,doc),new=tw.serve(root,r,diag,df,enabled=True)
    put(root/"reports/internal/operational-calibration"/(DAY+".json"),new)
    t=h.moment(AT)
    monkeypatch.setenv("TOKYO_GRID_EMS_D1_WRITER","windows-etl")
    def save(snap):
        return sh.record(root,doc,snap,df,(AT,None),clock=lambda:t+timedelta(seconds=2))
    snap={**s,**doc}
    path=save(snap)
    assert path==save(snap)
    assert sh.read(path)["record"]["status"]=="ok"
    with pytest.raises(ValueError,match="collision"):
        save(dict(snap,runType="etl"))
    day=t.date()
    commit={path.relative_to(root).as_posix():("a"*40,t.replace(hour=8))}
    put(root/".etl_state.json",dict(okDates=[]))
    assert "scores" not in monitor.report(root,commit,day,day)
    put(root/".etl_state.json",dict(okDates=[DAY]))
    actual["series"]=winter_issue()[-1]["series"]
    put(root/"actual"/(DAY+".json"),actual)
    res=monitor.report(root,commit,day,day)
    assert res["schedule"]["succeeded"]==1
    assert res["scores"]["all"]["rows"]==15 and res["schedule"]["counts"]["lateRows"]==1
    assert res["scores"]["eligible"]["rows"]==0 and res["decision"]=="insufficient"
    json.dumps(res,allow_nan=False)
    (root/"index.html").write_text("test")
    prepare(root,pages=True)
    assert not path.exists() and (root/"actual"/(DAY+".json")).exists()


def test_schedule_and_issuance_independent_from_pages():
    import yaml
    from pathlib import Path

    cfg=yaml.safe_load(Path(".github/workflows/intraday.yml").read_bytes())
    assert set(sh.SCHEDULE)=={r["cron"] for r in cfg[True]["schedule"]}
    job=cfg["jobs"]["tracking-audit"]
    assert job["permissions"]=={"contents":"read"} and job["continue-on-error"]
    assert job["needs"]=="update-today"
    assert "tracking-audit" not in cfg["jobs"]["recover"]["needs"]
    assert sh.schedule(h.moment(AT),"windows-etl",None).endswith("07:30:00+09:00")
    assert sh.schedule(h.moment(AT),"github-intraday","20 21 * * *") is None
    assert sh.schedule(h.moment(AT),"github-manual-etl",None) is None


def test_audit_first_addition_and_modification(tmp_path):
    import subprocess
    def git(*args):
        return subprocess.check_output(["git","-C",str(tmp_path),"-c","user.name=test",
                                        "-c","user.email=test@example.invalid","-c","commit.gpgsign=false",*args])
    git("init","-q")
    path=tmp_path/sh.ROOT/DAY/"a.json"
    put(path,{"example":1})
    git("add",".")
    git("commit","-qm","fixture")
    head,proofs=monitor.evidence(tmp_path)
    assert proofs[path.relative_to(tmp_path).as_posix()][0]==head
    put(path,{"example":2})
    git("commit","-am","fixture update")
    with pytest.raises(ValueError,match="append-only"):
        monitor.evidence(tmp_path)
