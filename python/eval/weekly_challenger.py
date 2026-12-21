"""Read-only weekly v14 refresh and paired issue-cache replay. Never publish a model."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from datetime import date, timedelta
from importlib.metadata import version
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import yaml

from python.eval.build_v14_candidate import build_candidate, hourly_estimator_fingerprints
from python.eval.fixed_origin_model_replay import (
    JST, ROOT, _actuals, _cache_at, _git, _origin_inference_cache,
)
from python.eval.model_validation import (
    _complete_dates, artifact_sha256, config_fingerprint,
)
from python.eval.promotion_routes import screen
from python.forecast.d1_component import ARTIFACT
from python.forecast import d0_refit
from python.forecast.lgbm_model import LGBMForecaster


def _write(path: Path, value: dict | list) -> None:
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, allow_nan=False, indent=2, default=str)


def _read(repo: Path, sha: str, name: str) -> dict:
    return json.loads(_git(repo, "show", f"{sha}:{name}"))


def _incumbent(repo: Path, sha: str, config: dict) -> tuple[LGBMForecaster, dict]:
    meta = _read(repo, sha, ".lgbm_model_meta.json")
    payload = _git(repo, "show", f"{sha}:.lgbm_model.pkl", binary=True)
    # Data-branch metadata is not a trust anchor for a pickle.
    if (hashlib.sha256(payload).hexdigest() != ARTIFACT or meta["artifactSha256"] != ARTIFACT
            or meta["artifactConfigFingerprint"] != config_fingerprint(config)):
        raise ValueError("unapproved incumbent artifact or feature contract")
    model = joblib.load(io.BytesIO(payload))
    if (not model.is_compatible() or model.interval_version != LGBMForecaster.INTERVAL_VERSION
            or config_fingerprint(model.config) != config_fingerprint(config)):
        raise ValueError("incumbent is not the active v14 contract")
    return model, meta


def _origins(repo: Path, tip: str) -> dict[date, list[tuple[pd.Timestamp, str]]]:
    history = _git(repo, "log", "-720", "--first-parent", "--format=%H%x09%cI%x09%s", tip)
    origins = {}
    for line in history.splitlines():
        sha, stamp, subject = line.split("\t", 2)
        if subject.startswith(("chore: intraday ", "chore: local ETL ", "chore: ETL ")):
            at = pd.Timestamp(stamp).tz_convert(JST)
            origins.setdefault(at.date(), []).append((at, sha))
    return origins


def _last(origins: dict, day: date, start: int, stop: int):
    return max((item for item in origins.get(day, []) if start <= item[0].hour < stop),
               default=None)


def _finalized(repo: Path, sha: str, before: date) -> pd.DataFrame:
    confirmed = {date.fromisoformat(s) for s in _read(repo, sha, ".etl_state.json")["okDates"]}
    cache = _cache_at(repo, sha)
    complete = confirmed.intersection(_complete_dates(cache))
    selected = cache[cache.ts.dt.date.isin(complete) & (cache.ts < pd.Timestamp(before, tz=JST))]
    if selected.empty or (before - selected.ts.max().date()).days > 2:
        raise ValueError(f"stale training/label evidence at {sha}")
    if (not np.isfinite(selected.actual_mw).all() or (selected.actual_mw <= 0).any()
            or not selected.ts.dt.floor("h").equals(selected.ts)):
        raise ValueError(f"invalid actuals at {sha}")
    return selected.copy()


def _fit(repo, origin, champion, config, out, name):
    at, sha = origin
    training = _finalized(repo, sha, at.date())
    print(f"{name}: {sha} through {training.ts.max()} ({len(training)} rows)", flush=True)
    # Never persist job or service configuration in a model artifact.
    model_config = {k: config.get(k, {}) for k in ("forecast", "weather_features", "interval_calibration")}
    candidate = build_candidate(champion, training, model_config)
    path = out / f"{name}.pkl"
    candidate.save(path)
    manifest = dict(
        originSha=sha, capturedAt=at.isoformat(), trainedThrough=training.ts.max().isoformat(),
        trainingHours=len(training), contract=config_fingerprint(config),
        sourceChampion=ARTIFACT, artifactSha256=artifact_sha256(path),
        estimatorSha256=hourly_estimator_fingerprints(candidate),
    )
    _write(out / f"{name}.json", manifest)
    return candidate, manifest


def _points(model, day, cache):
    points = model.predict(day, cache.copy())
    indexed = {pd.Timestamp(x.ts).tz_convert(JST): x for x in points}
    if len(points) != 24 or set(indexed) != set(pd.date_range(day, periods=24, tz=JST, freq="h")):
        raise ValueError(f"invalid forecast timestamps for {day}")
    return {stamp.hour: x for stamp, x in indexed.items()}


def _replay(repo, origins, day, horizon, actual, models, *, refit=None, winter=None, long_window=None):
    # D0 and D-1 each have one fixed issue window. No opportunistic best-of-day pairing.
    lead, start, stop, first = {"D0": (0, 6, 9, 9), "D-1": (1, 15, 18, 0)}[horizon]
    origin = _last(origins, day - timedelta(days=lead), start, stop)
    if origin is None:
        return [], "missing_origin"
    if len(actual) != 24:
        return [], "unconfirmed_actual"
    at, sha = origin
    incumbent_sha = ARTIFACT
    if refit is not None and day >= d0_refit.FIRST_DAY and horizon == "D0":
        issued = _read(repo, sha, f"forecast/{day}.json")
        incumbent_sha = issued.get("model", {}).get("artifactSha256")
        if incumbent_sha in (d0_refit.ARTIFACT, d0_refit.winter.ARTIFACT, d0_refit.winter.LONG):
            d0_refit.reference_rows(issued)
            if pd.Timestamp(issued["d0Refit"]["issuedAt"]) > at:
                return [], "late_refit"
            deployed = winter if incumbent_sha == d0_refit.winter.ARTIFACT else refit
            if incumbent_sha == d0_refit.winter.LONG:
                deployed = long_window
            if deployed is None:
                return [], "missing_incumbent"
            models = (deployed, models[1])
        elif incumbent_sha != ARTIFACT or "d0Refit" in issued:
            return [], "unknown_model"
    cache = _origin_inference_cache(_cache_at(repo, sha), day, at)
    targets = cache[(cache.ts.dt.date == day) & (cache.ts.dt.hour >= first)]
    if (len(targets) != 24-first or not np.isfinite(targets.temp_c).all()
            or not targets.weather_source.str.contains("FORECAST", na=False).all()):
        return [], "missing_forecast_weather"
    forecasts = [_points(model, day, cache) for model in models]
    rows = []
    for hour in range(first, 24):
        row = dict(date=day, hour=hour, actual=actual[hour],
                   issuedAt=at.isoformat(), originSha=sha, horizon=horizon, incumbentSha=incumbent_sha)
        for name, values in zip(("incumbent", "challenger"), forecasts, strict=True):
            p = values[hour]
            row[name] = dict(predicted=p.forecast_mw, p95Lower=p.p95_lower_mw, p95Upper=p.p95_upper_mw,
                             p99Lower=p.p99_lower_mw, p99Upper=p.p99_upper_mw)
        rows.append(row)
    return rows, None


def run(repo: Path, ref: str, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=False)
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    tip = _git(repo, "rev-parse", "--verify", "--end-of-options", ref+"^{commit}")
    origins = _origins(repo, tip)
    now = pd.Timestamp(_git(repo, "show", "-s", "--format=%cI", tip)).tz_convert(JST)
    weekday = config["model_promotion"]["retrain_weekday"]
    monday = now.date() - timedelta(days=(now.weekday() - weekday) % 7)
    anchor = monday - timedelta(days=28)
    latest, prior = [_last(origins, d, 7, 11) for d in (monday, anchor)]
    if not latest or not prior:
        raise ValueError("missing Monday training snapshot")
    champion, meta = _incumbent(repo, tip, config)
    if pd.Timestamp(meta["promotedAt"]) > prior[0]:
        raise ValueError("incumbent not yet active at replay anchor")
    age = (monday - date.fromisoformat(meta["trainingCutoff"])).days
    if age > 56:
        print(f"::warning::D-1/reference training cutoff is {age} days old; review required")
    # The current refit cannot inherit its predecessor's scores.
    _, fresh = _fit(repo, latest, champion, config, out, "latest")
    candidate, held = _fit(repo, prior, champion, config, out, "evaluated")
    labels = _finalized(repo, latest[1], monday)
    report = dict(
        schema="weekly-challenger/1", status="screen_only",
        scope="paired Git-cache proxy, not as-served raw or post",
        limitations=["target-day demand masked", "no native weather correction or intraday injection",
                     "commit time is not publication time", "native replay required before adoption"],
        dataSha=tip, codeSha=_git(ROOT, "rev-parse", "HEAD"), incumbent=ARTIFACT,
        versions={p: version(p) for p in ("lightgbm", "numpy", "pandas", "scikit-learn", "jpholiday")},
        cutoff=meta["trainingCutoff"], cutoffAgeDays=age, ageAlert=age > 56,
        latest=dict(**fresh, status="pending_forward_labels"),
        evaluated=held, labelSha=latest[1], automaticPromotion=False, horizons={},
    )
    refit = d0_refit.load(config) if monday > d0_refit.FIRST_DAY else None
    winter = d0_refit.winter.load(config) if monday > d0_refit.winter.FIRST_DAY else None
    long_window = d0_refit.winter.load(config, long_window=True) if monday > date(2026,12,22) else None
    for horizon in ("D0", "D-1"):
        rows, missing = [], {}
        for i in range(1, 28):
            day = anchor + timedelta(days=i)
            paired, reason = _replay(repo, origins, day, horizon, _actuals(labels, day),
                                     (champion, candidate), refit=refit, winter=winter, long_window=long_window)
            if reason:
                missing[str(day)] = reason
            rows.extend(paired)
        _write(out / f"{horizon}.json", rows)
        changed_inputs = any(r["incumbentSha"] in (d0_refit.winter.ARTIFACT, d0_refit.winter.LONG) for r in rows)
        result = screen(rows, horizon=horizon, route="general" if changed_inputs else "refresh", expected_days=27,
                        same_contract=held["contract"] == config_fingerprint(champion.config))
        by_artifact = {}
        for key in sorted({r["incumbentSha"] for r in rows}):
            cutoff = {d0_refit.ARTIFACT: d0_refit.CUTOFF,
                      d0_refit.winter.ARTIFACT: d0_refit.winter.CUTOFF,
                      d0_refit.winter.LONG: d0_refit.winter.CUTOFF}.get(key, meta["trainingCutoff"])
            days_old = (monday - date.fromisoformat(cutoff)).days
            by_artifact[key] = dict(hours=sum(r["incumbentSha"] == key for r in rows),
                                    cutoff=cutoff, ageDays=days_old, ageAlert=days_old > 56)
            if days_old > 56 and key != ARTIFACT:
                print(f"::warning::{horizon} refit training cutoff is {days_old} days old")
        report["horizons"][horizon] = dict(**result, missingDates=missing, status="screen_only",
                                            comparedWith=by_artifact)
        if missing:
            print(f"::warning::{horizon}: {len(missing)} excluded dates; see report.json")
        print(horizon, result["decision"], result["reasons"], flush=True)
    _write(out / "report.json", report)
    if any(item["decision"] == "insufficient" for item in report["horizons"].values()):
        raise RuntimeError("incomplete paired evaluation; inspect report.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.repo, args.ref, args.out)


if __name__ == "__main__":
    main()
