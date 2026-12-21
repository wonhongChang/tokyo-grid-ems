"""D0-only W overlay. The T, B and original controls never consume W residuals."""
from __future__ import annotations

import gzip
import hashlib
import json
from copy import deepcopy
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from . import d0_refit as refit
from .baseline import HourlyForecast, forecast_to_dict, peak_of_forecasts
from .d1_component import shift
from .hourly_next import BANDS, digest, moment, observed

VERSION = "T+W/1"
W = "bf45366199d98c3832ef29f604ceff7d1dc8af39efdacf4f4c739d4dc2876b96"
POLICY = digest([VERSION, refit.winter.ARTIFACT, refit.POLICY, W, "future-only:T-carry:T-width"])


def package(name, expected):
    raw = Path(__file__).with_name(name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("tracking_artifact")
    return json.loads(gzip.decompress(raw))


@lru_cache(maxsize=1)
def load():
    from . import demand_departure as dp
    import lightgbm as lgb

    data = package("departure-w.json.gz", W)
    heads = {int(k): lgb.Booster(model_str=v) for k, v in data["heads"].items()}
    if set(heads) != set(dp.HORIZONS) or any(tuple(b.feature_name()) != dp.COLUMNS for b in heads.values()):
        raise ValueError("tracking_features")
    return dp.Model(date.fromisoformat(data["cutoff"]), heads)


def point(row):
    return HourlyForecast(row["ts"], row["forecastMw"], *(row[b] for b in BANDS))


def inputs(actual, diag, t):
    if not (actual["date"] == diag["date"] == str(t.date()) and actual["availability"] == "ok"
            and 0 <= (t - moment(diag["generatedAt"])).total_seconds() <= 180):
        raise ValueError("input_clock")
    ob = observed(actual["series"], t)
    if ob != observed(diag["hourlyDiagnostics"], t):
        raise ValueError("input_mismatch")
    return ob


def estimate(t, rows, ob, cache):
    from . import demand_departure as dp
    import pandas as pd

    future = {i: r["forecastMw"] for i, r in enumerate(rows) if i > t.hour}
    if not future:
        return future, "end_of_day"
    m = max(ob, default=-1) + 1
    if m < 3 or not set(range(m-3, m)).issubset(ob):
        return future, "missing_completed_hours"
    if t.hour >= m + 6:
        return future, "stale"
    start = pd.Timestamp(t).normalize()
    hist = dp.daily_load(cache.loc[cache.ts.between(start - timedelta(days=63), start, inclusive="left")])
    predicted = dp.predict(load(), t, ob, hist, future)
    if any(not 1000 <= x <= 100000 for x in predicted.values()):
        raise ValueError("tracking_output")
    return predicted, "applied" if predicted != future else "no_change_or_history_gap"


def overlay(payload, predictions, diagnostic):
    """Apply a translation after T calibration; keep widths and original stage values."""
    rows = payload["series"]
    for h, value in predictions.items():
        delta = round(value - rows[h]["forecastMw"], 1)
        if delta:
            rows[h] = forecast_to_dict(shift(point(rows[h]), delta))
    refit._validate(rows, date.fromisoformat(payload["date"]))
    payload["peak"] = peak_of_forecasts(list(map(point, rows)))
    previous = None
    for h, item in enumerate(diagnostic["hourlyDiagnostics"]):
        item["winterPostMw"] = item["postCalibrationForecastMw"]
        if h in predictions:
            item["postCalibrationForecastMw"] = predictions[h]
        value = item["postCalibrationForecastMw"]
        if value is not None and previous is not None:
            item["postCalibrationForecastDeltaMw"] = round(value - previous, 1)
        previous = value


def verify(doc, proof):
    info = doc["d0Refit"]["tracking"]
    control = info["winterSeries"]
    day = date.fromisoformat(doc.get("targetDate") or doc["date"])
    refit._validate(control, day)
    if (info["version"] != VERSION or info["policy"] != POLICY or info["artifact"] != W
            or doc["model"]["tracking"] != info["status"]
            or digest([proof, info]) != doc["d0Refit"]["trackingSha256"]):
        raise ValueError("tracking_proof")
    return control


def winter_rows(doc):
    if "tracking" in doc.get("d0Refit", {}) or "tracking" in doc.get("model", {}):
        refit.reference_rows(doc)
        return doc["d0Refit"]["tracking"]["winterSeries"]
    return doc["series"]


def serve(out, result, diagnostic, cache, *, enabled):
    """Transactional: no mutation of the verified T result, including on failure."""
    _, name, native = result
    day = native["date"]
    t = moment(native["d0Refit"]["issuedAt"])
    old_path = out / "forecast" / (day + ".json")
    frozen = native["d0Refit"]["preservedHours"]
    control = list(native["series"])
    if frozen and old_path.is_file():
        old = json.loads(old_path.read_bytes())
        if old["date"] != day:
            raise ValueError("prior_date")
        before = winter_rows(old)
        for i in frozen:
            control[i] = before[i]
    if not enabled and control == native["series"]:
        return result, diagnostic
    payload, diag = deepcopy((native, diagnostic))
    status, predictions = "off", {}
    if enabled:
        try:
            actual = json.loads((out / "actual" / (day + ".json")).read_bytes())
            predictions, status = estimate(t, control, inputs(actual, diag, t), cache)
            if frozen and set(frozen).intersection(predictions):
                raise ValueError("tracking_preserved")
            overlay(payload, predictions, diag)
        except Exception as exc:
            status = "fallback_" + type(exc).__name__
            payload, diag = deepcopy((native, diagnostic))
    data = payload["d0Refit"]
    data["tracking"] = dict(policy=POLICY, artifact=W, version=VERSION, status=status, winterSeries=control)
    payload["model"]["tracking"] = status
    proof = refit._winter_digest(data["issuedAt"], payload["series"], data["referenceSeries"],
                                 data["baselineSeries"], frozen)
    data.update(comparisonSha256=proof, trackingSha256=digest([proof, data["tracking"]]))
    refit.reference_rows(payload)
    diag["tracking"] = dict(policy=POLICY, status=status)
    print(f"[D0] {VERSION} status={status} policy={POLICY}")
    return (list(map(point, payload["series"])), name, payload), diag
