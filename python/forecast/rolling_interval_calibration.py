"""Leakage-safe rolling calibration for operational forecast intervals."""
from __future__ import annotations

import json
import hashlib
import math
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo


_TEPCO_FORECAST_FALLBACK_SOURCE = "tepco_forecast_fallback"
_TIME_BANDS: tuple[tuple[str, int, int], ...] = (
    ("overnight", 0, 5),
    ("morning", 6, 10),
    ("daytime", 11, 15),
    ("late_afternoon", 16, 18),
    ("evening", 19, 23),
)
_JST = ZoneInfo("Asia/Tokyo")
_LEAD_BANDS = (("0_2h", 0, 2), ("2_4h", 2, 4), ("4_8h", 4, 8),
               ("8_24h", 8, 24), ("24_48h", 24, 48))


def serving_policy_fingerprint(config: dict) -> str:
    """Identify q50 serving semantics independently of interval width settings."""
    payload = {key: config.get(key, {}) for key in (
        "forecast", "weather_features", "weather_forecast_bias_correction",
        "adjustment", "intraday_correction", "serving_calibration",
    )}
    payload["servingSemanticsVersion"] = 3
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode()).hexdigest()


def forecast_lead_band(hours: float) -> str | None:
    return next((name for name, low, high in _LEAD_BANDS if low < hours <= high), None)


def _aware_timestamp(value: Any) -> datetime | None:
    try:
        timestamp = datetime.fromisoformat(str(value))
        return timestamp.astimezone(_JST) if timestamp.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


def build_lead_conformal_profile(
    out_dir: Path, target_date: date, config: dict,
    issued_at: str, artifact_hash: str | None,
) -> dict:
    """Calibrate only with compatible forecasts actually issued before targets.

    Finalized records lack historical publication timestamps. Exclude the
    immediately preceding day as well as the issue day to avoid assuming its
    morning CSV was available in an earlier replay run.
    """
    from . import d0_refit as refit
    cfg = config.get("served_interval_calibration", {})
    interval = config.get("interval_calibration", {})
    issued = _aware_timestamp(issued_at)
    policy = serving_policy_fingerprint(config)
    profile = {
        "schemaVersion": "2.0.0", "availability": "insufficient_history",
        "method": "lead_aware_conformal_target_width",
        "source": "finalized_actual_vs_issued_forecast",
        "issuedAt": issued_at, "artifactSha256": artifact_hash,
        "servingPolicyFingerprint": policy,
        "floorsMwByTimeBand": {},
        "servedTarget": {"availability": "insufficient_history",
            "application": "replace_symmetric_p95_half_width",
            "targetWidthsMwByHour": {}, "detailsByHour": {}},
    }
    if issued is None or not artifact_hash:
        profile["availability"] = "missing_issue_or_artifact"
        return profile
    coverage = float(interval.get("rolling_conformal_floor", {}).get("target_coverage", .95))
    min_samples = max(1, int(cfg.get("minimum_samples_per_lead_band", 24)))
    min_days = max(2, int(cfg.get("minimum_history_days", 4)))
    window = max(min_days, int(cfg.get("window_days", 28)))
    safety = max(1.0, _finite_float(cfg.get("safety_scale")) or 1.05)
    minimum = max(0.0, _finite_float(interval.get("min_p95_half_width_mw")) or 500.0)
    cap = _finite_float(cfg.get("max_p95_half_width_mw"))
    eligible = _finalized_dates(out_dir, min(target_date, issued.date() - timedelta(days=1)))
    eligible = [day for day in eligible if (issued.date() - day).days <= window]
    selected = {}
    excluded = {"artifact": 0, "policy": 0, "timestamp": 0, "incomplete_actual": 0}
    for day in eligible:
        actuals = _actual_by_hour(_read_json(out_dir / "actual" / f"{day}.json"), day)
        if len(actuals) != 24:
            excluded["incomplete_actual"] += 1
            continue
        paths = list((out_dir / "forecast_snapshots" / str(day)).glob("*.json"))
        paths += list((out_dir / "forecast_origins" / str(day)).glob("*.json"))
        for path in sorted(paths):
            snapshot = _read_json(path) or {}
            if not snapshot.get("series"):
                continue
            source = (snapshot.get("model") or {}).get("artifactSha256")
            rows = snapshot["series"]
            if "j10" in snapshot.get("d0Refit", {}):
                from . import d0_long
                try:
                    if artifact_hash == refit.winter.LONG:
                        rows = d0_long.own(snapshot)
                        source = artifact_hash
                    else:
                        snapshot = d0_long.control(snapshot)
                        rows, source = snapshot["series"], refit.winter.ARTIFACT
                except (KeyError, TypeError, ValueError, OverflowError):
                    excluded["artifact"] += 1
                    continue
            elif artifact_hash == refit.winter.LONG or source == refit.winter.LONG:
                excluded["artifact"] += 1
                continue
            refits = (refit.ARTIFACT, refit.winter.ARTIFACT)
            if source in refits and artifact_hash in (*refits, refit.REFERENCE):
                try:
                    control = refit.reference_rows(snapshot)
                except (KeyError, TypeError, ValueError, OverflowError):
                    excluded["artifact"] += 1
                    continue
                if artifact_hash == refit.REFERENCE:
                    rows = control
                elif source == refit.winter.ARTIFACT and artifact_hash == refit.ARTIFACT:
                    rows = snapshot["d0Refit"]["baselineSeries"]
                elif source == artifact_hash == refit.winter.ARTIFACT and "tracking" in snapshot["model"]:
                    rows = snapshot["d0Refit"]["tracking"]["winterSeries"]
            elif source != artifact_hash:
                # Warm start from actual prior v14 issues (including D-1).
                # Once available, B contributes its own D0 errors, never both.
                if not (artifact_hash in refits and source == refit.REFERENCE
                        and policy == refit.POLICY):
                    excluded["artifact"] += 1
                    continue
            value_key = "forecastMw"
            if snapshot.get("servingPolicyFingerprint") != policy:
                from python.forecast.d1_component import interval_role
                value_key = interval_role(snapshot, policy)
            if value_key is None:
                excluded["policy"] += 1
                continue
            captured = _aware_timestamp(snapshot.get("generatedAt"))
            if captured is None or captured >= issued:
                excluded["timestamp"] += 1
                continue
            for row in rows:
                ts = _aware_timestamp(row.get("ts"))
                value = _finite_float(row.get(value_key))
                if ts is None or ts.date() != day or value is None:
                    continue
                lead = forecast_lead_band((ts - captured).total_seconds() / 3600)
                if lead is None:
                    continue
                key = (day, ts.hour, lead)
                if key not in selected or captured > selected[key][0]:
                    selected[key] = (captured, abs(value - actuals[ts.hour]))
    target_non_business = _is_non_business_day(target_date)
    widths = profile["servedTarget"]["targetWidthsMwByHour"]
    details = profile["servedTarget"]["detailsByHour"]
    for hour in range(24):
        ts = datetime.combine(target_date, datetime.min.time(), _JST).replace(hour=hour)
        lead = forecast_lead_band((ts - issued).total_seconds() / 3600)
        band = interval_time_band(hour)
        groups = {}
        for scope in ("same_regime", "all_regime"):
            values = [(day, value[1]) for (day, h, bucket), value in selected.items()
                      if bucket == lead and interval_time_band(h) == band
                      and (scope == "all_regime" or _is_non_business_day(day) == target_non_business)]
            days = {day for day, _ in values}
            q = finite_sample_upper_quantile((error for _, error in values), coverage)
            groups[scope] = {"samples": len(values), "days": len(days),
                             "quantileMw": round(q, 1) if q is not None else None}
        valid = [g["quantileMw"] for g in groups.values()
                 if g["samples"] >= min_samples and g["days"] >= min_days and g["quantileMw"] is not None]
        detail = {"leadBand": lead, "timeBand": band, "groups": groups,
                  "application": "native_fallback"}
        if lead is not None and valid:
            requested = max(minimum, max(valid) * safety)
            # A safety cap cannot be advertised as a conformal target when it
            # clips the required quantile. Keep native width and expose risk.
            if cap is not None and requested > cap:
                detail.update(application="native_fallback_cap_exceeded", requiredHalfWidthMw=round(requested, 1))
            else:
                widths[str(hour)] = round(requested, 1)
                detail["application"] = "lead_target"
        details[str(hour)] = detail
    target_status = "ok" if widths else "insufficient_history"
    profile.update(availability=target_status, targetCoveragePct=coverage * 100,
                   minimumSamples=min_samples, minimumHistoryDays=min_days,
                   historyCutoffExclusive=min(target_date, issued.date() - timedelta(days=1)).isoformat(),
                   excludedSnapshots=excluded, selectedSamples=len(selected))
    profile["servedTarget"]["availability"] = target_status
    return profile


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _finite_float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _is_non_business_day(target: date) -> bool:
    from python.forecast.business_calendar import nonworking
    return nonworking(target)


def interval_time_band(hour: int) -> str | None:
    """Return the operational interval-calibration band for an hour."""
    for name, start_hour, end_hour in _TIME_BANDS:
        if start_hour <= int(hour) <= end_hour:
            return name
    return None


def finite_sample_upper_quantile(
    values: Iterable[float],
    coverage: float,
) -> float | None:
    """Return the finite-sample conformal upper quantile.

    The rank is ceil((n + 1) * coverage), clamped to the available sample.
    This is deliberately more conservative than an interpolated percentile.
    """
    clean_values = sorted(
        value
        for raw_value in values
        if (value := _finite_float(raw_value)) is not None
    )
    if not clean_values or not 0.0 < float(coverage) < 1.0:
        return None
    rank = min(len(clean_values), math.ceil((len(clean_values) + 1) * coverage))
    return clean_values[rank - 1]


def _actual_by_hour(payload: dict | None, target_date: date | None = None) -> dict[int, float]:
    result: dict[int, float] = {}
    for point in (payload or {}).get("series", []):
        if point.get("actualSource") == _TEPCO_FORECAST_FALLBACK_SOURCE:
            continue
        actual = _finite_float(point.get("actualMw"))
        timestamp = point.get("ts")
        if actual is None or not timestamp:
            continue
        if target_date is not None:
            parsed = _aware_timestamp(timestamp)
            if parsed is None or parsed.date() != target_date:
                continue
            hour = parsed.hour
        else:
            try:
                hour = int(str(timestamp)[11:13])
            except (TypeError, ValueError):
                continue
        if 0 <= hour <= 23:
            result[hour] = actual
    return result


def _forecast_by_hour(payload: dict | None) -> dict[int, float]:
    result: dict[int, float] = {}
    for point in (payload or {}).get("series", []):
        forecast = _finite_float(point.get("forecastMw"))
        timestamp = point.get("ts")
        if forecast is None or not timestamp:
            continue
        try:
            hour = int(str(timestamp)[11:13])
        except (TypeError, ValueError):
            continue
        if 0 <= hour <= 23:
            result[hour] = forecast
    return result


def _finalized_dates(out_dir: Path, target_date: date) -> list[date]:
    state = _read_json(out_dir / ".etl_state.json") or {}
    finalized: list[date] = []
    for raw_date in state.get("okDates", []):
        try:
            parsed = date.fromisoformat(str(raw_date))
        except ValueError:
            continue
        if parsed < target_date:
            finalized.append(parsed)
    return sorted(set(finalized))


def build_rolling_conformal_floor_profile(
    out_dir: Path,
    target_date: date,
    config: dict | None,
) -> dict | None:
    """Build a same-regime, time-band p95 minimum-width profile.

    Only dates marked complete by ETL are eligible. The target date is always
    excluded, so intraday actuals cannot leak into its forecast interval.
    """
    interval_config = (config or {}).get("interval_calibration", {})
    floor_config = interval_config.get("rolling_conformal_floor", {})
    if not bool(floor_config.get("enabled", False)):
        return None

    window_days = max(1, int(floor_config.get("window_days", 28)))
    target_coverage = float(floor_config.get("target_coverage", 0.95))
    if not 0.0 < target_coverage < 1.0:
        target_coverage = 0.95
    min_samples = max(1, int(floor_config.get("min_samples_per_band", 24)))
    configured_min = max(
        0.0,
        float(interval_config.get("min_p95_half_width_mw", 500.0)),
    )
    configured_max = _finite_float(interval_config.get("max_p95_half_width_mw"))
    width_scale = _finite_float(interval_config.get("p95_half_width_scale"))
    if width_scale is None or width_scale <= 0.0:
        width_scale = 1.0

    target_is_non_business = _is_non_business_day(target_date)
    eligible_dates: list[date] = []
    rows_by_band: dict[str, list[float]] = {name: [] for name, _, _ in _TIME_BANDS}

    # The window is the latest N finalized calendar days, then the target's
    # business regime is selected inside that window.
    for historical_date in reversed(_finalized_dates(out_dir, target_date)):
        actual_by_hour = _actual_by_hour(
            _read_json(out_dir / "actual" / f"{historical_date.isoformat()}.json")
        )
        forecast_by_hour = _forecast_by_hour(
            _read_json(out_dir / "forecast" / f"{historical_date.isoformat()}.json")
        )
        if len(actual_by_hour) != 24 or len(forecast_by_hour) != 24:
            continue
        eligible_dates.append(historical_date)
        if len(eligible_dates) >= window_days:
            break

    eligible_dates.sort()
    contributing_dates: list[date] = []
    for historical_date in eligible_dates:
        if _is_non_business_day(historical_date) != target_is_non_business:
            continue
        actual_by_hour = _actual_by_hour(
            _read_json(out_dir / "actual" / f"{historical_date.isoformat()}.json")
        )
        forecast_by_hour = _forecast_by_hour(
            _read_json(out_dir / "forecast" / f"{historical_date.isoformat()}.json")
        )
        if len(actual_by_hour) != 24 or len(forecast_by_hour) != 24:
            continue
        contributing_dates.append(historical_date)
        for hour in range(24):
            band = interval_time_band(hour)
            if band is None:
                continue
            rows_by_band[band].append(
                abs(forecast_by_hour[hour] - actual_by_hour[hour])
            )

    floors_by_band: dict[str, float] = {}
    sample_hours_by_band: dict[str, int] = {}
    for band, residuals in rows_by_band.items():
        sample_hours_by_band[band] = len(residuals)
        if len(residuals) < min_samples:
            continue
        floor = finite_sample_upper_quantile(residuals, target_coverage)
        if floor is None:
            continue
        floor = max(configured_min, floor)
        if configured_max is not None:
            floor = min(floor, configured_max)
        floors_by_band[band] = round(float(floor), 1)

    # The model artifact owns native quantile generation. This optional layer
    # is a serving-only calibration policy, so it intentionally lives outside
    # interval_calibration (and therefore outside the artifact fingerprint).
    # It replaces saturated native widths only when both a same-regime profile
    # and a short all-regime drift profile are available.
    served_config = (config or {}).get("served_interval_calibration", {})
    target_enabled = bool(served_config.get("enabled", False)) and str(
        served_config.get("mode", "")
    ) == "rolling_conformal_target_width"
    target_widths_by_band: dict[str, float] = {}
    recent_widths_by_band: dict[str, float] = {}
    recent_sample_hours_by_band: dict[str, int] = {}
    recent_dates: list[date] = []
    target_availability = "disabled"
    target_safety_scale = 1.0
    target_max_half_width = None

    if target_enabled:
        recent_window_days = max(
            1,
            int(served_config.get("recent_all_regime_window_days", 10)),
        )
        recent_min_samples = max(
            1,
            int(served_config.get("recent_min_samples_per_band", min_samples)),
        )
        target_safety_scale = _finite_float(
            served_config.get("safety_scale", 1.05)
        ) or 1.0
        if target_safety_scale <= 0.0:
            target_safety_scale = 1.0
        target_max_half_width = _finite_float(
            served_config.get("max_p95_half_width_mw")
        )
        if target_max_half_width is not None and target_max_half_width <= 0.0:
            target_max_half_width = None
        if target_max_half_width is None and configured_max is not None:
            target_max_half_width = configured_max * width_scale

        recent_dates = eligible_dates[-recent_window_days:]
        recent_rows_by_band: dict[str, list[float]] = {
            name: [] for name, _, _ in _TIME_BANDS
        }
        for historical_date in recent_dates:
            actual_by_hour = _actual_by_hour(
                _read_json(
                    out_dir / "actual" / f"{historical_date.isoformat()}.json"
                )
            )
            forecast_by_hour = _forecast_by_hour(
                _read_json(
                    out_dir / "forecast" / f"{historical_date.isoformat()}.json"
                )
            )
            if len(actual_by_hour) != 24 or len(forecast_by_hour) != 24:
                continue
            for hour in range(24):
                band = interval_time_band(hour)
                if band is None:
                    continue
                recent_rows_by_band[band].append(
                    abs(forecast_by_hour[hour] - actual_by_hour[hour])
                )

        for band, residuals in recent_rows_by_band.items():
            recent_sample_hours_by_band[band] = len(residuals)
            if len(residuals) < recent_min_samples:
                continue
            width = finite_sample_upper_quantile(residuals, target_coverage)
            if width is not None:
                recent_widths_by_band[band] = round(float(width), 1)

        for band, same_regime_width in floors_by_band.items():
            recent_width = recent_widths_by_band.get(band)
            if recent_width is None:
                continue
            target_width = max(same_regime_width, recent_width, configured_min)
            target_width *= target_safety_scale
            if target_max_half_width is not None:
                target_width = min(target_width, target_max_half_width)
            target_widths_by_band[band] = round(float(target_width), 1)
        target_availability = (
            "ok"
            if len(target_widths_by_band) == len(_TIME_BANDS)
            else "insufficient_history"
        )

    availability = "ok" if floors_by_band else "insufficient_history"
    return {
        "schemaVersion": "1.2.0",
        "availability": availability,
        "method": "rolling_conformal_minimum_floor",
        "source": "finalized_actual_vs_served_forecast",
        "targetCoveragePct": round(target_coverage * 100.0, 1),
        "windowDays": window_days,
        "minimumSamplesPerBand": min_samples,
        "targetRegime": "nonBusiness" if target_is_non_business else "business",
        "historyStart": eligible_dates[0].isoformat() if eligible_dates else None,
        "historyEnd": eligible_dates[-1].isoformat() if eligible_dates else None,
        "contributingDates": len(contributing_dates),
        "sampleHoursByTimeBand": sample_hours_by_band,
        "floorsMwByTimeBand": floors_by_band,
        "servedTarget": {
            "availability": target_availability,
            "method": "rolling_conformal_target_width",
            "application": "replace_symmetric_p95_half_width",
            "recentAllRegimeWindowDays": len(recent_dates),
            "recentAllRegimeHistoryStart": (
                recent_dates[0].isoformat() if recent_dates else None
            ),
            "recentAllRegimeHistoryEnd": (
                recent_dates[-1].isoformat() if recent_dates else None
            ),
            "recentSampleHoursByTimeBand": recent_sample_hours_by_band,
            "recentWidthsMwByTimeBand": recent_widths_by_band,
            "safetyScale": round(target_safety_scale, 4),
            "maxP95HalfWidthMw": (
                round(target_max_half_width, 1)
                if target_max_half_width is not None
                else None
            ),
            "targetWidthsMwByTimeBand": target_widths_by_band,
        },
        "preScaleMaxP95HalfWidthMw": (
            round(configured_max, 1) if configured_max is not None else None
        ),
        "p95HalfWidthScale": round(width_scale, 4),
        "maxP95HalfWidthMw": (
            round(configured_max * width_scale, 1)
            if configured_max is not None
            else None
        ),
    }
