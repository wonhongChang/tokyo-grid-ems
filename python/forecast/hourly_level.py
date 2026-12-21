"""Frozen SD-Pulse L. Only predicts the next clock hour; never updates the daily curve."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import jpholiday
import numpy as np

MODEL = "SD-Pulse-L/1"
IDENTITY = "20081aaf2782ee3adf655a84327f38da892d4e3fabdc04ac27d883be3fbf3300"
WEIGHTS = Path(__file__).with_name("sd-pulse-l.json")


def load_level():
    try:
        raw = WEIGHTS.read_bytes()
    except OSError as exc:
        raise ValueError("level_load") from exc
    if hashlib.sha256(raw).hexdigest() != IDENTITY:
        raise ValueError("level_integrity")
    artifact = json.loads(raw)
    if (artifact["model"] != MODEL or artifact["week"] != "2026-12-13"
            or artifact["trainingThrough"] != "2026-12-11" or artifact["lagMinutes"] != 10):
        raise ValueError("level_version")
    return artifact


def _estimate(artifact, day, y, temp, slot, latest, partial):
    m = len(y)
    work = int(day.weekday() < 5 and not jpholiday.is_holiday(day))
    bank = artifact["banks"].get(f"{m}:{work}")
    if not bank or len(bank["centers"]) < 6:
        raise ValueError("level_unsupported")

    angle = 2 * math.pi * (day.timetuple().tm_yday - 1) / 365.25
    season = [math.cos(angle), math.sin(angle)]
    saturday = int(day.weekday() == 5)
    last = y[-1]
    # Match issuance-time level, trajectory, slopes and heating exposure.
    t = temp[[0, 2, 3]]
    heat = np.maximum(18 - t, 0)
    cool = np.maximum(t - 22, 0)
    signature = np.r_[season, saturday, last, y[-6:] - last, np.diff(y[-4:]),
                      t[1:] - t[0], heat.mean()]
    scaled = (signature - bank["mean"]) / bank["scale"]
    distances = np.square(np.asarray(bank["centers"]) - scaled).sum(axis=1)
    nearest = np.argsort(distances, kind="stable")[:math.ceil(math.sqrt(len(distances)))]
    weights = np.exp(-distances[nearest] / max(distances[nearest[-1]], 1e-12))
    weights /= weights.sum()
    # These constants fold in the original neighbors' H1 changes and 5m
    # reference deviations. No historical observations are needed at runtime.
    analogue = weights @ np.asarray(bank["contributions"])[nearest, slot // 5]

    thermal = np.r_[1, (last - 30000)/10000, (last - y[-2])/2000, np.diff(y[-4:]).mean()/2000,
                    (last - y[0])/10000, season, work, saturday, (t - 18)/10,
                    (heat[1:] - heat[0])/5, (cool[1:] - cool[0])/5]
    phase = 2 * np.pi * m / 24
    direct = np.array([work, np.sin(phase), np.cos(phase), slot, last,
                       last - y[-2], latest - last, partial - last])
    return float(last + artifact["intercept"] + analogue
                 + thermal @ artifact["thermal"][str(m)] + direct @ artifact["direct"])


def level_prediction(native, actual, snap, cal, *, temp):
    """Called only after H1 validates the native snapshot and pre-start issue."""
    from .hourly_next import moment, observed

    ts = moment(snap["generatedAt"])
    day, m = ts.date(), ts.hour
    if (not 3 <= m <= 21 or ts.minute < 10 or snap["runType"] != "intraday"
            or str(day) < "2026-12-13"):
        raise ValueError("level_unsupported")
    if not native["date"] == actual["date"] == snap["targetDate"] == cal["date"] == str(day):
        raise ValueError("level_day")
    series = observed(actual["series"], ts)
    if set(series) != set(range(m)) or series != observed(cal["hourlyDiagnostics"], ts):
        raise ValueError("level_incomplete")
    y = np.array([series[i] for i in range(m)], dtype=float)
    if temp is None or len(temp) != 4 or not np.isfinite(temp).all():
        raise ValueError("level_weather")
    pulse = snap.get("subhourObservation")
    if not pulse:
        raise ValueError("level_missing")
    end, received = moment(pulse["latestAt"]), moment(pulse["receivedAt"])
    if (not end <= received <= ts or end.replace(minute=0) != ts.replace(minute=0, second=0, microsecond=0)
            or end.minute % 5 or pulse["sampleCount"] != end.minute // 5 + 1):
        raise ValueError("level_timing")
    latest, partial = pulse["latestMw"], pulse["partialMeanMw"]
    if not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in (latest, partial)):
        raise ValueError("level_demand")
    result = _estimate(load_level(), day, y, np.asarray(temp, dtype=float), end.minute, latest, partial)
    if not math.isfinite(result) or result <= 0:
        raise ValueError("level_prediction")
    return result
