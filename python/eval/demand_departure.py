"""SD-Departure/2-W: offline forecast of departures from the usual ramp.

No ETL hooks. Inputs for inference must come from a single as-issued tree, not
a later rebuild of the same date. The forecast target is an hourly mean in MW.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from math import cos, isfinite, pi, sin
from typing import Mapping
from zoneinfo import ZoneInfo

import jpholiday
import lightgbm as lgb
import numpy as np
import pandas as pd

JST = ZoneInfo("Asia/Tokyo")
MODEL = "SD-Departure/2-W"
HORIZONS = range(1, 7)
COLUMNS = (
    "month", "weekday", "holiday", "nonworking", "sin", "cos", "issue_hour",
    "last", "rise", "prior_rise", "typical_last", "typical_ramp", "ramp_sd",
    "departure", "departure_change", "prior_departure_change",
)


@lru_cache(maxsize=4096)
def _nonworking(day: date) -> bool:
    return day.weekday() >= 5 or jpholiday.is_holiday(day)


@lru_cache(maxsize=4096)
def reference_dates(day: date) -> tuple[date, ...]:
    """Eight prior days of the same business type, never eight arbitrary rows."""
    dates = []
    for offset in range(1, 64):
        prev = day - timedelta(days=offset)
        if _nonworking(prev) == _nonworking(day):
            dates.append(prev)
            if len(dates) == 8:
                break
    return tuple(dates)


def daily_load(cache: pd.DataFrame) -> dict[date, np.ndarray]:
    """Convert a cache to JST clock slots. Preserve holes and reject duplicates."""
    times = cache.ts.dt.tz_convert(JST)
    if times.duplicated().any() or not times.dt.floor("h").equals(times):
        raise ValueError("Expected unique hourly timestamps")
    valid = cache.actual_source.isin(("observed", "observed_legacy"))
    values = cache.actual_mw.where(valid & cache.actual_mw.gt(0) & np.isfinite(cache.actual_mw))
    wide = pd.DataFrame({"day": times.dt.date, "hour": times.dt.hour, "mw": values})
    wide = wide.pivot(index="day", columns="hour", values="mw").reindex(columns=range(24))
    return dict(zip(wide.index, wide.to_numpy(dtype=float), strict=True))


def reference(history: Mapping[date, np.ndarray], day: date) -> np.ndarray | None:
    dates = reference_dates(day)
    if len(dates) != 8 or any(d not in history for d in dates):
        return None
    return np.stack([history[d] for d in dates])


def features(day: date, m: int, h: int, tail: np.ndarray, prior: np.ndarray):
    """Use only m-3..m-1 today. Learn the excess over a paired historical ramp."""
    if not (3 <= m < h < 24 and h - m in HORIZONS):
        raise ValueError("Unsupported issue or target hour")
    if tail.shape != (3,) or prior.shape != (8, 24):
        raise ValueError("Expected three observations and eight JST days")
    slots = prior[:, [m - 3, m - 2, m - 1, h]]
    if not (np.isfinite(slots).all() and (slots > 0).all()
            and np.isfinite(tail).all() and (tail > 0).all()):
        return None
    typical = slots.mean(axis=0)
    ramp = slots[:, 3] - slots[:, 2]
    departure = tail - typical[:3]
    angle = 2 * pi * day.timetuple().tm_yday / 365.25
    expected_ramp = ramp.mean()
    row = [
        day.month, day.weekday(), int(jpholiday.is_holiday(day)), int(_nonworking(day)),
        sin(angle), cos(angle), m, tail[2], tail[2] - tail[1], tail[1] - tail[0],
        typical[2], expected_ramp, ramp.std(), departure[2],
        departure[2] - departure[1], departure[1] - departure[0],
    ]
    return tail[2] + expected_ramp, row


@dataclass(frozen=True)
class Model:
    cutoff: date  # exclusive
    boosters: Mapping[int, lgb.Booster]


def fit(cache: pd.DataFrame, *, start: date, cutoff: date) -> Model:
    """Fit one robust regression per lead. No evaluation rows or weather hindsight."""
    if start >= cutoff:
        raise ValueError("Empty training period")
    history = daily_load(cache.loc[cache.ts < pd.Timestamp(cutoff, tz=JST)])
    samples = {j: ([], []) for j in HORIZONS}
    for day in sorted(history):
        if day < start:
            continue
        past = reference(history, day)
        if past is None:
            continue
        demand = history[day]
        for j, (rows, labels) in samples.items():
            for m in range(3, 24 - j):
                target = demand[m + j]
                example = features(day, m, m + j, demand[m - 3:m], past)
                if example is not None and isfinite(target):
                    base, row = example
                    rows.append(row)
                    labels.append((target - base) / 1000)
    models = {}
    for j, (rows, labels) in samples.items():
        if len(rows) < 170:
            raise ValueError(f"Insufficient training data at horizon {j}")
        estimator = lgb.LGBMRegressor(
            objective="huber", alpha=0.9, n_estimators=170, learning_rate=0.06,
            num_leaves=23, min_child_samples=85, reg_lambda=3, random_state=1128,
            n_jobs=4, deterministic=True, force_col_wise=True, verbosity=-1,
        )
        estimator.fit(pd.DataFrame(rows, columns=COLUMNS), labels)
        models[j] = estimator.booster_
    return Model(cutoff, models)


def predict(model: Model, issued: datetime, observed: Mapping[int, float],
            history: Mapping[date, np.ndarray], champion: Mapping[int, float]) -> dict[int, float]:
    """Return a separate copy. Keys are JST hour starts on the issue date.

    observed is the verified actual/calibration intersection for this issue.
    A stale or incomplete prefix cannot silently turn into a shorter lag.
    """
    if issued.utcoffset() is None:
        raise ValueError("Issue time requires a timezone")
    local = issued.astimezone(JST)
    day = local.date()
    if day < model.cutoff:
        raise ValueError("Forecast precedes training cutoff")
    result = dict(champion)
    # Two releases can see the same last observation. Do not restart the
    # horizon at the newer wall clock or bounce back to the native curve.
    t = max((h for h in observed if 0 <= h < local.hour), default=-1)
    m = t + 1
    if not 3 <= m <= 22 or local.hour >= 23:
        return result
    tail = np.array([observed.get(i, np.nan) for i in range(m - 3, m)], dtype=float)
    past = reference(history, day)
    if past is None:
        return result
    for j in HORIZONS:
        h = m + j
        if h <= local.hour or h >= 24 or h not in champion:
            continue
        example = features(day, m, h, tail, past)
        if example is None:
            continue
        base, row = example
        extra = model.boosters[j].predict(np.array([row]), num_threads=1)[0]
        direct = base + 1000 * float(extra)
        if isfinite(direct) and direct > 0:
            # Relative weights: (7-j)/6 for demand, j for Champion.
            # Equal at the first horizon; no new contribution from j=7.
            remaining = HORIZONS.stop - j
            weight = remaining / (len(HORIZONS) * j + remaining)
            result[h] = round(champion[h] + (direct - champion[h]) * weight, 1)
    return result
