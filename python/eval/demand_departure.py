"""Training entry point and compatibility imports for frozen research artifacts."""
from __future__ import annotations

from datetime import date
from math import isfinite

import lightgbm as lgb
import pandas as pd

from python.forecast.demand_departure import (
    COLUMNS, HORIZONS, JST, MODEL, Model, _nonworking, daily_load, features,
    predict, reference, reference_dates,
)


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
