"""One-off, evidence-gated New Year D0 trial. Never feed the overlay into T or W."""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta
from functools import lru_cache
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import pickle
import re
from statistics import median

from . import d0_refit as refit, d0_tracking as tw, d0_winter as winter, ny_rebound as rebound
from .baseline import forecast_to_dict, peak_of_forecasts
from .d1_component import shift
from .hourly_next import JST, digest, moment

VERSION = "NY-Limited/1-E"
ENABLE = "limited-202701"
LAST = {date(2027, 1, 2): 19, date(2027, 1, 3): 11}
WEIGHTS = Path(__file__).with_name("d0-ny-k-20261122.pkl.gz")
PACKED = "036e1e9689f5dcd6c370394b8ed98e834d8c992b40e22266fc4d4f6554a2f114"
ARTIFACT = "144bc2e84dc47079517917b5f6446fd2204265488644539ced6917707347ecb5"
BASE = winter.ARTIFACT + ":" + tw.W
POLICY = digest([VERSION, ARTIFACT, tw.POLICY, [[str(d), 8, h] for d, h in LAST.items()],
                 "sealed-prestart:3:median/2:Kraw/4:cap500:closest3-stop100"])
EARLY_DAY = date(2027, 1, 3)
EARLY_ENABLE = "jan03-early-v1"
EARLY_HOURS = (6, 7)
EARLY_POLICY = digest([POLICY, EARLY_ENABLE, str(EARLY_DAY), list(EARLY_HOURS),
                       "issue:05-06:prestart:separate-from-08-stop"])
REBOUND_POLICY = digest([EARLY_POLICY, rebound.VERSION, rebound.ARTIFACT, str(rebound.DAY),
                         "lead1-3:3anchors:common/2:cap500:unmodified-only:closest3-stop100"])


def enabled(day):
    return day in LAST and os.getenv("TGEMS_NY_E") == ENABLE


def early_window(t):
    return t.date() == EARLY_DAY and t.hour in (5, 6)


def rebound_enabled(t):
    return (enabled(t.date()) and os.getenv("TGEMS_NY_EARLY") == EARLY_ENABLE
            and os.getenv("TGEMS_NY_REBOUND") == rebound.ENABLE and bool(rebound.targets(t)))


def targets(t, policy=POLICY):
    # Replay uses the sealed policy, never the current switches.
    if policy == REBOUND_POLICY and rebound.targets(t):
        return tuple(sorted(set(rebound.targets(t)).union(targets(t))))
    if policy == EARLY_POLICY and early_window(t):
        start = EARLY_HOURS[0]
    elif policy == POLICY:
        start = 8
    else:
        raise ValueError("ny_scope")
    return range(max(start, t.hour + 1), LAST.get(t.date(), -1) + 1)


@lru_cache(maxsize=1)
def load():
    from python.eval.model_validation import config_fingerprint
    from .lgbm_model import LGBMForecaster

    packed = WEIGHTS.read_bytes()
    if hashlib.sha256(packed).hexdigest() != PACKED:
        raise ValueError("ny_package")
    raw = gzip.decompress(packed)
    if hashlib.sha256(raw).hexdigest() != ARTIFACT:
        raise ValueError("ny_artifact")
    model = pickle.loads(raw)
    if (not isinstance(model, LGBMForecaster) or not model.is_compatible()
            or config_fingerprint(model.config) != refit.CONTRACT
            or model.interval_version != LGBMForecaster.INTERVAL_VERSION):
        raise ValueError("ny_contract")
    return model


def features(day, cache, config):
    """Frozen K's 63 winter columns and 21 calendar columns, not the business override."""
    import numpy as np
    import pandas as pd
    from .business_calendar import default_off
    from .feature_builder import build_inference_features

    base = build_inference_features(cache, day, config)
    if base.hour.tolist() != list(range(24)):
        raise ValueError("ny_clock")
    x = pd.concat([base[winter._BASE].reset_index(drop=True), winter._heat_features(day, cache)], axis=1)
    anchor = date(day.year, 1, 1)
    k = (day - anchor).days

    first = next(i for i in range(3, 10) if not default_off(anchor + timedelta(days=i)))
    if not 0 <= k <= 2:
        raise ValueError("ny_calendar")
    columns = dict(ny_position=k+5, ny_phase=3, ny_rel_return=k-first, ny_first_work=0,
                   ny_hour=x.hour+1, ny_rest=int(default_off(day)), ny_thaw=x.temp_delta_2h,
                   ny_heat=(18-x.temp_c).clip(lower=0), ny_vs_prev=x.temp_delta_24h)
    columns.update({f"ny_md_{i+5:02d}": int(k == i) for i in range(-4, 8)})
    result = pd.concat([x, pd.DataFrame(columns, index=x.index, dtype=float)], axis=1)
    if (list(result) != load().model_q50.booster_.feature_name()
            or not np.isfinite(result.to_numpy(dtype=float)).all()):
        raise ValueError("ny_features")
    return result


def raw(day, cache, config):
    points = load()._predict_from_features(day, cache, features(day, cache, config))
    if len(points) != 24 or any(not 1000 <= p.forecast_mw <= 100000 for p in points):
        raise ValueError("ny_raw")
    return [p.forecast_mw for p in points]


def adjustment(base, k, residual):
    proposal = (k - base) / 4
    if proposal * residual <= 0:
        return 0.
    return round(math.copysign(min(abs(proposal), abs(residual) / 2, 500.), proposal), 1)


def _recent(vintage, t, cutoff, h):
    issued, sealed = moment(vintage["issuedAt"]), moment(vintage["sealedAt"])
    start = t.replace(hour=h, minute=0, second=0, microsecond=0)
    if not (issued.date() == t.date() and issued <= sealed < start <= cutoff
            and 1000 <= vintage["tw"] <= 100000 and 1000 <= vintage["actual"] <= 100000
            and re.fullmatch("[0-9a-f]{64}", vintage["ledger"])):
        raise ValueError("ny_vintage")
    return vintage["actual"] - vintage["tw"]


def must_stop(losses):
    return ((len(losses) >= 3 and round(sum(losses[-3:]), 1) >= 300)
            or max(losses, default=0) > 500.00001)


def _project_e(t, baseline, info):
    if info["policy"] not in (POLICY, EARLY_POLICY):
        raise ValueError("ny_policy")
    cutoff = moment(info["cutoff"])
    latest = info["lastObserved"]
    slots = targets(t, info["policy"])
    if (not slots or info["version"] != VERSION
            or info["artifact"] != ARTIFACT or info["issuedAt"] != t.isoformat()
            or cutoff.date() != t.date() or not 0 <= (t-cutoff).total_seconds() <= 180
            or type(latest) is not int or not max(3, t.hour-2) <= latest < cutoff.hour
            or type(info["halted"]) is not bool or len(info["support"]) != 3
            or len(info["recentLossDeltaMw"]) > 3
            or (must_stop(info["recentLossDeltaMw"]) and not info["halted"])):
        raise ValueError("ny_issue")
    residual = median(_recent(v, t, cutoff, h)
                      for h, v in zip(range(latest-2, latest+1), info["support"], strict=True))
    rows = list(baseline)
    wanted = [] if info["halted"] else slots
    for h, k in zip(wanted, info["kRaw"], strict=True):
        if type(k) not in (float, int) or not 1000 <= k <= 100000:
            raise ValueError("ny_k")
        step = adjustment(rows[h]["forecastMw"], k, residual)
        if step:
            rows[h] = forecast_to_dict(shift(tw.point(rows[h]), step))
    refit._validate(rows, t.date())
    return rows


def before_rebound(t, baseline, info):
    """Rebuild the previous release as a control, independently of today's switches."""
    if info is None:
        return baseline
    if info["policy"] != REBOUND_POLICY:
        return _project_e(t, baseline, info)
    parent = info["parent"]
    if targets(t) and info["lastObserved"] >= 3:
        expected = EARLY_POLICY if early_window(t) else POLICY
        if (not parent or parent["policy"] != expected or parent["halted"]
                or parent["cutoff"] != info["cutoff"] or parent["lastObserved"] != info["lastObserved"]
                or [s["actual"] for s in parent["support"]] != info["observedMw"]):
            raise ValueError("ny_rebound_parent")
        return _project_e(t, baseline, parent)
    if parent is not None:
        raise ValueError("ny_unexpected_parent")
    return baseline


def projected(t, baseline, info):
    """Reconstruct every permitted point and band, including unmodified slots."""
    if info["policy"] != REBOUND_POLICY:
        return _project_e(t, baseline, info)
    cutoff = moment(info["cutoff"])
    latest = info["lastObserved"]
    slots = rebound.targets(t)
    if (not slots or info["version"] != rebound.VERSION or info["artifact"] != rebound.ARTIFACT
            or info["issuedAt"] != t.isoformat() or cutoff.date() != t.date()
            or not 0 <= (t-cutoff).total_seconds() <= 180
            or type(latest) is not int or not max(2, t.hour-2) <= latest < cutoff.hour
            or type(info["halted"]) is not bool or len(info["recentLossDeltaMw"]) > 3
            or (must_stop(info["recentLossDeltaMw"]) and not info["halted"])):
        raise ValueError("ny_rebound_issue")
    rows = list(before_rebound(t, baseline, info))
    for h in slots:
        delta = rebound.adjustment(baseline[h]["forecastMw"], h, latest, info["observedMw"])
        if not info["halted"] and rows[h] == baseline[h] and delta:
            rows[h] = forecast_to_dict(shift(tw.point(rows[h]), delta))
    refit._validate(rows, t.date())
    return rows


def control(doc):
    """Unwrap to the original, independently checksummed J10 vs T+W comparison."""
    data = doc["d0Refit"]
    pair = data["j10"]
    info = data["newYear"]
    t = moment(data["issuedAt"])
    if (pair["served"] is not False or doc["model"] != {**pair["twModel"], "newYearPolicy": info["policy"]}
            or data["newYearSha256"] != digest([data["longSha256"], info, doc["series"]])
            or doc["series"] != projected(t, pair["twSeries"], info)):
        raise ValueError("ny_comparison")
    return {**doc, "series": pair["twSeries"], "model": pair["twModel"], **pair["twMetadata"],
            "d0Refit": {k: v for k, v in data.items() if k not in ("newYear", "newYearSha256")}}


def verify_record(r):
    """The holiday experiment's 'auto' remains T+W, even on pilot issues."""
    from . import d0_long

    info = r["newYear"]
    t = moment(r["generatedAt"])
    curves = r["curves"]
    values = (info["observedMw"] if info["policy"] == REBOUND_POLICY
              else [v["actual"] for v in info["support"]])
    if (r["targetDate"] != str(t.date()) or r["longServed"] is not False or r["policy"] != refit.POLICY
            or r["tracking"] != "applied" or r["versions"].get("J10W") != d0_long.POLICY
            or "J10W" not in curves or r["versions"]["official"] != BASE + ":" + info["policy"]
            or r["versions"]["auto"] != BASE
            or r["versions"]["TW"] != tw.POLICY or info["cutoff"] != r["inputCutoff"]
            or curves["TW"] != curves["auto"] or curves["official"] != projected(t, curves["TW"], info)
            or info["lastObserved"] != max(map(int, r["observations"]))
            or any(v != r["observations"][str(info["lastObserved"]-2+i)]
                   for i, v in enumerate(values))):
        raise ValueError("ny_audit")


def _history(out, t, cutoff, observed):
    """Use append-only, already sealed D0 issues, never the latest recalculation for past hours."""
    from .issue_audit import ROOT
    from .tracking_shadow import read

    day = t.date()
    current = json.loads((out/"forecast"/f"{day}.json").read_bytes())
    refit.reference_rows(current)
    previous = {}
    halted = False
    rebound_halted = False
    last, curves = None, {}
    for path in sorted((out/ROOT/str(day)).glob(t.strftime("%Y%m%d-*.json"))):
        block = read(path)
        r = block["record"]
        issued, sealed = moment(r["generatedAt"]), moment(r["sealedAt"])
        if (issued.date() != day or r["targetDate"] != str(day) or r["schemaVersion"] != 1
                or path.stem != issued.strftime("%Y%m%d-%H%M%S-%f")
                or not moment(r["inputCutoff"]) <= issued <= sealed <= cutoff
                or (last and issued <= last) or r["policy"] != refit.POLICY
                or r["longServed"] is not False or r["versions"]["TW"] != tw.POLICY
                or r["tracking"].startswith("fallback") or r["tracking"] == "off"
                or "input" in r.get("errors", {})):
            raise ValueError("ny_prior")
        last = issued
        curves = r["curves"]
        refit._validate(curves["TW"], day)
        parent = curves["official"]
        if "newYear" in r:
            verify_record(r)
            info = r["newYear"]
            if info["policy"] == REBOUND_POLICY:
                parent = before_rebound(issued, curves["TW"], info)
                rebound_halted |= info["halted"]
            else:
                halted |= info["halted"]
        elif (r["versions"]["official"] != BASE or curves["official"] != curves["TW"]
              or curves["auto"] != curves["TW"]):
            raise ValueError("ny_prior_control")
        for h in observed:
            if sealed < t.replace(hour=h, minute=0, second=0, microsecond=0):
                previous[h] = (dict(issuedAt=r["generatedAt"], sealedAt=r["sealedAt"],
                                    ledger=block["sha256"], tw=curves["TW"][h]["forecastMw"],
                                    actual=observed[h]), parent[h]["forecastMw"], curves["official"][h]["forecastMw"])
    if (not last or last != moment(current["d0Refit"]["issuedAt"])
            or current["series"] != curves["official"] or current["d0Refit"]["j10"]["twSeries"] != curves["TW"]):
        raise ValueError("ny_missing_prior")
    # E is scored against TW, and rebound against the prior release, never each other.
    losses = [abs(y-v["actual"])-abs(v["tw"]-v["actual"]) for h,(v,y,_) in sorted(previous.items())
              if h >= 8 and v["tw"] != y]
    extra = [abs(z-v["actual"])-abs(y-v["actual"]) for _,(v,y,z) in sorted(previous.items()) if z != y]
    return (previous, halted or must_stop(losses), [round(v, 1) for v in losses[-3:]],
            rebound_halted or must_stop(extra), [round(v, 1) for v in extra[-3:]])


def history(out, t, cutoff, observed):
    previous, halted, losses, _, _ = _history(out, t, cutoff, observed)
    end = max(observed)
    return [previous[h][0] for h in range(end-2, end+1)], halted, losses


def decide(out, t, cutoff, obs, config, cache):
    last = max(obs, default=-1)
    use_e = last >= max(3, t.hour-2) and bool(targets(t))
    use_rebound = rebound_enabled(t) and last >= max(2, t.hour-2)
    if not (use_e or use_rebound):
        return None
    if set(obs) != set(range(last+1)):
        raise ValueError("ny_observation_gap")
    if use_rebound:
        previous, halted, losses, stopped, extra = _history(out, t, moment(cutoff), obs)
        # Hour 00 can anchor a ramp but has no same-day pre-start issue.
        support = [previous[h][0] for h in range(max(1, last-2), last+1)]
    else:
        support, halted, losses = history(out, t, moment(cutoff), obs)
    parent = None
    if use_e:
        k = [] if halted else raw(t.date(), cache, config)
        early = enabled(t.date()) and early_window(t) and os.getenv("TGEMS_NY_EARLY") == EARLY_ENABLE
        policy = EARLY_POLICY if early else POLICY
        parent = dict(version=VERSION, policy=policy, artifact=ARTIFACT, issuedAt=t.isoformat(),
                      cutoff=cutoff, lastObserved=last, support=support, halted=halted,
                      recentLossDeltaMw=losses, kRaw=[] if halted else [k[h] for h in targets(t, policy)])
    if not use_rebound or (halted and (use_e or t.hour < LAST[t.date()])):
        return parent
    # A loss on the last morning E issue can first be observed after E's
    # own window closes. Seal that veto on the afternoon arm as well.
    return dict(version=rebound.VERSION, policy=REBOUND_POLICY, artifact=rebound.ARTIFACT,
                issuedAt=t.isoformat(), cutoff=cutoff, lastObserved=last, parent=parent,
                observedMw=[obs[h] for h in range(last-2, last+1)], halted=stopped or halted,
                recentLossDeltaMw=extra)


def diagnostic_rows(diagnostic, rows, changed):
    previous = None
    for i, item in enumerate(diagnostic["hourlyDiagnostics"]):
        if i in changed:
            item["twForecastMw"] = item["postCalibrationForecastMw"]
            item["postCalibrationForecastMw"] = rows[i]["forecastMw"]
        value = item["postCalibrationForecastMw"]
        if (i in changed or i-1 in changed) and value is not None and previous is not None:
            item["postCalibrationForecastDeltaMw"] = round(value - previous, 1)
        previous = value


def serve(out, result, diagnostic, cache, config, times, *, clock=lambda: datetime.now(JST)):
    """After native pairing only. No mutation or change to weights, carries or interval widths."""
    points, name, native = result
    t = moment(native["d0Refit"]["issuedAt"])
    day = t.date()
    data = native["d0Refit"]
    if (not enabled(day) or not (targets(t) or rebound_enabled(t)) or os.getenv("TGEMS_J10_MODE") != "live"
            or os.getenv("TGEMS_H1_REGULAR") != "1" or not times or not times[1]
            or native["date"] != str(day) or data.get("j10", {}).get("served") is not False
            or data["tracking"]["status"] != "applied" or native["availability"] != "ok"):
        return result, diagnostic
    cutoff, weather = times
    if not moment(weather) <= moment(cutoff) <= t:
        raise ValueError("ny_input_clock")
    refit.reference_rows(native)
    actual = json.loads((out/"actual"/f"{day}.json").read_bytes())
    obs = tw.inputs(actual, diagnostic, t)
    info = decide(out, t, cutoff, obs, config, cache)
    if info is None:
        return result, diagnostic
    doc, diag = deepcopy((native, diagnostic))
    rows = projected(t, native["series"], info)
    changed = [h for h in targets(t, info["policy"]) if rows[h] != native["series"][h]]
    doc["series"] = rows
    doc["model"] = {**doc["model"], "newYearPolicy": info["policy"]}
    doc["d0Refit"].update(newYear=info, newYearSha256=digest([data["longSha256"], info, rows]))
    points = list(map(tw.point, rows))
    doc["peak"] = peak_of_forecasts(points)
    diagnostic_rows(diag, rows, changed)
    refit.reference_rows(doc)
    now = clock()
    if now.date() != day or now.hour != t.hour or not 0 <= (now-t).total_seconds() <= 180:
        raise ValueError("ny_runtime_clock")
    print(f"[D0] {info['version']} changed={changed} halted={info['halted']}")
    return (points, name, doc), diag
