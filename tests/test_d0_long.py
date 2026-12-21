from copy import deepcopy
from datetime import date, timedelta

import pytest

from python.forecast import d0_long as j, d0_tracking as tw, d0_refit as refit
from python.forecast import hourly_next as h, tracking_shadow as sh
from scripts import sameday_refresh
from tests.test_tracking_shadow import fixture, put, DAY, AT
from tests.test_d0_winter import CONFIG


def test_season_and_interruption():
    for d in ("2026-12-22","2026-12-27","2027-01-09","2027-02-28"):
        assert j.allowed(date.fromisoformat(d))
    for d in ("2026-12-21","2026-12-28","2027-01-04","2027-01-08","2027-03-01"):
        assert not j.allowed(date.fromisoformat(d))


def test_contract_and_candidate_package(monkeypatch):
    model = j.winter.load(CONFIG, long_window=True).model
    assert model.model_q50.booster_.feature_name() == j.winter._BASE + j.winter._EXTRA
    monkeypatch.setattr(j.winter, "LONG_PACKED", "f"*64)
    with pytest.raises(ValueError, match="winter_package"):
        j.winter.load(CONFIG, long_window=True)
    assert j.winter.load(CONFIG).model.is_compatible()


def issue(root, mode):
    a,b,result,snap,actual,diag,df = fixture(root)
    result[2]["intervalCalibration"] = dict(issuedAt=AT, availability="ok")
    incumbent, cal = tw.serve(root, result, diag, df, enabled=True)
    cand = deepcopy(result)
    cand[2]["model"]["artifactSha256"] = j.winter.LONG
    cand[2]["intervalCalibration"] = dict(issuedAt=AT, availability="insufficient_history")
    cand[2]["series"] = [tw.forecast_to_dict(tw.shift(x, -350)) for x in cand[0]]
    cand[2]["series"][0]["forecastMw"] += 30
    other = deepcopy(diag)
    for r in other["hourlyDiagnostics"]:
        r.update(postCalibrationForecastMw=30150, preCalibrationForecastMw=30150)
    put(root / "forecast" / (DAY+".json"), a)
    selected, newdiag, active = j.pair(root, cand, other, incumbent, cal, df, mode)
    doc = selected[2]
    return a, b, doc, newdiag, incumbent[2], actual, snap, active, df


@pytest.mark.parametrize("mode", ["live", "shadow"])
def test_independent_controls_and_h1(tmp_path, monkeypatch, mode):
    monkeypatch.setattr(j, "FIRST", date.fromisoformat(DAY))
    a,b,doc,diag,tw_doc,actual,snap,active,df = issue(tmp_path, mode)
    assert active == (mode=="live")
    pair = doc["d0Refit"]["j10"]
    assert j.control(doc) == tw_doc
    assert refit.reference_rows(doc) == a["series"]
    assert refit.baseline_rows(doc) == b["series"]
    assert tw.winter_rows(doc) == tw_doc["d0Refit"]["tracking"]["winterSeries"]
    assert j.own(doc)[11] != tw.winter_rows(doc)[11]
    assert j.own(doc, carry=True) == pair["preW"][7:]
    assert doc["series"][:7] == tw_doc["series"][:7]
    assert pair["longSeries"][12] != pair["twSeries"][12]
    assert doc["series"] == pair["longSeries" if active else "twSeries"]
    artifact = j.winter.LONG if active else j.winter.ARTIFACT
    diag.update(modelArtifactSha256=artifact)
    snap.update(doc)
    snap["forecastBuild"]["series"][8]["forecastMwByStage"]["pre_calibration"] = diag["hourlyDiagnostics"][8]["preCalibrationForecastMw"]
    assert sameday_refresh.preview_artifact(doc, 4, prestart_only=False) == artifact
    with pytest.raises(ValueError):
        sameday_refresh.preview_artifact(doc,14,prestart_only=True)
    links = h.propose(doc,actual,snap,diag,h.load_model())
    assert links["championMw"] == doc["series"][8]["forecastMw"]
    assert links["h1ReferenceMw"] == a["series"][8]["forecastMw"]
    put(tmp_path/"reports/internal/operational-calibration"/(DAY+".json"),diag)
    t=h.moment(AT)
    ledger=sh.record(tmp_path,doc,snap,df,(AT,AT),clock=lambda:t+timedelta(seconds=1))
    record=sh.read(ledger)["record"]
    assert record["status"]=="ok" and record["servedArtifact"] == artifact
    assert record["curves"]["TW"][8]==tw_doc["series"][8]["forecastMw"]
    assert record["post"][8]==30500 and record["pre"][8]==30200
    pair["preW"][8]["forecastMw"] += 1
    with pytest.raises(ValueError,match="invalid_long_contract"):
        refit.reference_rows(doc)


def test_temporal_guard_and_legacy(tmp_path,monkeypatch):
    _,_,doc,*_ = issue(tmp_path, "live")
    assert not doc["d0Refit"]["j10"]["served"]
    assert j.own(j.control(doc))==[]
    doc["d0Refit"]["j10"]["served"] = True
    with pytest.raises(ValueError):
        j.own(doc)
