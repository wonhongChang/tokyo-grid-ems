"""Append-only D0 research receipt. No write access to the serving curves or other ledgers."""
from __future__ import annotations

import base64
from datetime import date, datetime, timedelta
import json
import math
import os
from pathlib import Path
import re
import sys
import zlib

from . import d0_long, issue_audit, tracking_shadow
from .hourly_next import BANDS, JST, digest, moment

VERSION = "SD-Innovation-N3/1"
FIRST = date(2026, 12, 24)
LAST = date(2027, 2, 28)
ROOT = Path("ops/d0-innovation-shadow")
WINDOW = range(9, 16)
HISTORY = 28
MIN_ROWS = 100
MIN_DAYS = 7
POLICY = digest([VERSION, d0_long.POLICY, str(FIRST), str(LAST), list(WINDOW), [1, 2],
                 "own-prestart;fresh-completed;agree;native-ramp;round1",
                 "absolute-order-statistic", HISTORY, MIN_ROWS, MIN_DAYS])


def _box():
    # Windows runner mounts a release-local Linux wheel directory, never the host packages.
    vendor = Path(__file__).with_name("_receipt_lib")
    if vendor.is_dir() and str(vendor) not in sys.path:
        sys.path.append(str(vendor))
    from nacl.secret import SecretBox
    return SecretBox(base64.b64decode(os.environ["TGEMS_INNOVATION_KEY"], validate=True))


def pack(record):
    data = json.dumps(record, allow_nan=False, separators=(",", ":")).encode()
    sealed = _box().encrypt(zlib.compress(data))
    return json.dumps(dict(v=1, sealed=base64.b64encode(sealed).decode()), separators=(",", ":")).encode()


def unpack(data):
    doc = json.loads(data)
    if doc["v"] != 1 or set(doc) != {"v", "sealed"}:
        raise ValueError("format")
    try:
        raw = _box().decrypt(base64.b64decode(doc["sealed"], validate=True))
    except Exception as exc:
        raise ValueError("receipt authentication") from exc
    return json.loads(zlib.decompress(raw))


def read(path):
    r = unpack(path.read_bytes())
    issued = moment(r["issue"])
    if (r["version"] != VERSION or r["policy"] != POLICY or r["day"] != path.parent.name
            or str(issued.date()) != r["day"] or path.stem != r["id"]
            or r["id"] != issued.strftime("%Y%m%d-%H%M%S-%f")
            or not moment(r["cutoff"]) <= issued <= moment(r["sealedAt"])):
        raise ValueError("foreign state")
    return r


def commit_time(proof):
    if not re.fullmatch("[a-f0-9]{40}:[0-9]{10}", proof):
        raise ValueError("git proof")
    return datetime.fromtimestamp(int(proof.split(":")[1]), JST)


def _known(history, proof, issue):
    """Reconstruct strict pre-start state. Restored Git tip is a conservative upper bound."""
    prior, last, latest, when = {}, -1, None, None
    for item in history:
        r, mark = item
        at = commit_time(mark)
        t, sealed = moment(r["issue"]), moment(r["sealedAt"])
        if (t.date() != issue.date() or sealed.replace(microsecond=0) > at or
                at >= issue or (when and when >= t) or t >= issue):
            raise ValueError("out of order")
        if r["state"] != "restored" or not r["points"]:
            prior.clear()
            last = -1
        for hour, p in r["points"].items():
            h = int(hour)
            if max(at, sealed) < t.replace(hour=h, minute=0, second=0, microsecond=0):
                prior[h] = dict(p, source=r["id"])
        last = r["j"] if r["points"] else -1
        latest, when = r, max(at, sealed)
    if latest and history[-1][1] != proof:
        raise ValueError("unverified parent")
    return prior, last, latest


def restore(folder, issue, proof, audit_dir):
    at = commit_time(proof)
    if at >= issue:
        raise ValueError("base clock")
    paths = sorted(folder.glob("*.json"))
    history, missing = [], False
    mark = proof
    expected = checksum = None
    for path in reversed(paths):
        r = read(path)
        if moment(r["issue"]) >= issue:
            raise ValueError("reversed issue")
        if moment(r["sealedAt"]).replace(microsecond=0) > commit_time(mark):
            continue  # Another generation inside this ETL, not a committed predecessor.
        if expected and (r["id"] != expected or digest(r) != checksum):
            raise ValueError("chain gap")
        history.append((r, mark))
        expected = None
        if r["state"] != "restored" or not r["parent"]:
            break
        expected, mark = r["parent"], r["parentProof"]
        checksum = r["parentHash"]
    if expected:
        raise ValueError("incomplete chain")
    prior, last, latest = _known(history[::-1], proof, issue)
    # An audit without its paired receipt must not be silently bridged.
    for path in sorted(audit_dir.glob("*.json"), reverse=True):
        if latest and path.stem <= latest["id"]:
            break
        if path.stem < issue.strftime("%Y%m%d-%H%M%S-%f"):
            a = tracking_shadow.read(path)["record"]
            if (moment(a["generatedAt"]).date() == issue.date()
                    and moment(a["sealedAt"]).replace(microsecond=0) <= at):
                missing = True
                break
    if missing:
        raise ValueError("missing receipt")
    return prior, last, latest


def revise(base, raw, prev, anchor, fresh, actual, gap, low, high):
    """Frozen sequence.correction N3 (no ColdPath model or unobserved input)."""
    if not prev or not anchor or prev.get("raw") is None:
        return base, None, False
    demand = (actual - anchor["predicted"]) / gap if fresh else 0.
    remaining = raw + (prev["predicted"] - prev["raw"]) + demand - base
    change = math.copysign(min(abs(remaining), abs(demand)), remaining) if remaining*demand > 0 else 0.
    value = max(min(low, base), min(max(high, base), base + change))
    return round(float(value), 1), change, bool(value != base + change)


def limits(day, weather, cfg, ob, j):
    from .feature_builder import build_inference_features
    from .intraday_correction import IntradayResidualCorrector
    from .d0_tracking import HourlyForecast
    frame = build_inference_features(weather.copy(), day, cfg, include_context=True)
    guard = IntradayResidualCorrector(cfg)
    relaxed = guard._is_observed_drop_relaxation_active(ob, j)
    def bound(v):
        curve = [HourlyForecast(f"{day}T{h:02}:00:00+09:00", v, v, v, v, v) for h in range(24)]
        return [p.forecast_mw for p in guard._apply_ramp_guard(curve, j, ob[j], relaxed, frame)[0]]
    return bound(0.), bound(100000.)


def _confirmed(out, day):
    payload = json.loads((out / "actual" / f"{day}.json").read_bytes())
    series = payload["series"]
    if (payload["date"] != day or payload["availability"] != "ok" or len(series) != 24
            or payload.get("provisional") or payload.get("finalized") is False or payload.get("isFinal") is False):
        return None
    for h, p in enumerate(series):
        if (p["ts"] != f"{day}T{h:02}:00:00+09:00" or p.get("provisional") or p.get("finalized") is False
                or p.get("actualSource") not in (None, "observed", "observed_legacy")
                or not 1000 <= (p.get("actualMw") or 0) <= 100000):
            return None
    return [p["actualMw"] for p in series]


def calibration(out, cutoff):
    # .etl_state and actual files are already finalized before this run's weather/input cutoff.
    ok = set(json.loads((out / ".etl_state.json").read_bytes())["okDates"])
    errors, manifests = [], {}
    for lag in range(1, HISTORY + 1):
        d = cutoff.date() - timedelta(days=lag)
        if d < FIRST or str(d) not in ok or not d0_long.allowed(d):
            continue
        folder = out / ROOT / str(d)
        observed = _confirmed(out, str(d))
        if not observed:
            continue
        origins = []
        # Only take prior forecasts attested by a later receipt's restored Git tip.
        proved = {}
        for path in sorted(folder.glob("*.json"), reverse=True):
            if not 7 <= int(path.stem[9:11]) <= 23:
                continue
            r = read(path)
            if moment(r["sealedAt"]) >= cutoff:
                continue
            if r["parent"]:
                mark = commit_time(r["parentProof"])
                if mark >= moment(r["issue"]):
                    raise ValueError("future parent")
                proved[r["parent"]] = mark, r["parentHash"]
            at, check = proved.get(r["id"], (None, None))
            if at and check != digest(r):
                raise ValueError("foreign parent")
            if not at or not moment(r["sealedAt"]).replace(microsecond=0) <= at < cutoff:
                continue
            for hour, p in r["points"].items():
                h = int(hour)
                if p["eligible"] and at < moment(r["issue"]).replace(hour=h, minute=0, second=0, microsecond=0):
                    errors.append(abs(p["predicted"] - observed[h]))
                    origins.append([r["id"], h, p["predicted"]])
        if origins:
            manifests[str(d)] = digest([origins, observed])
    n = len(errors)
    result = dict(status="insufficient_history", cutoff=cutoff.isoformat(), rows=n, days=len(manifests),
                  sources=digest(manifests))
    if n:
        errors.sort()
        result.update(status="calibrated" if n >= MIN_ROWS and len(manifests) >= MIN_DAYS else "provisional",
                      radii=[errors[min(n, math.ceil((n+1)*q))-1] for q in (.95, .99)])
    return result


def estimate(issue, series, raw, observations, prior, last, bounds, profile, reason=None):
    j = max(observations, default=-1)
    anchor = prior.get(j)
    fresh = j > last
    points = {}
    for h in range(issue.hour+1, 24):
        lead = h - issue.hour
        test = h in WINDOW and lead in (1, 2)
        a = series[h]
        base = y = float(a["forecastMw"])
        old = prior.get(h)
        reason_h = reason if test else None
        limited, proposed = False, None
        if test and not reason_h:
            y, proposed, limited = revise(base, raw[h], old, anchor, fresh, observations[j], h-j,
                                          bounds[0][h], bounds[1][h])
            if proposed is None:
                reason_h = "missing_prestart"
        width = [a[k] for k in BANDS]
        if test and "radii" in profile:
            width = [round(max(0, y+sign*v), 1) for v in profile["radii"] for sign in (-1, 1)]
        elif test:
            width = [round(max(0, w + y-base), 1) for w in width]
        points[str(h)] = dict(predicted=y, p95Lower=width[0], p95Upper=width[1],
                              p99Lower=width[2], p99Upper=width[3], baseline=base, raw=raw[h],
                              eligible=test, changed=y != base, lead=lead, source=old and old["source"],
                              proposed=proposed, limited=limited, correction=round(y-base, 1),
                              fallback=bool(reason_h), reason=reason_h)
    return points


def _compute(out, r, snap, audit, weather, cfg, received):
    t = moment(r["issue"])
    day, cutoff = t.date(), moment(r["cutoff"])
    if day < FIRST:
        r.update(status="prestart")
        return
    if not d0_long.allowed(day) or audit.get("longServed") is not True:
        holiday = issue_audit.START <= day <= issue_audit.END
        r.update(status="holiday" if holiday else "inactive")
        return
    if (audit["versions"]["J10W"] != d0_long.POLICY or audit["curves"]["J10W"] != snap["series"]
            or audit["curves"]["official"] != snap["series"] or audit["snapshot"] != digest(snap)
            or audit["inputCutoff"] != r["cutoff"] or moment(audit["generatedAt"]) != t):
        raise ValueError("comparison")
    folder = out / ROOT / str(day)
    try:
        prior, last, parent = restore(folder, t, r["parentProof"], out / issue_audit.ROOT / str(day))
        if parent and parent["status"] not in {"inactive", "holiday", "no_audit"}:
            r.update(parent=parent["id"], state="restored", parentHash=digest(parent))
        else:
            prior, last = {}, -1
    except Exception:
        prior, last, parent = {}, -1, None
        r.update(state="recovered")

    obs = {int(k): v for k, v in audit.get("observations", {}).items()}
    j = max(obs, default=-1)
    if (j >= cutoff.hour or cutoff.date() != day or cutoff > t
            or any(h < 0 or not math.isfinite(v) or v <= 0 for h, v in obs.items())):
        raise ValueError("observations")
    active = any(h in WINDOW for h in [t.hour+1,t.hour+2])
    anchor = prior.get(j)
    stamp = received.isoformat() if received and received.replace(microsecond=0) <= cutoff else None
    if (not stamp and parent and parent.get("j") == j and parent.get("actual") == obs.get(j)):
        stamp = parent.get("receivedAt")
    r.update(j=j, actual=obs.get(j), receivedAt=stamp, observedBy=r["cutoff"], fresh=j > last,
             anchor=anchor and anchor["source"], previousOwn=anchor and anchor["predicted"],
             previousOfficial=anchor and anchor["baseline"],
             innovation=(obs[j]-anchor["predicted"]) if anchor else None)
    reason = None
    raw, bounds = [None]*24, None
    try:
        raw = [float(p["forecastMwByStage"]["raw_lgbm"]) for p in snap["forecastBuild"]["series"]]
        if len(raw) != 24 or not all(map(math.isfinite, raw)):
            raise ValueError("raw")
    except (KeyError, TypeError, ValueError):
        raw, reason = [None]*24, "raw_gap"
    if active:
        if j < 2 or set(obs) != set(range(j+1)) or j < last:
            reason = "observations_gap"
        elif "input" in audit["errors"] or not audit.get("tempCFromPrevious01") or weather is None:
            reason = "weather_gap"
        elif not reason:
            try:
                bounds = limits(day, weather, cfg, obs, j)
            except Exception:
                reason = "guard_unavailable"
        try:
            r["interval"] = calibration(out, cutoff)
        except Exception:
            r["interval"]["error"] = "history_unavailable"
    if r["state"] == "recovered":
        reason = "state_gap"
    points = estimate(t, audit["curves"]["official"], raw, obs, prior, last, bounds, r["interval"], reason)
    changed = {int(h) for h, p in points.items() if p["changed"]}
    status = ("recovered" if r["state"] == "recovered" else
              "missing_input" if reason else "ok" if active else "outside_window")
    r.update(status=status, points=points, resume=sorted(h+1 for h in changed if h+1 not in changed and h<23))


def record(out, snap, cfg, weather, times, received=None, *, clock=lambda: datetime.now(JST)):
    issue = moment(snap["generatedAt"])
    day = str(issue.date())
    if (snap["targetDate"] != day or snap["runType"] not in {"etl", "intraday"}
            or issue.date() > LAST or issue.date() < FIRST-timedelta(days=1)):
        return None
    folder = out / ROOT / day
    stem = issue.strftime("%Y%m%d-%H%M%S-%f")
    path = folder / (stem+".json")
    if path.exists():
        if read(path)["snapshot"] != digest(snap):
            raise ValueError("issue conflict")
        return path
    if any(p.stem > stem for p in folder.glob("*.json")):
        raise ValueError("stale run")
    r = dict(version=VERSION, policy=POLICY, day=day, id=stem, issue=issue.isoformat(),
             code=os.getenv("TGEMS_INNOVATION_SHA") or os.getenv("GITHUB_SHA"),
             cutoff=times[0], weatherResponseAt=times[1], snapshot=digest(snap), audit=None,
             run="windows" if os.getenv("TOKYO_GRID_EMS_D1_WRITER") == "windows-etl" else "actions",
             parentProof=os.getenv("TGEMS_INNOVATION_BASE", ""), parent=None, state="reset",
             status="no_audit", points={}, j=-1, interval=dict(status="insufficient_history", cutoff=times[0]))
    try:
        blob = tracking_shadow.read(out / issue_audit.ROOT / day / path.name)
        a = blob["record"]
        r.update(audit=blob["sha256"], official=a["versions"]["official"], tracking=a["tracking"],
                 snapshotBlob=a["snapshotBlob"], serving=a["policy"])
        _compute(out, r, snap, a, weather, cfg, received)
    except Exception as exc:
        r.update(state="unavailable", failure=type(exc).__name__)
    r["calculatedAt"] = clock().isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    if moment(r["calculatedAt"]) < issue:
        raise ValueError("clock regression")
    r["sealedAt"] = clock().isoformat()
    payload = pack(r)
    try:
        with path.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        if read(path)["snapshot"] != r["snapshot"]:
            raise ValueError("concurrent conflict")
    return path


def recovery_check():
    """Exercise receipt authentication, prior-state reconstruction and one own-anchor update."""
    t = datetime(2026, 12, 24, 8, 30, tzinfo=JST)
    stamp = t-timedelta(hours=2)
    proof = "0"*40+":"+str(int(stamp.timestamp()+1))
    r = dict(id="demo", issue=stamp.isoformat(), sealedAt=stamp.isoformat(), state="reset", j=5,
             points={"7":dict(predicted=31000), "9":dict(raw=32100, predicted=32000)})
    state, last, _ = _known([(unpack(pack(r)), proof)], proof, t)
    return last == 5 and revise(32100, 32200, state[9], state[7], True, 31200, 2, 0, 99999)[0] == 32200
