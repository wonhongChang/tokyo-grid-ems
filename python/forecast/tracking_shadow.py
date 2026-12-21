"""Issue-time D0 evidence. Safe numeric summaries only, outside the Pages artifact."""
from __future__ import annotations

from datetime import datetime, timedelta
from functools import lru_cache
import json
import os
from pathlib import Path
import re

from .business_calendar import nonworking
import numpy as np

from . import d0_tracking as tw, d0_refit as refit
from .hourly_next import JST, LEDGER, digest, moment

S = "da425f053a95055044e67db6738116b00e711b4ec21ac349005b2fac87617859"
ROOT = Path("ops/d0-shadow")
VERSION = "SD-FuturePulse/2-S"
SCHEDULE = {"10 15 * * *": (0,), "20 16-20/2 * * *": (1, 3, 5),
            "20 21 * * *": (6,), "20 1 * * *": (10,), "20 2-12/2 * * *": (11,13,15,17,19,21),
            "5 3 * * *": (12,), "50 14 * * *": (23,)}
SLOTS = {h: {0:10, 12:5, 23:50}.get(h, 20) for group in SCHEDULE.values() for h in group}
SLOTS.update({7:30, 8:30, 9:30})


def schedule(t, writer, cron):
    # A local publication and its dispatched refresh share a slot but not a prediction.
    if writer == "windows-etl" or (writer == "github-intraday" and not cron):
        hours = (7, 8, 9)
    else:
        hours = SCHEDULE.get(cron, ())
    choices = [t.replace(hour=h, minute=SLOTS[h], second=0, microsecond=0) for h in hours]
    origin = max((s for s in choices if s <= t), default=None)
    if origin and t - origin < timedelta(hours=1):
        return origin.isoformat()
    return None


@lru_cache(maxsize=1)
def load():
    import lightgbm as lgb

    data = tw.package("future-pulse-s.json.gz", S)
    coeff = np.asarray(data["coeff"])
    model = lgb.Booster(model_str=data["now"])
    if coeff.shape != (44,) or not np.isfinite(coeff).all() or model.num_feature() != 8:
        raise ValueError("shadow_features")
    return model, coeff


def pulse(t, obs, sub):
    m = t.hour
    if not sub or m-1 not in obs:
        return None, "missing_pulse_or_hour"
    end, received = map(moment, (sub["latestAt"], sub["receivedAt"]))
    slot = end.minute
    if not (end <= received <= t and end.replace(minute=0) == t.replace(minute=0, second=0, microsecond=0)
            and slot <= 45 and slot % 5 == 0 and sub["sampleCount"] == slot//5 + 1
            and (received-end).total_seconds() <= 1200 and (t-end).total_seconds() < 1500):
        return None, "invalid_or_stale"
    last, latest, avg = obs[m-1], sub["latestMw"], sub["partialMeanMw"]
    if not all(1000 <= v <= 100000 for v in (last, latest, avg)):
        return None, "invalid_mw"
    off = int(nonworking(t.date()))
    x = [m, off, slot, last, last-obs.get(m-2, np.nan), latest-last, avg-last, (latest-avg)*120/max(5,slot)]
    value = avg + float(load()[0].predict(np.asarray([x]), num_threads=1)[0])
    return (value, "valid") if 1000 <= value <= 100000 else (None, "invalid_nowcast")


def read(path):
    blob = json.loads(path.read_bytes())
    if digest(blob["record"]) != blob["sha256"]:
        raise ValueError("ledger_hash")
    return blob


def prior(folder, t):
    for path in sorted(folder.glob("*.json"), reverse=True):
        if path.stem >= t.strftime("%H%M%S-%f"):
            continue
        blob = read(path)
        r = blob["record"]
        if (r["status"] == "ok" and r["policy"] == tw.POLICY and r["sArtifact"] == S
                and moment(r["issuedAt"]).date() == t.date() and moment(r["sealedAt"]) <= t):
            return blob
        break
    return None


def mix(curves, m, now, old):
    out = {}
    for key in ("T", "TW"):
        updated = list(curves[key])
        if now is not None and old:
            s = load()[1]
            for h in range(m+1, 24):
                k = h-m-1
                if k >= 22:
                    continue
                base = updated[h]
                prev = old["record"]["curves"][key][h]
                v = base + s[k]*(now-curves[key][m]) + s[k+22]*(prev-base)
                if not 1000 <= v <= 100000:
                    raise ValueError("invalid_mix")
                updated[h] = float(np.round(v, 1))
        out[key+"S"] = updated
    return out


def matched_h1(out, t):
    path = out / LEDGER / str(t.date()) / t.strftime("%H%M%S-%f.json")
    if not path.is_file():
        return None
    link = read(path)
    r = link["record"]
    if not t <= moment(r["issuedAt"]) < moment(r["targetStart"]):
        return None
    return dict(sha256=link["sha256"], target=r["targetStart"], H1=r["forecastMw"],
                L=(r.get("selection") or {}).get("levelMw"))


def fill(r, out, native, snap, weather, folder, t):
    refit.verified_pair(native, snap)
    issued_model = native["model"]["artifactSha256"]
    long = native.get("d0Refit", {}).get("j10")
    if long:
        from .d0_long import control
        native = control(native)
    r.update(servedArtifact=issued_model, calendarVersion=(snap.get("businessCalendar") or {}).get("version"))
    if native["model"]["artifactSha256"] != refit.winter.ARTIFACT or native["availability"] != "ok":
        raise ValueError("no_T")
    actual = json.loads((out/"actual"/(native["date"]+".json")).read_bytes())
    cal = json.loads((out/"reports/internal/operational-calibration"/(native["date"]+".json")).read_bytes())
    if cal.get("modelArtifactSha256") != issued_model:
        raise ValueError("calibration_identity")
    ob = tw.inputs(actual, cal, t)
    src = tw.winter_rows(native)
    curves = {"T": [x["forecastMw"] for x in src]}
    active = native["d0Refit"].get("tracking", {}).get("status")
    if active and active != "off":
        w = {i:x["forecastMw"] for i,x in enumerate(native["series"]) if i > t.hour}
    else:
        w, active = tw.estimate(t, src, ob, weather)
    curves["TW"] = [w.get(i,y) for i,y in enumerate(curves["T"])]
    diag = cal["hourlyDiagnostics"]
    temperatures, sources = [], []
    for row in weather[weather.ts.dt.date == t.date()].sort_values("ts").itertuples():
        tag = str(row.weather_source)
        sources.append(tag if re.fullmatch("[A-Z0-9_+.-]{1,80}", tag) else "unknown")
        temperatures.append(float(row.temp_c) if np.isfinite(row.temp_c) else None)
    sub = snap.get("subhourObservation") if snap["runType"] == "intraday" else None
    lag = None
    if sub:
        sub = {k: sub[k] for k in ("latestAt","receivedAt","latestMw","sampleCount","partialMeanMw")}
        lag = (moment(sub["receivedAt"])-moment(sub["latestAt"])).total_seconds()
    prev = prior(folder,t)
    try:
        now, status = pulse(t, ob, sub)
        if now is not None:
            status = "applied" if prev and t.hour < 23 else "no_previous_or_target"
        curves.update(mix(curves, t.hour, now, prev))
    except Exception as e:
        now, status = None, "error_"+type(e).__name__
        curves.update(mix(curves,t.hour,None,None))
    r.update(status="ok", observations={str(k):v for k,v in ob.items()},
             tempC=temperatures, weatherSource=sources, pulse=sub, lagSeconds=lag, nowcastMw=now,
             previous=prev["sha256"] if prev else None, wStatus=active, sStatus=status,
             raw=[x["forecastMwByStage"]["raw_lgbm"] for x in diag],
             pre=[x["preCalibrationForecastMw"] for x in diag],
             post=[x.get("winterPostMw",x["postCalibrationForecastMw"]) for x in diag],
             curves=curves, h1=matched_h1(out,t),
             served=native["model"].get("tracking","off") if issued_model == refit.winter.ARTIFACT else "parallel",
             widths=[[round(x["forecastMw"]-x["p95LowerMw"],1),round(x["p95UpperMw"]-x["forecastMw"],1),
                      round(x["forecastMw"]-x["p99LowerMw"],1),round(x["p99UpperMw"]-x["forecastMw"],1)]
                     for x in src])
    if long:
        r.update(raw=long["twRaw"], pre=long["twPre"], post=long["twPost"])


def record(out, native, snap, weather, times, clock=lambda:datetime.now(JST)):
    t = moment(snap["generatedAt"])
    folder = out / ROOT / str(t.date())
    path = folder / t.strftime("%H%M%S-%f.json")
    key = digest(snap)
    if path.exists():
        if read(path)["record"]["snapshot"] != key:
            raise ValueError("tracking_issue_collision")
        return path
    writer = os.getenv("TOKYO_GRID_EMS_D1_WRITER")
    if writer not in ("github-intraday","github-manual-etl","windows-etl"):
        writer = "other"
    cutoff, wx = times
    item = dict(schema=1, snapshot=key, issuedAt=t.isoformat(), writer=writer,
                scheduled=schedule(t,writer,os.getenv("TGEMS_CRON")), inputCutoff=cutoff,
                weatherResponseAt=wx, runType=snap["runType"], policy=tw.POLICY,
                model=refit.winter.EDITION, tArtifact=refit.winter.ARTIFACT,
                wModel=tw.VERSION, wArtifact=tw.W, sModel=VERSION, sArtifact=S)
    try:
        if moment(cutoff)>t or (wx and moment(wx)>moment(cutoff)):
            raise ValueError("input_clock")
        fill(item, out, native, snap, weather, folder, t)
    except Exception as exc:
        item.update(status="failed", error=type(exc).__name__)
    end = clock()
    if end < t:
        raise ValueError("clock_regression")
    item.update(sealedAt=end.isoformat(), targets=[
        dict(start=target.isoformat(), leadSeconds=int((target-t).total_seconds()), late=end>=target)
        for h in range(t.hour+1, 24)
        for target in [t.replace(hour=h,minute=0,second=0,microsecond=0)]])
    packed = json.dumps(dict(record=item,sha256=digest(item)),allow_nan=False,separators=(",",":")).encode()
    folder.mkdir(exist_ok=True,parents=True)
    with path.open("xb") as f:
        f.write(packed)
    print(f"[Tracking] {item['status']} W={item.get('wStatus')} S={item.get('sStatus')} targets={len(item['targets'])}")
    return path
