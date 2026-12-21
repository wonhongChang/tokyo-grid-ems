"""Pinned D0 winter feature contract. No change to D-1 or common post-processing."""
from __future__ import annotations

import gzip
import hashlib
import io
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from .d1_component import BASE as POLICY, JST
from .feature_builder import FEATURE_COLS, build_inference_features
from .lgbm_model import LGBMForecaster

EDITION = "v14-r2-d0-heat-20261122"
CUTOFF = "2026-11-22"
FIRST_DAY = date(2026, 12, 21)
LAST_DAY = date(2027, 2, 28)
WEIGHTS = Path(__file__).with_name("d0-heat-20261122.joblib.gz")
COMPRESSED = "2a1311adbbcd1babc76bf81e6d310aa722b8a91df2ce971a885a35901b62660d"
ARTIFACT = "0acd60c5520a8d81c2b7c99d7a2a5a85fd6404596459109887c57cecf0b8f31b"
LONG = "e7cfc9dd8fc42b336070426d6eaabe11993fd6db6a871a2f47c16dbf80070f06"
LONG_VERSION = "v14-r2-d0-j10-20261122"
LONG_WEIGHTS = WEIGHTS.with_name("d0-j10-20261122.joblib.gz")
LONG_PACKED = "ddc123858de10ccff41239501b11dc5012c4497acb74b872b5d4a58e7490c9c1"

_BASE = [c for c in FEATURE_COLS if not any(
    term in c for term in ("humidity", "discomfort", "apparent")
)]
_EXTRA = ["F_h1", "F_h2", "F_h6", "F_h24", "F_h168", "F_week",
          "F_on", "F_cont", "F_thaw", "F_drop"]


def enabled(day: date) -> bool:
    return os.environ.get("TGEMS_D0_WINTER") == "1" and FIRST_DAY <= day <= LAST_DAY


def _heat_features(day: date, cache: pd.DataFrame) -> pd.DataFrame:
    """Use a continuous 7-day history and the issue's 24-hour temperature path."""
    start = pd.Timestamp(day, tz=JST)
    hours = pd.date_range(start - pd.Timedelta(hours=168), periods=192, freq="h")
    if not {"ts", "temp_c"}.issubset(cache.columns) or not isinstance(
        cache["ts"].dtype, pd.DatetimeTZDtype
    ):
        raise ValueError("winter_weather_schema")
    window = cache.loc[cache["ts"].between(hours[0], hours[-1]), ["ts", "temp_c"]]
    if (len(window) != len(hours) or not window["ts"].is_unique
            or not window["ts"].dt.hour.eq(window["ts"].dt.tz_convert(JST).dt.hour).all()):
        raise ValueError("winter_weather_clock")
    temp = window.set_index("ts")["temp_c"].reindex(hours).astype(float)
    if not np.isfinite(temp).all():
        raise ValueError("winter_weather_gap")

    # The heating base is 18 C. The second knot (13 C) was fit on training winters only.
    hd = (18 - temp).clip(lower=0)
    sub = (13 - temp).clip(lower=0)
    i = np.arange(len(temp))
    run = i - np.maximum.accumulate(np.where(temp <= 13, -1, i))
    features = {f"F_h{lag}": hd - hd.shift(lag) for lag in (1, 2, 6, 24, 168)}
    features.update(
        F_week=hd - hd.shift().rolling(168).mean(),
        F_on=sub * (temp.shift(24) > 13),
        F_cont=sub * np.minimum(run, 48),
        F_thaw=(temp - temp.rolling(48).min()) * (sub > 0),
        F_drop=sub * (temp.shift(24) - temp),
    )
    return pd.DataFrame(features).iloc[-24:].reset_index(drop=True)


@dataclass(frozen=True)
class _WinterPredictor:
    model: LGBMForecaster

    def predict(self, day: date, cache: pd.DataFrame):
        heat = _heat_features(day, cache)
        base = build_inference_features(cache, day, self.model.config)
        if base["hour"].tolist() != list(range(24)):
            raise ValueError("winter_prediction_hours")
        matrix = pd.concat([base[_BASE].reset_index(drop=True), heat], axis=1)
        if list(matrix) != _BASE + _EXTRA or not np.isfinite(matrix.to_numpy(dtype=float)).all():
            raise ValueError("winter_feature_contract")
        return self.model._predict_from_features(day, cache, matrix)


def load(config: dict, *, long_window=False) -> _WinterPredictor:
    import joblib
    from python.eval.model_validation import config_fingerprint
    from .d0_refit import CONTRACT
    from .rolling_interval_calibration import serving_policy_fingerprint

    if config_fingerprint(config) != CONTRACT or serving_policy_fingerprint(config) != POLICY:
        raise ValueError("winter_config_contract")
    packed = (LONG_WEIGHTS if long_window else WEIGHTS).read_bytes()
    if hashlib.sha256(packed).hexdigest() != (LONG_PACKED if long_window else COMPRESSED):
        raise ValueError("winter_package")
    raw = gzip.decompress(packed)
    if hashlib.sha256(raw).hexdigest() != (LONG if long_window else ARTIFACT):
        raise ValueError("winter_artifact")
    model = joblib.load(io.BytesIO(raw))
    if (not isinstance(model, LGBMForecaster) or not model.is_compatible()
            or config_fingerprint(model.config) != CONTRACT
            or model.interval_version != LGBMForecaster.INTERVAL_VERSION
            or model.model_q50.booster_.feature_name() != _BASE + _EXTRA):
        raise ValueError("winter_model_contract")
    return _WinterPredictor(model)
