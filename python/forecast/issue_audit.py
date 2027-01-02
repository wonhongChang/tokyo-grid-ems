"""Sealed, append-only counterfactuals. Never write the serving forecast or trigger I/O upstream."""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import business_calendar as bc, d0_refit as refit, d0_tracking as tw
from .baseline import forecast_to_dict
from .d1_component import shift
from .hourly_next import JST, moment, digest, observed

ROOT = Path("ops/forecast-audit")
START = date(2026, 12, 28)
END = date(2027, 1, 8)
NY = "ec2b36d77b98075074c4880516c37cb3b31db507086f0ca39920f14d073aa22b"


def translated(rows, values):
    return [forecast_to_dict(shift(tw.point(row), value - row["forecastMw"]))
            for row, value in zip(rows, values, strict=True)]


def temperatures(cache, day):
    times = pd.date_range(pd.Timestamp(day, tz=JST) - timedelta(hours=23), periods=47, freq="h")
    frame = cache[cache.ts.between(times[0], times[-1])].set_index("ts").reindex(times)
    values = frame.temp_c.to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("temperature_gap")
    return values.tolist()


def activity(day, temps):
    raw = Path(__file__).with_name("ny-activity-2026.json").read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != NY:
        raise ValueError("activity_artifact")
    weights = json.loads(raw)["days"][str(day)]
    points = []
    for h, (base, t, m, cold, warm) in enumerate(weights):
        x, y = temps[h + 23] - 8, sum(temps[h:h+24])/24 - 8
        points.append(base + t*x + m*y + cold*max(-x, 0) + warm*max(x-5, 0))
    return points


def previous(out, day, version, t):
    """Use the last frozen control, never its W-adjusted points or a D-1 issue."""
    from .tracking_shadow import read
    for path in sorted((out / ROOT / str(day)).glob("*.json"), reverse=True):
        record = read(path)["record"]
        if (moment(record["sealedAt"]) > t or moment(record["generatedAt"]).date() != day
                or record["targetDate"] != str(day)):
            continue
        if record.get("controlVersion") == version:
            rows = record["preW"]
            refit._validate(rows, day)
            return rows
    return None


def compare(rb, out, day, t, cfg, cache, model, calendar, ob, base, record, *, stress=False):
    """Native pipeline, holding issue inputs and serving interval widths fixed."""
    d0 = day == t.date()
    fc = cfg["forecast"]
    build = rb._build_forecast_pipeline(
        model, cache, day, fc.get("n_weeks", 12), fc.get("min_samples_per_slot", 4), cfg,
        rb._make_adjuster(cfg), rb._make_guard(cfg), rb._make_midday_guard(cfg),
        rb._make_localized_shape_spike_guard(cfg), rb._make_same_regime_calibrator(cfg, out),
        issued_at=t.isoformat())
    if "raw_lgbm" not in build.stages:
        raise ValueError("no_native")
    points = build.forecasts
    if d0:
        from .feature_builder import build_inference_features
        from .intraday_correction import IntradayResidualCorrector
        version = digest([calendar.version, tw.POLICY])
        yesterday = day - timedelta(days=1)
        before = previous(out, yesterday, version, t)
        carry = list(map(tw.point, before)) if before else rb._load_existing_forecast(
            out, yesterday, winter=True)[0]
        points = IntradayResidualCorrector(cfg).apply(
            points, rb._load_actual_series(out, day),
            previous_actual_series=rb._load_actual_series(out, yesterday),
            previous_forecasts=carry,
            inference_features=build_inference_features(cache, day, cfg, include_context=True),
        ).forecasts
        last = previous(out, day, version, t)
        rows = [last[i] if last and i in ob else forecast_to_dict(p) for i, p in enumerate(points)]
        if not stress:
            record.update(controlVersion=version, preW=rows, prior="own" if before else "T_cold_start")
        status = record["tracking"]
        if status.startswith("fallback"):
            raise ValueError("no_W_control")
        future = {} if status == "off" else tw.estimate(t, rows, ob, cache)[0]
        values = [future.get(i, r["forecastMw"]) for i, r in enumerate(rows)]
    else:
        values = [p.forecast_mw for p in points]
    return translated(base, values)


def record(rb, out, native, snap, cfg, weather, times, forecaster=None, *, snapshot_path,
           amedas_sun1h=None, clock=lambda:datetime.now(JST)):
    day = date.fromisoformat(snap["targetDate"])
    t = moment(snap["generatedAt"])
    d0 = day == t.date()
    event = START <= day <= END
    if (snap["runType"] not in ("intraday", "etl") or (not d0 and day != t.date()+timedelta(days=1))
            or not (event or (d0 and refit.winter.enabled(day) and os.getenv("TGEMS_J10_MODE") in ("live","shadow")))):
        return
    from .tracking_shadow import read
    path = out / ROOT / str(day) / t.strftime("%Y%m%d-%H%M%S-%f.json")
    if path.exists():
        if read(path)["record"]["snapshot"] != digest(snap):
            raise ValueError("collision")
        return path
    cutoff, wx = times
    cal = bc.current()
    rows = native["series"]
    identity = native["model"]["artifactSha256"]
    refit._validate(rows, day)
    tracking = native["model"].get("tracking", "off")
    versions = {"official": identity + ":" + (tw.W if tracking != "off" else "off")}
    curves = {"official": rows}
    errors = {}
    r = dict(schemaVersion=1, targetDate=str(day), generatedAt=t.isoformat(), inputCutoff=cutoff,
             weatherResponseAt=wx, calendar=cal.receipt(day), snapshot=digest(snap), versions=versions,
             curves=curves, errors=errors, tracking=tracking, policy=native["servingPolicyFingerprint"])
    raw = snapshot_path.read_bytes().replace(b"\r\n", b"\n")
    r["snapshotBlob"] = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw,
                                     usedforsecurity=False).hexdigest()

    def add(key, series, version):
        refit._validate(series, day)
        curves[key], versions[key] = series, version
    try:
        if moment(cutoff)>t or (wx and moment(wx)>moment(cutoff)) or rows != snap["series"]:
            raise ValueError("inputs")
        if d0 and wx and amedas_sun1h:
            # Only evidence from this issue's weather fetch, never a later revision.
            try:
                limit = moment(wx)
                samples = {}
                for sample in amedas_sun1h["observations"]:
                    end = moment(sample["endAt"])
                    value = sample["value"]
                    if (end.date() == day and not (end.minute or end.second or end.microsecond)
                            and end <= moment(sample["receivedAt"]) <= limit
                            and type(value) in (float, int) and 0 <= value <= 1
                            and type(sample["quality"]) is int and sample["quality"] == 0):
                        samples.setdefault(end, dict(endAt=end.isoformat(), value=value, quality=0,
                                                     receivedAt=sample["receivedAt"]))
                writer = os.getenv("TOKYO_GRID_EMS_D1_WRITER")
                if writer not in {"github-intraday", "github-manual-etl", "windows-etl"}:
                    writer = "unknown"
                if amedas_sun1h.get("station") == "44132" and amedas_sun1h.get("unit") == "h":
                    r["amedasSun1h"] = dict(station="44132", unit="h", writer=writer,
                        rejectedHours=sorted({h for h in amedas_sun1h.get("rejectedHours", [])
                                              if type(h) is int and 0 <= h <= limit.hour}),
                        observations=list(samples.values()))
            except (KeyError, TypeError, ValueError) as exc:
                print(f"[Forecast audit] Optional sun1h skipped: {type(exc).__name__}")
        actual = rb._load_actual_series(out, t.date())
        ob = observed(actual, moment(cutoff))
        r["observations"] = {str(h):v for h,v in ob.items()}
        if snap.get("subhourObservation"):
            r["pulseSha256"] = digest(snap["subhourObservation"])
        r["tempCFromPrevious01"] = temperatures(weather, day)
        r["weatherHourlySources"] = [v if re.fullmatch(r"[A-Z0-9_+.-]{1,80}", str(v)) else "unknown"
                                     for v in weather[weather.ts.dt.date == day].sort_values("ts").weather_source]
        if d0:
            if "d0Refit" in native:
                refit.verified_pair(native, snap)
            pair = native.get("d0Refit", {}).get("j10")
            if pair:
                add("J10W", pair["longSeries"], pair["policy"])
                add("TW", pair["twSeries"], tw.POLICY)
                r.update(longStatus=pair["status"], longServed=pair["served"], longInterval=pair["interval"])
            elif identity == refit.winter.ARTIFACT and tracking != "off":
                add("TW", rows, tw.POLICY)
            if not pair:
                errors["J10W"] = native.get("longFallback", "not_available")
        if event:
            if identity != (refit.winter.ARTIFACT if d0 else refit.REFERENCE) or "d1PointPolicy" in native:
                raise ValueError("event_anchor")
            # Calendar comparisons must keep the unaltered automatic T+W control.
            if d0 and "newYear" in native.get("d0Refit", {}):
                from . import d0_newyear
                rows = curves["TW"]
                add("auto", rows, versions["official"])
                r["newYear"] = native["d0Refit"]["newYear"]
                versions["official"] += ":" + r["newYear"]["policy"]
                d0_newyear.verify_record(r)
            else:
                add("auto", rows, versions["official"])
            r["bandBasis"] = "hold_published_widths_for_calendar_and_activity"
            try:
                values = activity(day, r["tempCFromPrevious01"])
                add("NYA", translated(rows, values), NY)
                add("NYB", translated(rows, [(p+v["forecastMw"])/2 for p,v in zip(values,rows,strict=True)]),
                    digest([NY,versions["auto"]]))
            except Exception as exc:
                errors["activity"] = type(exc).__name__
            if cal.fallback:
                raise ValueError("invalid_calendar")
            model = refit.winter.load(cfg) if d0 else forecaster
            for key in (["exception","fullClosure"] if day == date(2027,1,4) else ["exception"]):
                try:
                    stress = key == "fullClosure"
                    alt = bc.Calendar({**cal.entries,day:{"day_type":"shutdown"}},cal.version) if stress else cal
                    with bc.scenario(alt):
                        result = compare(rb, out, day, t, cfg, weather, model, cal, ob, rows, r, stress=stress)
                    add(key, result, digest([versions["auto"],cal.version,key]))
                except Exception as exc:
                    errors[key] = type(exc).__name__
    except Exception as exc:
        errors["input"] = type(exc).__name__
    end = clock()
    if end < t:
        raise ValueError("clock_regression")
    r["sealedAt"] = end.isoformat()
    packed = json.dumps(dict(record=r,sha256=digest(r)), allow_nan=False, separators=(",", ":")).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(packed)
    print(f"[Forecast audit] {day} arms={list(curves)} errors={errors}")
    return path
