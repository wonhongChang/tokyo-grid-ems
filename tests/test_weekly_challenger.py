"""Recovery, weekly reviews and operational prediction must stay separate."""
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
import yaml

from python.eval import weekly_challenger as weekly
from python.eval.promotion_routes import Scope, screen


def _pairs(days=21, old=1100, new=900):
    pairs = []
    for n in range(days):
        d = date(2026, 11, 1) + timedelta(days=n)
        pairs.append(dict(date=d, hour=9, issuedAt=f"{d}T08:25:00+09:00", horizon="H1",
                          actual=30000, originSha=str(n), incumbent=dict(predicted=30000+old),
                          challenger=dict(predicted=30000+new)))
    return pairs


def _general(rows, **kwargs):
    return screen(rows, horizon="H1", route="general", expected_days=21, intervals=False, **kwargs)


def test_independent_routes_and_required_sample_counts():
    rows = _pairs(14)
    assert screen(rows, horizon="H1", route="refresh", same_contract=True, intervals=False,
                  expected_days=14)["decision"] == "eligible_for_approval"
    with pytest.raises(ValueError, match="contract"):
        screen(rows, horizon="H1", route="refresh", expected_days=14)
    assert _general(rows)["decision"] == "insufficient"
    assert _general([])["decision"] == "insufficient"
    assert _general(_pairs())["decision"] == "eligible_for_approval"
    assert _general(_pairs(new=1081))["decision"] == "hold"
    assert screen([], horizon="D0", route="emergency", expected_days=0)["decision"] == "use_recovery_gate"


def test_partial_scope_preserves_all_expected_rows_and_refuses_future_information():
    rows = _pairs(23)
    rule = Scope(datetime.fromisoformat("2026-10-30T00:00:00+09:00"),
                 months=(11,), hours=(9,), max_temp_c=5.0, weather=("cold",), requires_signal=True)
    for row in rows:
        row["inputs"] = dict(receivedAt=row["issuedAt"], temperatureC=4, weather="cold", available=True)
    rows[0]["inputs"]["receivedAt"] = "2026-11-01T08:25:01+09:00"
    rows[1]["challenger"] = None
    result = screen(rows, horizon="H1", route="general", expected_days=23, intervals=False, scope=rule)
    assert result["selectedHours"] == 21
    assert result["operational"]["overall"]["hours"] == 23
    assert result["absoluteErrorSavedMw"] == 4200
    assert result["maeGainPct"] < result["selectedGainPct"]
    with pytest.raises(ValueError, match="registered"):
        _general(rows[:21], scope=Scope(datetime.fromisoformat(rows[0]["issuedAt"])))


def test_drift_is_evaluated_with_realized_error_not_an_automatic_failure():
    result = _general(_pairs(old=-3000))
    assert result["decision"] == "independent_review"
    assert result["drift"]["largeHelped"] == 21
    assert result["drift"]["largeHarmed"] == 0
    bad = _pairs()
    bad[0]["challenger"]["predicted"] = 34000
    result = _general(bad)
    assert result["absoluteErrorSavedMw"] > 0
    assert "maximum_loss_limit" in result["reasons"]
    assert result["drift"]["largeHarmed"] == 1
    assert result["decision"] == "hold"


def test_interval_width_and_coverage_cannot_be_hidden_by_point_gain():
    rows = _pairs()
    for r in rows:
        r["incumbent"].update(p95Lower=29900, p95Upper=31500, p99Lower=29800, p99Upper=31600)
        r["challenger"].update(p95Lower=30100, p95Upper=32500, p99Lower=29700, p99Upper=32600)
    result = screen(rows, horizon="H1", route="general", expected_days=21)
    assert "coverage_loss_over_3pp" in result["reasons"]
    assert "width_growth_over_10pct" in result["reasons"]


@pytest.mark.parametrize("change", [dict(issuedAt="2026-11-01T09:00:00+09:00"),
                                     dict(actual=np.nan), dict(horizon="H2"),
                                     dict(challenger=dict(predicted=np.inf))])
def test_invalid_evidence_cannot_pass(change):
    rows = _pairs()
    rows[0].update(change)
    with pytest.raises(ValueError):
        _general(rows)
    with pytest.raises(ValueError):
        _general(_pairs() + _pairs(1))


def test_pickle_fails_before_deserialization(monkeypatch):
    monkeypatch.setattr(weekly, "_read", lambda *a: {"artifactSha256": weekly.ARTIFACT})
    monkeypatch.setattr(weekly, "_git", lambda *a, **kw: b"wrong")
    monkeypatch.setattr(weekly.joblib, "load", lambda *a: pytest.fail("deserialized untrusted data"))
    with pytest.raises(ValueError, match="unapproved"):
        weekly._incumbent(None, "sha", {})


def test_training_respects_cutoff_and_confirmation(monkeypatch):
    cache = pd.DataFrame({
        "ts": pd.date_range("2026-12-17", periods=120, tz=weekly.JST, freq="h"),
        "actual_mw": 30000,
        "actual_source": "observed",
    })
    cache.loc[3, "actual_source"] = "tepco_forecast_fallback"
    monkeypatch.setattr(weekly, "_read", lambda *a: {"okDates": [
        "2026-12-17", "2026-12-19", "2026-12-20", "2026-12-21"]})
    monkeypatch.setattr(weekly, "_cache_at", lambda *a: cache)
    result = weekly._finalized(None, "sha", date(2026, 12, 21))
    assert len(result) == 48
    assert set(result.ts.dt.day) == {19, 20}
    with pytest.raises(ValueError, match="stale"):
        weekly._finalized(None, "sha", date(2026, 12, 26))


def test_workflow_cannot_publish():
    path = weekly.ROOT / ".github/workflows/weekly-challenger.yml"
    text = path.read_text(encoding="utf8")
    workflow = yaml.safe_load(text)
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow[True]["schedule"] == [{"cron": "45 2 * * 1"}]
    assert "python -m python.eval.weekly_challenger" in text
    assert workflow[True]["workflow_dispatch"]["inputs"]["shadow_only"]["default"] is False
    fit, = [s for s in workflow["jobs"]["review"]["steps"] if "python -m python.eval.weekly_challenger" in s.get("run","")]
    assert fit["if"] == "github.event_name == 'schedule' || !inputs.shadow_only"
    assert "git push" not in text and "run_batch" not in text
    assert "persist-credentials: false" in text and "if: always()" in text


@pytest.mark.parametrize("horizon", ["D-1", "H2"])
def test_mislabeled_targets_are_rejected(horizon):
    rows = _pairs()
    for r in rows:
        r["horizon"] = horizon
    with pytest.raises(ValueError, match="horizon"):
        screen(rows, horizon=horizon, route="general", expected_days=21, intervals=False)


def test_cache_proxy_masks_demand_including_same_day_and_later():
    cache = pd.DataFrame({
        "ts": pd.date_range("2026-12-17", periods=72, tz=weekly.JST, freq="h"),
        "actual_mw": 30000.0, "actual_source": "observed",
    })
    d = date(2026, 12, 18)
    for issue in ("2026-12-18T08:30:00+09:00", "2026-12-17T17:30:00+09:00"):
        result = weekly._origin_inference_cache(cache, d, issue)
        cutoff = min(pd.Timestamp(d, tz=weekly.JST), pd.Timestamp(issue).floor("h"))
        assert result.loc[result.ts >= cutoff, "actual_mw"].isna().all()
        assert result.loc[result.ts < cutoff, "actual_mw"].notna().all()


def test_training_artifact_excludes_non_model_config(tmp_path, monkeypatch):
    training = pd.DataFrame({"ts": [pd.Timestamp("2026-12-20", tz=weekly.JST)]})
    monkeypatch.setattr(weekly, "_finalized", lambda *args: training)
    seen = {}

    class Model:
        def save(self, path):
            path.write_bytes(b"fixture")

    def build(champion, data, config):
        seen.update(config)
        return Model()

    monkeypatch.setattr(weekly, "build_candidate", build)
    monkeypatch.setattr(weekly, "hourly_estimator_fingerprints", lambda x: {})
    weekly._fit(None, (training.ts[0], "sha"), None, {"sensitive": "not-model"}, tmp_path, "example")
    assert set(seen) == {"forecast", "weather_features", "interval_calibration"}
    assert "not-model" not in (tmp_path / "example.json").read_text()
