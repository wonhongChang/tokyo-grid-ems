"""Compile SD-Pulse L coefficients and a dated research bank into a compact H1 artifact.

Offline only. Inputs are a frozen training bundle; no registry writes or network.
Only model coefficients, standardized neighbors and scalar lookup terms ship.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import date, datetime
from pathlib import Path

import numpy as np

WEEK = "2026-12-13"
REF = "9f135c4e581c54cdbb88244fd5a188d4619c79ad"
PROVIDER_SHA256 = "e1dc57af7c1e13ba3ebe81d9e158498a2f798f1f9614fab15fa2727aca8dc50c"


def signature(row):
    day = date.fromisoformat(row["day"])
    phase = 2 * math.pi * (day.timetuple().tm_yday - 1) / 365.25
    t, h, k = np.array(row["temp"])[[0, 2, 3]]
    y = np.array(row["obs"])
    return np.r_[math.cos(phase), math.sin(phase), int(day.weekday() == 5),
                 y[-1], y[-6:] - y[-1], np.diff(y[-4:]), h-t, k-t,
                 np.maximum(18-np.array([t, h, k]), 0).mean()]


def compile_bank(rows, labels, archive, w, m):
    # All terms in the kernel distance use their original scales. A block's
    # mean squared distance is the sum after dividing by sqrt(block width).
    x = np.stack([signature(row) for row in rows])
    mu, sd = x.mean(axis=0), x.std(axis=0)
    sd[:3] = 1
    sd[sd == 0] = 1
    tail = min(m, 6)
    sd[4:4+tail] *= np.sqrt(tail)
    sd[4+tail:-3] *= np.sqrt(min(m-1, 3))
    sd[-3:] = np.maximum(sd[-3:], 1)
    sd[-3:-1] *= np.sqrt(2)
    normalized = (x - mu) / sd
    terms = []
    for row in rows:
        key = row["day"]
        last = row["obs"][-1]
        ramp = labels[key][m:m+3] - last
        pulse = np.array([archive[key][m*60+n] for n in range(0, 60, 5)]) - last
        avg = pulse.cumsum() / np.arange(1, 13)
        # Merge the analog H1 anchor and the L ridge terms that depend on
        # the same neighbors; store neither raw trajectories nor the H2 output.
        terms.append(ramp[1] + ramp @ w[6:9] - pulse * w[11] - avg * w[12])
    return dict(mean=mu.tolist(), scale=sd.tolist(), centers=normalized.tolist(),
                contributions=np.asarray(terms).tolist())


def compile_level(training):
    fold, source, thermal, models, labels, archive = training
    params = models["L"]
    if fold["ref"] != REF or fold["last"] != "2026-12-11" or max(labels) != fold["last"]:
        raise ValueError("unexpected training snapshot")
    coef = np.asarray(params["beta"])[:, 1]
    w = coef[1:] / params["scale"]
    intercept = coef[0] - w @ params["mu"]
    groups, thermal_coef = {}, {}
    for m in range(3, 22):
        for work in (False, True):
            ids = fold["donorGroups"].get(str((m+2, work)), [])
            if len(ids) < 6:
                continue
            rows = [source[key] for key in ids]
            days = [r["day"] for r in rows]
            if sorted(set(days)) != days or not all(
                r["day"] in labels and r["h"] == m+2 and r["work"] == work
                and len(r["obs"]) == m == datetime.fromisoformat(r["issue"]).hour
                and r["issue"] <= r["pub"] <= fold["cutoff"] for r in rows
            ):
                raise ValueError("invalid or future donor")
            groups[f"{m}:{int(work)}"] = compile_bank(rows, labels, archive, w, m)
            # Thermal's pooled + hour-specific ridge projected onto L's H1.
            b = np.asarray(thermal).reshape(20, 16, 2)
            thermal_coef[str(m)] = ((b[0]+b[m-2]) @ np.array([1+w[9], w[10]])).tolist()
    return dict(model="SD-Pulse-L/1", week=WEEK, trainingThrough=fold["last"],
                trainingRef=REF, lagMinutes=10, intercept=float(intercept),
                direct=np.r_[w[:6], w[11:]].tolist(), thermal=thermal_coef, banks=groups)


def export(bundle, dest):
    # The pinned reader also verifies the original local-only training bundle.
    import runpy
    if hashlib.sha256(bundle.read_bytes()).hexdigest() != PROVIDER_SHA256:
        raise ValueError("unexpected training provider")
    reader = runpy.run_path(str(bundle), run_name="release_reader")
    reader["seal"]()
    with reader["src"].prev_store() as db:
        training = reader["prep"](db)
    model = compile_level(training)
    raw = json.dumps(model, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    with dest.open("xb") as fp:
        fp.write(raw)
    print(hashlib.sha256(raw).hexdigest(), len(raw))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("provider", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    export(args.provider, args.out)
