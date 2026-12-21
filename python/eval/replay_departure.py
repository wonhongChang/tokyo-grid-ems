"""Reproduce a Same-day point forecast using only local Git objects.

Usage: python -m python.eval.replay_departure FULL_DATA_ISSUE_SHA [...]
Prints research JSON lines. Never invokes ETL, writes a forecast, or fetches.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
import hashlib
import io
import json
import math
import re
import subprocess

import pandas as pd

from ..forecast.hourly_next import NATIVE, POLICY, moment, observed
from . import demand_departure as dp

TRAINING_TREE = "105312383ef238ba66ce2b32225db374abf975f4"
TRAINING_AVAILABLE = datetime.fromisoformat("2026-08-21T13:42:18+09:00")
TRAINING_CACHE = "92760eca5bed4396020de00588540d1b3cc5ab70c5887b6b264624782e820514"
TRAINING_START = date(2023, 1, 15)
CUTOFF = date(2026, 8, 1)
CACHE = ".hourly_cache.parquet"


def _git(*args: str) -> bytes:
    return subprocess.check_output(["git", "--no-replace-objects", "--no-lazy-fetch", *args])


def _cache(raw: bytes) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(raw), columns=["ts", "actual_mw", "actual_source"])


def fit_baseline() -> dp.Model:
    data = _git("cat-file", "blob", f"{TRAINING_TREE}:{CACHE}")
    if hashlib.sha256(data).hexdigest() != TRAINING_CACHE:
        raise ValueError("Unexpected training cache")
    return dp.fit(_cache(data), start=TRAINING_START, cutoff=CUTOFF)


def replay(model: dp.Model, published: datetime, snapshot: dict, native: dict,
           actual: dict, calibration: dict, cache: pd.DataFrame) -> dict:
    """Use one immutable issue, never the latest file for a historical date."""
    issued = moment(snapshot["generatedAt"])
    day = str(issued.date())
    if issued < TRAINING_AVAILABLE:
        raise ValueError("Training cache was not yet available at issue time")
    if (published.utcoffset() is None or published < issued
            or published.astimezone(dp.JST).date() != issued.date()
            or snapshot["runType"] not in ("intraday", "intraday_refresh", "etl")
            or snapshot["targetDate"] != day
            or not all(doc["date"] == day for doc in (native, actual, calibration))
            or not all(doc["availability"] == "ok" for doc in (actual, native))):
        raise ValueError("Not a regular Same-day issue")
    expected = NATIVE
    if "d0Refit" in native or "d0Refit" in snapshot:
        from ..forecast import d0_refit
        d0_refit.verified_pair(native, snapshot)
        expected = native["model"]["artifactSha256"]  # pinned by verified_pair
        if calibration.get("modelArtifactSha256") != expected:
            raise ValueError("D0 calibration mismatch")
    if (snapshot["series"] != native["series"]
            or any(doc["model"]["artifactSha256"] != expected
                   or doc["servingPolicyFingerprint"] != POLICY for doc in (snapshot, native))
            or not 0 <= (issued - moment(calibration["generatedAt"])).total_seconds() <= 180):
        raise ValueError("Native series, policy or calibration mismatch")

    obs = observed(actual["series"], issued)
    if (obs != observed(calibration["hourlyDiagnostics"], issued)
            or max(obs, default=None) != snapshot["observationSummary"]["lastObservedActualHour"]):
        raise ValueError("Inconsistent observation prefix")
    if len(native["series"]) != 24:
        raise ValueError("Expected 24 hourly points")
    points = {}
    for h, (point, diag) in enumerate(zip(native["series"], calibration["hourlyDiagnostics"], strict=True)):
        start = issued.replace(hour=h, minute=0, second=0, microsecond=0)
        if moment(point["ts"]) != start or moment(diag["ts"]) != start:
            raise ValueError("Misaligned clock slots")
        if start <= published:
            continue
        value = point["forecastMw"]
        if not math.isfinite(value) or value <= 0 or diag["postCalibrationForecastMw"] != value:
            raise ValueError("Invalid comparison point")
        points[h] = value

    midnight = issued.replace(hour=0, minute=0, second=0, microsecond=0)
    prior = cache.ts.between(midnight - timedelta(days=63), midnight, inclusive="left")
    history = dp.daily_load(cache.loc[prior])
    # Audit against the simultaneous control. Do not apply W twice after rollout.
    control = dict(points)
    if "tracking" in native["model"]:
        from ..forecast.d0_tracking import winter_rows
        from ..forecast import d0_long
        baseline = (d0_long.own(native) if native["model"]["artifactSha256"] == d0_long.winter.LONG
                    else winter_rows(native))
        control = {h: baseline[h]["forecastMw"] for h in points}
    estimates = dp.predict(model, issued, obs, history, control)
    return {
        "candidate": dp.MODEL, "cutoffExclusive": str(model.cutoff), "championSha256": expected,
        "generatedAt": issued.isoformat(), "gitAt": published.astimezone(dp.JST).isoformat(),
        "lastObservedHour": max(obs, default=None),
        "points": [{"hour": h, "championMw": value, "controlMw": control[h], "candidateMw": estimates[h]}
                   for h, value in points.items()],
    }


def from_commit(model: dp.Model, commit: str) -> dict:
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("Expected a full data commit SHA")
    # 'git show -s' can prefetch an unrelated diff even with patch output
    # disabled. Read only the commit header, never the author's timestamp.
    header = _git("cat-file", "commit", commit).split(b"\n\n", 1)[0]
    committer, = (line for line in header.splitlines() if line.startswith(b"committer "))
    ts = int(committer.rsplit(b" ", 2)[1])
    published = datetime.fromtimestamp(ts, dp.JST)
    day = str(published.date())
    paths = _git("diff-tree", "--no-commit-id", "--no-renames", "--diff-filter=A", "--name-only", "-r",
                 commit, "--", f"forecast_snapshots/{day}").decode().splitlines()
    snapshots = [p for p in paths if p.endswith(".json") and not p.endswith("/index.json")]
    if len(snapshots) != 1:
        raise ValueError("Expected one newly issued snapshot for the commit date")

    def blob(path: str) -> bytes:
        return _git("cat-file", "blob", f"{commit}:{path}")

    result = replay(model, published, json.loads(blob(snapshots[0])),
                    json.loads(blob(f"forecast/{day}.json")), json.loads(blob(f"actual/{day}.json")),
                    json.loads(blob(f"reports/internal/operational-calibration/{day}.json")),
                    _cache(blob(CACHE)))
    return {"dataCommit": commit, "snapshot": snapshots[0], **result}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commits", nargs="+", help="Full regular issue commit SHA on data")
    args = parser.parse_args()
    model = fit_baseline()
    fingerprints = {j: hashlib.sha256(b.model_to_string().encode()).hexdigest()
                    for j, b in model.boosters.items()}
    for commit in args.commits:
        print(json.dumps({"trainingTree": TRAINING_TREE, "modelHashes": fingerprints,
                          **from_commit(model, commit)}, allow_nan=False))


if __name__ == "__main__":
    main()
