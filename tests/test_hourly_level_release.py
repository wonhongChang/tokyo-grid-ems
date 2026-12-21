from datetime import timedelta
import json

import pandas as pd
import pytest

from python.forecast import hourly_level as level, hourly_next as h
from scripts import hourly_delivery as delivery
from tests.test_hourly_next_release import inputs, write, DAY as OLD, SHA

DAY = "2026-12-20"
T = h.moment(DAY+"T07:31:50+09:00")


def fixture():
    n,a,s,c = json.loads(json.dumps(inputs()).replace(OLD, DAY))
    s["subhourObservation"] = dict(latestAt=DAY+"T07:20:00+09:00", receivedAt=T.isoformat(),
                                    latestMw=31200, partialMeanMw=31000, sampleCount=5)
    w = pd.DataFrame(dict(ts=pd.date_range(T.replace(hour=6,minute=0,second=0), periods=4, freq="h"),
                          weather_source=["JMA_FORECAST"]*4,temp_c=[5.,6.,7.,8.]))
    return n,a,s,c,w


@pytest.mark.parametrize("fault,reason", [
    ("none","selected"), ("missing","missing"), ("gap","invalid_time"), ("lag","stale"),
    ("future","invalid_time"), ("zero","invalid_demand"), ("notemp","weather"),
    ("weather","weather"), ("history","incomplete"), ("identity","model_error"),
    ("load","model_error"), ("exception","model_error"), ("nan","invalid_output")
])
def test_selection_release(tmp_path, monkeypatch, fault, reason):
    n,a,s,c,w=fixture()
    p=s["subhourObservation"]
    if fault=="missing": s.pop("subhourObservation")
    if fault=="gap": p["sampleCount"]=3
    if fault=="lag": p.update(latestAt=DAY+"T07:10:00+09:00",sampleCount=3)
    if fault=="future": p["receivedAt"]=(T+timedelta(seconds=1)).isoformat()
    if fault=="zero": p["latestMw"]=0
    if fault=="notemp": w=None
    if fault=="weather": w.loc[3,"weather_source"]="observed"
    if fault=="history":
        a["series"].pop(0)
        c["hourlyDiagnostics"][0].pop("actualMw")
    if fault=="identity": monkeypatch.setattr(level,"IDENTITY","other")
    if fault=="load": monkeypatch.setattr(level,"WEIGHTS",tmp_path/"no_model")
    if fault=="exception": monkeypatch.setattr(level,"level_prediction",lambda *a,**kw:1/0)
    if fault=="nan": monkeypatch.setattr(level,"level_prediction",lambda *a,**kw:float("nan"))
    baseline=h.propose(n,a,s,c,h.load_model())
    path=h.seal(tmp_path,n,a,s,c,clock=lambda:T,weather=w,level=True)
    key,r=next(delivery.records(tmp_path,DAY))
    assert all(r[k]==v for k,v in baseline.items())
    choice=r["selection"]
    assert choice["reason"]==reason and choice["fallback"]==(fault!="none")
    assert delivery.selected(r)==(choice["levelMw"] if fault=="none" else baseline["forecastMw"])
    for sub,obj in (("forecast",n),("actual",a),("reports/internal/operational-calibration",c)):
        write(tmp_path/sub/(DAY+".json"),obj)
    write(tmp_path/"status.json",dict(today=dict(date=DAY)))
    proofs=delivery.project(tmp_path,SHA,clock=lambda:T+timedelta(seconds=5))
    assert json.loads((tmp_path/"status.json").read_bytes())["hourlyNext"]["rows"][0]["selection"]==choice
    delivery.remember(tmp_path,dict(hourlyProofs=proofs))
    y=dict(a,series=[dict(ts=r["targetStart"],actualMw=31500)])
    assert delivery.finalized_comparison(tmp_path,DAY,y) is None
    write(tmp_path/".etl_state.json",dict(okDates=[DAY]))
    result=delivery.finalized_comparison(tmp_path,DAY,y)
    assert result["servedMaeMw"]==round(abs(delivery.selected(r)-31500),1)
    assert result["levelTargets"]==int(fault=="none") and result["sampleTargets"]==1
    assert result["fallbackTargets"]==int(fault!="none")
    if fault=="none":
        assert result["matchedLegacyMaeMw"]==result["h1MaeMw"] and result["levelMaeMw"]==result["servedMaeMw"]
    r["selection"]["forecastMw"]+=1
    write(path,dict(record=r,sha256=h.digest(r)))
    with pytest.raises(ValueError,match="origin"):
        list(delivery.records(tmp_path,DAY))


def test_opt_out_and_missed_opportunity(tmp_path,monkeypatch):
    n,a,s,c,w=fixture()
    path=h.seal(tmp_path,n,a,s,c,clock=lambda:T,weather=w)
    assert "selection" not in json.loads(path.read_bytes())["record"]
    monkeypatch.setenv("TGEMS_H1_REGULAR","1")
    monkeypatch.setenv("TGEMS_H1_LEVEL","1")
    s["observationSummary"]["lastObservedActualHour"]=4
    h.regular(tmp_path,n,s,weather=w)
    attempt=next(path.parent.glob("attempt-*.json"))
    assert json.loads(attempt.read_bytes())["issueId"] is None
    assert len(list(delivery.records(tmp_path,DAY)))==1
