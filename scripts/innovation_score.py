"""Private, read-only paired scorecard for the frozen N3 shadow. No installation path."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from math import isfinite
from statistics import fmean

import numpy as np

from python.eval.fixed_origin_model_replay import JST, _interval_metrics
from python.eval.promotion_routes import _validate_point, screen
from python.forecast import d0_long
from python.forecast.business_calendar import nonworking

START = date(2026, 12, 24)
DAY = timedelta(days=1)
MODELS = ("A", "N3")


def _jst(value):
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise ValueError("timezone required")
    return at.astimezone(JST)


def _validated(rows, as_of):
    seen, targets, origins = set(), {}, {}
    for r in rows:
        day, at, hour = date.fromisoformat(r["day"]), _jst(r["issue"]), r["h"]
        published = _jst(r["gitAt"])
        if (day < START or day > as_of or not d0_long.allowed(day)
                or type(hour) is not int or not 0 <= hour < 24
                or day != at.date() or published < at.replace(microsecond=0) or published.date() != day
                or published.hour >= hour or not r["sha"]
                or (day, hour, at) in seen or origins.setdefault(at, r["sha"]) != r["sha"]):
            raise ValueError("invalid, duplicate, late or out-of-scope issue")
        seen.add((day, hour, at))
        for model in MODELS:
            _validate_point(r[model], True)
        measurements = (r["actual"], r.get("temp"), r.get("sun"))
        if (not all(v is None or isfinite(v) for v in measurements)
                or r["actual"] is None or r["actual"] <= 0
                or (r.get("sun") is not None and not 0 <= r["sun"] <= 1)
                or targets.setdefault((day, hour), measurements) != measurements):
            raise ValueError("invalid or mismatched target observations")
        changed = r["A"]["predicted"] != r["N3"]["predicted"]
        near = 9 <= hour <= 15 and hour - at.hour in (1, 2)
        if (type(r["fallback"]) is not bool or type(r["calibrated"]) is not bool
                or r["eligible"] is not near or r["changed"] is not changed
                or (changed and (not near or r["fallback"]))):
            raise ValueError("policy, fallback or changed flag mismatch")
        yield dict(r, date=day, at=at, lead=hour-at.hour, target=(day, hour))


def _groups(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[row[key]].append(row)
    return groups


def _ae(r, model):
    return abs(r[model]["predicted"] - r["actual"])


def _accuracy(rows):
    targets = _groups(rows, "target")
    result = dict(rows=len(rows), targets=len(targets), days=len({r["day"] for r in rows}))
    if not rows:
        return dict(**result, A=None, N3=None, status="no_pairs")
    result["status"] = "sparse" if result["days"] < 3 else "descriptive"
    daily = defaultdict(list)
    for group in targets.values():
        daily[group[0]["day"]].append(fmean(_ae(r, "A") - _ae(r, "N3") for r in group))
    gains = {day: fmean(values) for day, values in daily.items()}
    result.update(betterDays=sum(g > 0 for g in gains.values()), worseDays=sum(g < 0 for g in gains.values()),
                  tiedDays=sum(g == 0 for g in gains.values()))
    actuals = np.array([r["actual"] for r in rows], dtype=float)
    for model in MODELS:
        errors = np.array([r[model]["predicted"] for r in rows]) - actuals
        ae = np.abs(errors)
        p90, p95, p99 = np.percentile(ae, (90, 95, 99)).tolist()
        result[model] = dict(
            rowMaeMw=float(ae.mean()),
            targetMaeMw=fmean(fmean(_ae(r, model) for r in group) for group in targets.values()),
            biasMw=float(errors.mean()), rmseMw=float(np.sqrt(np.square(errors).mean())),
            mapePct=float((ae / actuals).mean() * 100), wapePct=float(ae.sum() / actuals.sum() * 100),
            p90Mw=p90, p95Mw=p95, p99Mw=p99, maxMw=float(ae.max()))
    base, new = result["A"]["targetMaeMw"], result["N3"]["targetMaeMw"]
    result["targetGainPct"] = 100 * (base - new) / base if base else None
    result["targetSavedMw"] = base - new
    return result


def _intervals(rows):
    return {m: _interval_metrics([{**r[m], "actual": r["actual"]} for r in rows]) for m in MODELS}


def _extreme_intervals(rows, near, own):
    # A complete confirmed day's maximum, when supplied, not a maximum over issue rows.
    peaks = {}
    for r in rows:
        peak = r.get("dayPeak")
        if peak is not None:
            if not isfinite(peak) or peak < r["actual"] or peaks.setdefault(r["day"], peak) != peak:
                raise ValueError("invalid daily peak")
    threshold = float(np.percentile(list(peaks.values()), 95)) if peaks else None
    dates = sorted(day for day, peak in peaks.items() if peak >= threshold)
    return dict(confirmedPeaks=len(peaks), thresholdMw=threshold, dates=dates,
                near=_intervals([r for r in near if r["day"] in dates]),
                own=_intervals([r for r in own if r["day"] in dates]))


def _movements(rows):
    """Same-target issue revisions and within-issue hourly slopes have different axes."""
    by_issue = _groups(rows, "at")
    by_target = _groups(rows, "target")
    boundary = {name: [] for name in ("entry", "exit", "afterExit", "interior")}
    for group in by_issue.values():
        previous_exit = False
        for a, b in zip(group, group[1:]):
            if b["h"] == a["h"] + 1:
                if previous_exit:
                    boundary["afterExit"].append((a, b))
                if a["changed"] or b["changed"]:
                    key = "exit" if not b["changed"] else "interior" if a["changed"] else "entry"
                    boundary[key].append((a, b))
            previous_exit = a["changed"] and not b["changed"] and b["h"] == a["h"] + 1
    slopes = {}
    for name, pairs in boundary.items():
        item = dict(pairs=len(pairs), days=len({b["day"] for a, b in pairs}))
        for m in MODELS:
            item[m] = fmean(abs((b[m]["predicted"] - a[m]["predicted"]) - (b["actual"] - a["actual"]))
                            for a, b in pairs) if pairs else None
        slopes[name] = item
    pairs = [(a, b) for group in by_target.values() for a, b in zip(group, group[1:])]
    touched = [(a, b) for a, b in pairs if a["changed"] or b["changed"]]
    revisions = dict(pairs=len(pairs), affectedPairs=len(touched),
                     affectedDays=len({b["day"] for a, b in touched}))
    losses = {}
    for m in MODELS:
        flips = []
        for group in by_target.values():
            moves = np.diff([r[m]["predicted"] for r in group])
            signs = np.sign(moves[moves != 0])
            flips.append(int(np.count_nonzero(np.diff(signs))))
        shifts = [abs(b[m]["predicted"] - a[m]["predicted"]) for a, b in pairs]
        losses[m] = [_ae(b, m) - _ae(a, m) for a, b in pairs]
        revisions[m] = dict(
            meanMw=fmean(shifts) if shifts else None,
            p95Mw=float(np.percentile(shifts, 95)) if shifts else None,
            benefitMw=-sum(min(0, v) for v in losses[m]), harmMw=sum(max(0, v) for v in losses[m]),
            netUtilityMw=-sum(losses[m]), reversals=sum(flips), repeatedTargets=sum(n >= 2 for n in flips))
    paired = list(zip(losses["A"], losses["N3"]))
    revisions.update(newHarm=sum(a <= 0 < n for a, n in paired), preventedHarm=sum(n <= 0 < a for a, n in paired))
    return revisions, slopes


def _regimes(rows, near):
    """Post-event labels only. Unknown days cannot prove a cold spell began or ended."""
    obs = {r["target"]: r for r in rows}
    groups = {k: [] for k in (
        "business", "return", "off", "normalWinter", "coldEntry", "coldPersistent", "release",
        "missingWeather", "morningSurge", "noonDrop", "lowSunDay", "sunRising", "sunFalling")}
    by_day = _groups(near, "date")
    cold, dull, business = {}, set(), {}
    for day in sorted(by_day):
        hours = [obs.get((day, h), {}) for h in range(9, 16)]
        if all(r.get("temp") is not None for r in hours):
            cold[day] = min(r["temp"] for r in hours) <= 4
        if all(r.get("sun") is not None for r in hours) and fmean(r["sun"] for r in hours) <= .2:
            dull.add(day)
        business[day] = "off" if nonworking(day) else "return" if nonworking(day - DAY) else "business"
    events = []
    start = None
    for day in sorted(by_day):
        previous, now = cold.get(day - DAY), cold.get(day)
        if previous is None or now is None:
            start = None
        if now is None:
            label = "missingWeather"
        elif now and previous is False:
            start, label = day, "coldEntry"
        elif now:
            label = "coldPersistent" if previous else "missingWeather"
        elif previous:
            label = "release"
            if start:
                events.append((start, day))
            start = None
        else:
            label = "normalWinter"
        for r in by_day[day]:
            groups[business[day]].append(r)
            groups[label].append(r)
            if day in dull:
                groups["lowSunDay"].append(r)
            prior = obs.get((day, r["h"] - 1))
            if prior is None:
                continue
            jump = r["actual"] - prior["actual"]
            if r["h"] <= 11 and jump >= 2000:
                groups["morningSurge"].append(r)
            if 12 <= r["h"] <= 14 and jump <= -2000:
                groups["noonDrop"].append(r)
            if r.get("sun") is not None and prior.get("sun") is not None:
                if prior["sun"] <= .2 and r["sun"] >= .8:
                    groups["sunRising"].append(r)
                if prior["sun"] >= .8 and r["sun"] <= .2:
                    groups["sunFalling"].append(r)
    leave_one_out = []
    for start, release in events:
        remaining = _accuracy([r for r in near if not start <= r["date"] <= release])
        leave_one_out.append(dict(start=start.isoformat(), release=release.isoformat(),
                                  remainingDays=remaining["days"], savedMw=remaining.get("targetSavedMw")))
    return {k: _accuracy(v) for k, v in groups.items()}, leave_one_out


def _earliest(as_of, changed_days, pending):
    """Optimistic lower bound only; unknown future events and publication delays may push it later."""
    need = 21 - len(changed_days)
    if need <= 0:
        return as_of.isoformat()
    day = min([max(as_of, START)] + [date.fromisoformat(d) for d in pending])
    while day <= d0_long.winter.LAST_DAY:
        if (day >= START and d0_long.allowed(day) and day not in changed_days
                and (day >= as_of or day.isoformat() in pending)):
            need -= 1
            if need == 0:
                return max(day + DAY, as_of).isoformat()
        day += DAY
    return None


def score(rows: list[dict], readiness: dict) -> dict:
    """Score only sealed, confirmed D0 issue pairs. Missing evidence cannot authorize promotion."""
    as_of = date.fromisoformat(readiness["asOf"])
    expected = readiness["expectedDays"]
    slots, success = readiness["expectedSlots"], readiness["successfulSlots"]
    if min(expected, slots, success) < 0 or success > slots:
        raise ValueError("invalid schedule counters")
    rows = sorted(_validated(rows, as_of), key=lambda r: (r["at"], r["h"]))
    near = [r for r in rows if r["eligible"]]
    changed = [r for r in near if r["changed"]]
    days = {r["date"] for r in changed}
    calibrated = [r for r in near if r["calibrated"] and not r["fallback"]]
    pending = readiness.get("pendingDays") or []
    groups = dict(
        all=rows, near=near, changed=changed,
        closest=[v[-1] for v in _groups(rows, "target").values()],
        nearClosest=[v[-1] for v in _groups(near, "target").values()],
        fullLead1=[r for r in rows if r["lead"] == 1], fullLead2=[r for r in rows if r["lead"] == 2],
        fullMorning=[r for r in rows if 9 <= r["h"] <= 11], fullNoon=[r for r in rows if 12 <= r["h"] <= 14],
        lead1=[r for r in near if r["lead"] == 1], lead2=[r for r in near if r["lead"] == 2],
        morning=[r for r in near if r["h"] <= 11], noon=[r for r in near if 12 <= r["h"] <= 14])
    scores = {k: _accuracy(v) for k, v in groups.items()}
    regimes, events = _regimes(rows, near)
    revisions, slopes = _movements(rows)
    intervals = dict(near=_intervals(near), own=_intervals(calibrated),
                     extremeDays=_extreme_intervals(rows, near, calibrated),
                     changedOwn=_intervals([r for r in calibrated if r["changed"]]),
                     provisional=_intervals([r for r in near if not r["calibrated"]]))
    # Match the registered study: selectedDays counts actual point changes, not guard/fallback days.
    inputs = [dict(date=r["date"], hour=r["h"], issuedAt=r["at"], horizon="D0",
                   actual=r["actual"], originSha=r["sha"], incumbent=r["A"],
                   challenger=r["N3"] if r["changed"] else None) for r in near]
    if len({r["date"] for r in rows}) > expected:
        raise ValueError("unexpected confirmed day")
    paired = (screen(inputs, horizon="D0", route="general", expected_days=expected)
              if expected else dict(decision="insufficient", reasons=["no_completed_days"]))
    evidence = dict(
        issues=len(_groups(rows, "at")), eligibleIssues=len(_groups(near, "at")),
        eligibleDays=scores["near"]["days"], eligibleTargets=scores["near"]["targets"],
        changedDays=len(days), changedTargets=scores["changed"]["targets"],
        changedRows=len(changed), ownIntervalRows=len(calibrated), independentEvents=len(events),
        fallbackRows=sum(r["fallback"] for r in near),
        fallbackPct=100 * sum(r["fallback"] for r in near) / len(near) if near else None,
        successPct=100 * success / slots if slots else None,
        remainingChangedDays=max(0, 21-len(days)), remainingEvents=max(0, 3-len(events)))
    minimum = dict(
        integrity=readiness.get("integrityOk") is True, recovery=readiness.get("recoveryVerified") is True,
        confirmed="pendingDays" in readiness and not pending,
        schedule=slots > 0 and success >= slots * .9,
        eligibleDays=scores["near"]["days"] >= 21 and scores["near"]["days"] >= expected * .9,
        changedDays=len(days) >= 21, independentEvents=len(events) >= 3,
        ownIntervals=any(r["changed"] for r in calibrated),
        revisionEvidence=bool(days) and revisions["affectedDays"] == len(days),
        exitEvidence=bool(days) and slopes["exit"]["days"] == len(days))
    checks, margins, advisory99, missing_segments = {}, {}, {}, []
    if near:
        main = scores["near"]
        margins.update(
            nearGainPp=main["targetGainPct"] - 2 if main["targetGainPct"] is not None else None,
            dayMajority=main["betterDays"] - main["days"] / 2,
            allTargetMw=scores["all"]["targetSavedMw"],
            allRowMw=scores["all"]["A"]["rowMaeMw"] - scores["all"]["N3"]["rowMaeMw"],
            harmMw=revisions["A"]["harmMw"] * 1.05 - revisions["N3"]["harmMw"] if revisions["affectedPairs"] else None,
            exitMw=slopes["exit"]["A"] * 1.1 - slopes["exit"]["N3"] if slopes["exit"]["pairs"] else None)
        for name in ("own", "near"):
            a, n = (intervals[name][m] for m in MODELS)
            margins[name+"CoveragePp"] = n["p95CoveragePct"] - a["p95CoveragePct"] + 3 if a["hours"] else None
            margins[name+"WidthMw"] = a["meanP95WidthMw"] * 1.1 - n["meanP95WidthMw"] if a["hours"] else None
            # No paired-v1 hard gate for 99%. These margins use the 95% tolerances as references only.
            advisory99[name] = dict(
                coverageMarginPp=n["p99CoveragePct"] - a["p99CoveragePct"] + 3 if a["hours"] else None,
                widthMarginMw=a["meanP99WidthMw"] * 1.1 - n["meanP99WidthMw"] if a["hours"] else None)
        for name in ("morning", "noon", "lead1", "lead2", "business", "return", "off"):
            segment = scores.get(name, regimes.get(name))
            if not segment["rows"]:
                missing_segments.append(name)
                continue
            margins[name+"MaeMw"] = segment["A"]["targetMaeMw"] * 1.1 - segment["N3"]["targetMaeMw"]
        checks.update({k: (v >= 0 if k != "dayMajority" else v > 0) if v is not None else None
                       for k, v in margins.items()})
        checks["eventExclusion"] = all((e["savedMw"] or 0) > 0 for e in events) if events else None
    reasons = [k for k, ok in minimum.items() if not ok]
    earliest = _earliest(as_of, days, pending)
    if paired["decision"] not in ("insufficient", "hold", "independent_review", "eligible_for_approval"):
        decision = "insufficient"
        reasons.append("unknown_paired_decision")
    elif reasons or paired["decision"] == "insufficient":
        decision = "collecting" if expected < 21 and minimum["integrity"] and earliest else "insufficient"
    elif paired["decision"] == "hold" or not all(checks.values()):
        decision = "rejected" if scores["near"]["targetSavedMw"] <= 0 and paired["maeGainPct"] <= 0 else "hold"
    elif paired["decision"] == "independent_review" or missing_segments:
        decision = "eligible_for_review"
    else:
        decision = "eligible_for_approval"
    reasons += ["missing:"+name for name in missing_segments]
    reasons += [k for k, ok in checks.items() if ok is False] + paired["reasons"]
    return dict(decision=decision, reasons=reasons, schedule=readiness, evidence=evidence,
                scores=scores, paired=paired, minimum=minimum, checks=checks, margins=margins,
                earliestReviewOn=earliest, intervals=intervals,
                regimes=regimes, events=events, revisions=revisions, connections=slopes,
                advisory99=advisory99)
