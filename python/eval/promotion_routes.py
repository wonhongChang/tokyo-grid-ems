"""Paired, horizon-local screening, independent of legacy emergency installers."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from math import isfinite

import numpy as np
import pandas as pd

from python.eval.fixed_origin_model_replay import JST, _interval_metrics, _paired_daily_mae_bootstrap
from python.eval.model_validation import _is_non_business_day, _metric_bundle


@dataclass(frozen=True)
class Scope:
    """Predeclare an issue-time subset. Conditions can never inspect outcomes."""
    registered_at: datetime
    months: tuple[int, ...] = ()
    hours: tuple[int, ...] = ()
    non_business: bool | None = None
    max_temp_c: float | None = None
    weather: tuple[str, ...] = ()
    requires_signal: bool = False

    def includes(self, target: date, hour: int, issued: datetime, inputs: dict) -> bool:
        if self.registered_at.tzinfo is None or self.registered_at >= issued:
            raise ValueError("selection rule not registered before evaluation")
        if self.months and target.month not in self.months:
            return False
        if self.hours and hour not in self.hours:
            return False
        if self.non_business is not None and self.non_business != _is_non_business_day(target):
            return False
        if self.max_temp_c is not None or self.weather or self.requires_signal:
            received = pd.Timestamp(inputs.get("receivedAt"))
            if pd.isna(received) or received.tzinfo is None or received > issued:
                return False
        if self.max_temp_c is not None:
            value = inputs.get("temperatureC")
            if type(value) not in (float, int) or not isfinite(value) or value > self.max_temp_c:
                return False
        if self.weather and inputs.get("weather") not in self.weather:
            return False
        return not self.requires_signal or inputs.get("available") is True


def _validate_point(point: dict, intervals: bool) -> None:
    keys = ("p99Lower", "p95Lower", "predicted", "p95Upper", "p99Upper") if intervals else ("predicted",)
    values = [point[k] for k in keys]
    if (not all(isfinite(v) for v in values) or point["predicted"] <= 0
            or values != sorted(values)):
        raise ValueError("invalid prediction or interval")


def _stats(rows: list[dict], intervals: bool) -> dict:
    summary = _metric_bundle(rows)
    # H1/H2 pairs from different issues are not one forecast curve.
    if len({(r["date"], r["issuedAt"]) for r in rows}) > len({r["date"] for r in rows}):
        for part in [summary["overall"], *summary["regimes"].values(), *summary["timeBands"].values()]:
            part["shapeDeltaMaeMw"] = None
    ae = np.array([abs(r["predicted"] - r["actual"]) for r in rows])
    summary.update(
        absoluteErrorSumMw=round(float(ae.sum()), 1),
        p90Mw=float(np.percentile(ae, 90)), p95Mw=float(np.percentile(ae, 95)),
        errorsAtLeast2500Mw=int((ae >= 2500).sum()),
    )
    if intervals:
        summary["intervals"] = _interval_metrics(rows)
    return summary


def screen(rows: list[dict], *, horizon: str, route: str, expected_days: int,
           same_contract: bool = False, scope: Scope | None = None,
           intervals: bool = True) -> dict:
    """Screen one horizon. A pass requests review; this is not a model installer.

    Input is a paired issue ledger; failed challenger inference is an explicit
    null (fallback), never a reason to remove an otherwise valid target.
    """
    if route == "emergency":
        return dict(decision="use_recovery_gate", reasons=["existing_exact_artifact_checks_required"])
    if route not in {"refresh", "general"} or (route == "refresh" and not same_contract):
        raise ValueError("invalid route or mismatched refresh contract")
    if expected_days <= 0 or not horizon:
        raise ValueError("expected cohort required")
    baseline, served, active, seen = [], [], [], set()
    for row in rows:
        day, hour, at = row["date"], row["hour"], pd.Timestamp(row["issuedAt"])
        target = pd.Timestamp(day, tz=JST) + pd.Timedelta(hours=hour)
        key = (day, hour, at)
        if (row["horizon"] != horizon or not 0 <= hour < 24 or at.tzinfo is None
                or at >= target or key in seen or not row["originSha"]
                or not isfinite(row["actual"]) or row["actual"] <= 0):
            raise ValueError("invalid, late, duplicate or mixed-horizon observation")
        local = at.tz_convert(JST)
        if horizon in {"D-1", "D0"} and (day-local.date()).days != int(horizon == "D-1"):
            raise ValueError("wrong calendar horizon")
        if horizon in {"H1", "H2"} and target-local.floor("h") != pd.Timedelta(hours=int(horizon[-1])):
            raise ValueError("wrong hourly horizon")
        seen.add(key)
        enabled = scope is None or scope.includes(day, hour, at, row.get("inputs", {}))
        champion = row["incumbent"]
        candidate = row["challenger"] if enabled else None
        _validate_point(champion, intervals)
        if candidate is not None:
            _validate_point(candidate, intervals)
        common = dict(date=day, hour=hour, issuedAt=at, actual=row["actual"],
                      isNonBusinessDay=_is_non_business_day(day))
        baseline.append({**champion, **common})
        served.append({**(candidate if candidate is not None else champion), **common})
        active.append(candidate is not None)

    days = len({x["date"] for x in baseline})
    used_days = len({x["date"] for x, use in zip(baseline, active) if use})
    if days > expected_days:
        raise ValueError("unexpected extra dates")
    result = dict(policy="paired-v1", route=route, horizon=horizon, days=days, expectedDays=expected_days,
                  scope=asdict(scope) if scope else None, selectedHours=sum(active),
                  fallbackOrOutOfScopeHours=len(active)-sum(active), selectedDays=used_days)
    if not baseline:
        return dict(**result, decision="insufficient", reasons=["no_pairs"])

    inc, new = [_stats(group, intervals) for group in (baseline, served)]
    err = np.array([[r["predicted"] - r["actual"] for r in group] for group in (baseline, served)])
    gain = np.abs(err[0]) - np.abs(err[1])
    drift = np.abs(err[0] - err[1])
    large = drift > 2500
    selected = np.asarray(active)
    denominator = np.abs(err[0]).sum()
    pct = 100 * gain.sum() / denominator if denominator > 0 else 0
    active_base = np.abs(err[0][selected]).sum()
    active_pct = 100 * gain[selected].sum() / active_base if active_base > 0 else 0
    daily = pd.Series(gain, index=[r["date"].isoformat() for r in baseline]).groupby(level=0).mean()
    daily_base = pd.Series(np.abs(err[0]), index=[r["date"] for r in baseline]).groupby(level=0).mean()
    ci = (_paired_daily_mae_bootstrap(baseline, served)
          if daily_base.min() > 0
          else {"valid": False, "reason": "possible_zero_denominator"})
    result.update(
        incumbent=inc, operational=new, maeGainPct=float(pct),
        selectedGainPct=float(active_pct), absoluteErrorSavedMw=float(gain.sum()),
        dailyGainMw=daily.round(2).to_dict(), pairedDaily=ci,
        betterDays=int((daily > 0).sum()), worseDays=int((daily < 0).sum()),
        drift=dict(meanMw=float(drift.mean()), maxMw=float(drift.max()),
                   largeHelped=int((large & (gain > 0)).sum()),
                   largeHarmed=int((large & (gain < 0)).sum()),
                   largeSavedMw=float(gain[large].sum())),
    )
    reasons = []
    if used_days < (14 if route == "refresh" else 21) or days < expected_days * .9:
        return dict(**result, decision="insufficient", reasons=["paired_or_active_days"])
    if pct < 2 or gain.sum() <= 0:
        reasons.append("expected_gain_below_2pct")
    if new["overall"]["rmseMw"] > inc["overall"]["rmseMw"] * 1.05:
        reasons.append("rmse_regression_over_5pct")
    if new["p95Mw"] > inc["p95Mw"] * 1.1:
        reasons.append("tail_regression_over_10pct")
    if new["overall"]["maxErrorMw"] > min(6500, inc["overall"]["maxErrorMw"] + 500):
        reasons.append("maximum_loss_limit")
    for group in ("regimes", "timeBands"):
        for segment, metrics in new[group].items():
            if metrics["hours"] and metrics["maeMw"] > 1.10 * inc[group][segment]["maeMw"]:
                reasons.append(f"{segment}_regression_over_10pct")
    if intervals:
        if new["intervals"]["p95CoveragePct"] < inc["intervals"]["p95CoveragePct"] - 3:
            reasons.append("coverage_loss_over_3pp")
        if new["intervals"]["meanP95WidthMw"] > inc["intervals"]["meanP95WidthMw"] * 1.1:
            reasons.append("width_growth_over_10pct")

    review = []
    if drift.mean() > 900 or large.any():
        review.append("inspect_large_drift_against_actuals")
    if not ci["valid"] or ci["maeRatioCi95Upper"] >= 1:
        review.append("uncertain_daily_gain")
    decision = "hold" if reasons else ("independent_review" if review else "eligible_for_approval")
    return dict(**result, decision=decision, reasons=reasons + review)
