"""Optional SD-H1-P50 pre-start issue. Never feeds a native forecast or interval."""
from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")
IDENTITY = "753f7a732df26f42bb7a4f8c20370ccc8bcbc97628967a93015c229ab5ebd4d7"
WEIGHTS = "d2420c84815b5d1d3daa775fa8a6dc7d0ffe7f52d54eafe3f0d15a64e35f6d26"
NATIVE = "c2914b699dc306c61c6eb8f777d99fdebf1f7336dbf83bd01d851156e8b0cdd3"
POLICY = "ba4d14312e56659c46a87b8e9c13750b51e93334dcb59661b8d37e6f2d0647bc"
BANDS = ("p95LowerMw", "p95UpperMw", "p99LowerMw", "p99UpperMw")
LEDGER = Path("ops/hourly-next")
LEVEL_ID = "20081aaf2782ee3adf655a84327f38da892d4e3fabdc04ac27d883be3fbf3300"
LEVEL_NAME = "SD-Pulse-L/1"


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def moment(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("timezone required")
    return t.astimezone(JST)


def load_model():
    import lightgbm
    raw = Path(__file__).with_name("sd-h1-p50.lgb").read_bytes()
    if hashlib.sha256(raw).hexdigest() != WEIGHTS:
        raise ValueError("hourly model hash mismatch")
    return lightgbm.Booster(model_str=raw.decode("ascii"))


def observed(series, cutoff):
    rows = {}
    for row in series:
        if row.get("actualSource") != "observed" or row.get("actualMw") is None:
            continue
        t = moment(row["ts"])
        v = row["actualMw"]
        if (t.date() != cutoff.date() or t.minute or t.second or t.microsecond or
                t.hour >= cutoff.hour or t.hour in rows or type(v) not in (float, int) or not math.isfinite(v) or v <= 0):
            raise ValueError("invalid completed hour")
        rows[t.hour] = v
    return rows


def propose(native, actual, snap, cal, model):
    from .business_calendar import nonworking, public_holiday
    import numpy as np
    t = moment(snap["generatedAt"])
    day, m = t.date(), t.hour
    if not 1 <= m <= 22 or t.minute < 10 or snap["runType"] not in ("intraday", "intraday_refresh", "etl"):
        return None
    reference = None
    expected = NATIVE
    if "d0Refit" in native or "d0Refit" in snap:
        from . import d0_refit
        try:
            reference = d0_refit.verified_pair(native, snap)
        except (TypeError, KeyError, ValueError, OverflowError):
            return None
        expected = native["model"]["artifactSha256"]  # pinned by verified_pair
        if cal.get("modelArtifactSha256") != expected:
            return None
    if not (native["date"] == actual["date"] == snap["targetDate"] == cal["date"] == str(day)
            and native["availability"] == actual["availability"] == "ok"
            and native["model"]["artifactSha256"] == snap["model"]["artifactSha256"] == expected
            and native["servingPolicyFingerprint"] == snap["servingPolicyFingerprint"] == POLICY
            and 0 <= (t - moment(cal["generatedAt"])).total_seconds() <= 180):
        return None
    obs = observed(actual["series"], t)
    if m-1 not in obs or obs != observed(cal["hourlyDiagnostics"], t) or snap["observationSummary"]["lastObservedActualHour"] != m-1:
        return None
    h = m+1
    start = t.replace(hour=h, minute=0, second=0, microsecond=0)
    point, diag, stage = native["series"][h], cal["hourlyDiagnostics"][h], snap["forecastBuild"]["series"][h]["forecastMwByStage"]
    if (len(native["series"]) != 24 or moment(point["ts"]) != start or point["ts"] != diag["ts"]
            or any(snap["series"][h][key] != point[key] for key in ("ts", "forecastMw", *BANDS))
            or diag["postCalibrationForecastMw"] != point["forecastMw"]
            or diag["forecastMwByStage"]["raw_lgbm"] != stage["raw_lgbm"] or diag["preCalibrationForecastMw"] != stage["pre_calibration"]):
        return None
    # Score against the public point but keep the frozen H1 inputs and widths.
    public = point["forecastMw"]
    if reference is not None:
        point = reference[h]
    base = point["forecastMw"]
    lo, hi, outer_lo, outer_hi = (point[key] for key in BANDS)
    if not 0 <= outer_lo <= lo <= base <= hi <= outer_hi or not math.isfinite(outer_hi):
        return None
    hol = int(public_holiday(day))
    angle = 2*np.pi*day.timetuple().tm_yday/365.25
    v = [day.month, day.weekday(), hol, int(nonworking(day)), np.sin(angle), np.cos(angle),
         m, 1, (t.minute-10)//5*5, obs[m-1], obs[m-1]-obs.get(m-2, np.nan), obs.get(m-2, np.nan)-obs.get(m-3, np.nan)]
    direct = obs[m-1] + 1000*float(model.predict(np.array([v]), num_threads=1)[0])
    center = round((base+direct)/2, 1)
    if not math.isfinite(center) or outer_lo+center-base < 0:
        return None
    return dict(schema=1, model="SD-H1-P50", identity=IDENTITY, nativeGeneratedAt=t.isoformat(), targetStart=start.isoformat(),
                targetEnd=(start+timedelta(hours=1)).isoformat(), nativeSha256=digest(native), actualSha256=digest(actual),
                calibrationSha256=digest(cal), lastObservedStart=start.replace(hour=m-1).isoformat(), championMw=public, forecastMw=center,
                **(dict(h1ReferenceMw=base, h1ReferenceSha256=NATIVE, championSha256=expected) if reference is not None else {}),
                bands={key:round(point[key]+center-base, 1) for key in BANDS})


def _temperatures(weather, t):
    if weather is None:
        return None
    start = t.replace(minute=0, second=0, microsecond=0)
    expected = [start + timedelta(hours=i) for i in (-1, 0, 1, 2)]
    frame = weather.loc[weather.ts.isin(expected)].sort_values("ts")
    if frame.ts.tolist() != expected or not all(
        str(tag).startswith("JMA_FORECAST") for tag in frame.weather_source.iloc[2:]
    ):
        return None
    values = [float(v) for v in frame.temp_c]
    return values if all(math.isfinite(v) and -50 <= v <= 60 for v in values) else None


def select_level(native, actual, snapshot, calibration, legacy, weather):
    """Never change the baseline proof, bands or native series. Fail back to an already valid H1."""
    t = moment(snapshot["generatedAt"])
    meta = dict(latestAt=None, receivedAt=None, delaySeconds=None, sampleCount=0,
                levelIdentity=LEVEL_ID, levelMw=None)

    def fallback(reason):
        return dict(meta, model=legacy["model"], identity=IDENTITY, forecastMw=legacy["forecastMw"],
                    fallback=True, reason=reason)

    pulse = snapshot.get("subhourObservation")
    if not isinstance(pulse, dict):
        return fallback("missing")
    try:
        last, received = (moment(pulse[key]) for key in ("latestAt", "receivedAt"))
        n = pulse["sampleCount"]
        lag = (received-last).total_seconds()
        meta.update(latestAt=last.isoformat(), receivedAt=received.isoformat(), delaySeconds=round(lag, 3),
                    sampleCount=n if type(n) is int and 0<=n<=12 else 0)
        if not (t.replace(minute=0, second=0, microsecond=0) <= last <= received <= t
                and not (last.minute % 5 or last.second or last.microsecond)
                and meta["sampleCount"] == 1 + last.minute//5):
            return fallback("invalid_time")
    except (KeyError, ValueError, TypeError, OverflowError):
        return fallback("invalid_time")
    # The 20-minute sensitivity test floors the cutoff to a five-minute slot.
    if lag > 1200 or (t-last).total_seconds() >= 1500:
        return fallback("stale")
    if (snapshot["runType"] != "intraday" or t.hour not in {3,5,6,7,8,9,10,11,12,13,15,17,19,21}
            or str(t.date()) < "2026-12-13"):
        return fallback("unsupported")
    obs = observed(actual["series"], t)
    if set(obs) != set(range(t.hour)):
        return fallback("incomplete")
    values = [pulse.get("latestMw"), pulse.get("partialMeanMw"), *obs.values()]
    if not all(type(v) in (int, float) and 1000 <= v <= 100000 for v in values):
        return fallback("invalid_demand")
    if n == 1 and values[0] != values[1]:
        return fallback("invalid_demand")
    try:
        temp = _temperatures(weather, t)
        if temp is None:
            return fallback("weather")
        meta["inputSha256"] = digest(dict(pulse=pulse, temp=temp, actual=legacy["actualSha256"]))
        from python.forecast import hourly_level
        if hourly_level.IDENTITY != LEVEL_ID or hourly_level.MODEL != LEVEL_NAME:
            return fallback("model_error")
        prediction = float(hourly_level.level_prediction(native, actual, snapshot, calibration, temp=temp))
        if not 1000 <= prediction <= 100000:
            return fallback("invalid_output")
        return dict(meta, model=LEVEL_NAME, identity=LEVEL_ID, forecastMw=round(prediction, 1),
                    levelMw=round(prediction, 1), fallback=False, reason="selected")
    except Exception:
        return fallback("model_error")


def seal(out, native, actual, snapshot, calibration, *, clock=lambda: datetime.now(JST), model=None,
         level=False, weather=None):
    t = moment(snapshot["generatedAt"])
    now = clock()
    if not (t <= now < t.replace(minute=0, second=0, microsecond=0)+timedelta(hours=1)):
        return None
    if not 1 <= t.hour <= 22 or t.minute < 10:
        return None
    result = propose(native, actual, snapshot, calibration, model if model is not None else load_model())
    if result is None:
        return None
    if level:
        result["selection"] = select_level(native, actual, snapshot, calibration, result, weather)
    origin = digest(result)
    path = out / LEDGER / str(t.date()) / (t.strftime("%H%M%S-%f")+".json")
    if path.exists():
        old = json.loads(path.read_bytes())
        if old["sha256"] != digest(old["record"]) or old["record"]["origin"] != origin:
            raise ValueError("immutable issue collision")
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    recorded = clock()
    if not t <= recorded < moment(result["targetStart"]):
        return None
    record = dict(**result, origin=origin, issuedAt=recorded.isoformat())
    payload = json.dumps(dict(record=record, sha256=digest(record)), allow_nan=False, separators=(",", ":")).encode()
    with path.open("xb") as f:
        f.write(payload)
    return path


def switch(env):
    # Actions has loose cross-type equality. Preserve JSON null vs "" vs "0"
    # until here; only an explicitly opted-in regular job gets a default-on.
    if env.get("TGEMS_H1_REGULAR") != "1":
        return False, "outside_regular"
    raw = env.get("TGEMS_H1_ISSUE")
    if "TGEMS_H1_SETTING_JSON" in env:
        try:
            raw = json.loads(env["TGEMS_H1_SETTING_JSON"])
        except ValueError:
            return False, "invalid"
    if raw is None:
        return True, "default_unset"
    if raw == "":
        return True, "default_empty"
    return (True, "enabled") if raw == "1" else (False, "disabled" if raw == "0" else "invalid")


def regular(out, native, snapshot, *, weather=None):
    enabled, source = switch(os.environ)
    if source == "outside_regular" or native["date"] != snapshot["generatedAt"][:10]:
        return
    at = moment(snapshot["generatedAt"])
    target = at.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    state = "disabled" if not enabled else "waiting"
    issue = None
    try:
        if enabled and 1 <= at.hour <= 22 and at.minute >= 10 and snapshot["observationSummary"]["lastObservedActualHour"] == at.hour-1:
            state = "missed"
            day = native["date"]+".json"
            native = json.loads((out/"forecast"/day).read_bytes())
            actual = json.loads((out/"actual"/day).read_bytes())
            cal = json.loads((out/"reports/internal/operational-calibration"/day).read_bytes())
            path = seal(out, native, actual, snapshot, cal,
                        level=os.environ.get("TGEMS_H1_LEVEL") == "1", weather=weather)
            if path:
                payload = json.loads(path.read_bytes())
                issue = payload["sha256"]
                choice = payload["record"].get("selection")
                if choice:
                    print(f"[H1] selected={choice['model']} reason={choice['reason']} "
                          f"lag_seconds={choice['delaySeconds']} samples={choice['sampleCount']}")
                state = "recorded"
    finally:
        path = out/"ops"/"hourly-next-status.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = dict(schema=1, identity=IDENTITY, runAt=at.isoformat(), targetStart=target.isoformat(),
                     switch=source, state=state, issueId=issue)
        path.write_text(json.dumps(entry), encoding="utf8")
        # Preserve missing H1 as an opportunity, not a zero-error prediction.
        if enabled and os.environ.get("TGEMS_H1_LEVEL") == "1" and 1 <= at.hour <= 22:
            audit = out / LEDGER / str(at.date()) / at.strftime("attempt-%H%M%S-%f.json")
            audit.parent.mkdir(parents=True, exist_ok=True)
            if not audit.exists():
                with audit.open("x", encoding="utf8") as stream:
                    json.dump(dict(entry, levelIdentity=LEVEL_ID), stream)
        print(f"[H1] switch={source} state={state} run={at.isoformat()} issue={issue or '-'}")
