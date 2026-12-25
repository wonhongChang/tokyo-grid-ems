"""Pure inference on a single as-issued tree. No HTTP, publisher, scheduler or training."""
from functools import lru_cache
import gzip
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from python.etl import run_batch as rb
from python.forecast import adjustment, d0_long, d0_tracking, d0_winter as winter
from python.forecast import demand_departure as departure, feature_builder
from python.forecast.intraday_correction import IntradayResidualCorrector
from python.forecast.hourly_next import observed

from . import DAY, FIELDS, HOUR, JST, PACKED, RD, digest, moment, targets


class _Tree:
    def __init__(self, text):
        self.booster = lgb.Booster(model_str=text)

    def predict(self, x):
        if list(x.columns) != self.booster.feature_name():
            raise ValueError("tree input contract")
        return self.booster.predict(x, num_threads=1)


@lru_cache(maxsize=1)
def _load():
    config = rb.load_config(Path("config.yaml"))
    # The J10 and RD training configurations are identical. This instance lives only
    # in the isolated reader process. The original forecaster is not the control.
    model = winter.load(config, long_window=True).model
    packed = Path(__file__).with_name("trees.json.gz").read_bytes()
    if hashlib.sha256(packed).hexdigest() != PACKED:
        raise ValueError("tree package hash")
    data = json.loads(gzip.decompress(packed))
    if data["schema"] != 1 or data["original"] != RD or len(data["heads"]) != 13:
        raise ValueError("RD identity")
    trees = {key: _Tree(text) for key, text in data["trees"].items()}
    model.q50_feature_views = data["featureViews"]
    for name, key in data["heads"].items():
        if "." in name:
            view, role = name.split(".")
            model.q50_feature_views[view][role] = trees[key]
        else:
            setattr(model, name, trees[key])
    for name, columns in data["columns"].items():
        setattr(model, name, columns)
    return model, config, d0_tracking.load()


def raw_curve(day, cache, matrix):
    return _load()[0]._predict_from_features(day, cache, matrix)


def native(t, raw, frame, actual_rows, history, profile):
    _, cfg, w = _load()
    obs = observed(actual_rows, t)
    correction = IntradayResidualCorrector(cfg)
    # Fewer observations may require the prior candidate's own carry; never borrow J10's.
    if min(len(obs), correction._lookback_hours) < correction._min_observed_hours:
        raise ValueError("missing own carry")
    if adjustment.AnalogousDayAdjuster(cfg)._enabled:
        raise ValueError("guard configuration changed")
    pre = adjustment.PostHolidayTimeBandGuard(cfg).apply(raw, raw, frame)
    pre = adjustment.MiddayTransitionGuard(cfg).apply(pre, frame)
    pre = adjustment.LocalizedShapeSpikeGuard(cfg).apply(pre, frame)
    result = correction.apply(pre, actual_rows, previous_actual_series=[], previous_forecasts=[],
                              inference_features=frame)
    if result.carryover_adjustment_mw:
        raise ValueError("unexpected carry")
    post = rb._normalize_forecast_bands(result.forecasts, cfg, interval_floor_profile=profile)
    future = {h: post[h].forecast_mw for h in range(t.hour + 1, 24)}
    final = departure.predict(w, t, obs, history, future)
    curves = {}
    for h in targets(t):
        point = post[h]
        delta = round(final[h] - future[h], 1)
        values = [final[h]] + [round(value + delta, 1) for value in (
            point.p95_lower_mw, point.p95_upper_mw, point.p99_lower_mw, point.p99_upper_mw)]
        curves[h] = dict(zip(FIELDS, map(float, values), strict=True))
    return curves


def check_point(point):
    x, lo, hi, lo99, hi99 = [point[k] for k in FIELDS]
    if (not all(type(v) in (float, int) and math.isfinite(v) for v in [x, lo, hi, lo99, hi99])
            or not lo99 <= lo <= x <= hi <= hi99 or not 1000 <= x <= 100000):
        raise ValueError("point or bands")


def blend(incumbent, rd):
    check_point(incumbent)
    check_point(rd)
    a, b = (np.array([p[k] for k in FIELDS], dtype=float) for p in [incumbent, rd])
    out = dict(zip(FIELDS, (a + (b - a) * .5).round(1).tolist(), strict=True))
    check_point(out)
    return out


def infer(origin, forecast, actual, cache_bytes, solar):
    """Bind the same issue's official temperatures, completed actuals, widths and W history."""
    t = moment(origin["generatedAt"])
    cutoff = moment(origin["inputCutoff"])
    d = t.date()
    if (forecast["date"] != str(d) or not d0_long.allowed(d)
            or forecast["model"]["artifactSha256"] != winter.LONG
            or forecast["series"] != origin["curves"]["official"]
            or forecast["d0Refit"]["issuedAt"] != origin["generatedAt"]
            or not origin["longServed"] or forecast["d0Refit"]["j10"]["policy"] != d0_long.POLICY
            or not forecast["d0Refit"]["j10"]["served"] or not moment(origin["weatherResponseAt"]) <= cutoff <= t):
        raise ValueError("control mismatch")
    d0_long.control(forecast)
    _, cfg, _ = _load()
    cache = rb._apply_weather_forecast_bias_correction(pd.read_parquet(BytesIO(cache_bytes)), cfg, now=t)
    start = pd.Timestamp(d, tz=JST)
    frame = feature_builder.build_inference_features(cache, d, cfg, include_context=True)
    if list(frame.hour) != list(range(24)) or not np.allclose(
            frame.temp_c, origin["tempCFromPrevious01"][23:], atol=1e-7, rtol=0):
        raise ValueError("weather mismatch")
    rows = [item for item in actual["series"] if item.get("actualSource") == "observed"
            and item.get("actualMw") is not None and moment(item["ts"]) + HOUR <= cutoff]
    if (actual["date"] != str(d) or observed(rows, cutoff) !=
            {int(k): v for k, v in origin["observations"].items()}):
        raise ValueError("observation mismatch")
    sw = pd.DataFrame(solar, columns=["sw_fc_wm2", "sw_fc_change"])
    matrix = pd.concat([frame[winter._BASE].reset_index(drop=True), winter._heat_features(d, cache), sw], axis=1)
    if len(matrix) != 24 or not np.isfinite(matrix.to_numpy(dtype=float)).all():
        raise ValueError("feature matrix")
    raw = raw_curve(d, cache, matrix)
    history = departure.daily_load(cache[(cache.ts >= start-63*DAY) & (cache.ts < start)])
    curve = native(t, raw, frame, rows, history, forecast["intervalCalibration"])
    return {str(h): blend(forecast["series"][h], curve[h]) for h in targets(t)}, digest(curve)
