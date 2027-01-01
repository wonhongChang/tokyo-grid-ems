#!/usr/bin/env python3
"""
Tokyo Grid EMS — ETL batch runner (Phase 2).

Flow
----
1. Load state (.etl_state.json) and hourly cache (.hourly_cache.parquet).
2. Discover CSV files under data/raw/.
3. For each new date:
   a. Parse CSV + quality gate.
   b. Compute baseline forecast using history BEFORE that date.
   c. Detect anomalies (reserve risk / spike+drop / drift).
   d. Write alerts/YYYY-MM-DD.json and forecast/YYYY-MM-DD.json.
   e. Append to hourly cache.
4. Save updated cache and state.
5. Generate today/tomorrow forecast JSONs.
6. Write status.json.

Usage
-----
    python python/etl/run_batch.py
    python python/etl/run_batch.py --full-backfill
    python python/etl/run_batch.py --input data/raw --out web/public --config config.yaml
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from python.tepc_parser import parse_tepc_daily_csv
from python.etl.quality_gate import run_quality_gate, QualityStatus
from python.forecast.baseline import (
    compute_forecast, forecast_to_dict, peak_of_forecasts, HourlyForecast,
)
from python.forecast.interval_calibration import calibrate_p95_half_widths
from python.forecast.rolling_interval_calibration import (
    build_lead_conformal_profile,
    build_rolling_conformal_floor_profile,
    interval_time_band,
    serving_policy_fingerprint,
)
from python.anomaly.detector import (
    DEFAULT_RESERVE_CRITICAL_PCT,
    DEFAULT_RESERVE_WARNING_PCT,
    detect_anomalies,
)

JST = ZoneInfo("Asia/Tokyo")

_LGBM_MODEL_NAME = ".lgbm_model.pkl"
_LGBM_MODEL_METADATA_NAME = ".lgbm_model_meta.json"
_LGBM_SHADOW_MODEL_NAME = ".lgbm_model.shadow.pkl"
_LGBM_SHADOW_METADATA_NAME = ".lgbm_model.shadow_meta.json"
_LGBM_ROLLBACK_MODEL_NAME = ".lgbm_model.rollback.pkl"
_LGBM_ROLLBACK_METADATA_NAME = ".lgbm_model.rollback_meta.json"
_MODEL_PROMOTION_REPORT = "metrics/model_promotion.json"
_LGBM_MIN_ROWS   = 90 * 24
_TEPCO_FORECAST_FALLBACK_SOURCE = "tepco_forecast_fallback"
_FORECAST_SNAPSHOT_PATH_NAME = "forecast_snapshots"
_FORECAST_ORIGIN_PATH_NAME = "forecast_origins"
_OPERATIONAL_CALIBRATION_SNAPSHOT_PATH_NAME = (
    "reports/internal/operational-calibration/snapshots"
)


@dataclass(frozen=True)
class ForecastBuildResult:
    forecasts: list[HourlyForecast]
    model_name: str
    stages: dict[str, list[HourlyForecast]]
    metadata: dict = field(default_factory=dict)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def load_config(config_path: Path) -> dict:
    if config_path.exists():
        with config_path.open(encoding="utf-8") as f:
            return yaml.safe_load(f)
    return {
        "forecast": {"n_weeks": 12, "min_samples_per_slot": 4},
        "weather_forecast_bias_correction": {
            "enabled": False,
            "lookback_hours": 4,
            "observation_lag_hours": 1,
            "horizon_hours": 4,
            "min_abs_bias_c": 0.8,
            "max_abs_bias_c": 2.5,
            "decay_per_hour": 0.75,
        },
        "intraday_correction": {
            "negative_residual_damping": {
                "enabled": True,
                "min_reference_hour": 12,
                "multiplier": 0.5,
            },
            "negative_residual_near_term_floor": {
                "enabled": True,
                "target_hours": [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20],
                "min_reference_hour": 10,
                "max_lead_hours": 2,
                "min_adjustment_mw": 500,
                "actual_reference_slack_mw": 500,
                "anchor_slack_mw": 1200,
                "drop_slope_allowance_fraction": 0.25,
                "max_drop_slope_allowance_mw": 400,
                "max_restore_mw": 700,
                "min_restore_mw": 100,
            },
            "midday_residual_deweight": {
                "enabled": True,
                "hours": [12],
                "weight": 0.25,
                "min_abs_residual_mw": 600,
            },
            "shape_guard": {
                "enabled": True,
                "min_reference_hour": 12,
                "hours": [15, 16, 17, 18, 19],
                "max_drop_mw": 1000,
            },
            "ramp_guard": {
                "enabled": True,
                "min_reference_hour": 10,
                "max_lead_hours": 3,
                "max_increase_mw_by_lead_hour": [1800, 2400, 3000],
                "max_decrease_mw_by_lead_hour": [1600, 2600, 3600],
                "observed_drop_relaxation": {
                    "enabled": True,
                    "min_recent_drop_mw": 500,
                    "lookback_hours": 2,
                    "skip_shape_guard": True,
                    "max_decrease_mw_by_lead_hour": [1600, 2800, 4200],
                    "decline_support": {
                        "enabled": True,
                        "business_day_only": True,
                        "min_lead_hours": 1,
                        "max_support_delta_mw": -900,
                        "max_decrease_mw_by_lead_hour": [2600, 4800, 6500],
                    },
                },
            },
        },
        "adjustment": {
            "midday_transition_guard": {
                "enabled": True,
                "hours": [12],
                "min_negative_delta_mw": 500,
                "min_excess_mw": 300,
                "shrinkage": 0.5,
                "triggered_shrinkage": 0.75,
                "max_downward_adjustment_mw": 900,
                "triggered_max_downward_adjustment_mw": 1200,
                "same_day_softening_min_latest_hour": 10,
                "same_day_softening_delta_mw": -300,
                "use_recent_quantile_when_softening": True,
            },
            "localized_shape_spike_guard": {
                "enabled": True,
                "business_day_only": True,
                "hours": [13, 14, 15, 16, 17],
                "min_neighbor_excess_mw": 600,
                "neighbor_buffer_mw": 450,
                "max_supporting_delta_mw": 500,
                "max_weather_delta_c": 2.0,
                "max_same_day_slope_mw": 900,
                "shrinkage": 0.75,
                "max_reduction_mw": 700,
                "min_reduction_mw": 100,
                "morning_spike": {
                    "enabled": True,
                    "hours": [8, 9, 10],
                    "min_neighbor_excess_mw": 1000,
                    "min_forecast_delta_over_support_mw": 1000,
                    "min_next_drop_mw": 800,
                    "neighbor_buffer_mw": 400,
                    "max_weather_delta_c": 3.5,
                    "shrinkage": 0.75,
                    "max_reduction_mw": 1400,
                    "min_reduction_mw": 100,
                    "slope_overreaction": {
                        "enabled": True,
                        "min_forecast_delta_mw": 4000,
                        "min_forecast_delta_over_support_mw": 900,
                        "min_weather_delta_c": 1.5,
                        "min_discomfort_delta": 2.0,
                        "max_weather_delta_c": 6.0,
                    },
                },
            },
        },
        "forecast_snapshots": {
            "enabled": True,
            "retention_days": 21,
            "max_per_day": 16,
        },
        "operational_calibration_snapshots": {
            "enabled": True,
            "retention_days": 14,
            "max_per_day": 24,
        },
        "anomaly": {
            "reserve_risk": {
                "warning_pct": DEFAULT_RESERVE_WARNING_PCT,
                "critical_pct": DEFAULT_RESERVE_CRITICAL_PCT,
            },
            "drift": {"ewma_alpha": 0.3, "threshold_mw": 800.0, "sustained_hours": 3},
        },
    }

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def load_state(out_dir: Path) -> dict:
    p = out_dir / ".etl_state.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"okDates": [], "failedDates": [], "summaries": {}}


def save_state(out_dir: Path, state: dict) -> None:
    p = out_dir / ".etl_state.json"
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

# ---------------------------------------------------------------------------
# Hourly cache (parquet)
# ---------------------------------------------------------------------------

_CACHE_COLS = [
    "ts", "actual_mw", "forecast_mw", "usage_pct", "supply_mw",
    "actual_source",
    "temp_c", "apparent_temp_c", "humidity_pct", "discomfort_index",
    "weather_source",
]
_CACHE_PATH_NAME = ".hourly_cache.parquet"


def _cache_default_value(col: str):
    return None if col in {"actual_source", "weather_source"} else float("nan")


def load_hourly_cache(out_dir: Path) -> pd.DataFrame:
    p = out_dir / _CACHE_PATH_NAME
    if p.exists():
        df = pd.read_parquet(p)
        if "ts" in df.columns and df["ts"].dt.tz is None:
            df["ts"] = df["ts"].dt.tz_localize("Asia/Tokyo")
        if "actual_source" not in df.columns:
            df["actual_source"] = None
            if "actual_mw" in df.columns:
                df.loc[df["actual_mw"].notna(), "actual_source"] = "observed_legacy"
        for col in ["temp_c", "apparent_temp_c", "humidity_pct", "discomfort_index", "weather_source"]:
            if col not in df.columns:
                df[col] = _cache_default_value(col)
        return df
    return pd.DataFrame(columns=_CACHE_COLS)


def save_hourly_cache(out_dir: Path, cache: pd.DataFrame) -> None:
    if cache.empty:
        return
    (out_dir / _CACHE_PATH_NAME).parent.mkdir(parents=True, exist_ok=True)
    save_cols = [c for c in _CACHE_COLS if c in cache.columns]
    to_save = cache[save_cols].copy()
    if "actual_mw" in to_save.columns:
        source_rank = {
            _TEPCO_FORECAST_FALLBACK_SOURCE: 1,
            "observed_legacy": 2,
            "observed": 3,
        }
        to_save["_actual_rank"] = (
            to_save.get("actual_source", pd.Series(index=to_save.index, dtype="object"))
            .map(source_rank)
            .fillna(to_save["actual_mw"].notna().astype(int) * 2)
            .astype(int)
        )
        to_save = (
            to_save.sort_values(["ts", "_actual_rank"], ascending=[True, False])
                   .drop_duplicates(subset=["ts"], keep="first")
                   .drop(columns=["_actual_rank"])
        )
    else:
        to_save = to_save.drop_duplicates(subset=["ts"], keep="first")
    to_save.sort_values("ts").to_parquet(out_dir / _CACHE_PATH_NAME, index=False)


def _extract_cache_rows(hourly: pd.DataFrame) -> pd.DataFrame:
    result = hourly.copy()
    if "actual_source" not in result.columns:
        result["actual_source"] = None
    if "actual_mw" in result.columns:
        result.loc[result["actual_mw"].notna(), "actual_source"] = "observed"
    cols = [c for c in _CACHE_COLS if c in result.columns]
    return result[cols].copy()

# ---------------------------------------------------------------------------
# CSV discovery
# ---------------------------------------------------------------------------

def discover_csv_files(input_dir: Path) -> dict[date, Path]:
    result: dict[date, Path] = {}
    for csv_path in input_dir.rglob("*_power_usage.csv"):
        date_part = csv_path.stem.split("_")[0]
        if len(date_part) == 8 and date_part.isdigit():
            try:
                d = date(int(date_part[:4]), int(date_part[4:6]), int(date_part[6:8]))
                result[d] = csv_path
            except ValueError:
                continue
    return dict(sorted(result.items()))

# ---------------------------------------------------------------------------
# Per-day summary
# ---------------------------------------------------------------------------

def extract_day_summary(d: date, parsed) -> dict:
    hourly = parsed.hourly
    peak_idx = hourly["actual_mw"].idxmax()
    peak_row = hourly.loc[peak_idx]
    peak_ts = peak_row["ts"]
    return {
        "date": d.isoformat(),
        "peakActualMw": round(float(peak_row["actual_mw"]), 1) if pd.notna(peak_row["actual_mw"]) else None,
        "peakActualAt": peak_ts.isoformat(timespec="seconds") if pd.notna(peak_ts) else None,
        "peakUsagePct": round(float(hourly["usage_pct"].max()), 1) if "usage_pct" in hourly.columns else None,
        "peakSupplyMw": round(float(hourly["supply_mw"].max()), 1) if "supply_mw" in hourly.columns else None,
    }

# ---------------------------------------------------------------------------
# JSON builders
# ---------------------------------------------------------------------------

def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(
        data,
        ensure_ascii=False,
        indent=2,
        allow_nan=False,
    )
    temp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp_path.write_text(encoded, encoding="utf-8")
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def ts_now() -> str:
    return datetime.now(tz=JST).isoformat(timespec="seconds")


def build_alerts_json(d: date, events: list[dict]) -> dict:
    summary = {"critical": 0, "warning": 0, "info": 0}
    for e in events:
        sev = e.get("severity", "info")
        summary[sev] = summary.get(sev, 0) + 1
    return {
        "date": d.isoformat(),
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "summary": summary,
        "events": events,
    }


def _reserve_risk_severity_from_alerts_payload(payload: dict | None) -> str | None:
    """Return status severity from reserve-risk alerts only.

    The dashboard's day badge represents TEPCO usage-rate risk:
    stable below 92%, warning from 92% to below 97%, critical at 97%+.
    Forecast interval misses and drift can still appear in the alert list, but
    they should not turn the day tab into a usage-risk warning.
    """
    if payload is None:
        return None

    severities = [
        event.get("severity", "info")
        for event in payload.get("events", [])
        if event.get("type") == "reserve_risk"
    ]
    if "critical" in severities:
        return "critical"
    if "warning" in severities:
        return "warning"
    return "info"


def build_actual_json(d: date, hourly: pd.DataFrame) -> dict:
    series = []
    for _, row in hourly.sort_values("ts").iterrows():
        ts = row["ts"]
        if pd.isna(ts):
            continue
        actual_mw      = row.get("actual_mw")
        forecast_mw    = row.get("forecast_mw")
        usage_pct      = row.get("usage_pct")
        supply_mw      = row.get("supply_mw")
        series.append({
            "ts": ts.isoformat(timespec="seconds"),
            "actualMw":          round(float(actual_mw),   1) if pd.notna(actual_mw)   else None,
            "tepcoForecastMw":   round(float(forecast_mw), 1) if pd.notna(forecast_mw) else None,
            "usagePct":          round(float(usage_pct),   1) if pd.notna(usage_pct)   else None,
            "supplyMw":          round(float(supply_mw),   1) if pd.notna(supply_mw)   else None,
        })
    return {
        "date": d.isoformat(),
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": series,
    }


def _normalize_forecast_bands(
    fc_list: list[HourlyForecast],
    config: dict | None = None,
    interval_floor_profile: dict | None = None,
    preserved_timestamps: set[str] | None = None,
) -> list[HourlyForecast]:
    result: list[HourlyForecast] = []
    floor_by_band = (
        interval_floor_profile.get("floorsMwByTimeBand", {})
        if interval_floor_profile
        and interval_floor_profile.get("availability") == "ok"
        else {}
    )
    served_target = (
        interval_floor_profile.get("servedTarget", {})
        if interval_floor_profile
        and interval_floor_profile.get("availability") == "ok"
        else {}
    )
    target_by_band = (
        served_target.get("targetWidthsMwByTimeBand", {})
        if served_target.get("availability") == "ok"
        and served_target.get("application")
        == "replace_symmetric_p95_half_width"
        else {}
    )
    preserved_timestamps = preserved_timestamps or set()
    for forecast in fc_list:
        if forecast.ts in preserved_timestamps:
            result.append(forecast)
            continue
        point_forecast_mw = round(float(forecast.forecast_mw), 1)
        ordered_p95_lower = round(
            min(float(forecast.p95_lower_mw), float(forecast.p95_upper_mw), point_forecast_mw),
            1,
        )
        ordered_p95_upper = round(
            max(float(forecast.p95_lower_mw), float(forecast.p95_upper_mw), point_forecast_mw),
            1,
        )
        try:
            forecast_hour = pd.Timestamp(forecast.ts).hour
        except (TypeError, ValueError):
            forecast_hour = -1
        time_band = interval_time_band(forecast_hour)
        target_half_width = served_target.get("targetWidthsMwByHour", {}).get(
            str(forecast_hour), target_by_band.get(time_band)
        )
        if target_half_width is not None:
            half_lo = half_hi = max(0.0, float(target_half_width))
        else:
            minimum_half_width = floor_by_band.get(time_band)
            half_lo, half_hi = calibrate_p95_half_widths(
                point_forecast_mw - ordered_p95_lower,
                ordered_p95_upper - point_forecast_mw,
                config,
                minimum_half_width_mw=minimum_half_width,
            )
        p95_lower = round(point_forecast_mw - half_lo, 1)
        p95_upper = round(point_forecast_mw + half_hi, 1)
        p99_lower = round(p95_lower - half_lo, 1)
        p99_upper = round(p95_upper + half_hi, 1)
        result.append(HourlyForecast(
            ts=forecast.ts,
            forecast_mw=point_forecast_mw,
            p95_lower_mw=p95_lower,
            p95_upper_mw=p95_upper,
            p99_lower_mw=p99_lower,
            p99_upper_mw=p99_upper,
        ))
    return result


def build_forecast_json(
    d: date,
    fc_list: list,
    config: dict,
    model_name: str = "baseline_dow_hour_mean",
    *,
    out_dir: Path | None = None,
    generated_at: str | None = None,
    preserve_observed_bands: bool = False,
    d1_policy: dict | None = None,
    d0_refit: bool = False,
    long_window: bool = False,
    winter: bool = False,
) -> dict:
    if not fc_list:
        return {
            "date": d.isoformat(),
            "timezone": "Asia/Tokyo",
            "availability": "not_yet_available",
            "series": [],
            "message": "Insufficient historical data for this date.",
        }
    cfg_fc = config.get("forecast", {})
    model_metadata = {}
    if out_dir is not None:
        metadata_path = out_dir / _LGBM_MODEL_METADATA_NAME
        if metadata_path.exists():
            try:
                model_metadata = json.loads(
                    metadata_path.read_text(encoding="utf-8")
                )
            except (OSError, json.JSONDecodeError):
                model_metadata = {}
    if d0_refit:
        from python.forecast import d0_refit as refit
        if model_metadata.get("artifactSha256") != refit.REFERENCE or not model_name.startswith("lgbm_"):
            raise ValueError("invalid D0 reference")
        model_metadata["artifactSha256"] = refit.winter.ARTIFACT if winter else refit.ARTIFACT
        if long_window:
            model_metadata["artifactSha256"] = refit.winter.LONG
    lead_policy = config.get("served_interval_calibration", {})
    if (
        out_dir is not None
        and lead_policy.get("enabled")
        and lead_policy.get("mode") == "lead_aware_conformal_target_width"
    ):
        interval_floor_profile = build_lead_conformal_profile(
            out_dir, d, config, generated_at or ts_now(),
            model_metadata.get("artifactSha256") if model_name.startswith("lgbm_") else None,
        )
    else:
        interval_floor_profile = (
            build_rolling_conformal_floor_profile(out_dir, d, config)
            if out_dir is not None else None
        )
    observed_hours = (
        _load_observed_actual_hours(out_dir, d)
        if out_dir and preserve_observed_bands else set()
    )
    preserved = {
        point.ts for point in fc_list
        if pd.Timestamp(point.ts).hour in observed_hours
    }
    if d1_policy:
        from python.forecast.d1_component import shift
        differences = [p.forecast_mw - r for p, r in zip(fc_list, d1_policy["referenceMw"], strict=True)]
        fc_list = [shift(p, -d) for p, d in zip(fc_list, differences)]
    fc_list = _normalize_forecast_bands(
        fc_list, config, interval_floor_profile=interval_floor_profile,
        preserved_timestamps=preserved,
    )
    if d1_policy:
        fc_list = [shift(p, d) for p, d in zip(fc_list, differences)]
    if interval_floor_profile is not None:
        interval_floor_profile["preservedObservedHours"] = sorted(observed_hours)
    model = {
        "name": model_name,
        "version": "mvp-1",
        "nWeeks": cfg_fc.get("n_weeks", 12),
    }
    if model_name.startswith("lgbm_"):
        if cfg_fc.get("model_contract"):
            model["contract"] = str(cfg_fc["model_contract"])
        if model_metadata.get("artifactSha256"):
            model["artifactSha256"] = str(model_metadata["artifactSha256"])
    payload = {
        "date": d.isoformat(),
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "model": model,
        "servingPolicyFingerprint": serving_policy_fingerprint(config),
        "peak": peak_of_forecasts(fc_list),
        "series": [forecast_to_dict(f) for f in fc_list],
    }
    if interval_floor_profile is not None:
        payload["intervalCalibration"] = interval_floor_profile
    if d1_policy:
        payload["servingPolicyFingerprint"] = d1_policy["fingerprint"]
        payload["d1PointPolicy"] = {k: v for k, v in d1_policy.items() if k != "referenceMw"}
        for row, reference in zip(payload["series"], d1_policy["referenceMw"], strict=True):
            row["intervalReferenceForecastMw"] = reference
    return payload


def _load_existing_forecast(out_dir: Path, d: date, *, reference=False, baseline=False, winter=False, long_window=False) -> tuple[list[HourlyForecast], str | None]:
    """Load an already-published forecast for d, if it exists.

    Daily ETL runs after the operating day has finished.  If a forecast JSON was
    already published by the previous day's status/intraday runs, preserve it so
    the dashboard and operational accuracy report continue to compare against
    the forecast users actually saw.
    """
    forecast_path = out_dir / "forecast" / f"{d.isoformat()}.json"
    if not forecast_path.exists():
        return [], None
    try:
        data = json.loads(forecast_path.read_text(encoding="utf-8"))
        series = data.get("series", [])
        if reference:
            from python.forecast.d0_refit import legacy_rows
            series = legacy_rows(data)
        elif baseline:
            from python.forecast.d0_refit import baseline_rows
            series = baseline_rows(data)
        elif winter:
            from python.forecast.d0_tracking import winter_rows
            series = winter_rows(data)
        elif long_window:
            from python.forecast.d0_long import own
            series = own(data, carry=True)
        result = [
            HourlyForecast(
                ts=pt["ts"],
                forecast_mw=pt["forecastMw"],
                p95_lower_mw=pt["p95LowerMw"],
                p95_upper_mw=pt["p95UpperMw"],
                p99_lower_mw=pt["p99LowerMw"],
                p99_upper_mw=pt["p99UpperMw"],
            )
            for pt in series
            if pt.get("forecastMw") is not None
        ]
        model_name = data.get("model", {}).get("name")
        return result, model_name
    except Exception as e:
        print(f"[WARN] Failed to read existing forecast/{d.isoformat()}.json: {e}", file=sys.stderr)
        return [], None


def _to_jst_timestamp(value) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        return ts.tz_localize(JST)
    return ts.tz_convert(JST)


def _load_observed_actual_hours(out_dir: Path, d: date) -> set[int]:
    """Return hours with a real observed actual in actual/d.json.

    The marked TEPCO fallback for the final hour is intentionally excluded. It
    is useful as a temporary lag input, but it is not an observed actual.
    """
    actual_path = out_dir / "actual" / f"{d.isoformat()}.json"
    if not actual_path.exists():
        return set()

    try:
        data = json.loads(actual_path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[WARN] Failed to read actual/{d.isoformat()}.json: {e}", file=sys.stderr)
        return set()

    observed_hours: set[int] = set()
    for pt in data.get("series", []):
        if pt.get("actualMw") is None:
            continue
        if pt.get("actualSource") == _TEPCO_FORECAST_FALLBACK_SOURCE:
            continue
        try:
            ts = _to_jst_timestamp(pt["ts"])
        except Exception:
            continue
        if ts.date() == d:
            observed_hours.add(ts.hour)
    return observed_hours


def _freeze_observed_forecast_hours(
    out_dir: Path,
    d: date,
    forecasts: list[HourlyForecast],
    model_name: str,
    preserve_observed_hours: bool = True,
    *, reference: bool = False, baseline: bool = False,
) -> tuple[list[HourlyForecast], str]:
    """Keep already-published forecasts for hours that now have actuals.

    Intraday runs rebuild the whole day each time. Without this guard, a past
    hour can appear to change after the actual value arrived because the raw
    model is re-run without the intraday residual correction that was active
    before that hour was observed.
    """
    if not preserve_observed_hours:
        print(f"[FORECAST] Rebuilt observed forecast hours for {d.isoformat()}")
        return forecasts, model_name

    observed_hours = _load_observed_actual_hours(out_dir, d)
    if not observed_hours:
        return forecasts, model_name

    existing_forecasts, existing_model_name = _load_existing_forecast(
        out_dir, d, reference=reference, baseline=baseline)
    if not existing_forecasts:
        return forecasts, model_name

    existing_by_hour: dict[int, HourlyForecast] = {}
    for forecast in existing_forecasts:
        try:
            ts = _to_jst_timestamp(forecast.ts)
        except Exception:
            continue
        if ts.date() == d:
            existing_by_hour[ts.hour] = forecast

    frozen_count = 0
    result: list[HourlyForecast] = []
    for forecast in forecasts:
        try:
            ts = _to_jst_timestamp(forecast.ts)
        except Exception:
            result.append(forecast)
            continue
        if ts.date() == d and ts.hour in observed_hours and ts.hour in existing_by_hour:
            result.append(existing_by_hour[ts.hour])
            frozen_count += 1
        else:
            result.append(forecast)

    if frozen_count:
        print(f"[FORECAST] Preserved {frozen_count} observed forecast hours for {d.isoformat()}")
    if forecasts and frozen_count == len(forecasts) and existing_model_name:
        return result, existing_model_name
    return result, model_name


def _inject_today_actuals(
    out_dir: Path,
    today: date,
    cache: pd.DataFrame,
    fallback_through: date | None = None,
) -> pd.DataFrame:
    """Inject actual_mw from actual/ JSONs for dates missing from cache.

    Covers today (lag_24h for tomorrow) and any recent days not yet in the
    hourly cache (e.g. yesterday when TEPCO CSV hasn't been published yet).
    Missing published actuals use TEPCO forecasts only through ``fallback_through``.
    Callers therefore keep today's observed-demand context separate from the
    provisional lag-input cache used to forecast tomorrow.
    """
    if fallback_through is None:
        fallback_through = today

    if cache.empty or "ts" not in cache.columns:
        normalized_cache = cache.copy()
    else:
        normalized_cache = cache.copy()
        normalized_cache["ts"] = pd.to_datetime(normalized_cache["ts"], utc=True).dt.tz_convert("Asia/Tokyo")
    for col in _CACHE_COLS:
        if col not in normalized_cache.columns:
            normalized_cache[col] = _cache_default_value(col)
    existing_by_ts = (
        normalized_cache.drop_duplicates(subset=["ts"], keep="last")
        .set_index("ts")
    )

    updates: dict = {}
    actual_dir = out_dir / "actual"
    lookback = [today - timedelta(days=i) for i in range(8)]
    for d in lookback:
        actual_path = actual_dir / f"{d.isoformat()}.json"
        if not actual_path.exists():
            continue
        try:
            data = json.loads(actual_path.read_text(encoding="utf-8"))
            for pt in data.get("series", []):
                ts = pd.Timestamp(pt["ts"]).tz_convert("Asia/Tokyo")
                actual_mw = pt.get("actualMw")
                is_fallback = pt.get("actualSource") == _TEPCO_FORECAST_FALLBACK_SOURCE
                if actual_mw is None or is_fallback:
                    existing_actual = (
                        existing_by_ts.at[ts, "actual_mw"]
                        if ts in existing_by_ts.index
                        else float("nan")
                    )
                    existing_source = (
                        existing_by_ts.at[ts, "actual_source"]
                        if ts in existing_by_ts.index
                        else None
                    )
                    existing_is_observed = (
                        pd.notna(existing_actual)
                        and existing_source != _TEPCO_FORECAST_FALLBACK_SOURCE
                    )
                    if existing_is_observed:
                        updates[ts] = {
                            "actual_mw": existing_actual,
                            "actual_source": (
                                existing_source
                                if pd.notna(existing_source)
                                else "observed_legacy"
                            ),
                            "forecast_mw": pt.get("tepcoForecastMw"),
                            "usage_pct": pt.get("usagePct"),
                            "supply_mw": pt.get("supplyMw"),
                        }
                        continue
                    if d > fallback_through:
                        updates[ts] = {
                            "actual_mw": float("nan"),
                            "actual_source": None,
                            "forecast_mw": pt.get("tepcoForecastMw"),
                            "usage_pct": pt.get("usagePct"),
                            "supply_mw": pt.get("supplyMw"),
                        }
                        continue
                    actual_mw = pt.get("tepcoForecastMw")
                    is_fallback = True
                    if actual_mw is None:
                        continue
                updates[ts] = {
                    "actual_mw":   actual_mw,
                    "actual_source": (
                        _TEPCO_FORECAST_FALLBACK_SOURCE if is_fallback else "observed"
                    ),
                    "forecast_mw": pt.get("tepcoForecastMw"),
                    "usage_pct":   pt.get("usagePct"),
                    "supply_mw":   pt.get("supplyMw"),
                }
        except Exception as e:
            print(f"[WARN] Failed to read actual/{d.isoformat()}.json: {e}", file=sys.stderr)

    if not updates:
        return cache

    result = normalized_cache.drop_duplicates(subset=["ts"], keep="last").set_index("ts")
    for ts, values in updates.items():
        if ts not in result.index:
            result.loc[ts, _CACHE_COLS[1:]] = [
                _cache_default_value(col) for col in _CACHE_COLS[1:]
            ]
        for col, value in values.items():
            result.at[ts, col] = value
    result = result.reset_index()[_CACHE_COLS].sort_values("ts").reset_index(drop=True)

    injected_dates = sorted({ts.date() for ts in updates})
    print(f"[STATUS] Injected actuals for {[d.isoformat() for d in injected_dates]} ({len(updates)} rows)")
    return result


def _make_day_context(inf_features: pd.DataFrame, config: dict) -> dict:
    """Build day-level context dict for anomaly detector enrichment."""
    adj_cfg   = config.get("adjustment", {}).get("post_holiday_timeband_guard", {})
    min_consec = int(adj_cfg.get("min_consec_holiday_len", 3))
    max_dsh    = int(adj_cfg.get("max_days_since_holiday_end", 1))
    try:
        row0 = inf_features.iloc[0]
        post_holiday_early_morning = (
            float(row0["consec_holiday_len"]) >= min_consec
            and float(row0["days_since_holiday_end"]) <= max_dsh
        )
    except Exception:
        post_holiday_early_morning = False
    return {"post_holiday_early_morning": post_holiday_early_morning}


def _build_today_alerts(
    out_dir: Path,
    today: date,
    config: dict,
    day_context: dict | None = None,
) -> dict | None:
    """Build and write alerts JSON for one date. Returns the payload, or None on failure."""
    actual_path  = out_dir / "actual"   / f"{today.isoformat()}.json"
    forecast_path = out_dir / "forecast" / f"{today.isoformat()}.json"
    alerts_path  = out_dir / "alerts"   / f"{today.isoformat()}.json"

    if not actual_path.exists() or not forecast_path.exists():
        return
    try:
        actual_data = json.loads(actual_path.read_text(encoding="utf-8"))
        rows = []
        for pt in actual_data.get("series", []):
            if pt.get("actualSource") == _TEPCO_FORECAST_FALLBACK_SOURCE:
                continue
            if pt.get("actualMw") is None:
                continue
            rows.append({
                "ts":        pd.Timestamp(pt["ts"]).tz_convert("Asia/Tokyo"),
                "actual_mw": pt["actualMw"],
                "usage_pct": pt.get("usagePct"),
                "supply_mw": pt.get("supplyMw"),
            })
        if not rows:
            return
        hourly = pd.DataFrame(rows)

        fc_data = json.loads(forecast_path.read_text(encoding="utf-8"))
        fc_list = [
            HourlyForecast(
                ts=pt["ts"],
                forecast_mw=pt["forecastMw"],
                p95_lower_mw=pt["p95LowerMw"],
                p95_upper_mw=pt["p95UpperMw"],
                p99_lower_mw=pt["p99LowerMw"],
                p99_upper_mw=pt["p99UpperMw"],
            )
            for pt in fc_data.get("series", [])
        ]

        events = detect_anomalies(hourly, fc_list, config.get("anomaly", {}), day_context)
        payload = build_alerts_json(today, events)
        write_json(alerts_path, payload)
        print(f"[STATUS] Alerts {today.isoformat()}: {len(events)} events -> {alerts_path.name}")
        return payload
    except Exception as e:
        print(f"[WARN] Failed to build today alerts: {e}", file=sys.stderr)
    return None


def _build_alerts_for_date(
    out_dir: Path,
    d: date,
    config: dict,
    cache: pd.DataFrame,
) -> dict | None:
    """Rebuild alerts for any actual/forecast date using the current anomaly config."""
    day_context = None
    try:
        from python.forecast.feature_builder import build_inference_features
        day_context = _make_day_context(build_inference_features(cache, d, config), config)
    except Exception:
        pass
    return _build_today_alerts(out_dir, d, config, day_context=day_context)


def compute_missing_days(csv_dates: set[date]) -> list[str]:
    if not csv_dates:
        return []
    yesterday = datetime.now(tz=JST).date() - timedelta(days=1)
    start, end = min(csv_dates), min(max(csv_dates), yesterday)
    result, d = [], start
    while d <= end:
        if d not in csv_dates:
            result.append(d.isoformat())
        d += timedelta(days=1)
    return result


def _forecast_severity(
    fc_list: list,
    cache: pd.DataFrame,
    config: dict,
    allow_critical: bool = True,
) -> str:
    """Estimate severity from peak forecast vs recent supply."""
    if not fc_list:
        return "info"
    peak_forecast = max(fc_list, key=lambda f: f.forecast_mw)
    peak_fc_mw = peak_forecast.forecast_mw
    recent_supply = None
    if "supply_mw" in cache.columns:
        supply_df = cache[["ts", "supply_mw"]].dropna(subset=["supply_mw"]).copy()
        if not supply_df.empty:
            try:
                peak_ts = _to_jst_timestamp(peak_forecast.ts)
                exact_supply = supply_df.loc[supply_df["ts"] == peak_ts, "supply_mw"].dropna()
                if not exact_supply.empty:
                    recent_supply = float(exact_supply.iloc[-1])
            except Exception:
                recent_supply = None
        if recent_supply is None:
            # p75 of recent weekday supply: robust against GW-low outliers and peak-day highs
            weekday_supply = supply_df[supply_df["ts"].dt.dayofweek < 5].tail(24 * 14)
            if not weekday_supply.empty:
                recent_supply = weekday_supply["supply_mw"].quantile(0.75)
    if recent_supply and recent_supply > 0:
        est_pct = peak_fc_mw / recent_supply * 100
        rr = config.get("anomaly", {}).get("reserve_risk", {})
        if est_pct >= rr.get("critical_pct", DEFAULT_RESERVE_CRITICAL_PCT):
            return "critical" if allow_critical else "warning"
        if est_pct >= rr.get("warning_pct", DEFAULT_RESERVE_WARNING_PCT):
            return "warning"
    return "info"


def _enrich_latest_temp(latest: dict | None, cache: pd.DataFrame) -> dict | None:
    if not latest or "peakActualAt" not in latest or "temp_c" not in cache.columns:
        return latest
    try:
        peak_ts = pd.Timestamp(latest["peakActualAt"]).tz_convert("Asia/Tokyo")
        temp_row = cache.loc[cache["ts"] == peak_ts, "temp_c"]
        if not temp_row.empty and pd.notna(temp_row.iloc[0]):
            return {**latest, "peakTempC": round(float(temp_row.iloc[0]), 1)}
    except Exception:
        pass
    return latest


def build_status_json(
    ok_set: set[date],
    fail_set: set[date],
    summaries: dict,
    csv_dates: set[date],
    today: date,
    today_fc: list,
    tomorrow: date,
    tomorrow_fc: list,
    cache: pd.DataFrame,
    config: dict,
    today_severity: str | None = None,
    extended_cache: pd.DataFrame | None = None,
    display_cache: pd.DataFrame | None = None,
) -> dict:
    coverage_to = max(ok_set) if ok_set else None
    latest = summaries.get(coverage_to.isoformat()) if coverage_to else None
    missing = compute_missing_days(csv_dates)
    availability = "ok" if ok_set else ("failed" if fail_set else "not_yet_available")

    def _fc_summary(d: date, fc_list: list, override_sev: str | None = None) -> dict | None:
        if not fc_list:
            return None
        peak = peak_of_forecasts(fc_list)
        sev = (
            override_sev
            if override_sev is not None
            else _forecast_severity(
                fc_list,
                extended_cache if extended_cache is not None else cache,
                config,
                allow_critical=d <= today,
            )
        )
        result = {
            "date": d.isoformat(),
            "peakForecastMw": peak["forecastMw"] if peak else None,
            "peakForecastAt": peak["at"] if peak else None,
            "severity": sev,
        }
        if peak and extended_cache is not None and "temp_c" in extended_cache.columns:
            peak_ts = pd.Timestamp(peak["at"]).tz_convert("Asia/Tokyo")
            temp_source = display_cache if display_cache is not None else extended_cache
            if "ts" not in temp_source.columns or "temp_c" not in temp_source.columns:
                return result
            temp_row = temp_source.loc[temp_source["ts"] == peak_ts, "temp_c"]
            if not temp_row.empty and pd.notna(temp_row.iloc[0]):
                result["peakTempC"] = round(float(temp_row.iloc[0]), 1)
        return result

    yesterday = today - timedelta(days=1)
    return {
        "project": "tokyo-grid-ems",
        "schemaVersion": "1.0.0",
        "timezone": "Asia/Tokyo",
        "lastUpdatedAt": ts_now(),
        "coverageTo": coverage_to.isoformat() if coverage_to else None,
        "availability": availability,
        "missingDays": missing,
        "failedDays": [d.isoformat() for d in sorted(fail_set)],
        "latest": _enrich_latest_temp(latest, cache),
        "yesterday": yesterday.isoformat(),
        "today": _fc_summary(today, today_fc, today_severity),
        "tomorrow": _fc_summary(tomorrow, tomorrow_fc),
    }

# ---------------------------------------------------------------------------
# LightGBM helpers
# ---------------------------------------------------------------------------

def _try_load_lgbm(out_dir: Path):
    """Load saved LGBMForecaster from disk. Returns forecaster or None."""
    model_path = out_dir / _LGBM_MODEL_NAME
    if not model_path.exists():
        return None
    try:
        from python.forecast.lgbm_model import LGBMForecaster
        forecaster = LGBMForecaster.load(model_path)
        if hasattr(forecaster, "is_compatible") and not forecaster.is_compatible():
            print("[WARN] LightGBM model feature version is stale; retraining required", file=sys.stderr)
            return None
        return forecaster
    except Exception as e:
        print(f"[WARN] LightGBM load failed: {e}", file=sys.stderr)
        return None


def _try_train_lgbm(cache: pd.DataFrame, out_dir: Path, config: dict | None = None):
    """Train and save LGBMForecaster. Returns forecaster or None on any failure."""
    if len(cache) < _LGBM_MIN_ROWS:
        return None
    try:
        from python.forecast.lgbm_model import LGBMForecaster
        forecaster = LGBMForecaster(config=config)
        forecaster.fit(cache)
        forecaster.save(out_dir / _LGBM_MODEL_NAME)
        print(f"[LGBM] Trained and saved -> {_LGBM_MODEL_NAME}")
        return forecaster
    except ImportError:
        return None
    except Exception as e:
        print(f"[WARN] LightGBM training failed: {e}", file=sys.stderr)
        return None


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _model_retrain_due(
    target_date: date,
    config: dict,
    champion,
) -> tuple[bool, str]:
    promotion_config = config.get("model_promotion", {})
    if not promotion_config.get("enabled", True):
        return True, "promotion_gate_disabled"
    if champion is None:
        return True, "champion_missing"
    if _env_flag("TOKYO_GRID_EMS_FORCE_MODEL_TRAIN"):
        return True, "manual_force"
    if not promotion_config.get("scheduled_challenger_training_enabled", True):
        return False, "scheduled_challenger_training_disabled"
    retrain_weekday = int(promotion_config.get("retrain_weekday", 0))
    if target_date.weekday() == retrain_weekday:
        return True, "scheduled_weekly_retrain"
    return False, "not_scheduled"


def _write_model_promotion_report(out_dir: Path, report: dict) -> None:
    path = out_dir / _MODEL_PROMOTION_REPORT
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, report)


def _read_json_payload(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return None


def _last_model_evaluation(out_dir: Path) -> dict | None:
    previous = _read_json_payload(out_dir / _MODEL_PROMOTION_REPORT)
    if not previous:
        return None
    if previous.get("status") in {
        "promoted",
        "recovery_promoted",
        "recovery_approval_rejected",
        "rejected",
        "shadow_required",
        "recovery_candidate_ready",
        "gate_error",
    }:
        return previous
    if isinstance(previous.get("lastEvaluation"), dict):
        return previous["lastEvaluation"]
    return None


def _champion_health(out_dir: Path, champion, config: dict) -> dict:
    from python.eval.model_validation import config_fingerprint

    metadata = _read_json_payload(out_dir / _LGBM_MODEL_METADATA_NAME) or {}
    integrity_failures: list[str] = []
    if not metadata.get("trainingCutoff"):
        integrity_failures.append("training_cutoff_missing")
    stored_fingerprint = metadata.get("configFingerprint")
    current_fingerprint = config_fingerprint(config)
    if not stored_fingerprint:
        integrity_failures.append("config_fingerprint_missing")
    elif stored_fingerprint != current_fingerprint:
        integrity_failures.append("config_fingerprint_mismatch")
    stored_artifact_fingerprint = metadata.get("artifactConfigFingerprint")
    current_artifact_fingerprint = (
        config_fingerprint(getattr(champion, "config", {}) or {})
        if champion is not None
        else None
    )
    if (
        stored_artifact_fingerprint
        and stored_artifact_fingerprint != current_artifact_fingerprint
    ):
        integrity_failures.append("artifact_config_fingerprint_mismatch")
    if champion is None or not getattr(champion, "is_compatible", lambda: False)():
        integrity_failures.append("artifact_incompatible")

    replay = _read_json_payload(
        out_dir / "metrics" / "operational_replay.json"
    ) or {}
    expected_contract = str(
        config.get("forecast", {}).get("model_contract") or ""
    )
    expected_artifact = str(metadata.get("artifactSha256") or "")
    champion_scope = replay.get("championScope") or {}
    scope_matches = bool(
        expected_contract
        and expected_artifact
        and champion_scope.get("status") == "ok"
        and champion_scope.get("modelContract") == expected_contract
        and champion_scope.get("artifactSha256") == expected_artifact
    )
    if replay and expected_contract and expected_artifact:
        if scope_matches:
            operational = (
                (champion_scope.get("served") or {}).get("overall") or {}
            )
        else:
            operational = {}
            integrity_failures.append(
                "contract_scoped_operational_metrics_missing"
            )
    else:
        operational = (replay.get("served") or {}).get("overall") or {}

    calibration_health = {"status": "disabled"}
    calibration_config = config.get("forecast", {}).get(
        "same_regime_day_level_calibration",
        {},
    )
    if calibration_config.get("enabled", False):
        serving_policy = config.get("serving_calibration", {}).get(
            "same_regime_day_level",
            {},
        )
        max_state_lag_days = max(
            1,
            int(
                serving_policy.get(
                    "max_state_lag_days",
                    calibration_config.get("max_state_lag_days", 2),
                )
            ),
        )
        state_path = out_dir / str(
            calibration_config.get(
                "state_path",
                "metrics/same_regime_day_level_calibration.json",
            )
        )
        state = _read_json_payload(state_path) or {}
        entries = state.get("entries") or []
        entry_dates = []
        for entry in entries:
            try:
                entry_dates.append(date.fromisoformat(str(entry.get("date"))))
            except ValueError:
                continue
        latest_residual_date = max(entry_dates) if entry_dates else None
        replay_end_raw = (
            (champion_scope.get("period") or {}).get("end")
            if scope_matches
            else (replay.get("period") or {}).get("end")
        )
        try:
            replay_end = date.fromisoformat(str(replay_end_raw))
        except ValueError:
            replay_end = None
        lag_days = (
            (replay_end - latest_residual_date).days
            if replay_end is not None and latest_residual_date is not None
            else None
        )
        state_matches = bool(
            state
            and state.get("modelContract") == expected_contract
            and state.get("artifactSha256") == expected_artifact
        )
        if not state_matches:
            calibration_status = "missing_or_incompatible"
            integrity_failures.append("same_regime_calibration_state_invalid")
        elif lag_days is not None and lag_days > max_state_lag_days:
            calibration_status = "stale"
            integrity_failures.append("same_regime_calibration_state_stale")
        elif latest_residual_date is None:
            calibration_status = "insufficient_data"
            integrity_failures.append("same_regime_calibration_state_empty")
        else:
            calibration_status = "fresh"
        calibration_health = {
            "status": calibration_status,
            "latestResidualDate": (
                latest_residual_date.isoformat()
                if latest_residual_date is not None
                else None
            ),
            "referenceDate": replay_end.isoformat() if replay_end else None,
            "lagDays": lag_days,
            "modelContract": state.get("modelContract"),
            "artifactSha256": state.get("artifactSha256"),
        }
    degraded_config = config.get("model_promotion", {}).get(
        "degraded_champion",
        {},
    )
    performance_failures: list[str] = []
    mae = operational.get("maeMw")
    wape = operational.get("wapePct")
    if mae is not None and float(mae) > float(
        degraded_config.get("max_operational_mae_mw", 900)
    ):
        performance_failures.append("operational_mae_degraded")
    if wape is not None and float(wape) > float(
        degraded_config.get("max_operational_wape_pct", 2.7)
    ):
        performance_failures.append("operational_wape_degraded")

    critical = (
        mae is not None
        and float(mae) > float(
            degraded_config.get("critical_operational_mae_mw", 1000)
        )
    ) or (
        wape is not None
        and float(wape) > float(
            degraded_config.get("critical_operational_wape_pct", 3.0)
        )
    )
    minimum_failures = int(
        degraded_config.get("min_failed_performance_conditions", 2)
    )
    degraded = critical or len(performance_failures) >= minimum_failures
    if degraded:
        status = "degraded"
    elif integrity_failures:
        status = "review_required"
    elif not operational:
        status = "insufficient_operational_data"
    else:
        status = "healthy"
    return {
        "status": status,
        "eligibleForRecoveryPath": degraded,
        "integrityFailures": integrity_failures,
        "performanceFailures": performance_failures,
        "operationalMetrics": {
            "maeMw": mae,
            "wapePct": wape,
            "hours": operational.get("hours"),
        },
        "contractCoverage": champion_scope.get("coverage") or {},
        "sameRegimeCalibration": calibration_health,
        "artifact": {
            "intervalVersion": getattr(champion, "interval_version", None),
            "trainingCutoff": metadata.get("trainingCutoff"),
            "storedConfigFingerprint": stored_fingerprint,
            "currentConfigFingerprint": current_fingerprint,
            "storedArtifactConfigFingerprint": stored_artifact_fingerprint,
            "currentArtifactConfigFingerprint": current_artifact_fingerprint,
        },
    }


def _auxiliary_recovery_passed(reports: dict[str, dict]) -> tuple[bool, list[str]]:
    failures: list[str] = []
    for name, report in reports.items():
        comparison = report.get("contractComparison") or {}
        improvement = comparison.get("improvementPct") or {}
        mae_improvement = improvement.get("mae")
        wape_improvement = improvement.get("wape")
        if mae_improvement is None or float(mae_improvement) < 0:
            failures.append(f"{name}.mae_regression_vs_champion")
        if wape_improvement is None or float(wape_improvement) < 0:
            failures.append(f"{name}.wape_regression_vs_champion")
    return not failures, failures


def _recovery_shadow_evidence(
    out_dir: Path,
    config: dict,
    *,
    expected_artifact_sha256: str | None = None,
) -> dict:
    """Fail closed until a recovery candidate has enough finalized shadow data."""
    promotion_config = config.get("model_promotion", {})
    required_hours = int(
        promotion_config.get("recovery_shadow_hours", 72)
    )
    required_days = int(
        promotion_config.get("recovery_shadow_finalized_days", 2)
    )
    path = out_dir / "metrics" / "model_shadow_evaluation.json"
    payload = _read_json_payload(path)
    failures: list[str] = []
    if payload is None:
        failures.append("shadow_evaluation_missing")
        hours = 0
        finalized_days = 0
        reported_pass = False
        evidence_artifact_sha256 = None
    else:
        hours = int(payload.get("hours") or 0)
        finalized_days = int(payload.get("finalizedDays") or 0)
        reported_pass = payload.get("passed") is True
        evidence_artifact_sha256 = payload.get("artifactSha256")
        if not reported_pass:
            failures.append("shadow_evaluation_failed")
        if (
            expected_artifact_sha256 is not None
            and evidence_artifact_sha256 != expected_artifact_sha256
        ):
            failures.append("shadow_evaluation_artifact_mismatch")
    if hours < required_hours:
        failures.append("insufficient_shadow_hours")
    if finalized_days < required_days:
        failures.append("insufficient_shadow_finalized_days")
    return {
        "passed": not failures,
        "failures": failures,
        "hours": hours,
        "finalizedDays": finalized_days,
        "requiredHours": required_hours,
        "requiredFinalizedDays": required_days,
        "artifactSha256": evidence_artifact_sha256,
        "path": "metrics/model_shadow_evaluation.json",
    }


def _recovery_shadow_candidate_state(out_dir: Path, config: dict) -> dict:
    """Validate that shadow evidence belongs to the preserved candidate."""
    from python.eval.model_validation import artifact_sha256, config_fingerprint

    model_path = out_dir / _LGBM_SHADOW_MODEL_NAME
    metadata_path = out_dir / _LGBM_SHADOW_METADATA_NAME
    if not model_path.exists() and not metadata_path.exists():
        return {
            "available": False,
            "ready": False,
            "failures": [],
            "shadowEvidence": _recovery_shadow_evidence(out_dir, config),
        }

    failures: list[str] = []
    metadata = _read_json_payload(metadata_path) or {}
    artifact_hash = artifact_sha256(model_path)
    if artifact_hash is None:
        failures.append("shadow_artifact_missing")
    if not metadata:
        failures.append("shadow_metadata_missing")
    elif metadata.get("artifactSha256") != artifact_hash:
        failures.append("shadow_metadata_artifact_mismatch")
    if metadata.get("configFingerprint") != config_fingerprint(config):
        failures.append("shadow_config_fingerprint_mismatch")
    if not metadata.get("trainingCutoff"):
        failures.append("shadow_training_cutoff_missing")

    previous = _last_model_evaluation(out_dir) or {}
    if (
        artifact_hash is not None
        and previous.get("status") == "recovery_promoted"
        and (previous.get("champion") or {}).get("sha256") == artifact_hash
    ):
        return {
            "available": True,
            "ready": False,
            "alreadyPromoted": True,
            "failures": [],
            "artifactSha256": artifact_hash,
            "intervalVersion": metadata.get("intervalVersion"),
            "metadata": metadata,
            "shadowEvidence": _recovery_shadow_evidence(
                out_dir,
                config,
                expected_artifact_sha256=artifact_hash,
            ),
            "lastEvaluation": previous,
        }
    previous_challenger = previous.get("challenger") or {}
    if previous.get("reason") not in {
        "recovery_replay_passed_shadow_evidence_required",
        "recovery_gates_passed_manual_approval_required",
    }:
        failures.append("shadow_recovery_replay_not_verified")
    if previous_challenger.get("sha256") != artifact_hash:
        failures.append("shadow_promotion_report_artifact_mismatch")

    evidence = _recovery_shadow_evidence(
        out_dir,
        config,
        expected_artifact_sha256=artifact_hash,
    )
    failures.extend(evidence["failures"])
    return {
        "available": True,
        "ready": not failures,
        "failures": list(dict.fromkeys(failures)),
        "artifactSha256": artifact_hash,
        "intervalVersion": metadata.get("intervalVersion"),
        "metadata": metadata,
        "shadowEvidence": evidence,
        "lastEvaluation": previous,
    }


def _promote_recovery_shadow(
    out_dir: Path,
    champion,
    champion_health: dict,
    candidate_state: dict,
):
    """Atomically promote the exact shadow artifact that passed evaluation."""
    from python.eval.model_validation import artifact_sha256
    from python.forecast.lgbm_model import LGBMForecaster

    shadow_path = out_dir / _LGBM_SHADOW_MODEL_NAME
    staged_model_path = out_dir / f"{_LGBM_MODEL_NAME}.approved"
    staged_metadata_path = out_dir / f"{_LGBM_MODEL_METADATA_NAME}.approved"
    model_path = out_dir / _LGBM_MODEL_NAME
    metadata_path = out_dir / _LGBM_MODEL_METADATA_NAME

    shutil.copy2(shadow_path, staged_model_path)
    approved = LGBMForecaster.load(staged_model_path)
    if not approved.is_compatible():
        staged_model_path.unlink(missing_ok=True)
        raise RuntimeError("Approved recovery shadow artifact is incompatible.")
    metadata = dict(candidate_state["metadata"])
    metadata.update({
        "schemaVersion": "2.0.0",
        "promotionMode": "recovery_promoted",
        "promotedAt": ts_now(),
        "sourceShadowArtifact": _LGBM_SHADOW_MODEL_NAME,
    })
    write_json(staged_metadata_path, metadata)

    if model_path.exists():
        shutil.copy2(model_path, out_dir / _LGBM_ROLLBACK_MODEL_NAME)
    if metadata_path.exists():
        shutil.copy2(
            metadata_path,
            out_dir / _LGBM_ROLLBACK_METADATA_NAME,
        )
    os.replace(staged_model_path, model_path)
    os.replace(staged_metadata_path, metadata_path)
    report = {
        "schemaVersion": "2.0.0",
        "timezone": "Asia/Tokyo",
        "generatedAt": ts_now(),
        "status": "recovery_promoted",
        "reason": "approved_shadow_artifact_promoted",
        "championHealth": champion_health,
        "champion": {
            "artifact": _LGBM_MODEL_NAME,
            "sha256": artifact_sha256(model_path),
            "intervalVersion": getattr(approved, "interval_version", None),
        },
        "rollback": {
            "artifact": _LGBM_ROLLBACK_MODEL_NAME,
            "sha256": artifact_sha256(
                out_dir / _LGBM_ROLLBACK_MODEL_NAME
            ),
            "intervalVersion": getattr(champion, "interval_version", None),
        },
        "shadowEvidence": candidate_state["shadowEvidence"],
        "lastEvaluation": candidate_state["lastEvaluation"],
    }
    _write_model_promotion_report(out_dir, report)
    print(f"[LGBM] Approved recovery shadow promoted -> {_LGBM_MODEL_NAME}")
    return approved


def _load_or_promote_lgbm(
    cache: pd.DataFrame,
    out_dir: Path,
    config: dict,
    target_date: date,
    *,
    drift_cache_by_date: dict[date, pd.DataFrame] | None = None,
):
    """Keep the Champion unless normal or explicitly approved recovery gates pass."""
    champion = _try_load_lgbm(out_dir)
    due, reason = _model_retrain_due(target_date, config, champion)
    trigger_reason = reason
    model_path = out_dir / _LGBM_MODEL_NAME
    metadata_path = out_dir / _LGBM_MODEL_METADATA_NAME
    promotion_config = config.get("model_promotion", {})
    champion_health = _champion_health(out_dir, champion, config)
    shadow_candidate = _recovery_shadow_candidate_state(out_dir, config)
    recovery_approved = _env_flag(
        "TOKYO_GRID_EMS_APPROVE_RECOVERY_PROMOTION"
    )

    if shadow_candidate.get("alreadyPromoted"):
        recovery_approved = False
    elif shadow_candidate["available"] and shadow_candidate["ready"]:
        if recovery_approved:
            return _promote_recovery_shadow(
                out_dir,
                champion,
                champion_health,
                shadow_candidate,
            )
        from python.eval.model_validation import artifact_sha256

        _write_model_promotion_report(out_dir, {
            "schemaVersion": "2.0.0",
            "timezone": "Asia/Tokyo",
            "generatedAt": ts_now(),
            "status": "recovery_candidate_ready",
            "reason": "recovery_gates_passed_manual_approval_required",
            "championHealth": champion_health,
            "champion": {
                "artifact": _LGBM_MODEL_NAME,
                "sha256": artifact_sha256(model_path),
                "intervalVersion": getattr(champion, "interval_version", None),
            },
            "challenger": {
                "artifact": _LGBM_SHADOW_MODEL_NAME,
                "sha256": shadow_candidate["artifactSha256"],
                "intervalVersion": shadow_candidate["intervalVersion"],
                "preserved": True,
            },
            "shadowEvidence": shadow_candidate["shadowEvidence"],
            "lastEvaluation": shadow_candidate["lastEvaluation"],
        })
        print("[LGBM] Recovery shadow ready; explicit approval required")
        return champion

    if recovery_approved:
        _write_model_promotion_report(out_dir, {
            "schemaVersion": "2.0.0",
            "timezone": "Asia/Tokyo",
            "generatedAt": ts_now(),
            "status": "recovery_approval_rejected",
            "reason": "recovery_shadow_not_ready",
            "championHealth": champion_health,
            "shadowCandidate": shadow_candidate,
            "lastEvaluation": _last_model_evaluation(out_dir),
        })
        print(
            "[LGBM] Recovery approval rejected; shadow evidence is not ready",
            file=sys.stderr,
        )
        return champion

    if not due:
        from python.eval.model_validation import artifact_sha256

        _write_model_promotion_report(out_dir, {
            "schemaVersion": "2.0.0",
            "timezone": "Asia/Tokyo",
            "generatedAt": ts_now(),
            "status": "champion_retained",
            "reason": reason,
            "championHealth": champion_health,
            "champion": {
                "artifact": _LGBM_MODEL_NAME,
                "sha256": artifact_sha256(model_path),
                "intervalVersion": getattr(champion, "interval_version", None),
            },
            "lastEvaluation": _last_model_evaluation(out_dir),
            "nextScheduledWeekday": int(
                promotion_config.get("retrain_weekday", 0)
            ),
        })
        if reason == "scheduled_challenger_training_disabled":
            print("[LGBM] Champion retained; scheduled candidate training is disabled")
        else:
            print("[LGBM] Champion retained; weekly retraining is not due")
        return champion

    try:
        from python.eval.model_validation import (
            artifact_sha256,
            build_temporal_validation_report,
            config_fingerprint,
            prediction_drift_report,
        )
        from python.forecast.lgbm_model import LGBMForecaster

        generated_at = ts_now()
        champion_interval_version = getattr(champion, "interval_version", None)
        validation = build_temporal_validation_report(
            cache,
            config,
            window_days=int(
                promotion_config.get("validation_window_days", 28)
            ),
            generated_at=generated_at,
            champion_interval_version=champion_interval_version,
        )
        training_cutoff = pd.Timestamp(target_date, tz=JST)
        training_cache = cache[cache["ts"] < training_cutoff].copy()
        challenger = LGBMForecaster(config=config)
        challenger.fit(training_cache)

        drift = None
        drift_failures: list[str] = []
        if champion is not None:
            drift = prediction_drift_report(
                champion,
                challenger,
                cache.copy(),
                [target_date, target_date + timedelta(days=1)],
                cache_by_date=drift_cache_by_date,
            )
            if not drift.get("valid", False):
                drift_failures.append("prediction_drift_invalid")
            max_mean_drift = float(
                promotion_config.get("max_mean_prediction_drift_mw", 900)
            )
            max_hour_drift = float(
                promotion_config.get("max_hour_prediction_drift_mw", 2500)
            )
            if (
                drift.get("valid", False)
                and drift.get("meanAbsDeltaMw") is not None
                and drift["meanAbsDeltaMw"] > max_mean_drift
            ):
                drift_failures.append("mean_prediction_drift_exceeded")
            if (
                drift.get("valid", False)
                and drift.get("maxAbsDeltaMw") is not None
                and drift["maxAbsDeltaMw"] > max_hour_drift
            ):
                drift_failures.append("hour_prediction_drift_exceeded")

        auxiliary_validation: dict[str, dict] = {}
        primary_recovery_passed = bool(
            (validation.get("recoveryGate") or {}).get("passed")
        )
        if (
            champion_health["eligibleForRecoveryPath"]
            and primary_recovery_passed
            and champion_interval_version
        ):
            for window_days in promotion_config.get(
                "auxiliary_validation_window_days",
                [56, 84],
            ):
                days = int(window_days)
                auxiliary_validation[f"{days}d"] = (
                    build_temporal_validation_report(
                        cache,
                        config,
                        window_days=days,
                        generated_at=generated_at,
                        champion_interval_version=champion_interval_version,
                    )
                )
        auxiliary_passed, auxiliary_failures = _auxiliary_recovery_passed(
            auxiliary_validation
        )
        required_auxiliary = len(
            promotion_config.get("auxiliary_validation_window_days", [56, 84])
        )
        auxiliary_complete = len(auxiliary_validation) == required_auxiliary
        drift_valid = "prediction_drift_invalid" not in drift_failures
        recovery_replay_ready = (
            champion_health["eligibleForRecoveryPath"]
            and primary_recovery_passed
            and auxiliary_complete
            and auxiliary_passed
            and not drift_failures
        )
        validation_passed = bool(validation.get("gate", {}).get("passed"))
        normal_promoted = validation_passed and not drift_failures
        promoted = normal_promoted
        bootstrap_override = champion is None and bool(
            promotion_config.get("bootstrap_when_champion_missing", False)
        )
        if bootstrap_override and not promoted:
            promoted = True
            status = "promoted"
            reason = "bootstrap_without_compatible_champion"
        elif normal_promoted:
            status = "promoted"
            reason = "all_promotion_gates_passed"
        elif recovery_replay_ready:
            status = "shadow_required"
            reason = "recovery_replay_passed_shadow_evidence_required"
        elif validation_passed and drift_valid and drift_failures:
            status = "shadow_required"
            reason = "accuracy_gates_passed_prediction_drift_requires_shadow"
        else:
            status = "rejected"
            reason = "promotion_gate_failed"

        staged_model_path = out_dir / f"{_LGBM_MODEL_NAME}.candidate"
        staged_metadata_path = out_dir / f"{_LGBM_MODEL_METADATA_NAME}.candidate"
        staged_model_hash = None
        metadata = None
        preserve_challenger = promoted or status in {
            "shadow_required",
        }
        if preserve_challenger:
            challenger.save(staged_model_path)
            staged_challenger = LGBMForecaster.load(staged_model_path)
            if not staged_challenger.is_compatible():
                raise RuntimeError("Staged challenger artifact is incompatible.")
            staged_model_hash = artifact_sha256(staged_model_path)
            observed_training = training_cache.loc[
                _observed_cache_mask(training_cache),
                "ts",
            ]
            metadata = {
                "schemaVersion": "2.0.0",
                "createdAt": ts_now(),
                "promotionMode": status,
                "trainingCutoff": str(observed_training.dt.date.max()),
                "intervalVersion": challenger.interval_version,
                "configFingerprint": config_fingerprint(config),
                "artifactSha256": staged_model_hash,
                "validationPeriod": validation.get("validationPeriod"),
            }
            write_json(staged_metadata_path, metadata)

        original_champion_hash = (
            artifact_sha256(model_path) if model_path.exists() else None
        )
        shadow_evidence = {
            "passed": False,
            "failures": ["shadow_evaluation_pending_for_candidate"],
            "hours": 0,
            "finalizedDays": 0,
            "requiredHours": int(
                promotion_config.get("recovery_shadow_hours", 72)
            ),
            "requiredFinalizedDays": int(
                promotion_config.get("recovery_shadow_finalized_days", 2)
            ),
            "artifactSha256": staged_model_hash,
            "path": "metrics/model_shadow_evaluation.json",
        }
        promotion_report = {
            "schemaVersion": "2.0.0",
            "timezone": "Asia/Tokyo",
            "generatedAt": ts_now(),
            "status": status,
            "reason": reason,
            "trigger": trigger_reason,
            "championHealth": champion_health,
            "validation": validation,
            "auxiliaryValidation": auxiliary_validation,
            "auxiliaryRecoveryFailures": auxiliary_failures,
            "shadowEvidence": shadow_evidence,
            "predictionDrift": drift,
            "driftFailures": drift_failures,
            "champion": {
                "artifact": _LGBM_MODEL_NAME,
                "sha256": (
                    staged_model_hash if promoted else original_champion_hash
                ),
                "intervalVersion": (
                    challenger.interval_version
                    if promoted
                    else champion_interval_version
                ),
            },
            "challenger": {
                "artifact": (
                    _LGBM_MODEL_NAME if promoted else _LGBM_SHADOW_MODEL_NAME
                ),
                "sha256": staged_model_hash,
                "intervalVersion": challenger.interval_version,
                "preserved": preserve_challenger,
            },
        }
        if promoted:
            if model_path.exists():
                shutil.copy2(model_path, out_dir / _LGBM_ROLLBACK_MODEL_NAME)
            if metadata_path.exists():
                shutil.copy2(
                    metadata_path,
                    out_dir / _LGBM_ROLLBACK_METADATA_NAME,
                )
            os.replace(staged_model_path, model_path)
            os.replace(staged_metadata_path, metadata_path)
            _write_model_promotion_report(out_dir, promotion_report)
            champion = challenger
            print(f"[LGBM] Challenger promoted -> {_LGBM_MODEL_NAME}")
        elif preserve_challenger:
            os.replace(
                staged_model_path,
                out_dir / _LGBM_SHADOW_MODEL_NAME,
            )
            os.replace(
                staged_metadata_path,
                out_dir / _LGBM_SHADOW_METADATA_NAME,
            )
            _write_model_promotion_report(out_dir, promotion_report)
            print(
                "[LGBM] Challenger preserved for shadow/recovery review "
                f"({status})"
            )
        else:
            _write_model_promotion_report(out_dir, promotion_report)
            failures = (
                validation.get("gate", {}).get("failures", [])
                + auxiliary_failures
                + drift_failures
            )
            print(
                "[LGBM] Challenger rejected; champion retained "
                f"({', '.join(failures)})"
            )
        return champion
    except Exception as exc:
        for staged_path in (
            out_dir / f"{_LGBM_MODEL_NAME}.candidate",
            out_dir / f"{_LGBM_MODEL_METADATA_NAME}.candidate",
            out_dir / "metrics" / ".model_promotion.candidate.json",
        ):
            staged_path.unlink(missing_ok=True)
        print(f"[WARN] Model promotion gate failed: {exc}", file=sys.stderr)
        _write_model_promotion_report(out_dir, {
            "schemaVersion": "2.0.0",
            "timezone": "Asia/Tokyo",
            "generatedAt": ts_now(),
            "status": "gate_error",
            "reason": str(exc),
            "trigger": trigger_reason,
            "championHealth": champion_health,
            "lastEvaluation": _last_model_evaluation(out_dir),
        })
        if champion is not None:
            return champion
        if not promotion_config.get("enabled", True):
            return _try_train_lgbm(cache, out_dir, config)
        return None


def _observed_cache_mask(cache: pd.DataFrame) -> pd.Series:
    mask = cache["actual_mw"].notna()
    if "actual_source" in cache.columns:
        mask &= (
            cache["actual_source"].fillna("observed")
            != _TEPCO_FORECAST_FALLBACK_SOURCE
        )
    return mask


def _try_train_lgbm_as_of(
    cache: pd.DataFrame,
    cutoff_date: date,
    config: dict | None = None,
):
    """Train a temporary LightGBM model using only rows before cutoff_date."""
    cutoff_ts = pd.Timestamp(cutoff_date, tz=JST)
    train_cache = cache[cache["ts"] < cutoff_ts].copy()
    if len(train_cache) < _LGBM_MIN_ROWS:
        return None
    try:
        from python.forecast.lgbm_model import LGBMForecaster
        forecaster = LGBMForecaster(config=config)
        forecaster.fit(train_cache)
        return forecaster
    except ImportError:
        return None
    except Exception as e:
        print(f"[WARN] Historical LightGBM training failed for {cutoff_date}: {e}", file=sys.stderr)
        return None



def _extend_cache_with_forecast_weather(cache: pd.DataFrame, days: int = 3) -> pd.DataFrame:
    """Upsert virtual forecast-weather rows for upcoming days.

    build_inference_features looks up temp_c for the target_date from cache,
    so these virtual rows make forecast temperatures available to the model. Existing
    virtual rows are refreshed because intraday weather forecasts can change materially.
    Rows with actual demand retain their weather unless the incoming source is
    an official AMeDAS observation.
    """
    try:
        from python.etl.fetch_weather import fetch_forecast_temps
        weather = fetch_forecast_temps(days=days)
        weather_received = ts_now()
    except Exception as e:
        print(f"[WARN] Forecast weather fetch failed: {e}", file=sys.stderr)
        return cache

    result = cache.copy()
    for col in _CACHE_COLS:
        if col not in result.columns:
            result[col] = _cache_default_value(col)

    weather_cols = [
        col
        for col in ["ts", "temp_c", "apparent_temp_c", "humidity_pct", "discomfort_index", "weather_source"]
        if col in weather.columns
    ]
    weather_temp = weather[weather_cols].copy()
    forecast_col_map = {
        col: f"_forecast_{col}"
        for col in weather_cols
        if col != "ts"
    }
    result = result.merge(
        weather_temp.rename(columns=forecast_col_map),
        on="ts",
        how="left",
    )
    forecast_source_col = forecast_col_map.get("weather_source")
    observed_weather_mask = (
        result[forecast_source_col].astype("string").str.contains(
            "AMEDAS_ACTUAL",
            na=False,
        )
        if forecast_source_col in result.columns
        else pd.Series(False, index=result.index)
    )
    for col, forecast_col in forecast_col_map.items():
        can_refresh = (
            result[forecast_col].notna()
            & (result["actual_mw"].isna() | observed_weather_mask)
        )
        result.loc[can_refresh, col] = result.loc[can_refresh, forecast_col]
    result = result.drop(columns=list(forecast_col_map.values()))

    existing_ts = set(result["ts"])
    new_rows = weather_temp[~weather_temp["ts"].isin(existing_ts)].copy()
    for col in _CACHE_COLS:
        if col not in new_rows.columns:
            new_rows[col] = _cache_default_value(col)

    result = pd.concat([result[_CACHE_COLS], new_rows[_CACHE_COLS]], ignore_index=True)
    result = result.sort_values("ts").reset_index(drop=True)
    result.attrs["weatherResponseAt"] = weather_received
    if "amedasSun1h" in weather.attrs:
        result.attrs["amedasSun1h"] = weather.attrs["amedasSun1h"]
    return result


def _bounded_float(value, default: float, min_value: float | None = None) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if min_value is not None:
        result = max(min_value, result)
    return result


def _apply_weather_forecast_bias_correction(
    cache: pd.DataFrame,
    config: dict,
    now: datetime | None = None,
) -> pd.DataFrame:
    """Nudge near-term same-day forecast weather toward recent observed weather.

    This corrects the weather input, not the electric demand target. Source-aware
    caches preserve AMeDAS observations and bridge only a material discontinuity
    into the first JMA forecast hours. Older caches use the legacy bias comparison.
    """
    cfg = config.get("weather_forecast_bias_correction", {})
    if not cfg.get("enabled", True) or cache.empty or "ts" not in cache.columns:
        return cache

    lookback_hours = _bounded_float(cfg.get("lookback_hours"), 4.0, min_value=1.0)
    observation_lag_hours = _bounded_float(cfg.get("observation_lag_hours"), 1.0, min_value=0.0)
    horizon_hours = int(_bounded_float(cfg.get("horizon_hours"), 3.0, min_value=1.0))
    min_abs_bias_c = _bounded_float(cfg.get("min_abs_bias_c"), 1.5, min_value=0.0)
    max_abs_bias_c = _bounded_float(cfg.get("max_abs_bias_c"), 2.5, min_value=0.1)
    shrinkage = min(1.0, _bounded_float(cfg.get("shrinkage"), 0.7, min_value=0.0))
    max_observed_trend = _bounded_float(
        cfg.get("max_observed_trend_c_per_hour"),
        1.0,
        min_value=0.0,
    )
    decay_per_hour = min(1.0, _bounded_float(cfg.get("decay_per_hour"), 0.6, min_value=0.0))

    now_ts = _to_jst_timestamp(now or datetime.now(tz=JST))
    observed_cutoff = now_ts - pd.Timedelta(hours=observation_lag_hours)
    observed_start = max(
        pd.Timestamp(now_ts.date(), tz=JST),
        observed_cutoff - pd.Timedelta(hours=lookback_hours),
    )

    result = cache.copy()
    for col in _CACHE_COLS:
        if col not in result.columns:
            result[col] = _cache_default_value(col)
    result["ts"] = pd.to_datetime(result["ts"], utc=True).dt.tz_convert("Asia/Tokyo")

    source = result["weather_source"].astype("string")
    # A source-tagged AMeDAS row is already a published point observation. Use
    # the latest available hour as the forecast boundary instead of discarding
    # it via the conservative lag retained for legacy/source-less caches.
    source_observed_cutoff = now_ts.floor("h")
    source_observed_start = max(
        pd.Timestamp(now_ts.date(), tz=JST),
        source_observed_cutoff - pd.Timedelta(hours=lookback_hours),
    )
    observed_mask = (
        source.str.contains("AMEDAS_ACTUAL", na=False)
        & (result["ts"] >= source_observed_start)
        & (result["ts"] <= source_observed_cutoff)
        & result["temp_c"].notna()
    )
    observed_rows = result.loc[observed_mask, ["ts", "temp_c"]].sort_values("ts")
    if not observed_rows.empty:
        latest_observed_ts = observed_rows.iloc[-1]["ts"]
        forecast_mask = (
            ~source.str.contains("AMEDAS_ACTUAL", na=False)
            & (result["ts"].dt.date == now_ts.date())
            & (result["ts"] > latest_observed_ts)
            & result["actual_mw"].isna()
            & result["temp_c"].notna()
        )
        future_index = list(
            result.loc[forecast_mask].sort_values("ts").index[:horizon_hours]
        )
        if not future_index:
            return result.sort_values("ts").reset_index(drop=True)

        slopes: list[float] = []
        recent_rows = observed_rows.tail(max(2, int(lookback_hours) + 1))
        for previous, current in zip(
            recent_rows.itertuples(index=False),
            recent_rows.iloc[1:].itertuples(index=False),
        ):
            elapsed_hours = (current.ts - previous.ts) / pd.Timedelta(hours=1)
            if 0.5 <= elapsed_hours <= 1.5:
                slopes.append((float(current.temp_c) - float(previous.temp_c)) / elapsed_hours)
        observed_trend = float(np.median(slopes[-3:])) if slopes else 0.0
        observed_trend = float(np.clip(
            observed_trend,
            -max_observed_trend,
            max_observed_trend,
        ))

        latest_observed = observed_rows.iloc[-1]
        first_forecast_ts = result.at[future_index[0], "ts"]
        lead_hours = max(
            0.0,
            float((first_forecast_ts - latest_observed["ts"]) / pd.Timedelta(hours=1)),
        )
        expected_first_temp = (
            float(latest_observed["temp_c"]) + observed_trend * lead_hours
        )
        raw_gap = expected_first_temp - float(result.at[future_index[0], "temp_c"])
        continuity_bias = 0.0
        if abs(raw_gap) >= min_abs_bias_c:
            continuity_bias = float(np.clip(
                raw_gap * shrinkage,
                -max_abs_bias_c,
                max_abs_bias_c,
            ))

        if continuity_bias != 0.0:
            from python.etl.fetch_weather import (
                _apparent_temp_from_observation,
                _combine_weather_source,
                _discomfort_index,
            )

            for step, idx in enumerate(future_index):
                adjustment = continuity_bias * (decay_per_hour ** step)
                result.at[idx, "temp_c"] = result.at[idx, "temp_c"] + adjustment
                humidity_pct = result.at[idx, "humidity_pct"]
                if pd.notna(humidity_pct):
                    result.at[idx, "apparent_temp_c"] = (
                        _apparent_temp_from_observation(
                            result.at[idx, "temp_c"],
                            humidity_pct,
                            float("nan"),
                        )
                    )
                    result.at[idx, "discomfort_index"] = _discomfort_index(
                        result.at[idx, "temp_c"],
                        humidity_pct,
                    )
                elif pd.notna(result.at[idx, "apparent_temp_c"]):
                    result.at[idx, "apparent_temp_c"] = (
                        result.at[idx, "apparent_temp_c"] + adjustment
                    )
                result.at[idx, "weather_source"] = _combine_weather_source(
                    result.at[idx, "weather_source"],
                    "CONTINUITY_CORRECTED",
                )
            print(
                "[WEATHER] Forecast continuity correction "
                f"{now_ts.date()}: gap={raw_gap:+.1f}C bias={continuity_bias:+.1f}C "
                f"trend={observed_trend:+.1f}C/h "
                f"(latest_obs={latest_observed['ts'].hour:02d}:00, "
                f"first_forecast={first_forecast_ts.hour:02d}:00, "
                f"hours={len(future_index)})"
            )
        return result.sort_values("ts").reset_index(drop=True)

    try:
        from python.etl.fetch_weather import fetch_past_temps
        observed_weather = fetch_past_temps(now_ts.date(), now_ts.date())
    except Exception as e:
        print(f"[WARN] Weather bias correction fetch failed: {e}", file=sys.stderr)
        return cache

    if observed_weather.empty:
        return cache
    observed_weather = observed_weather.copy()
    observed_weather["ts"] = pd.to_datetime(observed_weather["ts"], utc=True).dt.tz_convert("Asia/Tokyo")
    observed_weather = observed_weather[
        (observed_weather["ts"] >= observed_start)
        & (observed_weather["ts"] <= observed_cutoff)
    ]
    if observed_weather.empty:
        return cache

    forecast_weather = result[["ts", "temp_c", "apparent_temp_c"]].copy()
    comparison = observed_weather.merge(
        forecast_weather.rename(columns={
            "temp_c": "_forecast_temp_c",
            "apparent_temp_c": "_forecast_apparent_temp_c",
        }),
        on="ts",
        how="inner",
    )
    comparison = comparison.dropna(subset=["temp_c", "_forecast_temp_c"])
    if comparison.empty:
        return cache

    temp_bias = float((comparison["temp_c"] - comparison["_forecast_temp_c"]).median())
    temp_bias = max(-max_abs_bias_c, min(max_abs_bias_c, temp_bias))
    if abs(temp_bias) < min_abs_bias_c:
        temp_bias = 0.0

    apparent_bias = temp_bias
    has_apparent_bias = False
    if "apparent_temp_c" in comparison.columns and "_forecast_apparent_temp_c" in comparison.columns:
        apparent_comparison = comparison.dropna(subset=["apparent_temp_c", "_forecast_apparent_temp_c"])
        if not apparent_comparison.empty:
            has_apparent_bias = True
            apparent_bias = float(
                (apparent_comparison["apparent_temp_c"] - apparent_comparison["_forecast_apparent_temp_c"]).median()
            )
            apparent_bias = max(-max_abs_bias_c, min(max_abs_bias_c, apparent_bias))
            if abs(apparent_bias) < min_abs_bias_c:
                apparent_bias = 0.0

    if not has_apparent_bias:
        apparent_bias = temp_bias
    if temp_bias == 0.0 and apparent_bias == 0.0:
        return cache

    future_mask = (
        (result["ts"].dt.date == now_ts.date())
        & (result["ts"] > observed_cutoff)
        & result["actual_mw"].isna()
    )
    future_index = list(result.loc[future_mask].sort_values("ts").index[:horizon_hours])
    if not future_index:
        return cache

    for step, idx in enumerate(future_index):
        decay = decay_per_hour ** step
        if temp_bias != 0.0 and pd.notna(result.at[idx, "temp_c"]):
            result.at[idx, "temp_c"] = result.at[idx, "temp_c"] + temp_bias * decay
        if apparent_bias != 0.0 and pd.notna(result.at[idx, "apparent_temp_c"]):
            result.at[idx, "apparent_temp_c"] = result.at[idx, "apparent_temp_c"] + apparent_bias * decay

    latest_observed_hour = comparison["ts"].max().hour
    first_adjusted_hour = int(result.loc[future_index[0], "ts"].hour)
    last_adjusted_hour = int(result.loc[future_index[-1], "ts"].hour)
    print(
        "[WEATHER] Forecast bias correction "
        f"{now_ts.date()}: temp_bias={temp_bias:+.1f}C apparent_bias={apparent_bias:+.1f}C "
        f"(samples={len(comparison)}, latest_obs={latest_observed_hour:02d}:00, "
        f"hours={first_adjusted_hour:02d}-{last_adjusted_hour:02d})"
    )
    return result.sort_values("ts").reset_index(drop=True)


def _make_adjuster(config: dict):
    """Instantiate AnalogousDayAdjuster from config. Returns None on import failure."""
    try:
        from python.forecast.adjustment import AnalogousDayAdjuster
        return AnalogousDayAdjuster(config)
    except Exception as e:
        print(f"[WARN] AnalogousDayAdjuster init failed: {e}", file=sys.stderr)
        return None


def _make_guard(config: dict):
    """Instantiate PostHolidayTimeBandGuard from config. Returns None on import failure."""
    try:
        from python.forecast.adjustment import PostHolidayTimeBandGuard
        cfg = config.get("adjustment", {}).get("post_holiday_timeband_guard", {})
        if not cfg.get("enabled", True):
            return None
        return PostHolidayTimeBandGuard(config)
    except Exception as e:
        print(f"[WARN] PostHolidayTimeBandGuard init failed: {e}", file=sys.stderr)
        return None


def _make_midday_guard(config: dict):
    """Instantiate MiddayTransitionGuard from config. Returns None on import failure."""
    try:
        from python.forecast.adjustment import MiddayTransitionGuard
        cfg = config.get("adjustment", {}).get("midday_transition_guard", {})
        if not cfg.get("enabled", True):
            return None
        return MiddayTransitionGuard(config)
    except Exception as e:
        print(f"[WARN] MiddayTransitionGuard init failed: {e}", file=sys.stderr)
        return None


def _make_localized_shape_spike_guard(config: dict):
    """Instantiate LocalizedShapeSpikeGuard from config. Returns None on import failure."""
    try:
        from python.forecast.adjustment import LocalizedShapeSpikeGuard
        cfg = config.get("adjustment", {}).get("localized_shape_spike_guard", {})
        if not cfg.get("enabled", True):
            return None
        return LocalizedShapeSpikeGuard(config)
    except Exception as e:
        print(f"[WARN] LocalizedShapeSpikeGuard init failed: {e}", file=sys.stderr)
        return None


def _make_same_regime_calibrator(config: dict, out_dir: Path):
    """Instantiate the artifact-scoped day-level residual calibrator."""
    try:
        from python.forecast.same_regime_calibration import (
            SameRegimeDayLevelCalibrator,
        )
        calibrator = SameRegimeDayLevelCalibrator(config, out_dir)
        return calibrator if calibrator.enabled else None
    except Exception as e:
        print(
            f"[WARN] Same-regime day-level calibrator init failed: {e}",
            file=sys.stderr,
        )
        return None


def _build_forecast_pipeline(
    forecaster,
    cache: pd.DataFrame,
    target_date: date,
    n_weeks: int,
    min_samples: int,
    config: dict | None = None,
    adjuster=None,
    guard=None,
    midday_guard=None,
    localized_shape_guard=None,
    same_regime_calibrator=None,
    *,
    issued_at: str | None = None,
) -> ForecastBuildResult:
    """Return forecast output plus intermediate stages.

    Pipeline: LightGBM → same-regime level calibration → analogous-day
    adjustment → time-band/midday/local shape guards → output.
    Falls back to baseline when LightGBM is unavailable or fails.
    """
    if forecaster is not None:
        try:
            from python.forecast.feature_builder import build_inference_features
            inference_features = build_inference_features(
                cache,
                target_date,
                config,
                include_context=True,
            )
            raw_lgbm_forecasts = forecaster.predict(target_date, cache)
            level_calibrated_forecasts = raw_lgbm_forecasts
            build_metadata: dict = {}
            if same_regime_calibrator is not None:
                same_regime_result = same_regime_calibrator.apply(
                    raw_lgbm_forecasts,
                    target_date,
                    inference_features,
                    issued_at=issued_at or ts_now(),
                )
                level_calibrated_forecasts = same_regime_result.forecasts
                build_metadata["sameRegimeDayLevelCalibration"] = (
                    same_regime_result.to_metadata()
                )
            analog_adjusted_forecasts = (
                adjuster.adjust(
                    forecaster,
                    level_calibrated_forecasts,
                    cache,
                    target_date,
                    inference_features,
                )
                if adjuster
                else level_calibrated_forecasts
            )
            guarded_forecasts = (
                guard.apply(
                    level_calibrated_forecasts,
                    analog_adjusted_forecasts,
                    inference_features,
                )
                if guard
                else analog_adjusted_forecasts
            )
            midday_guarded_forecasts = (
                midday_guard.apply(guarded_forecasts, inference_features)
                if midday_guard
                else guarded_forecasts
            )
            localized_shape_guarded_forecasts = (
                localized_shape_guard.apply(midday_guarded_forecasts, inference_features)
                if localized_shape_guard
                else midday_guarded_forecasts
            )
            return ForecastBuildResult(
                forecasts=localized_shape_guarded_forecasts,
                model_name="lgbm_quantile_q50",
                stages={
                    "raw_lgbm": raw_lgbm_forecasts,
                    "same_regime_level_calibrated": level_calibrated_forecasts,
                    "analog_adjusted": analog_adjusted_forecasts,
                    "post_holiday_guarded": guarded_forecasts,
                    "midday_guarded": midday_guarded_forecasts,
                    "localized_shape_guarded": localized_shape_guarded_forecasts,
                    "pre_calibration": localized_shape_guarded_forecasts,
                },
                metadata=build_metadata,
            )
        except Exception as e:
            print(f"[WARN] LightGBM predict failed for {target_date}: {e}", file=sys.stderr)
    baseline_forecasts = compute_forecast(cache, target_date, n_weeks, min_samples)
    return ForecastBuildResult(
        forecasts=baseline_forecasts,
        model_name="baseline_dow_hour_mean",
        stages={
            "baseline": baseline_forecasts,
            "pre_calibration": baseline_forecasts,
        },
    )


def _select_tomorrow_point(build, config, out_dir, target, issued_at):
    from python.forecast.d1_component import choose, with_trial
    return choose(build, with_trial(config), target, issued_at, out_dir)


def _build_forecast_with_fallback(
    forecaster,
    cache: pd.DataFrame,
    target_date: date,
    n_weeks: int,
    min_samples: int,
    config: dict | None = None,
    adjuster=None,
    guard=None,
    midday_guard=None,
    localized_shape_guard=None,
    same_regime_calibrator=None,
) -> tuple[list, str]:
    """Return (forecasts, model_name), preserving the historical helper API."""
    result = _build_forecast_pipeline(
        forecaster,
        cache,
        target_date,
        n_weeks,
        min_samples,
        config,
        adjuster,
        guard,
        midday_guard,
        localized_shape_guard,
        same_regime_calibrator,
    )
    return result.forecasts, result.model_name


def _load_actual_series(out_dir: Path, target_date: date) -> list[dict]:
    actual_path = out_dir / "actual" / f"{target_date.isoformat()}.json"
    if not actual_path.exists():
        return []
    try:
        data = json.loads(actual_path.read_text(encoding="utf-8"))
        return data.get("series", [])
    except Exception as e:
        print(f"[WARN] Failed to read actual/{target_date.isoformat()}.json: {e}", file=sys.stderr)
        return []


def _forecast_snapshot_config(config: dict) -> dict:
    snapshot_config = config.get("forecast_snapshots", {})
    return {
        "enabled": bool(snapshot_config.get("enabled", True)),
        "retention_days": max(int(snapshot_config.get("retention_days", 21)), 1),
        "max_per_day": max(int(snapshot_config.get("max_per_day", 16)), 1),
    }


def _forecast_origin_config(config: dict) -> dict:
    origin_config = config.get("forecast_origins", {})
    default_retention = config.get("forecast_vintages", {}).get(
        "retention_days",
        120,
    )
    return {
        "enabled": bool(origin_config.get("enabled", True)),
        "retention_days": max(
            int(origin_config.get("retention_days", default_retention)),
            1,
        ),
    }


def _snapshot_filename(generated_at: str) -> str:
    safe = "".join(ch if ch.isalnum() else "-" for ch in generated_at)
    safe = "-".join(part for part in safe.split("-") if part)
    return safe or "snapshot"


def _actual_observation_summary(actual_series: list[dict]) -> dict:
    actual_hours: set[int] = set()
    observed_hours: set[int] = set()
    fallback_hours: set[int] = set()
    for point in actual_series:
        if point.get("actualMw") is None:
            continue
        try:
            hour = int(str(point.get("ts", ""))[11:13])
        except ValueError:
            continue
        actual_hours.add(hour)
        if point.get("actualSource") == _TEPCO_FORECAST_FALLBACK_SOURCE:
            fallback_hours.add(hour)
        else:
            observed_hours.add(hour)

    return {
        "actualHoursAtGeneration": len(actual_hours),
        "observedActualHoursAtGeneration": len(observed_hours),
        "fallbackActualHoursAtGeneration": len(fallback_hours),
        "lastActualHour": max(actual_hours) if actual_hours else None,
        "lastObservedActualHour": max(observed_hours) if observed_hours else None,
        "lastFallbackActualHour": max(fallback_hours) if fallback_hours else None,
    }


def _forecast_hour_map(forecasts: list[HourlyForecast]) -> dict[int, HourlyForecast]:
    return {
        pd.Timestamp(forecast.ts).hour: forecast
        for forecast in forecasts
    }


def _forecast_stage_summary(stages: dict[str, list[HourlyForecast]]) -> dict:
    return {
        name: {
            "hours": len(forecasts),
            "peak": peak_of_forecasts(forecasts),
        }
        for name, forecasts in stages.items()
    }


def _forecast_stage_rows(stages: dict[str, list[HourlyForecast]]) -> list[dict]:
    if not stages:
        return []

    stage_maps = {
        name: _forecast_hour_map(forecasts)
        for name, forecasts in stages.items()
    }
    hours = sorted({
        hour
        for forecasts_by_hour in stage_maps.values()
        for hour in forecasts_by_hour
    })
    rows = []
    for hour in hours:
        ts = None
        forecasts_by_stage = {}
        for name, forecasts_by_hour in stage_maps.items():
            forecast = forecasts_by_hour.get(hour)
            if forecast is None:
                continue
            ts = ts or forecast.ts
            forecasts_by_stage[name] = round(float(forecast.forecast_mw), 1)
        rows.append({
            "hour": hour,
            "ts": ts,
            "forecastMwByStage": forecasts_by_stage,
        })
    return rows


def _snapshot_sort_key(path: Path) -> tuple[str, str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        generated_at = str(payload.get("generatedAt") or "")
    except Exception:
        generated_at = ""
    return generated_at, path.name


def _snapshot_index_entry(path: Path, out_dir: Path) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[WARN] Failed to read forecast snapshot {path}: {e}", file=sys.stderr)
        return None

    observation_summary = payload.get("observationSummary", {})
    return {
        "targetDate": payload.get("targetDate"),
        "generatedAt": payload.get("generatedAt"),
        "runType": payload.get("runType"),
        "path": path.relative_to(out_dir).as_posix(),
        "model": payload.get("model"),
        "peak": payload.get("peak"),
        "observedActualHoursAtGeneration": observation_summary.get("observedActualHoursAtGeneration"),
        "fallbackActualHoursAtGeneration": observation_summary.get("fallbackActualHoursAtGeneration"),
        "lastObservedActualHour": observation_summary.get("lastObservedActualHour"),
    }


def _prune_forecast_origins(
    out_dir: Path,
    current_date: date,
    retention_days: int,
) -> None:
    origin_root = out_dir / _FORECAST_ORIGIN_PATH_NAME
    if not origin_root.exists():
        return
    cutoff_date = current_date - timedelta(days=retention_days - 1)
    for date_dir in origin_root.iterdir():
        if not date_dir.is_dir():
            continue
        try:
            target_date = date.fromisoformat(date_dir.name)
        except ValueError:
            continue
        if target_date < cutoff_date:
            shutil.rmtree(date_dir)


def _write_forecast_origin_indexes(
    out_dir: Path,
    generated_at: str,
    config: dict,
) -> None:
    origin_root = out_dir / _FORECAST_ORIGIN_PATH_NAME
    if not origin_root.exists():
        return
    dates: list[dict] = []
    for date_dir in sorted(path for path in origin_root.iterdir() if path.is_dir()):
        entries = []
        for path in sorted(
            item for item in date_dir.glob("*.json") if item.name != "index.json"
        ):
            entry = _snapshot_index_entry(path, out_dir)
            if entry is None:
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            origin = payload.get("origin") or {}
            entry["originType"] = origin.get("type")
            entry["immutable"] = bool(origin.get("immutable"))
            entries.append(entry)
        if not entries:
            continue
        date_index = {
            "schemaVersion": "1.0.0",
            "timezone": "Asia/Tokyo",
            "generatedAt": generated_at,
            "targetDate": date_dir.name,
            "origins": entries,
        }
        write_json(date_dir / "index.json", date_index)
        dates.append({
            "date": date_dir.name,
            "path": (date_dir / "index.json").relative_to(out_dir).as_posix(),
            "originCount": len(entries),
        })
    settings = _forecast_origin_config(config)
    write_json(origin_root / "index.json", {
        "schemaVersion": "1.0.0",
        "timezone": "Asia/Tokyo",
        "generatedAt": generated_at,
        "retentionDays": settings["retention_days"],
        "dates": dates,
    })


def _write_forecast_origin_snapshot(
    out_dir: Path,
    target_date: date,
    snapshot: dict,
    config: dict,
) -> Path | None:
    settings = _forecast_origin_config(config)
    if not settings["enabled"]:
        return None
    generated_at = str(snapshot.get("generatedAt") or "")
    try:
        generated_date = datetime.fromisoformat(generated_at).date()
    except ValueError:
        return None
    # The fixed origin contract is the first forecast published before the
    # target date. A same-day refresh must never become a day-ahead origin.
    if generated_date >= target_date:
        return None
    model = snapshot.get("model") or {}
    artifact_hash = str(model.get("artifactSha256") or "")
    if not artifact_hash:
        return None
    raw_rows = [
        row
        for row in (snapshot.get("forecastBuild") or {}).get("series", [])
        if (row.get("forecastMwByStage") or {}).get("raw_lgbm") is not None
    ]
    if len(raw_rows) != 24:
        return None

    _prune_forecast_origins(
        out_dir,
        generated_date,
        settings["retention_days"],
    )
    origin_dir = out_dir / _FORECAST_ORIGIN_PATH_NAME / target_date.isoformat()
    origin_dir.mkdir(parents=True, exist_ok=True)
    safe_artifact = "".join(
        ch for ch in artifact_hash if ch.isalnum() or ch in {"-", "_"}
    )
    if not safe_artifact:
        return None
    origin_path = origin_dir / f"{safe_artifact}.json"
    if origin_path.exists():
        return None

    origin_payload = dict(snapshot)
    origin_payload["schemaVersion"] = "1.1.0"
    origin_payload["origin"] = {
        "type": "day_ahead_first_publish",
        "immutable": True,
        "capturedAt": generated_at,
    }
    write_json(origin_path, origin_payload)
    _write_forecast_origin_indexes(out_dir, generated_at, config)
    return origin_path


def _prune_forecast_snapshots(
    out_dir: Path,
    current_date: date,
    retention_days: int,
    max_per_day: int,
) -> None:
    snapshot_root = out_dir / _FORECAST_SNAPSHOT_PATH_NAME
    if not snapshot_root.exists():
        return

    cutoff_date = current_date - timedelta(days=retention_days - 1)
    for date_dir in snapshot_root.iterdir():
        if not date_dir.is_dir():
            continue
        try:
            target_date = date.fromisoformat(date_dir.name)
        except ValueError:
            continue
        if target_date < cutoff_date:
            shutil.rmtree(date_dir)
            continue

        snapshot_files = sorted(
            [
                path for path in date_dir.glob("*.json")
                if path.name != "index.json"
            ],
            key=_snapshot_sort_key,
        )
        for stale_file in snapshot_files[:-max_per_day]:
            stale_file.unlink()


def _write_forecast_snapshot_indexes(out_dir: Path, generated_at: str, config: dict) -> None:
    snapshot_root = out_dir / _FORECAST_SNAPSHOT_PATH_NAME
    if not snapshot_root.exists():
        return

    snapshot_config = _forecast_snapshot_config(config)
    dates: list[dict] = []
    for date_dir in sorted(path for path in snapshot_root.iterdir() if path.is_dir()):
        snapshot_files = sorted(
            [
                path for path in date_dir.glob("*.json")
                if path.name != "index.json"
            ],
            key=_snapshot_sort_key,
        )
        entries = [
            entry for entry in (
                _snapshot_index_entry(path, out_dir)
                for path in snapshot_files
            )
            if entry is not None
        ]
        if not entries:
            continue

        date_index = {
            "schemaVersion": "1.0.0",
            "timezone": "Asia/Tokyo",
            "generatedAt": generated_at,
            "targetDate": date_dir.name,
            "snapshots": entries,
        }
        write_json(date_dir / "index.json", date_index)
        dates.append({
            "date": date_dir.name,
            "path": (date_dir / "index.json").relative_to(out_dir).as_posix(),
            "snapshotCount": len(entries),
            "latest": entries[-1],
        })

    write_json(snapshot_root / "index.json", {
        "schemaVersion": "1.0.0",
        "timezone": "Asia/Tokyo",
        "generatedAt": generated_at,
        "retentionDays": snapshot_config["retention_days"],
        "maxPerDay": snapshot_config["max_per_day"],
        "dates": dates,
    })


def _write_forecast_snapshot(
    out_dir: Path,
    target_date: date,
    forecasts: list[HourlyForecast],
    config: dict,
    model_name: str,
    generated_at: str,
    run_type: str,
    preserve_observed_forecast_hours: bool,
    stage_forecasts: dict[str, list[HourlyForecast]] | None = None,
    build_metadata: dict | None = None,
    *,
    subhour: dict | None = None,
    h1_weather: pd.DataFrame | None = None,
    published: dict | None = None,
    tracking_times: tuple | None = None,
    audit_forecaster=None,
    amedas_sun1h: dict | None = None,
    actual_received_at: datetime | None = None,
) -> Path | None:
    snapshot_config = _forecast_snapshot_config(config)
    if not snapshot_config["enabled"] or not forecasts:
        return None

    forecast_json = published or build_forecast_json(
        target_date,
        forecasts,
        config,
        model_name,
        out_dir=out_dir,
        generated_at=generated_at,
        preserve_observed_bands=preserve_observed_forecast_hours,
        d1_policy=(build_metadata or {}).get("d1PointPolicy"),
    )
    if forecast_json.get("availability") != "ok":
        return None

    try:
        current_date = datetime.fromisoformat(generated_at).date()
    except ValueError:
        current_date = datetime.now(tz=JST).date()
    cutoff_date = current_date - timedelta(days=snapshot_config["retention_days"] - 1)
    if target_date < cutoff_date:
        _prune_forecast_snapshots(
            out_dir,
            current_date,
            snapshot_config["retention_days"],
            snapshot_config["max_per_day"],
        )
        _write_forecast_snapshot_indexes(out_dir, generated_at, config)
        return None

    actual_series = _load_actual_series(out_dir, target_date)
    try:
        from python.eval.forecast_vintage_accuracy import (
            append_forecast_vintage_snapshot,
        )

        vintage_path = append_forecast_vintage_snapshot(
            out_dir,
            target_date,
            generated_at=generated_at,
            run_type=run_type,
            model=forecast_json.get("model"),
            model_series=forecast_json.get("series", []),
            tepco_series=actual_series,
            config=config,
        )
        if vintage_path is not None:
            print(
                "[SNAPSHOT] Matched forecast vintage -> "
                f"{vintage_path.relative_to(out_dir)}"
            )
    except Exception as e:
        print(
            f"[WARN] Matched forecast vintage capture failed: {e}",
            file=sys.stderr,
        )
    snapshot = {
        "schemaVersion": "1.0.0",
        "timezone": "Asia/Tokyo",
        "targetDate": target_date.isoformat(),
        "generatedAt": generated_at,
        "runType": run_type,
        "preserveObservedForecastHours": preserve_observed_forecast_hours,
        "model": forecast_json.get("model"),
        "servingPolicyFingerprint": forecast_json.get("servingPolicyFingerprint"),
        "peak": forecast_json.get("peak"),
        "observationSummary": _actual_observation_summary(actual_series),
        "series": forecast_json.get("series", []),
    }
    from python.forecast.business_calendar import current
    snapshot["businessCalendar"] = current().receipt(target_date)
    if forecast_json.get("intervalCalibration") is not None:
        snapshot["intervalCalibration"] = forecast_json["intervalCalibration"]
    if forecast_json.get("d1PointPolicy") is not None:
        snapshot["d1PointPolicy"] = forecast_json["d1PointPolicy"]
    if forecast_json.get("d0Refit") is not None:
        snapshot["d0Refit"] = forecast_json["d0Refit"]
    if forecast_json.get("d0Fallback") is not None:
        snapshot["d0Fallback"] = forecast_json["d0Fallback"]
    if forecast_json.get("longFallback") is not None:
        snapshot["longFallback"] = forecast_json["longFallback"]
    if stage_forecasts:
        snapshot["forecastBuild"] = {
            "stageSummary": _forecast_stage_summary(stage_forecasts),
            "series": _forecast_stage_rows(stage_forecasts),
        }
        if build_metadata:
            snapshot["forecastBuild"]["metadata"] = build_metadata

    origin_path = _write_forecast_origin_snapshot(
        out_dir,
        target_date,
        snapshot,
        config,
    )
    if origin_path is not None:
        print(
            "[SNAPSHOT] Immutable day-ahead origin "
            f"{target_date.isoformat()} -> {origin_path.relative_to(out_dir)}"
        )

    snapshot_dir = out_dir / _FORECAST_SNAPSHOT_PATH_NAME / target_date.isoformat()
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    base_name = _snapshot_filename(generated_at)
    snapshot_path = snapshot_dir / f"{base_name}.json"
    suffix = 2
    while snapshot_path.exists():
        snapshot_path = snapshot_dir / f"{base_name}-{suffix}.json"
        suffix += 1

    # Attach only to the regular D0 issue, never to the day-ahead origin.
    if subhour is not None and target_date == current_date and run_type == "intraday":
        snapshot = {**snapshot, "subhourObservation": subhour}
    write_json(snapshot_path, snapshot)
    if target_date == current_date and os.environ.get("TGEMS_H1_REGULAR") == "1":
        try:
            from python.forecast.hourly_next import regular
            regular(out_dir, forecast_json, snapshot, weather=h1_weather)
        except Exception as exc:
            print(f"[WARN] Optional next-hour issue skipped: {type(exc).__name__}", file=sys.stderr)
        if os.environ.get("TGEMS_TRACK_SHADOW") == "1":
            try:
                from python.forecast.tracking_shadow import record
                record(out_dir, forecast_json, snapshot, h1_weather, tracking_times)
            except Exception as exc:
                print(f"[WARN] Tracking shadow skipped: {type(exc).__name__}", file=sys.stderr)
    if tracking_times and os.environ.get("TGEMS_H1_REGULAR") == "1":
        try:
            from python.forecast import issue_audit
            issue_audit.record(sys.modules[__name__], out_dir, forecast_json, snapshot, config,
                               h1_weather, tracking_times, audit_forecaster, snapshot_path=snapshot_path,
                               amedas_sun1h=amedas_sun1h)
        except Exception as exc:
            print(f"[WARN] Isolated forecast audit skipped: {type(exc).__name__}", file=sys.stderr)
        if target_date == current_date and os.getenv("TGEMS_INNOVATION") == "1":
            try:
                from python.forecast import innovation
                if innovation.record(out_dir, snapshot, config, h1_weather, tracking_times, actual_received_at):
                    print("[Research] Independent receipt sealed")
            except Exception as exc:
                print(f"[WARN] Optional research receipt unavailable: {type(exc).__name__}", file=sys.stderr)
    _prune_forecast_snapshots(
        out_dir,
        current_date,
        snapshot_config["retention_days"],
        snapshot_config["max_per_day"],
    )
    _write_forecast_snapshot_indexes(out_dir, generated_at, config)
    print(
        "[SNAPSHOT] Forecast snapshot "
        f"{target_date.isoformat()} {run_type} -> {snapshot_path.relative_to(out_dir)}"
    )
    return snapshot_path


def _actual_series_by_hour(actual_series: list[dict]) -> dict[int, dict]:
    result = {}
    for point in actual_series:
        try:
            hour = int(str(point.get("ts", ""))[11:13])
        except ValueError:
            continue
        result[hour] = point
    return result


def _round_mw(value) -> float | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    return round(float(value), 1)


def _operational_calibration_rows(
    actual_series: list[dict],
    stage_forecasts: dict[str, list[HourlyForecast]],
    post_calibration_forecasts: list[HourlyForecast],
    residual_adjustments_by_hour: list[dict] | None = None,
    inference_features: pd.DataFrame | None = None,
    terminal_adjustments_by_hour: list[dict] | None = None,
) -> list[dict]:
    actual_by_hour = _actual_series_by_hour(actual_series)
    stage_maps = {
        name: _forecast_hour_map(forecasts)
        for name, forecasts in stage_forecasts.items()
    }
    post_by_hour = _forecast_hour_map(post_calibration_forecasts)
    pre_by_hour = stage_maps.get("pre_calibration", {})
    residual_adjustment_map = {
        int(item["hour"]): item
        for item in (residual_adjustments_by_hour or [])
        if item.get("hour") is not None
    }
    terminal_adjustment_map = {
        int(item["hour"]): item for item in (terminal_adjustments_by_hour or [])
        if item.get("hour") is not None
    }
    feature_map: dict[int, pd.Series] = {}
    if inference_features is not None and not inference_features.empty:
        try:
            for _, feature_row in inference_features.iterrows():
                if "hour" not in feature_row:
                    continue
                hour_value = feature_row.get("hour")
                if pd.isna(hour_value):
                    continue
                feature_map[int(hour_value)] = feature_row
        except Exception:
            feature_map = {}
    hours = sorted(
        set(actual_by_hour)
        | set(post_by_hour)
        | {
            hour
            for forecasts_by_hour in stage_maps.values()
            for hour in forecasts_by_hour
        }
    )

    rows = []
    for hour in hours:
        actual_point = actual_by_hour.get(hour, {})
        post_forecast = post_by_hour.get(hour)
        pre_forecast = pre_by_hour.get(hour)
        ts = (
            (post_forecast.ts if post_forecast is not None else None)
            or (pre_forecast.ts if pre_forecast is not None else None)
            or actual_point.get("ts")
        )
        forecasts_by_stage = {
            name: _round_mw(forecasts_by_hour[hour].forecast_mw)
            for name, forecasts_by_hour in stage_maps.items()
            if hour in forecasts_by_hour
        }
        actual_mw = _round_mw(actual_point.get("actualMw"))
        tepco_forecast_mw = _round_mw(actual_point.get("tepcoForecastMw"))
        pre_mw = _round_mw(pre_forecast.forecast_mw if pre_forecast is not None else None)
        post_mw = _round_mw(
            post_forecast.forecast_mw if post_forecast is not None else None
        )
        previous_pre = pre_by_hour.get(hour - 1)
        previous_post = post_by_hour.get(hour - 1)
        previous_pre_mw = _round_mw(
            previous_pre.forecast_mw if previous_pre is not None else None
        )
        previous_post_mw = _round_mw(
            previous_post.forecast_mw if previous_post is not None else None
        )
        feature_row = feature_map.get(hour)
        residual_carryover = residual_adjustment_map.get(hour)
        row = {
            "hour": hour,
            "ts": ts,
            "actualMw": actual_mw,
            "actualSource": actual_point.get("actualSource"),
            "tepcoForecastMw": tepco_forecast_mw,
            "forecastMwByStage": forecasts_by_stage,
            "preCalibrationForecastMw": pre_mw,
            "postCalibrationForecastMw": post_mw,
            "forecastDeltaMw": (
                round(pre_mw - previous_pre_mw, 1)
                if pre_mw is not None and previous_pre_mw is not None
                else None
            ),
            "postCalibrationForecastDeltaMw": (
                round(post_mw - previous_post_mw, 1)
                if post_mw is not None and previous_post_mw is not None
                else None
            ),
            "lag24DeltaMw": _round_mw(
                feature_row.get("lag_24h_hourly_delta")
                if feature_row is not None
                else None
            ),
            "recentSameBusinessTypeDeltaMw": _round_mw(
                feature_row.get("recent_same_business_type_delta_mean")
                if feature_row is not None
                else None
            ),
            "sameDayActualSlopeMw": _round_mw(
                feature_row.get("same_day_latest_hourly_delta")
                if feature_row is not None
                else None
            ),
            "residualAdjustmentMw": _round_mw(
                residual_carryover.get("finalAdjustmentMw")
                if residual_carryover
                else None
            ),
            "weatherDeltaC": _round_mw(
                feature_row.get("temp_delta_24h")
                if feature_row is not None
                else None
            ),
            "coolingDelta24hC": _round_mw(
                feature_row.get("cooling_delta_24h")
                if feature_row is not None
                else None
            ),
            "humidityPct": _round_mw(
                feature_row.get("humidity_pct")
                if feature_row is not None
                else None
            ),
            "humidityDelta24hPct": _round_mw(
                feature_row.get("humidity_delta_24h")
                if feature_row is not None
                else None
            ),
            "discomfortIndex": _round_mw(
                feature_row.get("discomfort_index")
                if feature_row is not None
                else None
            ),
            "discomfortDelta24h": _round_mw(
                feature_row.get("discomfort_delta_24h")
                if feature_row is not None
                else None
            ),
            "calibrationDeltaMw": (
                round(post_mw - pre_mw, 1)
                if post_mw is not None and pre_mw is not None
                else None
            ),
            "actualVsPreCalibrationResidualMw": (
                round(actual_mw - pre_mw, 1)
                if actual_mw is not None and pre_mw is not None
                else None
            ),
            "actualVsPostCalibrationResidualMw": (
                round(actual_mw - post_mw, 1)
                if actual_mw is not None and post_mw is not None
                else None
            ),
            "tepcoErrorMw": (
                round(tepco_forecast_mw - actual_mw, 1)
                if tepco_forecast_mw is not None and actual_mw is not None
                else None
            ),
            "residualCarryover": residual_carryover,
            "terminalAdjustments": terminal_adjustment_map.get(hour),
        }
        rows.append(row)
    return rows


def _operational_calibration_snapshot_config(config: dict) -> dict:
    snapshot_config = config.get("operational_calibration_snapshots", {})
    return {
        "enabled": bool(snapshot_config.get("enabled", True)),
        "retention_days": max(int(snapshot_config.get("retention_days", 14)), 1),
        "max_per_day": max(int(snapshot_config.get("max_per_day", 24)), 1),
    }


def _operational_calibration_snapshot_entry(path: Path, out_dir: Path) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[WARN] Failed to read operational calibration snapshot {path}: {e}", file=sys.stderr)
        return None

    correction = payload.get("correction") or {}
    hourly_rows = payload.get("hourlyDiagnostics") or []
    observed_hours = [
        row.get("hour")
        for row in hourly_rows
        if row.get("actualMw") is not None
        and row.get("actualSource") != _TEPCO_FORECAST_FALLBACK_SOURCE
    ]
    fallback_hours = [
        row.get("hour")
        for row in hourly_rows
        if row.get("actualMw") is not None
        and row.get("actualSource") == _TEPCO_FORECAST_FALLBACK_SOURCE
    ]
    deltas = [
        abs(float(row["calibrationDeltaMw"]))
        for row in hourly_rows
        if row.get("calibrationDeltaMw") is not None
    ]
    applied_regime_reason = (
        payload.get("applied_regime_reason")
        or correction.get("appliedRegimeReason")
        or []
    )

    return {
        "date": payload.get("date"),
        "generatedAt": payload.get("generatedAt"),
        "path": path.relative_to(out_dir).as_posix(),
        "model": payload.get("model"),
        "applied": correction.get("applied"),
        "observedHours": correction.get("observedHours", len(observed_hours)),
        "fallbackActualHours": len(fallback_hours),
        "lastObservedHour": correction.get(
            "lastObservedHour",
            max(observed_hours) if observed_hours else None,
        ),
        "baseAdjustmentMw": correction.get("baseAdjustmentMw"),
        "appliedDayBiasMw": correction.get(
            "appliedDayBiasMw",
            payload.get("applied_day_bias"),
        ),
        "appliedRegimeReason": applied_regime_reason,
        "sourceConfidence": payload.get("source_confidence") or correction.get("sourceConfidence"),
        "businessTypeTransitionPriorApplied": correction.get(
            "businessTypeTransitionPriorApplied",
        ),
        "businessTypeTransitionApplied": correction.get("businessTypeTransitionApplied"),
        "positiveResidualMitigationApplied": correction.get(
            "positiveResidualMitigationApplied",
        ),
        "positiveResidualSlopeDampingApplied": correction.get(
            "positiveResidualSlopeDampingApplied",
        ),
        "positiveResidualSlopeDampingFactor": correction.get(
            "positiveResidualSlopeDampingFactor",
        ),
        "positiveResidualSlopeDampingMaxMw": correction.get(
            "positiveResidualSlopeDampingMaxMw",
        ),
        "morningRampContinuityGuardApplied": correction.get(
            "morningRampContinuityGuardApplied",
        ),
        "morningRampContinuityMaxRestoreMw": correction.get(
            "morningRampContinuityMaxRestoreMw",
        ),
        "morningObservedRampFloorApplied": correction.get(
            "morningObservedRampFloorApplied",
        ),
        "morningObservedRampFloorMaxLiftMw": correction.get(
            "morningObservedRampFloorMaxLiftMw",
        ),
        "morningObservedAnchorCapApplied": correction.get(
            "morningObservedAnchorCapApplied",
        ),
        "morningObservedAnchorCapMaxReductionMw": correction.get(
            "morningObservedAnchorCapMaxReductionMw",
        ),
        "afternoonObservedAnchorCapApplied": correction.get(
            "afternoonObservedAnchorCapApplied",
        ),
        "afternoonObservedAnchorCapMaxReductionMw": correction.get(
            "afternoonObservedAnchorCapMaxReductionMw",
        ),
        "eveningDeclineContinuityGuardApplied": correction.get(
            "eveningDeclineContinuityGuardApplied",
        ),
        "eveningDeclineContinuityMaxReductionMw": correction.get(
            "eveningDeclineContinuityMaxReductionMw",
        ),
        "negResidualRecoveryDampingApplied": correction.get(
            "negResidualRecoveryDampingApplied",
        ),
        "residualCarryoverHours": len(correction.get("residualCarryoverByHour") or []),
        "changedForecastHours": len(deltas),
        "maxAbsCalibrationDeltaMw": round(max(deltas), 1) if deltas else 0.0,
    }


def _prune_operational_calibration_snapshots(
    out_dir: Path,
    current_date: date,
    retention_days: int,
    max_per_day: int,
) -> None:
    snapshot_root = out_dir / _OPERATIONAL_CALIBRATION_SNAPSHOT_PATH_NAME
    if not snapshot_root.exists():
        return

    cutoff_date = current_date - timedelta(days=retention_days - 1)
    for date_dir in snapshot_root.iterdir():
        if not date_dir.is_dir():
            continue
        try:
            target_date = date.fromisoformat(date_dir.name)
        except ValueError:
            continue
        if target_date < cutoff_date:
            shutil.rmtree(date_dir)
            continue

        snapshot_files = sorted(
            [
                path for path in date_dir.glob("*.json")
                if path.name != "index.json"
            ],
            key=_snapshot_sort_key,
        )
        for stale_file in snapshot_files[:-max_per_day]:
            stale_file.unlink()


def _write_operational_calibration_snapshot_indexes(
    out_dir: Path,
    generated_at: str,
    config: dict,
) -> None:
    snapshot_root = out_dir / _OPERATIONAL_CALIBRATION_SNAPSHOT_PATH_NAME
    if not snapshot_root.exists():
        return

    snapshot_config = _operational_calibration_snapshot_config(config)
    dates: list[dict] = []
    for date_dir in sorted(path for path in snapshot_root.iterdir() if path.is_dir()):
        snapshot_files = sorted(
            [
                path for path in date_dir.glob("*.json")
                if path.name != "index.json"
            ],
            key=_snapshot_sort_key,
        )
        entries = [
            entry for entry in (
                _operational_calibration_snapshot_entry(path, out_dir)
                for path in snapshot_files
            )
            if entry is not None
        ]
        if not entries:
            continue

        date_index = {
            "schemaVersion": "1.0.0",
            "timezone": "Asia/Tokyo",
            "generatedAt": generated_at,
            "date": date_dir.name,
            "snapshots": entries,
        }
        write_json(date_dir / "index.json", date_index)
        dates.append({
            "date": date_dir.name,
            "path": (date_dir / "index.json").relative_to(out_dir).as_posix(),
            "snapshotCount": len(entries),
            "latest": entries[-1],
        })

    write_json(snapshot_root / "index.json", {
        "schemaVersion": "1.0.0",
        "timezone": "Asia/Tokyo",
        "generatedAt": generated_at,
        "retentionDays": snapshot_config["retention_days"],
        "maxPerDay": snapshot_config["max_per_day"],
        "dates": dates,
    })


def _write_operational_calibration_snapshot(
    out_dir: Path,
    target_date: date,
    calibration_payload: dict,
    config: dict,
) -> Path | None:
    snapshot_config = _operational_calibration_snapshot_config(config)
    if not snapshot_config["enabled"]:
        return None

    generated_at = str(calibration_payload.get("generatedAt") or ts_now())
    try:
        current_date = datetime.fromisoformat(generated_at).date()
    except ValueError:
        current_date = datetime.now(tz=JST).date()

    _prune_operational_calibration_snapshots(
        out_dir,
        current_date,
        snapshot_config["retention_days"],
        snapshot_config["max_per_day"],
    )

    cutoff_date = current_date - timedelta(days=snapshot_config["retention_days"] - 1)
    if target_date < cutoff_date:
        _write_operational_calibration_snapshot_indexes(out_dir, generated_at, config)
        return None

    snapshot_dir = (
        out_dir
        / _OPERATIONAL_CALIBRATION_SNAPSHOT_PATH_NAME
        / target_date.isoformat()
    )
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    base_name = _snapshot_filename(generated_at)
    snapshot_path = snapshot_dir / f"{base_name}.json"
    suffix = 2
    while snapshot_path.exists():
        snapshot_path = snapshot_dir / f"{base_name}-{suffix}.json"
        suffix += 1

    write_json(snapshot_path, calibration_payload)
    _prune_operational_calibration_snapshots(
        out_dir,
        current_date,
        snapshot_config["retention_days"],
        snapshot_config["max_per_day"],
    )
    _write_operational_calibration_snapshot_indexes(out_dir, generated_at, config)
    print(
        "[SNAPSHOT] Operational calibration snapshot "
        f"{target_date.isoformat()} -> {snapshot_path.relative_to(out_dir)}"
    )
    return snapshot_path


def _publish_calibration(out_dir, target_date, calibration_payload, config):
    write_json(out_dir / "reports" / "internal" / "operational-calibration" /
               f"{target_date.isoformat()}.json", calibration_payload)
    _write_operational_calibration_snapshot(out_dir, target_date, calibration_payload, config)


def _apply_intraday_residual_correction(
    out_dir: Path,
    target_date: date,
    forecasts: list[HourlyForecast],
    model_name: str,
    config: dict,
    cache: pd.DataFrame | None = None,
    stage_forecasts: dict[str, list[HourlyForecast]] | None = None,
    *, staged: list | None = None, reference: bool = False, baseline: bool = False, winter: bool = False,
    long_window: bool = False,
) -> tuple[list[HourlyForecast], str]:
    """Adjust the remaining hours of today's forecast using observed residuals."""
    actual_series = _load_actual_series(out_dir, target_date)
    previous_actual_series = _load_actual_series(out_dir, target_date - timedelta(days=1))
    previous_forecasts, _ = _load_existing_forecast(
        out_dir, target_date - timedelta(days=1), reference=reference, baseline=baseline, winter=winter,
        long_window=long_window)
    inference_features = None
    if cache is not None and not cache.empty:
        try:
            from python.forecast.feature_builder import build_inference_features
            inference_features = build_inference_features(
                cache,
                target_date,
                config,
                include_context=True,
            )
        except Exception as e:
            print(
                f"[WARN] Operational calibration feature build failed for {target_date}: {e}",
                file=sys.stderr,
            )
    try:
        from python.forecast.intraday_correction import IntradayResidualCorrector
        correction = IntradayResidualCorrector(config).apply(
            forecasts,
            actual_series,
            previous_actual_series=previous_actual_series,
            previous_forecasts=previous_forecasts,
            inference_features=inference_features,
        )
    except Exception as e:
        print(f"[WARN] Intraday residual correction failed for {target_date}: {e}", file=sys.stderr)
        return forecasts, model_name

    calibration_metadata = correction.metadata()
    effective_stage_forecasts = dict(stage_forecasts or {})
    effective_stage_forecasts.setdefault("pre_calibration", forecasts)
    generated_at = ts_now()
    calibration_payload = {
        "schemaVersion": "1.0.0",
        "timezone": "Asia/Tokyo",
        "date": target_date.isoformat(),
        "generatedAt": generated_at,
        "model": model_name,
        "source_confidence": calibration_metadata.get("sourceConfidence"),
        "applied_regime_reason": calibration_metadata.get("appliedRegimeReason"),
        "applied_day_bias": calibration_metadata.get("appliedDayBiasMw"),
        "forecast_build": {
            "stageSummary": _forecast_stage_summary(effective_stage_forecasts),
        },
        "correction": calibration_metadata,
        "hourlyDiagnostics": _operational_calibration_rows(
            actual_series,
            effective_stage_forecasts,
            correction.forecasts,
            calibration_metadata.get("residualCarryoverByHour"),
            inference_features,
            calibration_metadata.get("terminalAdjustmentsByHour"),
        ),
    }
    if staged is None:
        _publish_calibration(out_dir, target_date, calibration_payload, config)
    else:
        staged.append(calibration_payload)

    if not correction.applied:
        return forecasts, model_name

    corrected_model_name = f"{model_name}_intraday_residual"
    after_hour = (
        f"{correction.last_observed_hour:02d}"
        if correction.last_observed_hour is not None
        else "--"
    )
    ramp_guard_note = " ramp_guard=applied" if correction.ramp_guard_applied else ""
    negative_damping_note = (
        " negative_residual_damping=applied"
        if getattr(correction, "negative_adjustment_damped", False)
        else ""
    )
    shape_guard_note = (
        " shape_guard=applied"
        if getattr(correction, "shape_guard_applied", False)
        else ""
    )
    observed_drop_note = (
        " observed_drop_relaxation=active"
        if getattr(correction, "observed_drop_relaxation_active", False)
        else ""
    )
    carryover_note = (
        f" carryover={correction.carryover_adjustment_mw:+.1f}MW"
        if getattr(correction, "carryover_adjustment_mw", 0.0)
        else ""
    )
    day_bias_note = (
        f" day_bias={correction.applied_day_bias_mw:+.1f}MW"
        if getattr(correction, "applied_day_bias_mw", 0.0)
        else ""
    )
    positive_slope_note = (
        " positive_residual_slope_damping=applied"
        if getattr(correction, "positive_residual_slope_damping_applied", False)
        else ""
    )
    morning_ramp_note = (
        " morning_ramp_continuity=applied"
        if getattr(correction, "morning_ramp_continuity_guard_applied", False)
        else ""
    )
    non_business_evening_positive_note = (
        " non_business_evening_positive_damping=applied"
        if getattr(
            correction,
            "non_business_evening_positive_residual_damping_applied",
            False,
        )
        else ""
    )
    print(
        "[INTRADAY] Residual correction "
        f"{target_date}: base={correction.base_adjustment_mw:+.1f} MW "
        f"after hour={after_hour} "
        f"(observed={correction.observed_hours})"
        f"{ramp_guard_note}"
        f"{negative_damping_note}"
        f"{shape_guard_note}"
        f"{observed_drop_note}"
        f"{carryover_note}"
        f"{day_bias_note}"
        f"{positive_slope_note}"
        f"{morning_ramp_note}"
        f"{non_business_evening_positive_note}"
    )
    return correction.forecasts, corrected_model_name


def _serve_today(out_dir, today, control, cache, config, n_weeks, min_samples, preserve, *, tracking_times=None):
    """Stage A (H1), B (refit) and optional winter forecasts; publish just one."""
    from python.forecast import d0_refit as refit

    active = (os.environ.get("TGEMS_D0_REFIT") == "1" and preserve
              and today >= refit.FIRST_DAY and "raw_lgbm" in control.stages)

    def correct(build, reference=False, *, refit_control=False, winter=False, long_window=False):
        diagnostics = []
        points, name = _apply_intraday_residual_correction(
            out_dir, today, build.forecasts, build.model_name, config, cache,
            stage_forecasts=build.stages, staged=diagnostics, reference=reference, baseline=refit_control,
            winter=winter, long_window=long_window,
        )
        return points, name, diagnostics

    def render(arm, stamp, *, challenger=False, comparison=False, refit_control=False, winter=False):
        points, name = _freeze_observed_forecast_hours(
            out_dir, today, arm[0], arm[1], preserve, reference=comparison, baseline=refit_control)
        payload = build_forecast_json(today, points, config, name, out_dir=out_dir,
                                      generated_at=stamp, preserve_observed_bands=preserve,
                                      d0_refit=challenger, winter=winter)
        return points, name, payload

    def pipeline(model):
        build = _build_forecast_pipeline(
            model, cache, today, n_weeks, min_samples, config,
            _make_adjuster(config), _make_guard(config), _make_midday_guard(config),
            _make_localized_shape_spike_guard(config), _make_same_regime_calibrator(config, out_dir),
        )
        if "raw_lgbm" not in build.stages:
            raise ValueError("refit_inference")
        return build

    baseline = correct(control, True)
    chosen, diagnostics = control, baseline[2]
    selected = None
    reason = None
    if active:
        try:
            if not diagnostics:
                raise ValueError("missing_reference_diagnostics")
            candidate = pipeline(refit.load(config, out_dir))
            replacement = correct(candidate, refit_control=True)
            if not replacement[2]:
                raise ValueError("missing_refit_diagnostics")
            frozen = _load_observed_actual_hours(out_dir, today)
            winter_failure = None
            if refit.winter.enabled(today):
                try:
                    heat = pipeline(refit.winter.load(config))
                    adjusted = correct(heat, winter=True)
                    if not adjusted[2]:
                        raise ValueError("winter_diagnostics")
                    mode = os.getenv("TGEMS_J10_MODE")
                    long_arm = failure = None
                    if mode in ("shadow", "live") and os.getenv("TGEMS_D0_W") == "1" and today >= date(2026,12,22):
                        try:
                            from python.forecast import d0_long
                            long_build = pipeline(refit.winter.load(config, long_window=True))
                            trial = correct(long_build, long_window=True)
                            if not trial[2]:
                                raise ValueError("long_diagnostics")
                            long_arm = trial
                        except Exception as exc:
                            failure = type(exc).__name__
                    stamp = ts_now()
                    reference = render(baseline, stamp, comparison=True)[2]
                    paired = render(replacement, stamp, challenger=True, refit_control=True)[2]
                    result = render(adjusted, stamp, challenger=True, winter=True)
                    refit.attach(result[2], reference, stamp, frozen, baseline=paired)
                    chosen, diagnostics, selected = heat, adjusted[2], result
                    try:
                        from python.forecast import d0_tracking
                        selected, tracked = d0_tracking.serve(
                            out_dir, result, diagnostics[0], cache,
                            enabled=os.environ.get("TGEMS_D0_W") == "1")
                        diagnostics = [tracked]
                    except Exception as exc:
                        result[2]["d0Fallback"] = dict(version="T+W/1", reason=type(exc).__name__)
                        print(f"[WARN] W skipped; retaining T: {type(exc).__name__}", file=sys.stderr)
                    if long_arm is not None:
                        try:
                            long_json = build_forecast_json(
                                today, long_arm[0], config, long_arm[1], out_dir=out_dir, generated_at=stamp,
                                d0_refit=True, long_window=True)
                            pair, detail, served = d0_long.pair(
                                out_dir, (*long_arm[:2], long_json), long_arm[2][0],
                                selected, diagnostics[0], cache, mode)
                            selected, diagnostics = pair, [detail]
                            if served:
                                chosen = long_build
                            elif os.getenv("TGEMS_NY_E"):
                                try:
                                    from python.forecast import d0_newyear
                                    selected, diagnostics[0] = d0_newyear.serve(
                                        out_dir, pair, detail, cache, config, tracking_times)
                                except Exception as exc:
                                    print(f"[WARN] New Year overlay skipped; retaining T+W: {type(exc).__name__}",
                                          file=sys.stderr)
                        except Exception as exc:
                            failure = type(exc).__name__
                    if failure:
                        selected[2]["longFallback"] = failure
                        print(f"[WARN] J10 unavailable; retaining T path: {failure}", file=sys.stderr)
                except Exception as exc:
                    winter_failure = type(exc).__name__
                    print(f"[WARN] Winter forecast unavailable: {winter_failure}; retaining refit", file=sys.stderr)
            if selected is None:
                stamp = ts_now()
                reference = render(baseline, stamp, comparison=True)[2]
                result = render(replacement, stamp, challenger=True)
                refit.attach(result[2], reference, stamp, frozen)
                if frozen:
                    old = _read_json_payload(out_dir / "forecast" / f"{today}.json") or {}
                    refit.keep_baseline(old, result[2])
                if winter_failure:
                    result[2]["d0Fallback"] = {"version": refit.winter.EDITION, "reason": winter_failure}
                chosen, diagnostics, selected = candidate, replacement[2], result
            identity = selected[2]["model"]
            print(f"[D0] selected={identity['version']} sha={identity['artifactSha256']} reference={refit.REFERENCE}")
        except Exception as exc:
            reason = str(exc) if isinstance(exc, ValueError) and str(exc).isidentifier() else type(exc).__name__
            print(f"[WARN] D0 refit unavailable: {reason}; retaining v14", file=sys.stderr)
    if selected is None:
        stamp = ts_now()
        selected = render(baseline, stamp)
        if reason:
            selected[2]["d0Fallback"] = {"version": refit.EDITION, "reason": reason}
        # Rollback never repaints published hours. Keep their simultaneous
        # controls for the next day's residual, even across multiple OFF runs.
        if preserve and today >= refit.FIRST_DAY:
            old = _read_json_payload(out_dir / "forecast" / f"{today}.json") or {}
            if "d0Refit" in old or "d0Carry" in old:
                try:
                    refit.keep_control(old, selected[2], _load_observed_actual_hours(out_dir, today))
                except (KeyError, TypeError, ValueError, OverflowError):
                    print("[WARN] Original carry history unavailable", file=sys.stderr)
    if diagnostics:
        if active:
            diagnostics[0]["modelArtifactSha256"] = selected[2]["model"].get("artifactSha256")
        _publish_calibration(out_dir, today, diagnostics[0], config)
    return chosen, *selected, stamp


def _write_forecast_accuracy_report(out_dir: Path) -> None:
    try:
        from python.eval.forecast_accuracy import build_forecast_accuracy_report
        report = build_forecast_accuracy_report(out_dir, generated_at=ts_now())
        write_json(out_dir / "metrics" / "forecast_accuracy.json", report)
        hours = report.get("summary", {}).get("hours", 0)
        print(f"[METRICS] Forecast accuracy report updated ({hours} comparable hours)")
    except Exception as e:
        print(f"[WARN] Forecast accuracy report failed: {e}", file=sys.stderr)


def _write_forecast_vintage_accuracy_report(out_dir: Path, config: dict) -> None:
    try:
        from python.eval.forecast_vintage_accuracy import (
            backfill_forecast_vintages_from_snapshots,
            build_forecast_vintage_accuracy_report,
        )

        backfill = backfill_forecast_vintages_from_snapshots(
            out_dir,
            config=config,
        )
        report = build_forecast_vintage_accuracy_report(
            out_dir,
            generated_at=ts_now(),
            config=config,
        )
        write_json(
            out_dir / "metrics" / "forecast_vintage_accuracy.json",
            report,
        )
        coverage = report.get("coverage", {})
        print(
            "[METRICS] Matched-vintage accuracy report updated "
            f"({coverage.get('dates', 0)} days, "
            f"{coverage.get('matchedRows', 0)} rows, "
            f"legacy_imported={backfill.get('imported', 0)})"
        )
    except Exception as e:
        print(
            f"[WARN] Matched-vintage accuracy report failed: {e}",
            file=sys.stderr,
        )


def _write_model_backtest_report(
    out_dir: Path,
    cache: pd.DataFrame,
    config: dict,
) -> None:
    try:
        from python.eval.compare_models import build_model_backtest_report
        report = build_model_backtest_report(
            cache,
            generated_at=ts_now(),
            config=config,
        )
        write_json(out_dir / "metrics" / "model_backtest.json", report)
        test = report.get("testPeriod", {})
        print(
            "[METRICS] Model backtest report updated "
            f"({test.get('start')} -> {test.get('end')})"
        )
    except Exception as e:
        print(f"[WARN] Model backtest report failed: {e}", file=sys.stderr)


def _write_operational_replay_report(
    out_dir: Path,
    config: dict,
) -> None:
    try:
        from python.eval.operational_replay import build_operational_replay_report

        window_days = int(
            config.get("model_promotion", {}).get(
                "validation_window_days",
                28,
            )
        )
        report = build_operational_replay_report(
            out_dir,
            window_days=window_days,
            generated_at=ts_now(),
            model_contract=str(
                config.get("forecast", {}).get("model_contract") or ""
            ) or None,
        )
        write_json(out_dir / "metrics" / "operational_replay.json", report)
        print(
            "[EVAL] Operational replay "
            f"{report['period']['days']} days -> operational_replay.json"
        )
    except Exception as e:
        print(f"[WARN] Operational replay report failed: {e}", file=sys.stderr)


def _write_daily_operation_reports(out_dir: Path) -> None:
    try:
        from python.eval.daily_operation_report import build_daily_operation_reports
        index, reports = build_daily_operation_reports(out_dir, generated_at=ts_now())
        report_dir = out_dir / "reports" / "daily"
        write_json(report_dir / "index.json", index)
        for report in reports:
            write_json(report_dir / f"{report['date']}.json", report)
        latest = index.get("latest", {})
        print(
            "[METRICS] Daily operation reports updated "
            f"({len(reports)} reports, latest={latest.get('date')})"
        )
    except Exception as e:
        print(f"[WARN] Daily operation report failed: {e}", file=sys.stderr)


def _write_internal_daily_diagnostics(
    out_dir: Path,
    cache: pd.DataFrame,
    config: dict,
    diagnostics_dir: Path,
) -> None:
    try:
        from python.eval.daily_operation_report import build_internal_daily_diagnostics
        index, diagnostics = build_internal_daily_diagnostics(
            out_dir,
            generated_at=ts_now(),
            cache=cache,
            config=config,
        )
        write_json(diagnostics_dir / "index.json", index)
        for diagnostic in diagnostics:
            write_json(diagnostics_dir / f"{diagnostic['date']}.json", diagnostic)
        latest = index.get("latest") or {}
        print(
            "[INTERNAL] Daily diagnostics updated "
            f"({len(diagnostics)} reports, latest={latest.get('date')}) -> {diagnostics_dir}"
        )
    except Exception as e:
        print(f"[WARN] Internal daily diagnostics failed: {e}", file=sys.stderr)


def _write_ai_daily_reports(out_dir: Path) -> None:
    try:
        from python.eval.ai_daily_report import (
            OPENAI_DEFAULT_LOCALES,
            OPENAI_DEFAULT_MAX_CALLS_PER_RUN,
            _env_bool,
            _env_csv,
            _env_int,
            build_ai_daily_reports_multilingual,
        )
        generated_at = ts_now()
        report_dir = out_dir / "reports" / "ai" / "daily"
        latest = {}
        openai_budget = {
            "remaining": _env_int(
                "OPENAI_DAILY_REPORT_MAX_CALLS_PER_RUN",
                OPENAI_DEFAULT_MAX_CALLS_PER_RUN,
            ),
            "used": 0,
        }
        openai_locales = _env_csv("OPENAI_DAILY_REPORT_LOCALES", OPENAI_DEFAULT_LOCALES)
        use_openai = _env_bool("OPENAI_DAILY_REPORT_AUTO_ENABLE", False)
        languages = ("ko", "en", "ja")
        indexes, reports_by_language, openai_budget = build_ai_daily_reports_multilingual(
            out_dir,
            generated_at=generated_at,
            languages=languages,
            existing_report_root=report_dir,
            skip_existing=True,
            use_openai=use_openai,
            openai_budget=openai_budget,
            openai_locales=openai_locales,
        )
        total_reports = 0
        def should_write_report(path: Path, report: dict) -> bool:
            if not path.exists():
                return True
            return (report.get("generator") or {}).get("provider") == "openai"

        for language in ("ko", "en", "ja"):
            language_dir = report_dir / language
            index = indexes[language]
            reports = reports_by_language[language]
            write_json(language_dir / "index.json", index)
            for report in reports:
                report_path = language_dir / f"{report['date']}.json"
                if should_write_report(report_path, report):
                    write_json(report_path, report)
            if language == "ko":
                write_json(report_dir / "index.json", index)
                for report in reports:
                    report_path = report_dir / f"{report['date']}.json"
                    if should_write_report(report_path, report):
                        write_json(report_path, report)
                latest = index.get("latest") or {}
            total_reports += len(reports)
        print(
            "[AI-REPORT] Daily operation reports updated "
            f"({total_reports} localized reports, latest={latest.get('date')}, "
            f"openai_attempts={openai_budget.get('used', 0)})"
        )
    except Exception as e:
        print(f"[WARN] AI daily report failed: {e}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Status-only update (used by intraday workflow)
# ---------------------------------------------------------------------------

def _summary_from_actual_json(out_dir: Path, d: date) -> dict | None:
    """Derive a LatestSummary-compatible dict from actual/{d}.json (CSV not yet available)."""
    path = out_dir / "actual" / f"{d.isoformat()}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        # Use actualMw where available, fall back to tepcoForecastMw for missing hours
        series = []
        for pt in data.get("series", []):
            mw = pt.get("actualMw") if pt.get("actualMw") is not None else pt.get("tepcoForecastMw")
            if mw is not None:
                series.append({**pt, "_mw": mw})
        if not series:
            return None
        peak = max(series, key=lambda pt: pt["_mw"])
        usage_pcts = [pt["usagePct"] for pt in series if pt.get("usagePct") is not None]
        supply_mws = [pt["supplyMw"] for pt in series if pt.get("supplyMw") is not None]
        return {
            "date": d.isoformat(),
            "peakActualMw": round(float(peak["_mw"]), 1),
            "peakActualAt": peak["ts"],
            "peakUsagePct": round(max(usage_pcts), 1) if usage_pcts else None,
            "peakSupplyMw": round(max(supply_mws), 1) if supply_mws else None,
        }
    except Exception as e:
        print(f"[WARN] _summary_from_actual_json({d}): {e}", file=sys.stderr)
        return None


def _apply_actual_json_latest_fallback(
    out_dir: Path,
    today: date,
    ok_set: set[date],
    summaries: dict,
) -> tuple[set[date], dict]:
    """Use yesterday's actual JSON in status when the monthly CSV is not ready yet."""
    yesterday = today - timedelta(days=1)
    if yesterday in ok_set:
        return ok_set, summaries

    json_summary = _summary_from_actual_json(out_dir, yesterday)
    if not json_summary:
        return ok_set, summaries

    updated_ok = set(ok_set)
    updated_ok.add(yesterday)
    updated_summaries = {**summaries, yesterday.isoformat(): json_summary}
    print(f"[STATUS] Using actual/{yesterday.isoformat()}.json for latest (CSV pending)")
    return updated_ok, updated_summaries


def _finalize_previous_actual_json_fallbacks(
    out_dir: Path,
    today: date,
    lookback_days: int = 2,
) -> int:
    """Mark previous-day missing actuals with TEPCO forecast fallback.

    The live TEPCO intraday CSV can stop with the last one or two buckets still
    blank, and GitHub scheduled runs may be delayed past midnight. Once the date
    has rolled over, use the already captured TEPCO forecast values as temporary
    lag inputs until the official monthly CSV replaces them with observations.
    """
    actual_dir = out_dir / "actual"
    if not actual_dir.exists():
        return 0

    total_updated = 0
    for offset in range(1, max(1, lookback_days) + 1):
        d = today - timedelta(days=offset)
        path = actual_dir / f"{d.isoformat()}.json"
        if not path.exists():
            continue

        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"[WARN] Failed to read actual/{d.isoformat()}.json for fallback finalization: {e}", file=sys.stderr)
            continue

        updated = 0
        for pt in data.get("series", []):
            if pt.get("actualMw") is not None:
                continue
            tepco_forecast_mw = pt.get("tepcoForecastMw")
            if tepco_forecast_mw is None:
                continue
            try:
                fallback_mw = float(tepco_forecast_mw)
            except (TypeError, ValueError):
                continue
            if fallback_mw <= 0:
                continue
            pt["actualMw"] = round(fallback_mw, 1)
            pt["actualSource"] = _TEPCO_FORECAST_FALLBACK_SOURCE
            updated += 1

        if updated:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            total_updated += updated
            print(
                f"[STATUS] Finalized {updated} missing actual hours for {d.isoformat()} "
                "with TEPCO forecast fallback"
            )

    return total_updated


def _run_status_only(
    out_dir: Path,
    config: dict,
    preserve_observed_forecast_hours: bool = True,
    internal_diagnostics_out: Path | None = None,
) -> None:
    from python.etl.fetch_weather import enrich_cache_with_weather
    from python.etl.fetch_today import fetch_csv, parse_hourly, write_actual_json

    # Fetch today's intraday actuals from TEPCO before building forecasts/alerts
    received = None
    try:
        text = fetch_csv()
        fetched_at = datetime.now(tz=JST)
        date_iso, series = parse_hourly(text)
        if date_iso and series:
            write_actual_json(date_iso, series, out_dir)
            received = fetched_at
    except SystemExit as exc:
        if exc.code != 1:
            raise
        print("[WARN] No fresh TEPCO receipt; keeping prior actuals, not a new observation.", file=sys.stderr)
    except Exception as e:
        print(f"[WARN] Intraday fetch failed: {e}", file=sys.stderr)

    state = load_state(out_dir)
    ok_set   = {date.fromisoformat(d) for d in state.get("okDates",   [])}
    fail_set = {date.fromisoformat(d) for d in state.get("failedDates", [])}
    summaries: dict[str, dict] = state.get("summaries", {})
    hourly_cache = load_hourly_cache(out_dir)

    cfg_fc      = config.get("forecast", {})
    n_weeks     = cfg_fc.get("n_weeks", 12)
    min_samples = cfg_fc.get("min_samples_per_slot", 4)

    today    = datetime.now(tz=JST).date()
    tomorrow = today + timedelta(days=1)

    if received is None:
        last_hour = max(_load_observed_actual_hours(out_dir, today), default=None)
        last = "unknown" if last_hour is None else f"{today}T{last_hour:02d}:00+09:00"
        print(f"[STATUS] TEPCO degraded; last_observed_hour_start={last}", file=sys.stderr)

    _finalize_previous_actual_json_fallbacks(out_dir, today)

    # If yesterday's CSV hasn't been processed yet, derive latest from actual/{yesterday}.json
    ok_set, summaries = _apply_actual_json_latest_fallback(out_dir, today, ok_set, summaries)

    # Keep observed demand separate from provisional lag fallbacks. The today
    # pipeline may use finalized prior-day fallbacks, while tomorrow receives a
    # separate cache that can use today's TEPCO forecasts as provisional lag input.
    # Keep the raw forecast-weather cache for display/persistence; use the bias-corrected
    # copy only as model input so operational UI temperatures remain source temperatures.
    hourly_cache = enrich_cache_with_weather(hourly_cache)
    observed_cache = _inject_today_actuals(
        out_dir,
        today,
        hourly_cache,
        fallback_through=today - timedelta(days=1),
    )
    forecast_weather_cache = _extend_cache_with_forecast_weather(observed_cache, days=3)
    weather_received = forecast_weather_cache.attrs.pop("weatherResponseAt", None)
    amedas_sun1h = forecast_weather_cache.attrs.pop("amedasSun1h", None)
    extended_cache = _apply_weather_forecast_bias_correction(forecast_weather_cache, config)

    forecaster = _try_load_lgbm(out_dir)
    adjuster   = _make_adjuster(config)
    guard      = _make_guard(config)
    midday_guard = _make_midday_guard(config)
    localized_shape_guard = _make_localized_shape_spike_guard(config)
    same_regime_calibrator = _make_same_regime_calibrator(config, out_dir)

    extended_with_actuals = extended_cache
    tracking_times = (ts_now(), weather_received)
    tomorrow_with_lag_fallbacks = _inject_today_actuals(
        out_dir,
        today,
        extended_cache,
        fallback_through=today,
    )
    # Persist observed demand only. Today's provisional TEPCO lag values remain
    # ephemeral and cannot leak into same-day slope or residual context.
    save_hourly_cache(out_dir, forecast_weather_cache)
    if forecaster is None and not config.get("model_promotion", {}).get(
        "enabled",
        True,
    ):
        forecaster = _try_train_lgbm(extended_with_actuals, out_dir, config)

    # Today's forecast: uses injected cache so lag_24h (yesterday) is populated
    today_build = _build_forecast_pipeline(
        forecaster, extended_with_actuals, today, n_weeks, min_samples,
        config, adjuster, guard, midday_guard, localized_shape_guard,
        same_regime_calibrator,
    )
    # Tomorrow's forecast: same injected cache gives lag_24h (today) when available
    tomorrow_build = _build_forecast_pipeline(
        forecaster, tomorrow_with_lag_fallbacks, tomorrow, n_weeks, min_samples,
        config, adjuster, guard, midday_guard, localized_shape_guard,
        same_regime_calibrator,
    )
    today_build, today_fc, today_model, today_payload, snapshot_generated_at = _serve_today(
        out_dir, today, today_build, extended_with_actuals, config, n_weeks, min_samples,
        preserve_observed_forecast_hours, tracking_times=tracking_times)
    tomorrow_build = _select_tomorrow_point(tomorrow_build, config, out_dir, tomorrow, snapshot_generated_at)
    tomorrow_fc, tomorrow_model = tomorrow_build.forecasts, tomorrow_build.model_name
    snapshot_run_type = (
        "intraday_refresh"
        if not preserve_observed_forecast_hours
        else "intraday"
    )
    subhour = None
    if received is not None and date_iso == today.isoformat() and snapshot_run_type == "intraday":
        try:
            from python.etl.fetch_today import subhour_observation
            subhour = subhour_observation(text, received, datetime.fromisoformat(snapshot_generated_at))
        except Exception as exc:
            print(f"[WARN] Optional five-minute observation skipped: {type(exc).__name__}", file=sys.stderr)
    write_json(out_dir / "forecast" / f"{today.isoformat()}.json", today_payload)
    write_json(out_dir / "forecast" / f"{tomorrow.isoformat()}.json",
               build_forecast_json(tomorrow, tomorrow_fc, config, tomorrow_model, out_dir=out_dir,
                                   generated_at=snapshot_generated_at, d1_policy=tomorrow_build.metadata.get("d1PointPolicy")))
    _write_forecast_snapshot(
        out_dir,
        today,
        today_fc,
        config,
        today_model,
        snapshot_generated_at,
        snapshot_run_type,
        preserve_observed_forecast_hours,
        today_build.stages,
        today_build.metadata,
        subhour=subhour,
        actual_received_at=received if received and date_iso == today.isoformat() else None,
        tracking_times=tracking_times,
        amedas_sun1h=amedas_sun1h,
        h1_weather=extended_with_actuals,
        published=today_payload,
    )
    _write_forecast_snapshot(
        out_dir,
        tomorrow,
        tomorrow_fc,
        config,
        tomorrow_model,
        snapshot_generated_at,
        snapshot_run_type,
        preserve_observed_forecast_hours,
        tomorrow_build.stages,
        tomorrow_build.metadata,
        h1_weather=tomorrow_with_lag_fallbacks, tracking_times=tracking_times, audit_forecaster=forecaster,
    )

    # Rebuild recent actual alerts with the current config. This keeps yesterday's
    # alert file in sync after threshold/config changes even when the daily CSV
    # has already been processed.
    yesterday = today - timedelta(days=1)
    _build_alerts_for_date(out_dir, yesterday, config, extended_with_actuals)
    alerts_summary = _build_alerts_for_date(out_dir, today, config, extended_with_actuals)

    # The day badge is a reserve-risk signal, not a generic model-error alert.
    today_severity = _reserve_risk_severity_from_alerts_payload(alerts_summary)

    write_json(out_dir / "status.json", build_status_json(
        ok_set, fail_set, summaries, ok_set | fail_set,
        today, today_fc, tomorrow, tomorrow_fc, hourly_cache, config,
        today_severity=today_severity,
        extended_cache=extended_with_actuals,
        display_cache=forecast_weather_cache,
    ))
    _write_forecast_accuracy_report(out_dir)
    _write_forecast_vintage_accuracy_report(out_dir, config)
    _write_daily_operation_reports(out_dir)
    if internal_diagnostics_out is not None:
        _write_internal_daily_diagnostics(out_dir, extended_with_actuals, config, internal_diagnostics_out)
    print(f"[STATUS] Updated: model={today_model} tomorrow={'enabled' if tomorrow_fc else 'disabled'}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description="Tokyo Grid EMS ETL batch runner")
    ap.add_argument("--input", default="data/raw")
    ap.add_argument("--out", default="web/public")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--full-backfill", action="store_true",
                    help="Ignore existing state; reprocess all dates")
    ap.add_argument("--status-only", action="store_true",
                    help="Skip CSV processing; only update status.json with today/tomorrow forecasts")
    ap.add_argument("--refresh-today-forecast", action="store_true",
                    help="Deprecated no-op; observed forecast hours are always preserved")
    ap.add_argument("--internal-diagnostics-out", default=None,
                    help="Write internal lag/weather diagnostics JSON. Defaults under web/public/reports/internal/")
    args = ap.parse_args()

    input_dir = Path(args.input)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    config = load_config(Path(args.config))
    internal_diagnostics_out = (
        Path(args.internal_diagnostics_out)
        if args.internal_diagnostics_out
        else out_dir / "reports" / "internal" / "daily-diagnostics"
    )

    if args.status_only:
        _run_status_only(
            out_dir,
            config,
            preserve_observed_forecast_hours=True,
            internal_diagnostics_out=internal_diagnostics_out,
        )
        return

    if not input_dir.exists():
        print(f"[ERROR] Input dir not found: {input_dir}", file=sys.stderr)
        sys.exit(1)

    csv_map = discover_csv_files(input_dir)
    if not csv_map:
        print("[WARN] No CSV files found.", file=sys.stderr)
        sys.exit(0)

    print(f"[ETL] Found {len(csv_map)} CSVs  ({min(csv_map)} → {max(csv_map)})")

    # Load state
    state = {} if args.full_backfill else load_state(out_dir)
    ok_set = {date.fromisoformat(d) for d in state.get("okDates", [])}
    fail_set = {date.fromisoformat(d) for d in state.get("failedDates", [])}
    summaries: dict[str, dict] = state.get("summaries", {})

    # Load hourly cache — rebuild from scratch on full backfill or if cache missing
    cache_path = out_dir / _CACHE_PATH_NAME
    if args.full_backfill or not cache_path.exists():
        hourly_cache = pd.DataFrame(columns=_CACHE_COLS)
        ok_set.clear()
        fail_set.clear()
        summaries.clear()
    else:
        hourly_cache = load_hourly_cache(out_dir)

    cfg_fc = config.get("forecast", {})
    n_weeks = cfg_fc.get("n_weeks", 12)
    min_samples = cfg_fc.get("min_samples_per_slot", 4)

    new_ok = new_fail = 0
    new_ok_dates: list[date] = []
    reforecast_dates: list[date] = []

    for d, csv_path in csv_map.items():
        if d in ok_set or d in fail_set:
            continue

        print(f"[ETL] {d}  ←  {csv_path.name}")
        try:
            parsed = parse_tepc_daily_csv(csv_path)
            if run_quality_gate(parsed) == QualityStatus.FAILED:
                raise ValueError("quality gate: FAILED")

            hourly = parsed.hourly

            existing_fc_list, existing_model_name = _load_existing_forecast(out_dir, d)
            should_write_forecast = not existing_fc_list
            if existing_fc_list:
                fc_list = existing_fc_list
                print(
                    f"[ETL] Preserving existing forecast/{d.isoformat()}.json "
                    f"({existing_model_name or 'unknown model'})"
                )
            else:
                # Forecast uses only history BEFORE this date (filtered inside compute_forecast)
                fc_list = compute_forecast(hourly_cache, d, n_weeks, min_samples)
                reforecast_dates.append(d)

            # Anomaly detection on today's actuals vs forecast
            events = detect_anomalies(hourly, fc_list, config.get("anomaly", {}))

            write_json(out_dir / "alerts" / f"{d.isoformat()}.json",
                       build_alerts_json(d, events))
            if should_write_forecast:
                write_json(out_dir / "forecast" / f"{d.isoformat()}.json",
                           build_forecast_json(d, fc_list, config, out_dir=out_dir))
            write_json(out_dir / "actual" / f"{d.isoformat()}.json",
                       build_actual_json(d, hourly))

            # Append to cache (compute_forecast filters ts < target_date internally,
            # so order doesn't matter, but we append after for clarity)
            new_rows = _extract_cache_rows(hourly)
            if hourly_cache.empty:
                hourly_cache = new_rows.copy()
            else:
                hourly_cache = pd.concat([hourly_cache, new_rows], ignore_index=True)

            summaries[d.isoformat()] = extract_day_summary(d, parsed)
            ok_set.add(d)
            new_ok_dates.append(d)
            new_ok += 1

        except Exception as e:
            print(f"[WARN]  {d}: {e}", file=sys.stderr)
            fail_set.add(d)
            new_fail += 1

    # Enrich with weather, then persist state and cache
    from python.etl.fetch_weather import enrich_cache_with_weather
    hourly_cache = enrich_cache_with_weather(hourly_cache)
    save_state(out_dir, {
        "okDates": [d.isoformat() for d in sorted(ok_set)],
        "failedDates": [d.isoformat() for d in sorted(fail_set)],
        "summaries": summaries,
    })
    save_hourly_cache(out_dir, hourly_cache)

    # Reload the persisted cache so model training and validation use the same
    # deduplicated timestamp set that later runs consume.
    hourly_cache = load_hourly_cache(out_dir)

    # Build production-equivalent inference caches before promotion. Drift must
    # be measured on the same weather and provisional lag inputs used to serve
    # today's and tomorrow's forecasts.
    today = datetime.now(tz=JST).date()
    tomorrow = today + timedelta(days=1)
    _finalize_previous_actual_json_fallbacks(out_dir, today)
    observed_cache = _inject_today_actuals(
        out_dir,
        today,
        hourly_cache,
        fallback_through=today - timedelta(days=1),
    )
    forecast_weather_cache = _extend_cache_with_forecast_weather(
        observed_cache,
        days=3,
    )
    amedas_sun1h = forecast_weather_cache.attrs.pop("amedasSun1h", None)
    extended_cache = _apply_weather_forecast_bias_correction(
        forecast_weather_cache,
        config,
    )
    tomorrow_with_lag_fallbacks = _inject_today_actuals(
        out_dir,
        today,
        extended_cache,
        fallback_through=today,
    )

    # Train a weekly challenger and promote it only after temporal validation.
    forecaster = _load_or_promote_lgbm(
        hourly_cache,
        out_dir,
        config,
        today,
        drift_cache_by_date={
            today: extended_cache,
            tomorrow: tomorrow_with_lag_fallbacks,
        },
    )
    adjuster   = _make_adjuster(config)
    guard      = _make_guard(config)
    midday_guard = _make_midday_guard(config)
    localized_shape_guard = _make_localized_shape_spike_guard(config)
    same_regime_calibrator = _make_same_regime_calibrator(config, out_dir)

    # Re-generate backfilled forecasts using LightGBM only when no operational
    # forecast JSON already existed for that date.
    if forecaster is not None and reforecast_dates:
        for d in reforecast_dates:
            try:
                historical_forecaster = _try_train_lgbm_as_of(hourly_cache, d, config)
                historical_cache = hourly_cache[hourly_cache["ts"] < pd.Timestamp(d, tz=JST)].copy()
                fc_list, model_name = _build_forecast_with_fallback(
                    historical_forecaster, historical_cache, d, n_weeks, min_samples,
                    config, adjuster, guard, midday_guard, localized_shape_guard
                )
                write_json(out_dir / "forecast" / f"{d.isoformat()}.json",
                           build_forecast_json(d, fc_list, config, model_name, out_dir=out_dir))
                _build_today_alerts(out_dir, d, config)
                print(f"[LGBM] Re-forecast {d} -> {model_name}")
            except Exception as e:
                print(f"[WARN] LightGBM re-forecast {d}: {e}", file=sys.stderr)

    # Extend cache with forecast weather for today/tomorrow inference. Persist the
    # unadjusted forecast-weather cache after actual JSON injection; the
    # bias-corrected copy is model input only.
    status_ok_set, status_summaries = _apply_actual_json_latest_fallback(
        out_dir, today, ok_set, summaries
    )

    # Today / tomorrow forecasts
    extended_with_actuals = extended_cache
    tracking_times = (ts_now(), forecast_weather_cache.attrs.pop("weatherResponseAt", None))
    save_hourly_cache(out_dir, forecast_weather_cache)
    today_build = _build_forecast_pipeline(
        forecaster, extended_with_actuals, today, n_weeks, min_samples,
        config, adjuster, guard, midday_guard, localized_shape_guard,
        same_regime_calibrator,
    )
    tomorrow_build = _build_forecast_pipeline(
        forecaster, tomorrow_with_lag_fallbacks, tomorrow, n_weeks, min_samples,
        config, adjuster, guard, midday_guard, localized_shape_guard,
        same_regime_calibrator,
    )
    today_build, today_fc, today_model, today_payload, snapshot_generated_at = _serve_today(
        out_dir, today, today_build, extended_with_actuals, config, n_weeks, min_samples, True,
        tracking_times=tracking_times)
    tomorrow_build = _select_tomorrow_point(tomorrow_build, config, out_dir, tomorrow, snapshot_generated_at)
    tomorrow_fc, tomorrow_model = tomorrow_build.forecasts, tomorrow_build.model_name
    snapshot_run_type = "etl"
    write_json(out_dir / "forecast" / f"{today.isoformat()}.json", today_payload)
    write_json(out_dir / "forecast" / f"{tomorrow.isoformat()}.json",
               build_forecast_json(tomorrow, tomorrow_fc, config, tomorrow_model, out_dir=out_dir,
                                   generated_at=snapshot_generated_at, d1_policy=tomorrow_build.metadata.get("d1PointPolicy")))
    _write_forecast_snapshot(
        out_dir,
        today,
        today_fc,
        config,
        today_model,
        snapshot_generated_at,
        snapshot_run_type,
        True,
        today_build.stages,
        today_build.metadata,
        h1_weather=extended_with_actuals,
        published=today_payload,
        tracking_times=tracking_times,
        amedas_sun1h=amedas_sun1h,
    )
    _write_forecast_snapshot(
        out_dir,
        tomorrow,
        tomorrow_fc,
        config,
        tomorrow_model,
        snapshot_generated_at,
        snapshot_run_type,
        True,
        tomorrow_build.stages,
        tomorrow_build.metadata,
        h1_weather=tomorrow_with_lag_fallbacks, tracking_times=tracking_times, audit_forecaster=forecaster,
    )

    # Keep recent alert files aligned with the current anomaly thresholds, even
    # if their daily CSVs were processed by an older config.
    yesterday = today - timedelta(days=1)
    _build_alerts_for_date(out_dir, yesterday, config, extended_with_actuals)
    today_alerts_summary = _build_alerts_for_date(out_dir, today, config, extended_with_actuals)

    # status.json
    write_json(out_dir / "status.json", build_status_json(
        status_ok_set, fail_set, status_summaries, set(csv_map.keys()) | status_ok_set | fail_set,
        today, today_fc, tomorrow, tomorrow_fc, hourly_cache, config,
        today_severity=_reserve_risk_severity_from_alerts_payload(today_alerts_summary),
        extended_cache=extended_with_actuals,
        display_cache=forecast_weather_cache,
    ))
    _write_forecast_accuracy_report(out_dir)
    _write_forecast_vintage_accuracy_report(out_dir, config)
    _write_model_backtest_report(out_dir, hourly_cache, config)
    _write_operational_replay_report(out_dir, config)
    _write_daily_operation_reports(out_dir)
    if internal_diagnostics_out is not None:
        _write_internal_daily_diagnostics(out_dir, hourly_cache, config, internal_diagnostics_out)
    _write_ai_daily_reports(out_dir)

    coverage_to = max(ok_set) if ok_set else None
    print(
        f"[ETL] Done -- new: {new_ok} ok / {new_fail} failed  |  "
        f"total: {len(ok_set)} ok / {len(fail_set)} failed  |  coverage -> {coverage_to}"
    )


if __name__ == "__main__":
    main()
