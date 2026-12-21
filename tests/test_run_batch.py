"""Tests for python/etl/run_batch.py utility functions."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from python.forecast.baseline import HourlyForecast
from python.etl.run_batch import (
    _apply_actual_json_latest_fallback,
    _finalize_previous_actual_json_fallbacks,
    _apply_intraday_residual_correction,
    _apply_weather_forecast_bias_correction,
    _champion_health,
    _extend_cache_with_forecast_weather,
    _freeze_observed_forecast_hours,
    _inject_today_actuals,
    _load_or_promote_lgbm,
    _load_existing_forecast,
    _last_model_evaluation,
    _model_retrain_due,
    _recovery_shadow_candidate_state,
    _recovery_shadow_evidence,
    _reserve_risk_severity_from_alerts_payload,
    _write_forecast_snapshot,
    _write_operational_calibration_snapshot,
    build_actual_json,
    build_alerts_json,
    build_forecast_json,
    build_status_json,
    compute_missing_days,
    discover_csv_files,
    extract_day_summary,
    load_hourly_cache,
    save_hourly_cache,
)
from python.tepc_parser import TepcoDailyParsed

JST = ZoneInfo("Asia/Tokyo")


# ── build_actual_json ────────────────────────────────────────────────────────

def _make_hourly_df(n: int = 24) -> pd.DataFrame:
    base = pd.Timestamp("2024-01-01", tz=JST)
    rows = [
        {
            "ts": base + pd.Timedelta(hours=h),
            "actual_mw": 30000.0 + h * 100,
            "usage_pct": 85.0,
            "supply_mw": 35000.0,
        }
        for h in range(n)
    ]
    return pd.DataFrame(rows)


def test_build_actual_json_structure():
    result = build_actual_json(date(2024, 1, 1), _make_hourly_df())
    assert result["date"] == "2024-01-01"
    assert result["timezone"] == "Asia/Tokyo"
    assert result["availability"] == "ok"
    assert len(result["series"]) == 24


def test_build_actual_json_series_keys():
    result = build_actual_json(date(2024, 1, 1), _make_hourly_df())
    point = result["series"][0]
    assert set(point.keys()) == {"ts", "actualMw", "tepcoForecastMw", "usagePct", "supplyMw"}


def test_build_actual_json_ts_format():
    result = build_actual_json(date(2024, 1, 1), _make_hourly_df())
    ts = result["series"][0]["ts"]
    assert ts.endswith("+09:00")
    assert ts.startswith("2024-01-01T00:00:00")


def test_build_actual_json_mw_values():
    result = build_actual_json(date(2024, 1, 1), _make_hourly_df())
    assert result["series"][0]["actualMw"] == 30000.0
    assert result["series"][0]["supplyMw"] == 35000.0
    assert result["series"][0]["usagePct"] == 85.0


def test_build_actual_json_nan_becomes_none():
    df = _make_hourly_df()
    df.loc[0, "actual_mw"] = float("nan")
    result = build_actual_json(date(2024, 1, 1), df)
    assert result["series"][0]["actualMw"] is None


def test_build_actual_json_sorted_by_ts():
    df = _make_hourly_df().sample(frac=1, random_state=42)  # shuffle
    result = build_actual_json(date(2024, 1, 1), df)
    ts_list = [p["ts"] for p in result["series"]]
    assert ts_list == sorted(ts_list)


def test_build_actual_json_skips_nat_rows():
    df = _make_hourly_df()
    df.loc[0, "ts"] = pd.NaT
    result = build_actual_json(date(2024, 1, 1), df)
    assert len(result["series"]) == 23


# ── hourly cache ─────────────────────────────────────────────────────────────

def test_save_hourly_cache_prefers_actual_rows_over_virtual_rows(tmp_path):
    ts = pd.Timestamp("2024-01-01T00:00:00+09:00")
    cache = pd.DataFrame([
        {
            "ts": ts,
            "actual_mw": float("nan"),
            "forecast_mw": float("nan"),
            "usage_pct": float("nan"),
            "supply_mw": float("nan"),
            "temp_c": 9.0,
            "apparent_temp_c": 8.0,
        },
        {
            "ts": ts,
            "actual_mw": 20_000.0,
            "forecast_mw": 19_800.0,
            "usage_pct": 80.0,
            "supply_mw": 25_000.0,
            "temp_c": 8.5,
            "apparent_temp_c": 7.5,
        },
    ])

    save_hourly_cache(tmp_path, cache)
    result = load_hourly_cache(tmp_path)

    assert len(result) == 1
    assert result["actual_mw"].iloc[0] == pytest.approx(20_000.0)
    assert result["forecast_mw"].iloc[0] == pytest.approx(19_800.0)
    assert result["temp_c"].iloc[0] == pytest.approx(8.5)
    assert result["apparent_temp_c"].iloc[0] == pytest.approx(7.5)


def test_extend_cache_refreshes_existing_virtual_forecast_weather(monkeypatch):
    ts = pd.Timestamp("2024-01-02T12:00:00+09:00")
    cache = pd.DataFrame([{
        "ts": ts,
        "actual_mw": float("nan"),
        "forecast_mw": float("nan"),
        "usage_pct": float("nan"),
        "supply_mw": float("nan"),
        "temp_c": 24.5,
        "apparent_temp_c": 25.5,
        "humidity_pct": 60.0,
        "discomfort_index": 72.0,
    }])
    weather = pd.DataFrame({
        "ts": [ts],
        "temp_c": [21.8],
        "apparent_temp_c": [20.8],
        "humidity_pct": [88.0],
        "discomfort_index": [74.1],
    })
    monkeypatch.setattr(
        "python.etl.fetch_weather.fetch_forecast_temps",
        lambda days=3: weather,
    )

    result = _extend_cache_with_forecast_weather(cache, days=3)

    assert len(result) == 1
    assert result["temp_c"].iloc[0] == pytest.approx(21.8)
    assert result["apparent_temp_c"].iloc[0] == pytest.approx(20.8)
    assert result["humidity_pct"].iloc[0] == pytest.approx(88.0)
    assert result["discomfort_index"].iloc[0] == pytest.approx(74.1)


def test_extend_cache_keeps_historical_actual_weather(monkeypatch):
    ts = pd.Timestamp("2024-01-02T12:00:00+09:00")
    cache = pd.DataFrame([{
        "ts": ts,
        "actual_mw": 30_000.0,
        "forecast_mw": 29_500.0,
        "usage_pct": 80.0,
        "supply_mw": 36_000.0,
        "temp_c": 24.5,
        "apparent_temp_c": 25.5,
        "humidity_pct": 60.0,
        "discomfort_index": 72.0,
    }])
    weather = pd.DataFrame({
        "ts": [ts],
        "temp_c": [21.8],
        "apparent_temp_c": [20.8],
        "humidity_pct": [88.0],
        "discomfort_index": [74.1],
    })
    monkeypatch.setattr(
        "python.etl.fetch_weather.fetch_forecast_temps",
        lambda days=3: weather,
    )

    result = _extend_cache_with_forecast_weather(cache, days=3)

    assert len(result) == 1
    assert result["actual_mw"].iloc[0] == pytest.approx(30_000.0)
    assert result["temp_c"].iloc[0] == pytest.approx(24.5)
    assert result["apparent_temp_c"].iloc[0] == pytest.approx(25.5)
    assert result["humidity_pct"].iloc[0] == pytest.approx(60.0)
    assert result["discomfort_index"].iloc[0] == pytest.approx(72.0)


def test_extend_cache_refreshes_actual_weather_from_amedas(monkeypatch):
    ts = pd.Timestamp("2026-07-26T12:00:00+09:00")
    cache = pd.DataFrame([{
        "ts": ts,
        "actual_mw": 34_000.0,
        "actual_source": "observed",
        "forecast_mw": 33_800.0,
        "usage_pct": 80.0,
        "supply_mw": 42_000.0,
        "temp_c": 30.5,
        "apparent_temp_c": 33.0,
        "humidity_pct": 55.0,
        "discomfort_index": 79.0,
        "weather_source": "JMA_FORECAST",
    }])
    weather = pd.DataFrame({
        "ts": [ts],
        "temp_c": [31.2],
        "apparent_temp_c": [34.8],
        "humidity_pct": [61.0],
        "discomfort_index": [81.2],
        "weather_source": ["AMEDAS_ACTUAL"],
    })
    monkeypatch.setattr(
        "python.etl.fetch_weather.fetch_forecast_temps",
        lambda days=3: weather,
    )

    result = _extend_cache_with_forecast_weather(cache, days=3)

    assert result["temp_c"].iloc[0] == pytest.approx(31.2)
    assert result["apparent_temp_c"].iloc[0] == pytest.approx(34.8)
    assert result["humidity_pct"].iloc[0] == pytest.approx(61.0)
    assert result["weather_source"].iloc[0] == "AMEDAS_ACTUAL"


def test_weather_forecast_bias_correction_raises_near_term_morning_forecast(monkeypatch):
    base = pd.Timestamp("2024-01-02T08:00:00+09:00")
    cache = pd.DataFrame([{
        "ts": base + pd.Timedelta(hours=i),
        "actual_mw": float("nan"),
        "forecast_mw": float("nan"),
        "usage_pct": float("nan"),
        "supply_mw": float("nan"),
        "temp_c": 20.0,
        "apparent_temp_c": 19.0,
    } for i in range(6)])
    observed_weather = pd.DataFrame({
        "ts": [base, base + pd.Timedelta(hours=1)],
        "temp_c": [22.0, 22.0],
        "apparent_temp_c": [21.0, 21.0],
    })
    monkeypatch.setattr(
        "python.etl.fetch_weather.fetch_past_temps",
        lambda start, end: observed_weather,
    )

    result = _apply_weather_forecast_bias_correction(
        cache,
        {
            "weather_forecast_bias_correction": {
                "enabled": True,
                "lookback_hours": 4,
                "observation_lag_hours": 1,
                "horizon_hours": 4,
                "min_abs_bias_c": 0.1,
                "max_abs_bias_c": 2.5,
                "decay_per_hour": 0.5,
            }
        },
        now=pd.Timestamp("2024-01-02T10:30:00+09:00"),
    )

    by_hour = {int(row["ts"].hour): row for _, row in result.iterrows()}
    assert by_hour[8]["temp_c"] == pytest.approx(20.0)
    assert by_hour[9]["temp_c"] == pytest.approx(20.0)
    assert by_hour[10]["temp_c"] == pytest.approx(22.0)
    assert by_hour[11]["temp_c"] == pytest.approx(21.0)
    assert by_hour[12]["temp_c"] == pytest.approx(20.5)
    assert by_hour[13]["temp_c"] == pytest.approx(20.25)
    assert by_hour[10]["apparent_temp_c"] == pytest.approx(21.0)


def test_weather_forecast_bias_correction_lowers_cold_biased_forecast(monkeypatch):
    base = pd.Timestamp("2024-01-02T06:00:00+09:00")
    cache = pd.DataFrame([{
        "ts": base + pd.Timedelta(hours=i),
        "actual_mw": float("nan"),
        "forecast_mw": float("nan"),
        "usage_pct": float("nan"),
        "supply_mw": float("nan"),
        "temp_c": 8.0,
        "apparent_temp_c": 7.0,
    } for i in range(5)])
    observed_weather = pd.DataFrame({
        "ts": [base, base + pd.Timedelta(hours=1)],
        "temp_c": [6.0, 6.0],
        "apparent_temp_c": [5.0, 5.0],
    })
    monkeypatch.setattr(
        "python.etl.fetch_weather.fetch_past_temps",
        lambda start, end: observed_weather,
    )

    result = _apply_weather_forecast_bias_correction(
        cache,
        {
            "weather_forecast_bias_correction": {
                "enabled": True,
                "lookback_hours": 4,
                "observation_lag_hours": 1,
                "horizon_hours": 2,
                "min_abs_bias_c": 0.1,
                "max_abs_bias_c": 2.5,
                "decay_per_hour": 0.5,
            }
        },
        now=pd.Timestamp("2024-01-02T08:30:00+09:00"),
    )

    by_hour = {int(row["ts"].hour): row for _, row in result.iterrows()}
    assert by_hour[8]["temp_c"] == pytest.approx(6.0)
    assert by_hour[9]["temp_c"] == pytest.approx(7.0)
    assert by_hour[10]["temp_c"] == pytest.approx(8.0)


def test_weather_forecast_bias_correction_applies_humid_apparent_bias(monkeypatch):
    base = pd.Timestamp("2024-06-01T08:00:00+09:00")
    cache = pd.DataFrame([{
        "ts": base + pd.Timedelta(hours=i),
        "actual_mw": float("nan"),
        "forecast_mw": float("nan"),
        "usage_pct": float("nan"),
        "supply_mw": float("nan"),
        "temp_c": 22.0,
        "apparent_temp_c": 22.0,
    } for i in range(5)])
    observed_weather = pd.DataFrame({
        "ts": [base, base + pd.Timedelta(hours=1)],
        "temp_c": [22.2, 22.2],
        "apparent_temp_c": [25.0, 25.0],
    })
    monkeypatch.setattr(
        "python.etl.fetch_weather.fetch_past_temps",
        lambda start, end: observed_weather,
    )

    result = _apply_weather_forecast_bias_correction(
        cache,
        {
            "weather_forecast_bias_correction": {
                "enabled": True,
                "lookback_hours": 4,
                "observation_lag_hours": 1,
                "horizon_hours": 2,
                "min_abs_bias_c": 1.0,
                "max_abs_bias_c": 3.0,
                "decay_per_hour": 0.5,
            }
        },
        now=pd.Timestamp("2024-06-01T10:30:00+09:00"),
    )

    by_hour = {int(row["ts"].hour): row for _, row in result.iterrows()}
    assert by_hour[10]["temp_c"] == pytest.approx(22.0)
    assert by_hour[10]["apparent_temp_c"] == pytest.approx(25.0)
    assert by_hour[11]["apparent_temp_c"] == pytest.approx(23.5)


def test_weather_forecast_bias_correction_bridges_amedas_to_jma_without_fetch(
    monkeypatch,
):
    base = pd.Timestamp("2024-08-03T06:00:00+09:00")
    cache = pd.DataFrame([
        {
            "ts": base,
            "actual_mw": 28_000.0,
            "temp_c": 22.0,
            "apparent_temp_c": 23.0,
            "weather_source": "AMEDAS_ACTUAL",
        },
        {
            "ts": base + pd.Timedelta(hours=1),
            "actual_mw": 29_000.0,
            "temp_c": 22.2,
            "apparent_temp_c": 23.2,
            "weather_source": "AMEDAS_ACTUAL",
        },
        *[
            {
                "ts": base + pd.Timedelta(hours=hour),
                "actual_mw": float("nan"),
                "temp_c": temp,
                "apparent_temp_c": temp + 1.0,
                "weather_source": "JMA_FORECAST+FORWARD_FILL",
            }
            for hour, temp in [(2, 25.0), (3, 26.0), (4, 27.0)]
        ],
    ])
    monkeypatch.setattr(
        "python.etl.fetch_weather.fetch_past_temps",
        lambda start, end: (_ for _ in ()).throw(AssertionError("unexpected fetch")),
    )

    result = _apply_weather_forecast_bias_correction(
        cache,
        {
            "weather_forecast_bias_correction": {
                "enabled": True,
                "lookback_hours": 4,
                "observation_lag_hours": 1,
                "horizon_hours": 3,
                "min_abs_bias_c": 1.5,
                "max_abs_bias_c": 2.5,
                "shrinkage": 0.7,
                "max_observed_trend_c_per_hour": 1.0,
                "decay_per_hour": 0.6,
            }
        },
        now=pd.Timestamp("2024-08-03T08:30:00+09:00"),
    )

    by_hour = {int(row["ts"].hour): row for _, row in result.iterrows()}
    assert by_hour[6]["temp_c"] == pytest.approx(22.0)
    assert by_hour[7]["temp_c"] == pytest.approx(22.2)
    assert by_hour[8]["temp_c"] == pytest.approx(23.18)
    assert by_hour[9]["temp_c"] == pytest.approx(24.908)
    assert by_hour[10]["temp_c"] == pytest.approx(26.3448)
    assert by_hour[8]["apparent_temp_c"] == pytest.approx(24.18)
    assert "CONTINUITY_CORRECTED" in by_hour[8]["weather_source"]


def test_weather_forecast_bias_correction_uses_latest_published_amedas_boundary():
    base = pd.Timestamp("2026-08-13T13:00:00+09:00")
    cache = pd.DataFrame([
        {
            "ts": base,
            "actual_mw": 33_020.0,
            "temp_c": 27.4,
            "apparent_temp_c": 32.2,
            "humidity_pct": 86.0,
            "discomfort_index": 79.5,
            "weather_source": "AMEDAS_ACTUAL",
        },
        {
            "ts": base + pd.Timedelta(hours=1),
            "actual_mw": 32_910.0,
            "temp_c": 28.0,
            "apparent_temp_c": 32.7,
            "humidity_pct": 80.0,
            "discomfort_index": 79.7,
            "weather_source": "AMEDAS_ACTUAL",
        },
        {
            "ts": base + pd.Timedelta(hours=2),
            "actual_mw": float("nan"),
            "temp_c": 24.3,
            "apparent_temp_c": 27.7,
            "humidity_pct": 96.0,
            "discomfort_index": 75.3,
            "weather_source": "AMEDAS_ACTUAL",
        },
        {
            "ts": base + pd.Timedelta(hours=3),
            "actual_mw": float("nan"),
            "temp_c": 28.7,
            "apparent_temp_c": 35.0,
            "humidity_pct": 96.0,
            "discomfort_index": 81.3,
            "weather_source": "JMA_FORECAST+FORWARD_FILL",
        },
    ])

    result = _apply_weather_forecast_bias_correction(
        cache,
        {
            "weather_forecast_bias_correction": {
                "enabled": True,
                "lookback_hours": 4,
                "observation_lag_hours": 1,
                "horizon_hours": 3,
                "min_abs_bias_c": 1.5,
                "max_abs_bias_c": 2.5,
                "shrinkage": 0.7,
                "max_observed_trend_c_per_hour": 1.0,
                "decay_per_hour": 0.6,
            }
        },
        now=pd.Timestamp("2026-08-13T15:50:00+09:00"),
    )

    hour_16 = result.loc[result["ts"].dt.hour == 16].iloc[0]
    expected_discomfort = round(
        0.81 * 26.2 + 0.01 * 96.0 * (0.99 * 26.2 - 14.3) + 46.3,
        1,
    )
    assert hour_16["temp_c"] == pytest.approx(26.2)
    assert hour_16["discomfort_index"] == pytest.approx(expected_discomfort)
    assert hour_16["discomfort_index"] < 81.3
    assert hour_16["apparent_temp_c"] < 35.0
    assert "CONTINUITY_CORRECTED" in hour_16["weather_source"]


def test_weather_forecast_bias_correction_ignores_small_source_transition(
    monkeypatch,
):
    base = pd.Timestamp("2024-08-03T06:00:00+09:00")
    cache = pd.DataFrame([
        {
            "ts": base,
            "actual_mw": 28_000.0,
            "temp_c": 22.0,
            "apparent_temp_c": 23.0,
            "weather_source": "AMEDAS_ACTUAL",
        },
        {
            "ts": base + pd.Timedelta(hours=1),
            "actual_mw": 29_000.0,
            "temp_c": 22.2,
            "apparent_temp_c": 23.2,
            "weather_source": "AMEDAS_ACTUAL",
        },
        {
            "ts": base + pd.Timedelta(hours=2),
            "actual_mw": float("nan"),
            "temp_c": 23.0,
            "apparent_temp_c": 24.0,
            "weather_source": "JMA_FORECAST",
        },
    ])
    monkeypatch.setattr(
        "python.etl.fetch_weather.fetch_past_temps",
        lambda start, end: (_ for _ in ()).throw(AssertionError("unexpected fetch")),
    )

    result = _apply_weather_forecast_bias_correction(
        cache,
        {"weather_forecast_bias_correction": {"enabled": True}},
        now=pd.Timestamp("2024-08-03T08:30:00+09:00"),
    )

    assert result.loc[result["ts"].dt.hour == 8, "temp_c"].iloc[0] == pytest.approx(23.0)


def test_weather_forecast_bias_correction_bridges_upward_cold_jump():
    base = pd.Timestamp("2024-01-03T06:00:00+09:00")
    cache = pd.DataFrame([
        {
            "ts": base,
            "actual_mw": 30_000.0,
            "temp_c": 30.0,
            "apparent_temp_c": 31.0,
            "weather_source": "AMEDAS_ACTUAL",
        },
        {
            "ts": base + pd.Timedelta(hours=1),
            "actual_mw": 31_000.0,
            "temp_c": 30.2,
            "apparent_temp_c": 31.2,
            "weather_source": "AMEDAS_ACTUAL",
        },
        {
            "ts": base + pd.Timedelta(hours=2),
            "actual_mw": float("nan"),
            "temp_c": 27.0,
            "apparent_temp_c": 28.0,
            "weather_source": "JMA_FORECAST",
        },
    ])

    result = _apply_weather_forecast_bias_correction(
        cache,
        {
            "weather_forecast_bias_correction": {
                "enabled": True,
                "min_abs_bias_c": 1.5,
                "max_abs_bias_c": 2.5,
                "shrinkage": 0.7,
            }
        },
        now=pd.Timestamp("2024-01-03T08:30:00+09:00"),
    )

    assert result.loc[result["ts"].dt.hour == 8, "temp_c"].iloc[0] == pytest.approx(29.38)


def test_actual_json_latest_fallback_uses_yesterday_when_csv_pending(tmp_path):
    actual_dir = tmp_path / "actual"
    actual_dir.mkdir()
    (actual_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": [
            {
                "ts": "2024-01-02T00:00:00+09:00",
                "actualMw": 20_000.0,
                "tepcoForecastMw": 19_500.0,
                "usagePct": 80.0,
                "supplyMw": 25_000.0,
            },
            {
                "ts": "2024-01-02T23:00:00+09:00",
                "actualMw": None,
                "tepcoForecastMw": 21_000.0,
                "usagePct": None,
                "supplyMw": 25_500.0,
            },
        ],
    }), encoding="utf-8")

    ok_set, summaries = _apply_actual_json_latest_fallback(
        tmp_path, date(2024, 1, 3), {date(2024, 1, 1)}, {}
    )

    assert date(2024, 1, 2) in ok_set
    assert summaries["2024-01-02"]["peakActualMw"] == pytest.approx(21_000.0)
    assert summaries["2024-01-02"]["peakActualAt"] == "2024-01-02T23:00:00+09:00"


def test_finalize_previous_actual_json_fallbacks_marks_missing_tail_hours(tmp_path):
    actual_dir = tmp_path / "actual"
    actual_dir.mkdir()
    path = actual_dir / "2024-01-02.json"
    path.write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": [
            {
                "ts": "2024-01-02T21:00:00+09:00",
                "actualMw": 20_000.0,
                "actualSource": "observed",
                "tepcoForecastMw": 20_100.0,
            },
            {
                "ts": "2024-01-02T22:00:00+09:00",
                "actualMw": None,
                "actualSource": None,
                "tepcoForecastMw": 19_500.0,
            },
            {
                "ts": "2024-01-02T23:00:00+09:00",
                "actualMw": None,
                "actualSource": None,
                "tepcoForecastMw": 18_900.0,
            },
        ],
    }), encoding="utf-8")

    updated = _finalize_previous_actual_json_fallbacks(tmp_path, date(2024, 1, 3))

    data = json.loads(path.read_text(encoding="utf-8"))
    assert updated == 2
    assert data["series"][0]["actualSource"] == "observed"
    assert data["series"][1]["actualMw"] == pytest.approx(19_500.0)
    assert data["series"][1]["actualSource"] == "tepco_forecast_fallback"
    assert data["series"][2]["actualMw"] == pytest.approx(18_900.0)
    assert data["series"][2]["actualSource"] == "tepco_forecast_fallback"


def test_finalize_previous_actual_json_fallbacks_does_not_touch_today(tmp_path):
    actual_dir = tmp_path / "actual"
    actual_dir.mkdir()
    path = actual_dir / "2024-01-03.json"
    path.write_text(json.dumps({
        "date": "2024-01-03",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": [
            {
                "ts": "2024-01-03T23:00:00+09:00",
                "actualMw": None,
                "actualSource": None,
                "tepcoForecastMw": 18_900.0,
            },
        ],
    }), encoding="utf-8")

    updated = _finalize_previous_actual_json_fallbacks(tmp_path, date(2024, 1, 3))

    data = json.loads(path.read_text(encoding="utf-8"))
    assert updated == 0
    assert data["series"][0]["actualMw"] is None
    assert data["series"][0]["actualSource"] is None


def test_inject_today_actuals_keeps_tepco_forecast_fallback_until_csv_arrives(tmp_path):
    actual_dir = tmp_path / "actual"
    actual_dir.mkdir()
    (actual_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": [
            {
                "ts": "2024-01-02T23:00:00+09:00",
                "actualMw": 21_000.0,
                "actualSource": "tepco_forecast_fallback",
                "tepcoForecastMw": 21_000.0,
                "usagePct": None,
                "supplyMw": 25_500.0,
            },
        ],
    }), encoding="utf-8")
    cache = pd.DataFrame({
        "ts": pd.Series([], dtype="datetime64[ns, Asia/Tokyo]"),
        "actual_mw": pd.Series([], dtype="float64"),
        "forecast_mw": pd.Series([], dtype="float64"),
        "usage_pct": pd.Series([], dtype="float64"),
        "supply_mw": pd.Series([], dtype="float64"),
        "temp_c": pd.Series([], dtype="float64"),
    })

    result = _inject_today_actuals(tmp_path, date(2024, 1, 3), cache)

    row = result.loc[result["ts"] == pd.Timestamp("2024-01-02T23:00:00+09:00")].iloc[0]
    assert row["actual_mw"] == pytest.approx(21_000.0)
    assert row["forecast_mw"] == pytest.approx(21_000.0)


def test_inject_today_actuals_fills_missing_yesterday_hours_from_tepco_forecast(tmp_path):
    actual_dir = tmp_path / "actual"
    actual_dir.mkdir()
    (actual_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": [
            {
                "ts": "2024-01-02T22:00:00+09:00",
                "actualMw": 20_000.0,
                "actualSource": "observed",
                "tepcoForecastMw": 19_800.0,
                "usagePct": 80.0,
                "supplyMw": 25_000.0,
            },
            {
                "ts": "2024-01-02T23:00:00+09:00",
                "actualMw": None,
                "actualSource": None,
                "tepcoForecastMw": 21_000.0,
                "usagePct": None,
                "supplyMw": 25_500.0,
            },
        ],
    }), encoding="utf-8")
    cache = pd.DataFrame([
        {
            "ts": pd.Timestamp("2024-01-02T22:00:00+09:00"),
            "actual_mw": 20_000.0,
            "forecast_mw": 19_800.0,
            "usage_pct": 80.0,
            "supply_mw": 25_000.0,
            "temp_c": 8.5,
        },
        {
            "ts": pd.Timestamp("2024-01-02T23:00:00+09:00"),
            "actual_mw": float("nan"),
            "forecast_mw": 21_000.0,
            "usage_pct": float("nan"),
            "supply_mw": 25_500.0,
            "temp_c": 8.3,
        },
    ])

    result = _inject_today_actuals(tmp_path, date(2024, 1, 3), cache)

    row = result.loc[result["ts"] == pd.Timestamp("2024-01-02T23:00:00+09:00")].iloc[0]
    assert row["actual_mw"] == pytest.approx(21_000.0)
    assert row["forecast_mw"] == pytest.approx(21_000.0)


# ── build_alerts_json ────────────────────────────────────────────────────────

def test_inject_today_actuals_marks_tepco_fallback_source(tmp_path):
    actual_dir = tmp_path / "actual"
    actual_dir.mkdir()
    (actual_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "series": [{
            "ts": "2024-01-02T23:00:00+09:00",
            "actualMw": None,
            "actualSource": None,
            "tepcoForecastMw": 21_000.0,
        }],
    }), encoding="utf-8")
    cache = pd.DataFrame(columns=[
        "ts",
        "actual_mw",
        "actual_source",
        "forecast_mw",
        "usage_pct",
        "supply_mw",
    ])

    result = _inject_today_actuals(tmp_path, date(2024, 1, 3), cache)
    row = result.iloc[0]

    assert row["actual_mw"] == pytest.approx(21_000.0)
    assert row["actual_source"] == "tepco_forecast_fallback"


def test_inject_today_actuals_excludes_today_fallback_from_observed_cache(tmp_path):
    actual_dir = tmp_path / "actual"
    actual_dir.mkdir()
    (actual_dir / "2024-01-03.json").write_text(json.dumps({
        "date": "2024-01-03",
        "series": [{
            "ts": "2024-01-03T12:00:00+09:00",
            "actualMw": None,
            "actualSource": None,
            "tepcoForecastMw": 31_500.0,
            "supplyMw": 40_000.0,
        }],
    }), encoding="utf-8")
    cache = pd.DataFrame([{
        "ts": pd.Timestamp("2024-01-03T12:00:00+09:00"),
        "actual_mw": float("nan"),
        "actual_source": None,
        "forecast_mw": 31_500.0,
        "usage_pct": float("nan"),
        "supply_mw": 40_000.0,
    }])

    result = _inject_today_actuals(
        tmp_path,
        date(2024, 1, 3),
        cache,
        fallback_through=date(2024, 1, 2),
    )
    row = result.iloc[0]

    assert pd.isna(row["actual_mw"])
    assert pd.isna(row["actual_source"])
    assert row["forecast_mw"] == pytest.approx(31_500.0)


def test_inject_today_actuals_never_replaces_observed_with_fallback(tmp_path):
    actual_dir = tmp_path / "actual"
    actual_dir.mkdir()
    (actual_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "series": [{
            "ts": "2024-01-02T23:00:00+09:00",
            "actualMw": 21_000.0,
            "actualSource": "tepco_forecast_fallback",
            "tepcoForecastMw": 21_000.0,
        }],
    }), encoding="utf-8")
    cache = pd.DataFrame([{
        "ts": pd.Timestamp("2024-01-02T23:00:00+09:00"),
        "actual_mw": 20_650.0,
        "actual_source": "observed",
        "forecast_mw": 20_900.0,
        "usage_pct": 80.0,
        "supply_mw": 26_000.0,
    }])

    result = _inject_today_actuals(tmp_path, date(2024, 1, 3), cache)
    row = result.iloc[0]

    assert row["actual_mw"] == pytest.approx(20_650.0)
    assert row["actual_source"] == "observed"
    assert row["forecast_mw"] == pytest.approx(21_000.0)


def test_model_retrain_due_uses_weekly_schedule(monkeypatch):
    config = {
        "model_promotion": {
            "enabled": True,
            "retrain_weekday": 0,
        },
    }
    champion = object()

    assert _model_retrain_due(date(2026, 7, 27), config, champion) == (
        True,
        "scheduled_weekly_retrain",
    )
    assert _model_retrain_due(date(2026, 7, 28), config, champion) == (
        False,
        "not_scheduled",
    )

    monkeypatch.setenv("TOKYO_GRID_EMS_FORCE_MODEL_TRAIN", "true")
    assert _model_retrain_due(date(2026, 7, 28), config, champion) == (
        True,
        "manual_force",
    )


def test_model_retrain_due_can_disable_scheduled_candidate_training(monkeypatch):
    config = {
        "model_promotion": {
            "enabled": True,
            "scheduled_challenger_training_enabled": False,
            "retrain_weekday": 0,
        },
    }
    champion = object()

    assert _model_retrain_due(date(2026, 8, 24), config, champion) == (
        False,
        "scheduled_challenger_training_disabled",
    )

    monkeypatch.setenv("TOKYO_GRID_EMS_FORCE_MODEL_TRAIN", "true")
    assert _model_retrain_due(date(2026, 8, 24), config, champion) == (
        True,
        "manual_force",
    )


@pytest.mark.parametrize("scheduled,expected", [
    (False, "scheduled candidate training is disabled"),
    (True, "weekly retraining is not due"),
])
def test_retained_champion_log_distinguishes_disabled_training(
    tmp_path, monkeypatch, capsys, scheduled, expected,
):
    from python.etl import run_batch
    from python.eval import model_validation

    champion = object()
    monkeypatch.delenv("TOKYO_GRID_EMS_FORCE_MODEL_TRAIN", raising=False)
    monkeypatch.delenv("TOKYO_GRID_EMS_APPROVE_RECOVERY_PROMOTION", raising=False)
    monkeypatch.setattr(run_batch, "_try_load_lgbm", lambda *_: champion)
    monkeypatch.setattr(run_batch, "_champion_health", lambda *_: {})
    monkeypatch.setattr(run_batch, "_recovery_shadow_candidate_state", lambda *_: {"available": False})
    monkeypatch.setattr(run_batch, "_last_model_evaluation", lambda *_: None)
    monkeypatch.setattr(model_validation, "artifact_sha256", lambda *_: "test-artifact")
    config = {"model_promotion": {
        "enabled": True, "scheduled_challenger_training_enabled": scheduled,
        "retrain_weekday": 0,
    }}

    result = run_batch._load_or_promote_lgbm(pd.DataFrame(), tmp_path, config, date(2026, 9, 11))

    assert result is champion
    assert expected in capsys.readouterr().out
    report = json.loads((tmp_path / run_batch._MODEL_PROMOTION_REPORT).read_text(encoding="utf-8"))
    assert report["reason"] == ("not_scheduled" if scheduled else "scheduled_challenger_training_disabled")


def test_champion_health_detects_artifact_config_fingerprint_mismatch(tmp_path):
    from python.eval.model_validation import config_fingerprint

    class Champion:
        interval_version = "test"
        config = {"forecast": {"daily_level_model": {"weight": 0.20}}}

        @staticmethod
        def is_compatible():
            return True

    project_config = {"model_promotion": {}}
    metadata = {
        "trainingCutoff": "2026-08-19",
        "configFingerprint": config_fingerprint(project_config),
        "artifactConfigFingerprint": config_fingerprint(
            {"forecast": {"daily_level_model": {"weight": 0.25}}}
        ),
    }
    (tmp_path / ".lgbm_model_meta.json").write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )

    result = _champion_health(tmp_path, Champion(), project_config)

    assert result["status"] == "review_required"
    assert result["integrityFailures"] == [
        "artifact_config_fingerprint_mismatch"
    ]


def test_champion_health_uses_contract_scoped_metrics_and_calibration_freshness(
    tmp_path,
):
    from python.eval.model_validation import config_fingerprint

    class Champion:
        interval_version = "test"
        config = {}

        @staticmethod
        def is_compatible():
            return True

    project_config = {
        "forecast": {
            "model_contract": "v14-r2-source-robust-day-ahead",
            "same_regime_day_level_calibration": {
                "enabled": True,
                "state_path": "metrics/day-level.json",
            },
        },
        "model_promotion": {},
    }
    metadata = {
        "trainingCutoff": "2026-08-01",
        "configFingerprint": config_fingerprint(project_config),
        "artifactSha256": "artifact-v14",
    }
    (tmp_path / ".lgbm_model_meta.json").write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )
    metrics_dir = tmp_path / "metrics"
    metrics_dir.mkdir()
    (metrics_dir / "operational_replay.json").write_text(
        json.dumps({
            "period": {"end": "2026-09-01"},
            "served": {"overall": {"maeMw": 2_000.0, "wapePct": 8.0, "hours": 672}},
            "championScope": {
                "status": "ok",
                "modelContract": "v14-r2-source-robust-day-ahead",
                "artifactSha256": "artifact-v14",
                "period": {"end": "2026-09-01"},
                "served": {
                    "overall": {"maeMw": 700.0, "wapePct": 2.0, "hours": 240},
                },
                "coverage": {"matchingDays": 10, "hours": 240},
            },
        }),
        encoding="utf-8",
    )
    (metrics_dir / "day-level.json").write_text(
        json.dumps({
            "modelContract": "v14-r2-source-robust-day-ahead",
            "artifactSha256": "artifact-v14",
            "entries": [{"date": "2026-08-31"}],
        }),
        encoding="utf-8",
    )

    result = _champion_health(tmp_path, Champion(), project_config)

    assert result["status"] == "healthy"
    assert result["operationalMetrics"] == {
        "maeMw": 700.0,
        "wapePct": 2.0,
        "hours": 240,
    }
    assert result["contractCoverage"] == {"matchingDays": 10, "hours": 240}
    assert result["sameRegimeCalibration"]["status"] == "fresh"


def test_champion_health_marks_stale_same_regime_state_for_review(tmp_path):
    from python.eval.model_validation import config_fingerprint

    class Champion:
        interval_version = "test"
        config = {}

        @staticmethod
        def is_compatible():
            return True

    project_config = {
        "forecast": {
            "model_contract": "v14-r2-source-robust-day-ahead",
            "same_regime_day_level_calibration": {
                "enabled": True,
                "state_path": "metrics/day-level.json",
            },
        },
        "model_promotion": {},
    }
    (tmp_path / ".lgbm_model_meta.json").write_text(
        json.dumps({
            "trainingCutoff": "2026-08-01",
            "configFingerprint": config_fingerprint(project_config),
            "artifactSha256": "artifact-v14",
        }),
        encoding="utf-8",
    )
    metrics_dir = tmp_path / "metrics"
    metrics_dir.mkdir()
    (metrics_dir / "operational_replay.json").write_text(
        json.dumps({
            "period": {"end": "2026-09-01"},
            "championScope": {
                "status": "ok",
                "modelContract": "v14-r2-source-robust-day-ahead",
                "artifactSha256": "artifact-v14",
                "period": {"end": "2026-09-01"},
                "served": {
                    "overall": {"maeMw": 700.0, "wapePct": 2.0, "hours": 240},
                },
                "coverage": {},
            },
        }),
        encoding="utf-8",
    )
    (metrics_dir / "day-level.json").write_text(
        json.dumps({
            "modelContract": "v14-r2-source-robust-day-ahead",
            "artifactSha256": "artifact-v14",
            "entries": [{"date": "2026-08-20"}],
        }),
        encoding="utf-8",
    )

    result = _champion_health(tmp_path, Champion(), project_config)

    assert result["status"] == "review_required"
    assert "same_regime_calibration_state_stale" in result["integrityFailures"]
    assert result["sameRegimeCalibration"]["status"] == "stale"
    assert result["sameRegimeCalibration"]["lagDays"] == 12


def test_recovery_shadow_evidence_fails_closed_when_missing(tmp_path):
    result = _recovery_shadow_evidence(tmp_path, {"model_promotion": {}})

    assert result["passed"] is False
    assert result["hours"] == 0
    assert "shadow_evaluation_missing" in result["failures"]
    assert "insufficient_shadow_hours" in result["failures"]


def test_last_model_evaluation_prefers_current_decision_over_nested_history(
    tmp_path,
):
    metrics_dir = tmp_path / "metrics"
    metrics_dir.mkdir()
    current = {
        "status": "recovery_promoted",
        "champion": {"sha256": "new"},
        "lastEvaluation": {"status": "shadow_required"},
    }
    (metrics_dir / "model_promotion.json").write_text(
        json.dumps(current),
        encoding="utf-8",
    )

    assert _last_model_evaluation(tmp_path) == current

    retained = {
        "status": "champion_retained",
        "lastEvaluation": current,
    }
    (metrics_dir / "model_promotion.json").write_text(
        json.dumps(retained),
        encoding="utf-8",
    )
    assert _last_model_evaluation(tmp_path) == current


def test_recovery_shadow_evidence_requires_hours_and_finalized_days(tmp_path):
    metrics_dir = tmp_path / "metrics"
    metrics_dir.mkdir()
    (metrics_dir / "model_shadow_evaluation.json").write_text(
        json.dumps({"passed": True, "hours": 72, "finalizedDays": 2}),
        encoding="utf-8",
    )

    result = _recovery_shadow_evidence(tmp_path, {
        "model_promotion": {
            "recovery_shadow_hours": 72,
            "recovery_shadow_finalized_days": 2,
        },
    })

    assert result["passed"] is True
    assert result["failures"] == []


def test_recovery_shadow_candidate_requires_matching_artifact_evidence(tmp_path):
    from python.eval.model_validation import artifact_sha256, config_fingerprint

    config = {"forecast": {"n_weeks": 12}}
    shadow_path = tmp_path / ".lgbm_model.shadow.pkl"
    shadow_path.write_bytes(b"preserved-shadow-candidate")
    shadow_hash = artifact_sha256(shadow_path)
    (tmp_path / ".lgbm_model.shadow_meta.json").write_text(json.dumps({
        "artifactSha256": shadow_hash,
        "configFingerprint": config_fingerprint(config),
        "trainingCutoff": "2026-08-17",
        "intervalVersion": "candidate-v1",
    }), encoding="utf-8")
    metrics_dir = tmp_path / "metrics"
    metrics_dir.mkdir()
    (metrics_dir / "model_promotion.json").write_text(json.dumps({
        "status": "shadow_required",
        "reason": "recovery_replay_passed_shadow_evidence_required",
        "challenger": {"sha256": shadow_hash},
    }), encoding="utf-8")
    (metrics_dir / "model_shadow_evaluation.json").write_text(json.dumps({
        "passed": True,
        "hours": 72,
        "finalizedDays": 2,
        "artifactSha256": shadow_hash,
    }), encoding="utf-8")

    result = _recovery_shadow_candidate_state(tmp_path, config)
    assert result["ready"] is True

    (metrics_dir / "model_shadow_evaluation.json").write_text(json.dumps({
        "passed": True,
        "hours": 72,
        "finalizedDays": 2,
        "artifactSha256": "different-candidate",
    }), encoding="utf-8")
    result = _recovery_shadow_candidate_state(tmp_path, config)
    assert result["ready"] is False
    assert "shadow_evaluation_artifact_mismatch" in result["failures"]


def test_recovery_approval_promotes_preserved_shadow_not_new_training(
    tmp_path,
    monkeypatch,
):
    champion = object()
    approved = object()
    candidate_state = {
        "available": True,
        "ready": True,
        "artifactSha256": "candidate-sha",
        "intervalVersion": "candidate-v1",
        "shadowEvidence": {"passed": True},
        "lastEvaluation": {},
    }
    promoted_args = []
    monkeypatch.setattr(
        "python.etl.run_batch._try_load_lgbm",
        lambda out_dir: champion,
    )
    monkeypatch.setattr(
        "python.etl.run_batch._champion_health",
        lambda *args: {"status": "degraded"},
    )
    monkeypatch.setattr(
        "python.etl.run_batch._recovery_shadow_candidate_state",
        lambda *args: candidate_state,
    )

    def fake_promote(*args):
        promoted_args.append(args)
        return approved

    monkeypatch.setattr(
        "python.etl.run_batch._promote_recovery_shadow",
        fake_promote,
    )
    monkeypatch.setenv("TOKYO_GRID_EMS_APPROVE_RECOVERY_PROMOTION", "true")

    result = _load_or_promote_lgbm(
        pd.DataFrame(),
        tmp_path,
        {"model_promotion": {"enabled": True}},
        date(2026, 8, 18),
    )

    assert result is approved
    assert promoted_args[0][-1] is candidate_state


def test_model_promotion_rejects_challenger_and_keeps_champion(
    tmp_path,
    monkeypatch,
):
    champion = object()

    class FakeChallenger:
        interval_version = "test"

        def __init__(self, config):
            self.config = config

        def fit(self, cache):
            self.cache = cache

        def save(self, path):
            raise AssertionError("Rejected challenger must not be saved")

    monkeypatch.setattr(
        "python.etl.run_batch._try_load_lgbm",
        lambda out_dir: champion,
    )
    monkeypatch.setattr(
        "python.eval.model_validation.build_temporal_validation_report",
        lambda *args, **kwargs: {
            "gate": {"passed": False, "failures": ["test_failure"]},
            "validationPeriod": {"start": "2026-07-01", "end": "2026-07-28"},
        },
    )
    monkeypatch.setattr(
        "python.eval.model_validation.prediction_drift_report",
        lambda *args, **kwargs: {
            "valid": True,
            "hours": 48,
            "meanAbsDeltaMw": 10.0,
            "maxAbsDeltaMw": 20.0,
        },
    )
    monkeypatch.setattr(
        "python.forecast.lgbm_model.LGBMForecaster",
        FakeChallenger,
    )
    config = {
        "model_promotion": {
            "enabled": True,
            "retrain_weekday": 0,
            "bootstrap_when_champion_missing": False,
        },
    }
    cache = pd.DataFrame({
        "ts": [pd.Timestamp("2026-07-26T00:00:00+09:00")],
        "actual_mw": [30_000.0],
        "actual_source": ["observed"],
    })

    result = _load_or_promote_lgbm(
        cache,
        tmp_path,
        config,
        date(2026, 7, 27),
    )
    report = json.loads(
        (tmp_path / "metrics" / "model_promotion.json").read_text(
            encoding="utf-8"
        )
    )

    assert result is champion
    assert report["status"] == "rejected"
    assert report["reason"] == "promotion_gate_failed"


def test_model_promotion_rejects_invalid_drift_and_excludes_target_day_training(
    tmp_path,
    monkeypatch,
):
    champion = object()
    fitted_dates = []

    class FakeChallenger:
        interval_version = "test"

        def __init__(self, config):
            self.config = config

        def fit(self, cache):
            fitted_dates.extend(cache["ts"].dt.date.tolist())

        def save(self, path):
            raise AssertionError("Invalid drift must prevent artifact save")

    monkeypatch.setattr(
        "python.etl.run_batch._try_load_lgbm",
        lambda out_dir: champion,
    )
    monkeypatch.setattr(
        "python.eval.model_validation.build_temporal_validation_report",
        lambda *args, **kwargs: {
            "gate": {"passed": True, "failures": []},
            "validationPeriod": {"start": "2026-07-01", "end": "2026-07-26"},
        },
    )
    monkeypatch.setattr(
        "python.eval.model_validation.prediction_drift_report",
        lambda *args, **kwargs: {
            "valid": False,
            "expectedHours": 48,
            "hours": 24,
            "meanAbsDeltaMw": 500.0,
            "maxAbsDeltaMw": 1_000.0,
            "invalidPredictionCount": 24,
            "invalidPredictions": [],
        },
    )
    monkeypatch.setattr(
        "python.forecast.lgbm_model.LGBMForecaster",
        FakeChallenger,
    )
    config = {
        "model_promotion": {
            "enabled": True,
            "retrain_weekday": 0,
        },
    }
    cache = pd.DataFrame({
        "ts": [
            pd.Timestamp("2026-07-26T23:00:00+09:00"),
            pd.Timestamp("2026-07-27T00:00:00+09:00"),
        ],
        "actual_mw": [30_000.0, 31_000.0],
        "actual_source": ["observed", "observed"],
    })

    result = _load_or_promote_lgbm(
        cache,
        tmp_path,
        config,
        date(2026, 7, 27),
    )
    report = json.loads(
        (tmp_path / "metrics" / "model_promotion.json").read_text(
            encoding="utf-8"
        )
    )

    assert result is champion
    assert fitted_dates == [date(2026, 7, 26)]
    assert report["status"] == "rejected"
    assert "prediction_drift_invalid" in report["driftFailures"]


def test_model_promotion_does_not_bypass_failed_gate_without_champion(
    tmp_path,
    monkeypatch,
):
    class FakeChallenger:
        interval_version = "test"

        def __init__(self, config):
            self.config = config

        def fit(self, cache):
            self.cache = cache

        def save(self, path):
            raise AssertionError("Failed bootstrap must not be saved")

    monkeypatch.setattr(
        "python.etl.run_batch._try_load_lgbm",
        lambda out_dir: None,
    )
    monkeypatch.setattr(
        "python.eval.model_validation.build_temporal_validation_report",
        lambda *args, **kwargs: {
            "gate": {"passed": False, "failures": ["test_failure"]},
            "validationPeriod": {"start": "2026-07-01", "end": "2026-07-28"},
        },
    )
    monkeypatch.setattr(
        "python.forecast.lgbm_model.LGBMForecaster",
        FakeChallenger,
    )
    config = {
        "model_promotion": {
            "enabled": True,
            "retrain_weekday": 0,
            "bootstrap_when_champion_missing": False,
        },
    }
    cache = pd.DataFrame({
        "ts": [pd.Timestamp("2026-07-26T00:00:00+09:00")],
        "actual_mw": [30_000.0],
        "actual_source": ["observed"],
    })

    result = _load_or_promote_lgbm(
        cache,
        tmp_path,
        config,
        date(2026, 7, 27),
    )

    assert result is None


def test_injected_actuals_can_be_persisted_to_hourly_cache(tmp_path):
    actual_dir = tmp_path / "actual"
    actual_dir.mkdir()
    (actual_dir / "2026-06-06.json").write_text(json.dumps({
        "date": "2026-06-06",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": [
            {
                "ts": "2026-06-06T10:00:00+09:00",
                "actualMw": 25_430.0,
                "actualSource": "observed",
                "tepcoForecastMw": 25_180.0,
                "usagePct": 81.2,
                "supplyMw": 31_300.0,
            },
        ],
    }), encoding="utf-8")
    cache = pd.DataFrame([
        {
            "ts": pd.Timestamp("2026-06-06T10:00:00+09:00"),
            "actual_mw": float("nan"),
            "forecast_mw": float("nan"),
            "usage_pct": float("nan"),
            "supply_mw": float("nan"),
            "temp_c": 23.5,
            "apparent_temp_c": 25.2,
            "humidity_pct": 68.0,
            "discomfort_index": 72.1,
            "weather_source": "jma_forecast",
        },
    ])

    injected = _inject_today_actuals(tmp_path, date(2026, 6, 7), cache)
    save_hourly_cache(tmp_path, injected)

    loaded = load_hourly_cache(tmp_path)
    row = loaded.loc[loaded["ts"] == pd.Timestamp("2026-06-06T10:00:00+09:00")].iloc[0]
    assert row["actual_mw"] == pytest.approx(25_430.0)
    assert row["forecast_mw"] == pytest.approx(25_180.0)
    assert row["usage_pct"] == pytest.approx(81.2)
    assert row["supply_mw"] == pytest.approx(31_300.0)
    assert row["temp_c"] == pytest.approx(23.5)


def test_build_alerts_json_empty_events():
    result = build_alerts_json(date(2024, 1, 1), [])
    assert result["date"] == "2024-01-01"
    assert result["summary"] == {"critical": 0, "warning": 0, "info": 0}
    assert result["events"] == []


def test_build_alerts_json_counts_severity():
    events = [
        {"severity": "critical"},
        {"severity": "warning"},
        {"severity": "warning"},
        {"severity": "info"},
    ]
    result = build_alerts_json(date(2024, 1, 1), events)
    assert result["summary"]["critical"] == 1
    assert result["summary"]["warning"] == 2
    assert result["summary"]["info"] == 1


def test_build_alerts_json_preserves_events():
    events = [{"id": "abc", "severity": "warning", "type": "drift"}]
    result = build_alerts_json(date(2024, 1, 1), events)
    assert result["events"] == events


# ── build_forecast_json ───────────────────────────────────────────────────────

def test_reserve_risk_severity_ignores_model_error_warnings():
    payload = build_alerts_json(date(2024, 1, 1), [
        {"severity": "warning", "type": "spike"},
        {"severity": "warning", "type": "drift"},
    ])

    assert _reserve_risk_severity_from_alerts_payload(payload) == "info"


def test_reserve_risk_severity_uses_usage_risk_events():
    payload = build_alerts_json(date(2024, 1, 1), [
        {"severity": "warning", "type": "spike"},
        {"severity": "critical", "type": "reserve_risk"},
    ])

    assert _reserve_risk_severity_from_alerts_payload(payload) == "critical"


def test_build_forecast_json_not_yet_available_when_empty():
    result = build_forecast_json(date(2024, 1, 1), [], {})
    assert result["availability"] == "not_yet_available"
    assert result["series"] == []


def test_build_forecast_json_ok_when_has_data():
    from python.forecast.baseline import HourlyForecast
    fc = HourlyForecast(
        ts="2024-01-01T00:00:00+09:00",
        forecast_mw=30000.0,
        p95_lower_mw=28000.0, p95_upper_mw=32000.0,
        p99_lower_mw=27000.0, p99_upper_mw=33000.0,
    )
    result = build_forecast_json(date(2024, 1, 1), [fc], {})
    assert result["availability"] == "ok"
    assert len(result["series"]) == 1
    assert result["peak"]["forecastMw"] == 30000.0


def test_build_forecast_json_normalizes_crossed_bands():
    from python.forecast.baseline import HourlyForecast
    fc = HourlyForecast(
        ts="2024-01-01T20:00:00+09:00",
        forecast_mw=32000.0,
        p95_lower_mw=30000.0,
        p95_upper_mw=31500.0,
        p99_lower_mw=29000.0,
        p99_upper_mw=31500.0,
    )

    result = build_forecast_json(date(2024, 1, 1), [fc], {})
    point = result["series"][0]

    assert point["p95LowerMw"] <= point["forecastMw"] <= point["p95UpperMw"]
    assert point["p99LowerMw"] <= point["p95LowerMw"]
    assert point["p99UpperMw"] >= point["p95UpperMw"]
    assert result["peak"]["interval"]["p95Upper"] == point["p95UpperMw"]


def test_build_forecast_json_caps_extreme_one_sided_band():
    from python.forecast.baseline import HourlyForecast
    fc = HourlyForecast(
        ts="2024-01-01T13:00:00+09:00",
        forecast_mw=31_000.0,
        p95_lower_mw=30_200.0,
        p95_upper_mw=37_200.0,
        p99_lower_mw=29_400.0,
        p99_upper_mw=43_400.0,
    )
    config = {
        "interval_calibration": {
            "min_p95_half_width_mw": 500.0,
            "max_p95_half_width_mw": 3_000.0,
            "max_p95_asymmetry_ratio": 2.5,
            "asymmetry_reference_half_width_mw": 900.0,
        }
    }

    result = build_forecast_json(date(2024, 1, 1), [fc], config)
    point = result["series"][0]

    assert point["p95LowerMw"] == 30_200.0
    assert point["p95UpperMw"] == 33_250.0
    assert point["p99LowerMw"] == 29_400.0
    assert point["p99UpperMw"] == 35_500.0
    assert result["peak"]["interval"]["p95Upper"] == 33_250.0


def test_build_forecast_json_rebalances_extreme_one_sided_band():
    from python.forecast.baseline import HourlyForecast
    fc = HourlyForecast(
        ts="2024-01-01T09:00:00+09:00",
        forecast_mw=31_000.0,
        p95_lower_mw=28_750.0,
        p95_upper_mw=31_500.0,
        p99_lower_mw=26_500.0,
        p99_upper_mw=32_000.0,
    )
    config = {
        "interval_calibration": {
            "min_p95_half_width_mw": 500.0,
            "max_p95_half_width_mw": 3_000.0,
            "max_p95_asymmetry_ratio": 2.5,
            "asymmetry_reference_half_width_mw": 900.0,
            "rebalance_extreme_asymmetry": True,
            "rebalance_p95_asymmetry_ratio": 1.6,
        }
    }

    result = build_forecast_json(date(2024, 1, 1), [fc], config)
    point = result["series"][0]

    assert point["p95LowerMw"] == pytest.approx(29_307.7, abs=0.1)
    assert point["p95UpperMw"] == pytest.approx(32_057.7, abs=0.1)
    assert point["p99LowerMw"] == pytest.approx(27_615.4, abs=0.1)
    assert point["p99UpperMw"] == pytest.approx(33_115.4, abs=0.1)
    assert result["peak"]["interval"]["p95Upper"] == point["p95UpperMw"]


def _forecast_point(d: date, forecast_mw: float) -> HourlyForecast:
    return HourlyForecast(
        ts=f"{d.isoformat()}T11:00:00+09:00",
        forecast_mw=forecast_mw,
        p95_lower_mw=forecast_mw - 500.0,
        p95_upper_mw=forecast_mw + 500.0,
        p99_lower_mw=forecast_mw - 800.0,
        p99_upper_mw=forecast_mw + 800.0,
    )


def _forecast_point_at(d: date, hour: int, forecast_mw: float) -> HourlyForecast:
    return HourlyForecast(
        ts=f"{d.isoformat()}T{hour:02d}:00:00+09:00",
        forecast_mw=forecast_mw,
        p95_lower_mw=forecast_mw - 500.0,
        p95_upper_mw=forecast_mw + 500.0,
        p99_lower_mw=forecast_mw - 800.0,
        p99_upper_mw=forecast_mw + 800.0,
    )


def test_write_forecast_snapshot_retains_recent_files_and_indexes(tmp_path):
    target = date(2024, 1, 2)
    actual_dir = tmp_path / "actual"
    actual_dir.mkdir()
    (actual_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": [
            {
                "ts": "2024-01-02T10:00:00+09:00",
                "actualMw": 31_000.0,
                "actualSource": "observed",
            },
            {
                "ts": "2024-01-02T23:00:00+09:00",
                "actualMw": 32_000.0,
                "actualSource": "tepco_forecast_fallback",
            },
        ],
    }), encoding="utf-8")
    forecasts = [_forecast_point_at(target, hour, 30_000.0 + hour) for hour in range(24)]
    config = {
        "forecast": {"n_weeks": 12},
        "forecast_snapshots": {
            "enabled": True,
            "retention_days": 2,
            "max_per_day": 2,
        },
    }

    _write_forecast_snapshot(
        tmp_path, target, forecasts, config, "lgbm_quantile_q50",
        "2024-01-03T00:00:00+09:00", "intraday", True,
    )
    _write_forecast_snapshot(
        tmp_path, target, forecasts, config, "lgbm_quantile_q50",
        "2024-01-03T01:00:00+09:00", "intraday", True,
    )
    _write_forecast_snapshot(
        tmp_path, target, forecasts, config, "lgbm_quantile_q50",
        "2024-01-03T02:00:00+09:00", "intraday", True,
    )
    _write_forecast_snapshot(
        tmp_path, date(2024, 1, 1), forecasts, config, "lgbm_quantile_q50",
        "2024-01-03T02:30:00+09:00", "intraday", True,
    )

    target_dir = tmp_path / "forecast_snapshots" / "2024-01-02"
    snapshot_files = sorted(path.name for path in target_dir.glob("*.json") if path.name != "index.json")
    assert len(snapshot_files) == 2
    assert not (tmp_path / "forecast_snapshots" / "2024-01-01").exists()

    root_index = json.loads((tmp_path / "forecast_snapshots" / "index.json").read_text(encoding="utf-8"))
    assert root_index["retentionDays"] == 2
    assert root_index["maxPerDay"] == 2
    assert root_index["dates"][0]["date"] == "2024-01-02"
    assert root_index["dates"][0]["snapshotCount"] == 2
    assert root_index["dates"][0]["latest"]["observedActualHoursAtGeneration"] == 1
    assert root_index["dates"][0]["latest"]["fallbackActualHoursAtGeneration"] == 1


def test_subhour_only_in_same_day_intraday_file(tmp_path, monkeypatch):
    from python.forecast import hourly_next

    seen = []
    monkeypatch.setenv("TGEMS_H1_REGULAR", "1")
    monkeypatch.setattr(hourly_next, "regular", lambda out, forecast, snap, **kw: seen.append(snap))
    observation = dict(receivedAt="2024-01-02T07:14:32+09:00", latestAt="2024-01-02T07:05:00+09:00",
                       latestMw=31200, partialMeanMw=31000, sampleCount=2)
    for day, kind, expected in [(2, "intraday", True), (2, "etl", False), (3, "intraday", False)]:
        target = date(2024, 1, day)
        path = _write_forecast_snapshot(
            tmp_path, target, [_forecast_point_at(target, h, 30000.0) for h in range(24)],
            {"forecast_snapshots": {"enabled": True}}, "lgbm_quantile_q50",
            "2024-01-02T07:15:00+09:00", kind, True, subhour=observation,
        )
        snap = json.loads(path.read_bytes())
        assert snap.get("subhourObservation") == (observation if expected else None)
    assert [s.get("subhourObservation") for s in seen] == [observation, None]
    assert all(b"subhourObservation" not in f.read_bytes()
               for f in (tmp_path / "forecast_origins").rglob("*.json"))


def test_write_forecast_snapshot_can_include_build_stage_diagnostics(tmp_path):
    target = date(2024, 1, 2)
    forecasts = [_forecast_point_at(target, hour, 30_000.0 + hour) for hour in range(2)]
    raw_forecasts = [_forecast_point_at(target, hour, 29_500.0 + hour) for hour in range(2)]
    config = {
        "forecast_snapshots": {
            "enabled": True,
            "retention_days": 2,
            "max_per_day": 2,
        },
        "interval_calibration": {
            "rolling_conformal_floor": {"enabled": True},
        },
    }

    snapshot_path = _write_forecast_snapshot(
        tmp_path,
        target,
        forecasts,
        config,
        "lgbm_quantile_q50",
        "2024-01-03T00:00:00+09:00",
        "intraday",
        True,
        {
            "raw_lgbm": raw_forecasts,
            "pre_calibration": forecasts,
        },
    )

    assert snapshot_path is not None
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert snapshot["intervalCalibration"]["availability"] == "insufficient_history"
    assert snapshot["forecastBuild"]["stageSummary"]["raw_lgbm"]["hours"] == 2
    assert snapshot["forecastBuild"]["series"][0]["forecastMwByStage"]["raw_lgbm"] == 29_500.0
    assert snapshot["forecastBuild"]["series"][0]["forecastMwByStage"]["pre_calibration"] == 30_000.0


def test_write_forecast_snapshot_preserves_first_day_ahead_origin(tmp_path):
    target = date(2024, 1, 3)
    forecasts = [
        _forecast_point_at(target, hour, 30_000.0 + hour)
        for hour in range(24)
    ]
    first_raw = [
        _forecast_point_at(target, hour, 29_500.0 + hour)
        for hour in range(24)
    ]
    later_raw = [
        _forecast_point_at(target, hour, 31_000.0 + hour)
        for hour in range(24)
    ]
    (tmp_path / ".lgbm_model_meta.json").write_text(
        json.dumps({"artifactSha256": "artifact-a"}),
        encoding="utf-8",
    )
    config = {
        "forecast": {
            "n_weeks": 12,
            "model_contract": "test-day-ahead-contract",
        },
        "forecast_snapshots": {
            "enabled": True,
            "retention_days": 2,
            "max_per_day": 1,
        },
        "forecast_origins": {
            "enabled": True,
            "retention_days": 10,
        },
    }

    _write_forecast_snapshot(
        tmp_path,
        target,
        forecasts,
        config,
        "lgbm_quantile_q50",
        "2024-01-02T20:00:00+09:00",
        "intraday",
        True,
        {"raw_lgbm": first_raw, "pre_calibration": forecasts},
    )
    _write_forecast_snapshot(
        tmp_path,
        target,
        forecasts,
        config,
        "lgbm_quantile_q50",
        "2024-01-02T21:00:00+09:00",
        "intraday",
        True,
        {"raw_lgbm": later_raw, "pre_calibration": forecasts},
    )

    origin_path = (
        tmp_path
        / "forecast_origins"
        / target.isoformat()
        / "artifact-a.json"
    )
    origin = json.loads(origin_path.read_text(encoding="utf-8"))
    assert origin["origin"] == {
        "type": "day_ahead_first_publish",
        "immutable": True,
        "capturedAt": "2024-01-02T20:00:00+09:00",
    }
    assert (
        origin["forecastBuild"]["series"][0]["forecastMwByStage"]["raw_lgbm"]
        == 29_500.0
    )
    retained = [
        path
        for path in (tmp_path / "forecast_snapshots" / target.isoformat()).glob("*.json")
        if path.name != "index.json"
    ]
    assert len(retained) == 1
    origin_index = json.loads(
        (tmp_path / "forecast_origins" / "index.json").read_text(encoding="utf-8")
    )
    assert origin_index["dates"][0]["originCount"] == 1


def test_write_operational_calibration_snapshot_indexes_intraday_history(tmp_path):
    target = date(2024, 1, 2)
    config = {
        "operational_calibration_snapshots": {
            "enabled": True,
            "retention_days": 2,
            "max_per_day": 2,
        },
    }

    def payload(generated_at: str, base_adjustment_mw: float) -> dict:
        return {
            "schemaVersion": "1.0.0",
            "timezone": "Asia/Tokyo",
            "date": target.isoformat(),
            "generatedAt": generated_at,
            "model": "lgbm_quantile_q50",
            "source_confidence": {"residual": "observed"},
            "applied_regime_reason": ["intraday_observed_residual"],
            "applied_day_bias": 0.0,
            "correction": {
                "applied": True,
                "observedHours": 5,
                "lastObservedHour": 4,
                "baseAdjustmentMw": base_adjustment_mw,
                "appliedDayBiasMw": 0.0,
                "appliedRegimeReason": ["intraday_observed_residual"],
                "businessTypeTransitionPriorApplied": False,
                "businessTypeTransitionApplied": False,
                "positiveResidualMitigationApplied": False,
                "negResidualRecoveryDampingApplied": True,
            },
            "hourlyDiagnostics": [
                {
                    "hour": 4,
                    "actualMw": 24_000.0,
                    "actualSource": "observed",
                    "calibrationDeltaMw": None,
                },
                {
                    "hour": 8,
                    "actualMw": None,
                    "actualSource": None,
                    "calibrationDeltaMw": base_adjustment_mw,
                },
            ],
        }

    _write_operational_calibration_snapshot(
        tmp_path,
        target,
        payload("2024-01-03T00:00:00+09:00", -300.0),
        config,
    )
    _write_operational_calibration_snapshot(
        tmp_path,
        target,
        payload("2024-01-03T01:00:00+09:00", -400.0),
        config,
    )
    _write_operational_calibration_snapshot(
        tmp_path,
        target,
        payload("2024-01-03T02:00:00+09:00", -500.0),
        config,
    )
    _write_operational_calibration_snapshot(
        tmp_path,
        date(2024, 1, 1),
        {**payload("2024-01-03T02:30:00+09:00", -200.0), "date": "2024-01-01"},
        config,
    )

    target_dir = (
        tmp_path
        / "reports"
        / "internal"
        / "operational-calibration"
        / "snapshots"
        / "2024-01-02"
    )
    snapshot_files = sorted(
        path.name for path in target_dir.glob("*.json") if path.name != "index.json"
    )
    assert len(snapshot_files) == 2

    root_index = json.loads(
        (
            tmp_path
            / "reports"
            / "internal"
            / "operational-calibration"
            / "snapshots"
            / "index.json"
        ).read_text(encoding="utf-8")
    )
    assert root_index["retentionDays"] == 2
    assert root_index["maxPerDay"] == 2
    assert root_index["dates"][0]["date"] == "2024-01-02"
    assert root_index["dates"][0]["snapshotCount"] == 2
    assert root_index["dates"][0]["latest"]["lastObservedHour"] == 4
    assert root_index["dates"][0]["latest"]["negResidualRecoveryDampingApplied"] is True


def _recent_supply_cache(supply_mw: float = 34_000.0) -> pd.DataFrame:
    base = pd.Timestamp("2024-01-08T00:00:00+09:00")
    return pd.DataFrame({
        "ts": [base + pd.Timedelta(hours=i) for i in range(24 * 14)],
        "supply_mw": [supply_mw] * (24 * 14),
    })


def _reserve_risk_config() -> dict:
    return {
        "anomaly": {
            "reserve_risk": {
                "warning_pct": 92.0,
                "critical_pct": 97.0,
            }
        }
    }


def test_build_status_json_allows_today_forecast_critical_when_no_actual_override():
    today = date(2024, 1, 22)
    yesterday = date(2024, 1, 21)

    result = build_status_json(
        ok_set={yesterday},
        fail_set=set(),
        summaries={},
        csv_dates={yesterday},
        today=today,
        today_fc=[_forecast_point(today, 33_000.0)],
        tomorrow=date(2024, 1, 23),
        tomorrow_fc=[],
        cache=_recent_supply_cache(),
        config=_reserve_risk_config(),
    )

    assert result["today"]["severity"] == "critical"


def test_build_status_json_uses_same_day_supply_for_forecast_severity():
    today = date(2024, 1, 22)
    yesterday = date(2024, 1, 21)
    historical_cache = _recent_supply_cache(supply_mw=34_000.0)
    same_day_supply = pd.DataFrame({
        "ts": [pd.Timestamp("2024-01-22T11:00:00+09:00")],
        "supply_mw": [40_350.0],
    })
    extended_cache = pd.concat([historical_cache, same_day_supply], ignore_index=True)

    result = build_status_json(
        ok_set={yesterday},
        fail_set=set(),
        summaries={},
        csv_dates={yesterday},
        today=today,
        today_fc=[_forecast_point(today, 34_889.5)],
        tomorrow=date(2024, 1, 23),
        tomorrow_fc=[],
        cache=historical_cache,
        config=_reserve_risk_config(),
        extended_cache=extended_cache,
    )

    assert result["today"]["severity"] == "info"


def test_build_status_json_uses_display_cache_for_peak_temperature():
    today = date(2024, 1, 22)
    yesterday = date(2024, 1, 21)
    peak_ts = pd.Timestamp("2024-01-22T11:00:00+09:00")
    model_cache = pd.DataFrame({
        "ts": [peak_ts],
        "supply_mw": [40_000.0],
        "temp_c": [31.5],
    })
    display_cache = pd.DataFrame({
        "ts": [peak_ts],
        "supply_mw": [40_000.0],
        "temp_c": [28.0],
    })

    result = build_status_json(
        ok_set={yesterday},
        fail_set=set(),
        summaries={},
        csv_dates={yesterday},
        today=today,
        today_fc=[_forecast_point(today, 34_000.0)],
        tomorrow=date(2024, 1, 23),
        tomorrow_fc=[],
        cache=_recent_supply_cache(),
        config=_reserve_risk_config(),
        extended_cache=model_cache,
        display_cache=display_cache,
    )

    assert result["today"]["peakTempC"] == pytest.approx(28.0)


def test_build_status_json_caps_tomorrow_forecast_severity_at_warning():
    today = date(2024, 1, 22)
    yesterday = date(2024, 1, 21)
    tomorrow = date(2024, 1, 23)

    result = build_status_json(
        ok_set={yesterday},
        fail_set=set(),
        summaries={},
        csv_dates={yesterday},
        today=today,
        today_fc=[],
        tomorrow=tomorrow,
        tomorrow_fc=[_forecast_point(tomorrow, 33_000.0)],
        cache=_recent_supply_cache(),
        config=_reserve_risk_config(),
    )

    assert result["tomorrow"]["severity"] == "warning"


def test_load_existing_forecast_returns_published_forecast(tmp_path):
    forecast_dir = tmp_path / "forecast"
    forecast_dir.mkdir()
    (forecast_dir / "2024-01-01.json").write_text(json.dumps({
        "date": "2024-01-01",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "model": {"name": "lgbm_quantile_q50_intraday_residual"},
        "series": [
            {
                "ts": "2024-01-01T00:00:00+09:00",
                "forecastMw": 30_000.0,
                "p95LowerMw": 29_000.0,
                "p95UpperMw": 31_000.0,
                "p99LowerMw": 28_000.0,
                "p99UpperMw": 32_000.0,
            }
        ],
    }), encoding="utf-8")

    fc_list, model_name = _load_existing_forecast(tmp_path, date(2024, 1, 1))

    assert model_name == "lgbm_quantile_q50_intraday_residual"
    assert len(fc_list) == 1
    assert fc_list[0].forecast_mw == pytest.approx(30_000.0)


def test_load_existing_forecast_missing_file_returns_empty(tmp_path):
    fc_list, model_name = _load_existing_forecast(tmp_path, date(2024, 1, 1))

    assert fc_list == []
    assert model_name is None


def test_freeze_observed_forecast_hours_keeps_published_observed_hours(tmp_path):
    target = date(2024, 1, 2)
    forecast_dir = tmp_path / "forecast"
    actual_dir = tmp_path / "actual"
    forecast_dir.mkdir()
    actual_dir.mkdir()
    (forecast_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "model": {"name": "lgbm_quantile_q50_intraday_residual"},
        "series": [
            {
                "ts": "2024-01-02T10:00:00+09:00",
                "forecastMw": 31_000.0,
                "p95LowerMw": 30_000.0,
                "p95UpperMw": 32_000.0,
                "p99LowerMw": 29_500.0,
                "p99UpperMw": 32_500.0,
            },
            {
                "ts": "2024-01-02T11:00:00+09:00",
                "forecastMw": 32_000.0,
                "p95LowerMw": 31_000.0,
                "p95UpperMw": 33_000.0,
                "p99LowerMw": 30_500.0,
                "p99UpperMw": 33_500.0,
            },
        ],
    }), encoding="utf-8")
    (actual_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": [
            {
                "ts": "2024-01-02T10:00:00+09:00",
                "actualMw": 31_500.0,
                "actualSource": "observed",
            },
            {
                "ts": "2024-01-02T11:00:00+09:00",
                "actualMw": None,
                "actualSource": None,
            },
        ],
    }), encoding="utf-8")

    result, model_name = _freeze_observed_forecast_hours(
        tmp_path,
        target,
        [_forecast_point_at(target, 10, 29_000.0), _forecast_point_at(target, 11, 30_000.0)],
        "lgbm_quantile_q50",
    )

    assert model_name == "lgbm_quantile_q50"
    assert result[0].forecast_mw == pytest.approx(31_000.0)
    assert result[0].p95_upper_mw == pytest.approx(32_000.0)
    assert result[1].forecast_mw == pytest.approx(30_000.0)


def test_freeze_observed_forecast_hours_can_be_bypassed_for_manual_refresh(tmp_path):
    target = date(2024, 1, 2)
    forecast_dir = tmp_path / "forecast"
    actual_dir = tmp_path / "actual"
    forecast_dir.mkdir()
    actual_dir.mkdir()
    (forecast_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "model": {"name": "lgbm_quantile_q50_intraday_residual"},
        "series": [
            {
                "ts": "2024-01-02T10:00:00+09:00",
                "forecastMw": 31_000.0,
                "p95LowerMw": 30_000.0,
                "p95UpperMw": 32_000.0,
                "p99LowerMw": 29_500.0,
                "p99UpperMw": 32_500.0,
            },
        ],
    }), encoding="utf-8")
    (actual_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": [
            {
                "ts": "2024-01-02T10:00:00+09:00",
                "actualMw": 31_500.0,
                "actualSource": "observed",
            },
        ],
    }), encoding="utf-8")

    result, model_name = _freeze_observed_forecast_hours(
        tmp_path,
        target,
        [_forecast_point_at(target, 10, 29_000.0)],
        "lgbm_quantile_q50",
        preserve_observed_hours=False,
    )

    assert model_name == "lgbm_quantile_q50"
    assert result[0].forecast_mw == pytest.approx(29_000.0)


def test_freeze_observed_forecast_hours_does_not_freeze_tepco_fallback(tmp_path):
    target = date(2024, 1, 2)
    forecast_dir = tmp_path / "forecast"
    actual_dir = tmp_path / "actual"
    forecast_dir.mkdir()
    actual_dir.mkdir()
    (forecast_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "model": {"name": "lgbm_quantile_q50_intraday_residual"},
        "series": [
            {
                "ts": "2024-01-02T23:00:00+09:00",
                "forecastMw": 31_000.0,
                "p95LowerMw": 30_000.0,
                "p95UpperMw": 32_000.0,
                "p99LowerMw": 29_500.0,
                "p99UpperMw": 32_500.0,
            },
        ],
    }), encoding="utf-8")
    (actual_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": [
            {
                "ts": "2024-01-02T23:00:00+09:00",
                "actualMw": 30_800.0,
                "actualSource": "tepco_forecast_fallback",
            },
        ],
    }), encoding="utf-8")

    result, model_name = _freeze_observed_forecast_hours(
        tmp_path,
        target,
        [_forecast_point_at(target, 23, 29_000.0)],
        "lgbm_quantile_q50",
    )

    assert model_name == "lgbm_quantile_q50"
    assert result[0].forecast_mw == pytest.approx(29_000.0)


def test_intraday_correction_uses_current_model_before_freezing_observed_hours(tmp_path):
    target = date(2024, 1, 2)
    forecast_dir = tmp_path / "forecast"
    actual_dir = tmp_path / "actual"
    forecast_dir.mkdir()
    actual_dir.mkdir()
    published_series = []
    actual_series = []
    for hour in range(10, 13):
        published_series.append({
            "ts": f"2024-01-02T{hour:02d}:00:00+09:00",
            "forecastMw": 35_000.0,
            "p95LowerMw": 34_500.0,
            "p95UpperMw": 35_500.0,
            "p99LowerMw": 34_200.0,
            "p99UpperMw": 35_800.0,
        })
        actual_series.append({
            "ts": f"2024-01-02T{hour:02d}:00:00+09:00",
            "actualMw": 33_000.0,
            "actualSource": "observed",
        })
    (forecast_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "model": {"name": "lgbm_quantile_q50_intraday_residual"},
        "series": published_series,
    }), encoding="utf-8")
    (actual_dir / "2024-01-02.json").write_text(json.dumps({
        "date": "2024-01-02",
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": actual_series,
    }), encoding="utf-8")

    raw_forecasts = [
        _forecast_point_at(target, 10, 32_000.0),
        _forecast_point_at(target, 11, 32_000.0),
        _forecast_point_at(target, 12, 32_000.0),
        _forecast_point_at(target, 13, 34_000.0),
    ]
    corrected, corrected_model = _apply_intraday_residual_correction(
        tmp_path,
        target,
        raw_forecasts,
        "lgbm_quantile_q50",
        {
            "intraday_correction": {
                "lookback_hours": 3,
                "min_observed_hours": 3,
                "shrinkage": 0.5,
                "decay_per_hour": 1.0,
            },
        },
        stage_forecasts={
            "raw_lgbm": [
                _forecast_point_at(target, 10, 31_900.0),
                _forecast_point_at(target, 11, 31_900.0),
                _forecast_point_at(target, 12, 31_900.0),
                _forecast_point_at(target, 13, 33_800.0),
            ],
            "pre_calibration": raw_forecasts,
        },
    )
    frozen_forecasts, frozen_model = _freeze_observed_forecast_hours(
        tmp_path,
        target,
        corrected,
        corrected_model,
    )

    assert frozen_model == "lgbm_quantile_q50_intraday_residual"
    assert frozen_forecasts[0].forecast_mw == pytest.approx(35_000.0)
    assert frozen_forecasts[3].forecast_mw == pytest.approx(34_500.0)
    calibration_path = (
        tmp_path
        / "reports"
        / "internal"
        / "operational-calibration"
        / "2024-01-02.json"
    )
    calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
    assert calibration["forecast_build"]["stageSummary"]["raw_lgbm"]["hours"] == 4
    hour_13 = next(row for row in calibration["hourlyDiagnostics"] if row["hour"] == 13)
    assert hour_13["forecastMwByStage"]["raw_lgbm"] == pytest.approx(33_800.0)
    assert hour_13["preCalibrationForecastMw"] == pytest.approx(34_000.0)
    assert hour_13["postCalibrationForecastMw"] == pytest.approx(34_500.0)
    assert hour_13["calibrationDeltaMw"] == pytest.approx(500.0)


# ── compute_missing_days ──────────────────────────────────────────────────────

def test_compute_missing_days_empty():
    assert compute_missing_days(set()) == []


def test_compute_missing_days_no_gaps():
    dates = {date(2024, 1, d) for d in range(1, 6)}  # Jan 1-5
    # Missing days only checked up to yesterday. If all provided days are in the past,
    # result should be empty if no gaps.
    result = compute_missing_days(dates)
    # All days 1-5 covered, no missing days
    assert "2024-01-02" not in result
    assert "2024-01-03" not in result


def test_compute_missing_days_detects_gap():
    dates = {date(2024, 1, 1), date(2024, 1, 3)}  # Jan 2 is missing
    result = compute_missing_days(dates)
    assert "2024-01-02" in result


def test_compute_missing_days_returns_iso_strings():
    dates = {date(2024, 1, 1), date(2024, 1, 3)}
    result = compute_missing_days(dates)
    for d in result:
        assert len(d) == 10 and d[4] == "-" and d[7] == "-"


# ── discover_csv_files ────────────────────────────────────────────────────────

def test_discover_csv_files_finds_files(tmp_path):
    (tmp_path / "20240101_power_usage.csv").touch()
    (tmp_path / "20240102_power_usage.csv").touch()
    (tmp_path / "irrelevant.csv").touch()
    result = discover_csv_files(tmp_path)
    assert date(2024, 1, 1) in result
    assert date(2024, 1, 2) in result
    assert len(result) == 2


def test_discover_csv_files_recursive(tmp_path):
    sub = tmp_path / "2024" / "202401"
    sub.mkdir(parents=True)
    (sub / "20240115_power_usage.csv").touch()
    result = discover_csv_files(tmp_path)
    assert date(2024, 1, 15) in result


def test_discover_csv_files_sorted(tmp_path):
    (tmp_path / "20240103_power_usage.csv").touch()
    (tmp_path / "20240101_power_usage.csv").touch()
    (tmp_path / "20240102_power_usage.csv").touch()
    result = discover_csv_files(tmp_path)
    keys = list(result.keys())
    assert keys == sorted(keys)


def test_discover_csv_files_ignores_invalid_names(tmp_path):
    (tmp_path / "badname_power_usage.csv").touch()
    result = discover_csv_files(tmp_path)
    assert len(result) == 0


# ── extract_day_summary ───────────────────────────────────────────────────────

def test_extract_day_summary_structure():
    hourly = _make_hourly_df()
    parsed = TepcoDailyParsed(
        source_path="fake.csv",
        encoding_used="utf-8",
        updated_at=None,
        summary_blocks={},
        hourly=hourly,
        five_min=pd.DataFrame(),
        quality={},
    )
    result = extract_day_summary(date(2024, 1, 1), parsed)
    assert result["date"] == "2024-01-01"
    assert "peakActualMw" in result
    assert "peakActualAt" in result
    assert "peakUsagePct" in result
    assert "peakSupplyMw" in result


def test_extract_day_summary_peak_is_max():
    hourly = _make_hourly_df()
    parsed = TepcoDailyParsed(
        source_path="fake.csv",
        encoding_used="utf-8",
        updated_at=None,
        summary_blocks={},
        hourly=hourly,
        five_min=pd.DataFrame(),
        quality={},
    )
    result = extract_day_summary(date(2024, 1, 1), parsed)
    # _make_hourly_df: actual_mw = 30000 + h*100, max at h=23 → 32300
    assert result["peakActualMw"] == 32300.0
