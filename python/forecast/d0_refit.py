"""Pinned D0 weights. The data-branch model remains the D-1 and H1 anchor."""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import math
from datetime import date, datetime
from pathlib import Path

from .d1_component import ARTIFACT as REFERENCE, BASE as POLICY, JST
from . import d0_winter as winter

EDITION = "v14-r2-d0-20261122"
CUTOFF = "2026-11-22"
FIRST_DAY = date(2026, 12, 21)
WEIGHTS = Path(__file__).with_name("d0-20261122.joblib.gz")
COMPRESSED = "6b277e024e0c2c9af3b8ab50b3c269f2b4f92514298460fff5dfb92971a397d3"
ARTIFACT = "b49443e66c1dcc5517aa2a1f33d0f8a860c5f4ec7dfe3811c9727e3d3c555f27"
CONTRACT = "bf26cb87d9e32b659d9274288f463c39d8e66a95d4121f624ed65b76790b6f7c"


def load(config, out_dir=None):
    """Check the exact serialized bytes before allowing joblib to deserialize."""
    import joblib
    from python.eval.model_validation import config_fingerprint
    from .lgbm_model import LGBMForecaster
    from .rolling_interval_calibration import serving_policy_fingerprint

    if config_fingerprint(config) != CONTRACT or serving_policy_fingerprint(config) != POLICY:
        raise ValueError("config_contract")
    if out_dir is not None:
        meta = json.loads((out_dir / ".lgbm_model_meta.json").read_bytes())
        if (meta.get("artifactSha256") != REFERENCE or meta.get("configFingerprint") != CONTRACT
                or hashlib.sha256((out_dir / ".lgbm_model.pkl").read_bytes()).hexdigest() != REFERENCE):
            raise ValueError("reference_contract")
    packed = WEIGHTS.read_bytes()
    if hashlib.sha256(packed).hexdigest() != COMPRESSED:
        raise ValueError("refit_package")
    raw = gzip.decompress(packed)
    if hashlib.sha256(raw).hexdigest() != ARTIFACT:
        raise ValueError("refit_artifact")
    model = joblib.load(io.BytesIO(raw))
    if (not isinstance(model, LGBMForecaster) or not model.is_compatible()
            or config_fingerprint(model.config) != CONTRACT
            or model.interval_version != LGBMForecaster.INTERVAL_VERSION):
        raise ValueError("refit_contract")
    return model


def _validate(rows, day):
    if len(rows) != 24:
        raise ValueError("incomplete_day")
    for hour, row in enumerate(rows):
        ts = datetime.fromisoformat(row["ts"])
        if ts.tzinfo is None or ts != datetime.combine(day, datetime.min.time(), JST).replace(hour=hour):
            raise ValueError("clock_slot")
        lo, lower, y, upper, hi = (row[key] for key in (
            "p99LowerMw", "p95LowerMw", "forecastMw", "p95UpperMw", "p99UpperMw"))
        if not (0 <= lo <= lower <= y <= upper <= hi and 1000 <= y <= 100000 and math.isfinite(hi)):
            raise ValueError("point_or_band")


def _digest(issued, served, reference):
    content = [EDITION, ARTIFACT, REFERENCE, POLICY, issued, served, reference]
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def _winter_digest(issued, served, reference, baseline, frozen):
    parts = [winter.EDITION, winter.ARTIFACT, ARTIFACT, REFERENCE, POLICY,
             issued, served, reference, baseline, frozen]
    return hashlib.sha256(json.dumps(parts, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def attach(payload, reference, issued, frozen, *, baseline=None):
    day = date.fromisoformat(payload["date"])
    selected = winter.ARTIFACT if baseline is not None else ARTIFACT
    version = winter.EDITION if baseline is not None else EDITION
    if (day < FIRST_DAY or datetime.fromisoformat(issued).astimezone(JST).date() != day
            or payload["date"] != reference["date"]
            or payload["model"]["artifactSha256"] != selected
            or reference["model"]["artifactSha256"] != REFERENCE
            or payload["servingPolicyFingerprint"] != POLICY or reference["servingPolicyFingerprint"] != POLICY):
        raise ValueError("issue_contract")
    _validate(payload["series"], day)
    _validate(reference["series"], day)
    payload["model"].update(version=version, trainingCutoff=CUTOFF)
    payload["d0Refit"] = dict(
        version=version, issuedAt=issued, referenceSha256=REFERENCE,
        referenceSeries=reference["series"], preservedHours=sorted(frozen),
        comparisonSha256=_digest(issued, payload["series"], reference["series"]),
    )
    if baseline is not None:
        if (baseline["date"] != payload["date"] or baseline["model"]["artifactSha256"] != ARTIFACT
                or baseline["servingPolicyFingerprint"] != POLICY or not winter.FIRST_DAY <= day <= winter.LAST_DAY
                or baseline["intervalCalibration"]["issuedAt"] != issued):
            raise ValueError("winter_control")
        _validate(baseline["series"], day)
        payload["d0Refit"].update(
            baselineSha256=ARTIFACT, baselineSeries=baseline["series"],
            comparisonSha256=_winter_digest(issued, payload["series"], reference["series"],
                                           baseline["series"], sorted(frozen)))


def reference_rows(doc):
    """Require an intact, same-issue comparison. Never treat selected B as A."""
    data = doc["d0Refit"]
    if "j10" in data or "longSha256" in data:
        from .d0_long import control
        return reference_rows(control(doc))
    issued = data["issuedAt"]
    at = datetime.fromisoformat(issued)
    day = date.fromisoformat(doc.get("targetDate") or doc["date"])
    rows = data["referenceSeries"]
    heat = doc["model"]["artifactSha256"] == winter.ARTIFACT
    version = winter.EDITION if heat else EDITION
    if heat:
        if not winter.FIRST_DAY <= day <= winter.LAST_DAY or data["baselineSha256"] != ARTIFACT:
            raise ValueError("winter_identity")
        _validate(data["baselineSeries"], day)
        proof = _winter_digest(issued, doc["series"], rows, data["baselineSeries"], data["preservedHours"])
        if "tracking" in doc["model"] or "tracking" in data or "trackingSha256" in data:
            from .d0_tracking import verify
            verify(doc, proof)
    else:
        if doc["model"]["artifactSha256"] != ARTIFACT or "baselineSeries" in data:
            raise ValueError("unknown_refit")
        proof = _digest(issued, doc["series"], rows)
        if "baselineCarry" in data:
            _validate(data["baselineCarry"], day)
            proof = _carry_digest(proof, data["baselineCarry"], data["preservedHours"])
    if (doc["model"]["version"] != version
            or doc["model"]["trainingCutoff"] != CUTOFF or data["version"] != version
            or doc["servingPolicyFingerprint"] != POLICY or data["referenceSha256"] != REFERENCE
            or at.tzinfo is None or at.astimezone(JST).date() != day or day < FIRST_DAY
            or doc.get("generatedAt", issued) != issued
            or data["comparisonSha256"] != proof):
        raise ValueError("comparison_contract")
    _validate(rows, day)
    return rows


def verified_pair(native, snapshot):
    if (native["series"] != snapshot["series"] or native.get("d0Refit") != snapshot.get("d0Refit")
            or native["model"] != snapshot["model"] or native["date"] != snapshot["targetDate"]
            or native["servingPolicyFingerprint"] != snapshot["servingPolicyFingerprint"]):
        raise ValueError("refit_snapshot")
    return reference_rows(snapshot)


def legacy_rows(doc):
    if "d0Refit" in doc:
        return reference_rows(doc)
    if "d0Carry" not in doc:
        return doc.get("series", [])
    carry = doc["d0Carry"]
    rows = carry["referenceSeries"]
    if (doc["model"]["artifactSha256"] != REFERENCE or doc["servingPolicyFingerprint"] != POLICY
            or carry["digest"] != _digest(doc["date"], doc["series"], rows)):
        raise ValueError("carry_contract")
    _validate(rows, date.fromisoformat(doc["date"]))
    return rows


def baseline_rows(doc):
    """Only B's own values feed its shadow history during winter service."""
    if "d0Refit" in doc:
        reference_rows(doc)
        if doc["model"]["artifactSha256"] in (winter.ARTIFACT, winter.LONG):
            return doc["d0Refit"]["baselineSeries"]
        if "baselineCarry" in doc["d0Refit"]:
            return doc["d0Refit"]["baselineCarry"]
    return doc["series"]


def _carry_digest(proof, rows, locked):
    return hashlib.sha256(json.dumps(["B-carry", proof, rows, locked], sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def keep_baseline(previous, published):
    """On rollback, retain B's own frozen values for the next day's residual."""
    if previous.get("date") != published["date"] or "d0Refit" not in previous:
        return
    data = published["d0Refit"]
    frozen = data["preservedHours"]
    if not frozen:
        return
    prior = baseline_rows(previous)
    rows = [prior[i] if i in frozen else p for i, p in enumerate(published["series"])]
    if rows != published["series"]:
        data["baselineCarry"] = rows
        data["comparisonSha256"] = _carry_digest(data["comparisonSha256"], rows, frozen)


def keep_control(previous, published, frozen):
    """An OFF run can have frozen B points even though its new values use A."""
    if not frozen or previous["date"] != published["date"] or published["model"].get("artifactSha256") != REFERENCE:
        return
    prior = legacy_rows(previous)
    points = published["series"]
    rows = [prior[i] if i in frozen else p for i, p in enumerate(points)]
    if rows != points:
        published["d0Carry"] = dict(referenceSeries=rows, digest=_digest(published["date"], points, rows))


def retained_comparison(root, day, actual):
    """Last retained pre-start generation per target, not a Pages delivery proof."""
    if day < str(FIRST_DAY) or actual["date"] != day:
        return None
    if day not in json.loads((root / ".etl_state.json").read_bytes())["okDates"]:
        return None
    truth = {r["ts"]: r["actualMw"] for r in actual["series"]
             if r.get("actualSource") == "observed" and r.get("actualMw") is not None}
    if len(truth) != 24 or len(actual["series"]) != 24:
        return None
    by_target = {}
    version = EDITION
    for path in sorted((root / "forecast_snapshots" / day).glob("*.json")):
        snap = json.loads(path.read_bytes())
        if snap.get("targetDate") != day or "d0Refit" not in snap:
            continue
        reference = reference_rows(snap)
        estimates = snap["series"]
        if snap["model"]["artifactSha256"] in (winter.ARTIFACT, winter.LONG):
            # Never pool B vs A with winter vs B on switch/rollback days.
            if version != winter.EDITION:
                by_target.clear()
                version = winter.EDITION
            reference = snap["d0Refit"]["baselineSeries"]
            if "tracking" in snap["model"]:
                # The existing operations report compares T vs B, not W vs B.
                estimates = snap["d0Refit"]["tracking"]["winterSeries"]
        elif version == winter.EDITION:
            continue
        issued = datetime.fromisoformat(snap["generatedAt"])
        for h, (p, a) in enumerate(zip(estimates, reference, strict=True)):
            key = p["ts"]
            if (key != a["ts"] or key not in truth or h in snap["d0Refit"]["preservedHours"]
                    or issued >= datetime.fromisoformat(key)):
                continue
            if key not in by_target or issued > by_target[key][0]:
                by_target[key] = (issued, abs(p["forecastMw"]-truth[key]),
                                  abs(a["forecastMw"]-truth[key]), snap["d0Refit"]["comparisonSha256"])
    if not by_target:
        return None
    n = len(by_target)
    return dict(version=version, sampleTargets=n, basis="last_retained_refit_before_start",
                refitMaeMw=round(sum(x[1] for x in by_target.values()) / n, 1),
                referenceMaeMw=round(sum(x[2] for x in by_target.values()) / n, 1),
                evidence=[dict(ts=t, issuedAt=x[0].isoformat(), comparisonSha256=x[3])
                          for t, x in sorted(by_target.items())])
