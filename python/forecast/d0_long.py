"""Conditional winter D0 issue. T keeps its original proof, controls and W policy."""
from __future__ import annotations

import json
from copy import deepcopy
from datetime import date

from . import d0_refit as refit, d0_tracking as tw, d0_winter as winter
from .hourly_next import digest, moment

FIRST = date(2026, 12, 22)
VERSION = "J10+W/1"
POLICY = digest([VERSION, winter.LONG, tw.W, refit.POLICY, "J10-preW-carry:own-width"])


def allowed(day):
    return FIRST <= day <= winter.LAST_DAY and not date(2026,12,28) <= day <= date(2027,1,8)


def proof(doc, info):
    return digest([POLICY, doc["d0Refit"]["comparisonSha256"], doc["d0Refit"]["issuedAt"],
                   doc["model"], doc["series"], info])


def control(doc):
    """Validate the selected points before unwrapping the checksummed T issue."""
    if ("newYearPolicy" in doc["model"] or "newYear" in doc["d0Refit"]
            or "newYearSha256" in doc["d0Refit"]):
        from . import d0_newyear
        doc = d0_newyear.control(doc)
    data = doc["d0Refit"]
    info = data["j10"]
    day = moment(data["issuedAt"]).date()
    served = info["served"]
    if (info["policy"] != POLICY or info["artifact"] != winter.LONG or
            info["twModel"]["artifactSha256"] != winter.ARTIFACT or
            type(served) is not bool or (served and not allowed(day)) or
            (served and (doc["model"]["artifactSha256"] != winter.LONG
                         or doc["model"]["version"] != winter.LONG_VERSION
                         or doc["model"]["tracking"] != info["status"])) or
            (not served and doc["model"] != info["twModel"]) or
            doc["series"] != info["longSeries" if served else "twSeries"] or
            data["longSha256"] != proof(doc, info)):
        raise ValueError("invalid_long_contract")
    for name in ("preW", "longSeries", "twSeries"):
        refit._validate(info[name], day)
    original = {**doc, "model": info["twModel"], "series": info["twSeries"],
                "d0Refit": {k:v for k,v in data.items() if k not in ("j10","longSha256")}}
    for key in ("peak", "intervalCalibration"):
        original.pop(key, None)
        if key in info["twMetadata"]:
            original[key] = info["twMetadata"][key]
    return original


def own(doc, *, carry=False):
    if "j10" not in doc.get("d0Refit", {}):
        return []
    refit.reference_rows(doc)
    entry = doc["d0Refit"]["j10"]
    return [r for i,r in enumerate(entry["preW"]) if not carry or i not in entry["unissued"]]


def pair(out, candidate, diag, result, incumbent_diag, cache, mode):
    """No mutation before verification. Return the selected issue and its matching diagnostics."""
    _, name, original = result
    data = original["d0Refit"]
    stamp = data["issuedAt"]
    t = moment(stamp)
    day = t.date()
    if (original["model"]["artifactSha256"] != winter.ARTIFACT or
            data["tracking"]["status"].startswith("fallback") or data["tracking"]["status"] == "off"):
        raise ValueError("no_parallel_control")
    refit.reference_rows(original)
    long_doc, long_diag = deepcopy((candidate[2], diag))
    if (long_doc["model"]["artifactSha256"] != winter.LONG or
            long_doc["intervalCalibration"]["issuedAt"] != stamp or
            long_doc["servingPolicyFingerprint"] != refit.POLICY):
        raise ValueError("long_candidate_contract")
    obs = json.loads((out/"actual"/f"{day}.json").read_bytes())
    observed = tw.inputs(obs, long_diag, t)
    frozen = set(data["preservedHours"])
    if frozen != set(observed):
        raise ValueError("long_observed")
    history = list(long_doc["series"])
    unissued = []
    if frozen:
        old = json.loads((out/"forecast"/f"{day}.json").read_bytes())
        if old["date"] != str(day) or ("d0Refit" in old and moment(old["d0Refit"]["issuedAt"]) >= t):
            raise ValueError("late_history")
        prior = own(old)
        unissued = old["d0Refit"]["j10"]["unissued"] if prior else sorted(frozen)
        for h in frozen:
            # Do not insert a different model's points into J10's carry series.
            if prior:
                history[h] = prior[h]
            long_doc["series"][h] = original["series"][h]
    predictions, status = tw.estimate(t, history, observed, cache)
    tw.overlay(long_doc, predictions, long_diag)
    long_doc["model"].update(version=winter.LONG_VERSION, trainingCutoff=winter.CUTOFF,
                             tracking=status, trackingPolicy=POLICY, policyVersion=VERSION)
    served = mode == "live" and allowed(day)
    doc = deepcopy(original)
    if served:
        doc.update({key:long_doc[key] for key in ("series","model","intervalCalibration","peak")})
    # Preserve T diagnostics needed by the existing T+W+S ledger even on a J10 day.
    stages = incumbent_diag["hourlyDiagnostics"]
    info = dict(policy=POLICY, artifact=winter.LONG, version=VERSION, served=served,
                status=status, interval=long_doc["intervalCalibration"]["availability"],
                twModel=original["model"], twSeries=original["series"],
                twMetadata={k:original[k] for k in ("peak","intervalCalibration") if k in original},
                twRaw=[row["forecastMwByStage"]["raw_lgbm"] for row in stages],
                twPre=[row["preCalibrationForecastMw"] for row in stages],
                twPost=[row["winterPostMw"] for row in stages],
                unissued=unissued, preW=history, longSeries=long_doc["series"])
    doc["d0Refit"].update(j10=info, longSha256=proof(doc, info))
    refit.reference_rows(doc)
    chosen = long_diag if served else incumbent_diag
    if served:
        chosen["tracking"] = dict(policy=POLICY, status=status)
    print(f"[D0] {VERSION} served={served} W={status} interval={info['interval']}")
    return (list(map(tw.point, doc["series"])), candidate[1] if served else name, doc), chosen, served
