from copy import deepcopy
from datetime import date
import json
from pathlib import Path

import pytest
import yaml

from python.forecast import d0_refit as d, hourly_next as h
from python.forecast.rolling_interval_calibration import build_lead_conformal_profile


DAY = "2026-12-21"
AT = DAY + "T07:32:00+09:00"
CFG = yaml.safe_load(Path("config.yaml").read_bytes())


def issue():
    points = [dict(ts=f"{DAY}T{i:02d}:00:00+09:00", forecastMw=31100, p95LowerMw=29900,
                   p95UpperMw=33000, p99LowerMw=28500, p99UpperMw=35000) for i in range(24)]
    a = dict(date=DAY, availability="ok", model=dict(artifactSha256=h.NATIVE),
             servingPolicyFingerprint=h.POLICY, series=points)
    b = deepcopy(a)
    b["model"]["artifactSha256"] = d.ARTIFACT
    for row in b["series"][7:]:
        row["forecastMw"] = 30200
    d.attach(b, a, AT, range(7))
    snapshot = dict(**deepcopy(b), targetDate=DAY, generatedAt=AT, runType="intraday",
                    observationSummary=dict(lastObservedActualHour=6),
                    forecastBuild=dict(series=[dict(forecastMwByStage=dict(raw_lgbm=30100, pre_calibration=30200))
                                               for _ in points]))
    actual = dict(date=DAY, availability="ok",
                  series=[dict(ts=r["ts"], actualMw=30000, actualSource="observed") for r in points])
    return a, b, snapshot, actual


def test_pinned_artifact_and_contract(tmp_path, monkeypatch):
    assert d.load(CFG).is_compatible()
    with pytest.raises(ValueError, match="config_contract"):
        d.load({})
    monkeypatch.setattr(d, "WEIGHTS", tmp_path / "bad.gz")
    d.WEIGHTS.write_bytes(b"not a model")
    with pytest.raises(ValueError, match="refit_package"):
        d.load(CFG)


def test_midday_rollback_keeps_public_past_and_independent_overnight_anchor():
    a, b, _, _ = issue()
    first = deepcopy(a)
    first["series"][:20] = b["series"][:20]
    d.keep_control(b, first, set(range(20)))
    assert first["series"][:20] == b["series"][:20]
    assert d.legacy_rows(first) == a["series"]
    again = deepcopy(first)
    del again["d0Carry"]
    d.keep_control(first, again, set(range(22)))
    assert d.legacy_rows(again) == a["series"]
    again["d0Carry"]["referenceSeries"][8]["forecastMw"] += 1
    with pytest.raises(ValueError, match="carry_contract"):
        d.legacy_rows(again)


def test_same_h1_input_different_main_curve():
    a, b, s, actual = issue()
    actual["series"] = actual["series"][:7]
    cal = dict(date=DAY, generatedAt=AT, modelArtifactSha256=d.ARTIFACT,
               hourlyDiagnostics=[dict(**pt, postCalibrationForecastMw=30200, preCalibrationForecastMw=30200,
                                       forecastMwByStage=dict(raw_lgbm=30100))
                                  for pt in actual["series"] + [dict(ts=r["ts"]) for r in b["series"][7:]]])
    model = h.load_model()
    after = h.propose(b, actual, s, cal, model)
    s_old = {**s, **a}
    del s_old["d0Refit"]
    cal_old = deepcopy(cal)
    cal_old["hourlyDiagnostics"][8]["postCalibrationForecastMw"] = 31100
    before = h.propose(a, actual, s_old, cal_old, model)
    assert after["forecastMw"] == before["forecastMw"] and after["bands"] == before["bands"]
    assert after["championMw"] == 30200 and after["h1ReferenceMw"] == before["championMw"] == 31100
    cal["modelArtifactSha256"] = h.NATIVE
    assert h.propose(b, actual, s, cal, model) is None


@pytest.mark.parametrize("mutate", ["version", "target", "control", "point", "stamp", "policy"])
def test_reject_tampering(mutate):
    _, b, s, _ = issue()
    if mutate == "version":
        s["model"]["version"] = "unregistered"
    if mutate == "target":
        s["targetDate"] = "2026-12-22"
    if mutate == "control":
        s["d0Refit"]["referenceSeries"][8]["forecastMw"] += 1
        b["d0Refit"] = s["d0Refit"]
    if mutate == "point":
        s["series"][8]["forecastMw"] += 1
        b["series"] = s["series"]
    if mutate == "stamp":
        s["generatedAt"] = DAY + "T08:32:00+09:00"
    if mutate == "policy":
        s["servingPolicyFingerprint"] = b["servingPolicyFingerprint"] = "other"
    with pytest.raises(ValueError):
        d.verified_pair(b,s)


def test_separate_interval_histories_and_retained_report(tmp_path):
    a, _, snap, actual = issue()
    def write(name, obj):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj), encoding="utf8")
    write(".etl_state.json", dict(okDates=[]))
    write(f"actual/{DAY}.json", actual)
    write(f"forecast_snapshots/{DAY}/b.json", snap)
    assert d.retained_comparison(tmp_path, DAY, actual) is None
    write(".etl_state.json", dict(okDates=[DAY]))
    result = d.retained_comparison(tmp_path, DAY, actual)
    assert result["sampleTargets"] == 16
    assert result["refitMaeMw"] == 200 and result["referenceMaeMw"] == 1100
    def q(key):
        p = build_lead_conformal_profile(tmp_path, date(2026,12,23), CFG, "2026-12-23T07:32:00+09:00", key)
        return p["servedTarget"]["detailsByHour"]["8"]["groups"]["all_regime"]["quantileMw"]
    assert q(h.NATIVE) == 1100 and q(d.ARTIFACT) == 200
    write(f"forecast_snapshots/{DAY}/b.json", dict(**a,generatedAt=AT,targetDate=DAY))
    assert q(d.ARTIFACT) == 1100 and q("unrelated") is None
