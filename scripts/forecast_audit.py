"""Read-only evaluation of committed issue pairs. A Git clock is not a Pages receipt."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
from statistics import fmean
import subprocess

from python.forecast import issue_audit as audit, tracking_shadow as shadow
from python.forecast.hourly_next import JST, moment
from scripts.tracking_monitor import truth

FIRST = date(2026, 12, 22)
# Rollout commit 708830f084. Do not infer activation from the first successful pair.
ACTIVATION = datetime(2026, 12, 22, 1, 46, 6, tzinfo=JST)
LAST = audit.refit.winter.LAST_DAY
PHASES = {
    "slowdown": (audit.START, date(2026, 12, 29)),
    "shutdown": (date(2026, 12, 30), date(2027, 1, 4)),
    "return": (date(2027, 1, 5), audit.END),
}
DAY = timedelta(days=1)


def evidence(root, prefix=audit.ROOT.as_posix()):
    """Match immutable new ledger paths to snapshot Git blob IDs, including pruned snapshots."""
    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()

    if Path(git("rev-parse", "--show-toplevel")).resolve() != root.resolve():
        raise ValueError("supply the data checkout root")
    if git("status", "--porcelain", "--", prefix, "actual", ".etl_state.json"):
        raise ValueError("dirty evidence")
    boundary = Path(git("rev-parse", "--path-format=absolute", "--git-path", "shallow"))
    shallow = set(boundary.read_text().splitlines()) if boundary.exists() else set()
    sha = git("rev-parse", "HEAD")
    lines = git("log", "--first-parent", "--no-renames", "--format=#%H %ct", "--raw",
                "--no-abbrev", sha, "--", prefix, "forecast_snapshots").splitlines()
    ledger, snapshots = {}, {}
    for line in lines:
        if line.startswith("#"):
            commit, stamp = line[1:].split()
        elif line.startswith(":") and commit not in shallow:
            meta, path = line.split("\t", 1)
            blob, action = meta.split()[-2:]
            if path.startswith(prefix + "/"):
                if action != "A" or path in ledger:
                    raise ValueError("non-append-only forecast audit")
                ledger[path] = commit, datetime.fromtimestamp(int(stamp), JST)
            elif action == "A" and re.fullmatch(r"forecast_snapshots/\d{4}-\d\d-\d\d/\d{4}-[^/]+\.json", path):
                snapshots[commit, path.split("/")[1], blob] = path
    return sha, ledger, snapshots


def verify(r, path, day, commit, at, snapshots):
    issued, sealed = map(moment, (r["generatedAt"], r["sealedAt"]))
    cutoff = moment(r["inputCutoff"])
    if (r["schemaVersion"] != 1 or r["targetDate"] != str(day)
            or path.stem != issued.strftime("%Y%m%d-%H%M%S-%f")
            or issued.date() not in (day, day-DAY) or not cutoff <= issued <= sealed
            or sealed.replace(microsecond=0) > at
            or (r.get("weatherResponseAt") and moment(r["weatherResponseAt"]) > cutoff)):
        raise ValueError("unverified clock")
    key = commit, str(day), r["snapshotBlob"]
    if key not in snapshots or not re.fullmatch("[a-f0-9]{64}", r["snapshot"]):
        raise ValueError("unmatched issue")
    curves = r["curves"]
    pilot = "newYear" in r
    if pilot:
        from python.forecast import d0_newyear
        d0_newyear.verify_record(r)
    if (not curves.get("official") or (not pilot and curves.get("auto", curves["official"]) != curves["official"])
            or not re.fullmatch("[a-f0-9]{64}", r["calendar"]["version"])):
        raise ValueError("invalid comparison")
    if "J10W" in curves:
        served = r["longServed"]
        if (type(served) is not bool or issued.date() != day
                or curves["auto" if pilot else "official"] != curves["J10W" if served else "TW"]
                or (served and audit.START <= day <= audit.END)):
            raise ValueError("invalid long-model comparison")
    for name, rows in curves.items():
        if not r["versions"][name]:
            raise ValueError("missing model identity")
        audit.refit._validate(rows, day)
    return issued, max(sealed, at), key


def metric(rows, model):
    errors, covered, harms = [], Counter(), []
    prior = {}
    for day, hour, _, actual, curves in rows:
        point = curves[model][hour]
        error = point["forecastMw"] - actual
        errors.append(error)
        for level in ("95", "99"):
            covered[level] += point[f"p{level}LowerMw"] <= actual <= point[f"p{level}UpperMw"]
        if (day, hour) in prior:
            harms.append(max(0, abs(error) - prior[day, hour]))
        prior[day, hour] = abs(error)
    over = [e for e in errors if e > 0]
    under = [e for e in errors if e < 0]
    out = dict(mae=fmean(map(abs, errors)), bias=fmean(errors),
               maxAbsolute=max(map(abs, errors)), maxOver=max(over, default=0),
               maxUnder=-min(under, default=0), overRows=len(over), underRows=len(under),
               overBias=fmean(over) if over else None, underBias=fmean(under) if under else None,
               coverage95=covered["95"]/len(rows), coverage99=covered["99"]/len(rows),
               revisions=len(harms), harmful=sum(harms))
    for label, low, high in (("morning", 8, 11), ("evening", 16, 21)):
        subset = [abs(e) for row, e in zip(rows, errors) if low <= row[1] <= high]
        out[label] = dict(rows=len(subset), mae=fmean(subset) if subset else None)
    return out


def paired(rows, base, candidate):
    a, b = metric(rows, base), metric(rows, candidate)
    return {"rows": len(rows), "days": len({r[0] for r in rows}),
            "targets": len({r[:2] for r in rows}), base: a, candidate: b,
            "candidateMinusBaseMae": b["mae"] - a["mae"]}


def peaks(rows, names):
    # One complete curve per issue, not an artificial peak spliced across multiple revisions.
    result = []
    issues = defaultdict(list)
    for row in rows:
        issues[row[2]].append(row)
    for t, points in issues.items():
        if len(points) != 24:
            continue
        item = {"issuedAt": t.isoformat()}
        for name in names:
            curve = points[0][4][name]
            h = max(range(24), key=lambda h: curve[h]["forecastMw"])
            item[name] = {"hour": h, "mw": curve[h]["forecastMw"]}
        result.append(item)
    return result


def summarize(rows, base, candidate):
    rows.sort(key=lambda row: row[2])
    first, last, daily = {}, {}, defaultdict(list)
    for row in rows:
        first.setdefault(row[:2], row)
        last[row[:2]] = row
        daily[row[0]].append(row)

    def group(items):
        return dict(all=paired(items, base, candidate),
                    first=paired([r for r in items if first[r[:2]] is r], base, candidate),
                    closest=paired([r for r in items if last[r[:2]] is r], base, candidate))

    result = group(rows)
    result["daily"] = {str(d): dict(**group(g), fullDayPeaks=peaks(g, (base, candidate)))
                       for d, g in daily.items()}
    if candidate == "J10W":
        recent = sorted(daily)[-7:]
        result["recentConfirmed"] = group([r for r in rows if r[0] in recent])
        for scope in (result, result["recentConfirmed"]):
            score = scope["all"]
            if score["days"] < 7 or score["targets"] < 100 or not score[base]["revisions"]:
                scope["signal"] = "insufficient"
            else:
                flags = [k for k in ("mae", "harmful") if score[candidate][k] > 1.05 * score[base][k]]
                scope["signal"] = "review_rollback" if flags else "monitor"
                scope["aboveFivePercent"] = flags
    else:
        result["phases"] = {}
        for name, (a, b) in PHASES.items():
            part = [r for r in rows if a <= r[0] <= b]
            if part:
                result["phases"][name] = group(part)
    return result


def demand(actuals):
    means = {day: fmean(values) for day, values in actuals.items()}
    days = {}
    for day, values in actuals.items():
        days[str(day)] = dict(actualMw=values, peakMw=max(values), peakHour=values.index(max(values)),
                              meanMw=means[day], actualHash=shadow.digest(values),
                              changeMw=means[day]-means[day-DAY] if day-DAY in means else None)

    def difference(a, b):
        return means[a] - means[b] if a in means and b in means else None

    start, stop = PHASES["shutdown"]
    return dict(days=days, entryDropMw=difference(start-DAY, start),
                recoveryMw=difference(stop+DAY, stop))


def milestones(scores, actuals, as_of):
    """Date coverage only. Partial issue coverage is a separate, visible quality check."""
    found = defaultdict(set)
    for score in scores:
        found[score["horizon"], score["candidate"]].update(score["daily"])
    result = {}
    for name, (start, stop) in (("interim", PHASES["shutdown"]), ("final", (audit.START, audit.END))):
        dates = {start+i*DAY for i in range((stop-start).days+1)}
        missing = {}
        for horizon in ("D-1", "D0"):
            for arm in ("auto", "exception", "NYA", "NYB", "fullClosure"):
                expected = {str(PHASES["shutdown"][1])} if arm == "fullClosure" else set(map(str, dates))
                gaps = expected - found[horizon, arm]
                if gaps:
                    missing[f"{horizon}:{arm}"] = sorted(gaps)
        result[name] = dict(reviewFrom=str(stop+DAY), due=as_of > stop,
                            pendingTruth=sorted(map(str, dates - actuals.keys())), missingPairedDays=missing)
    return result


def morning_vintages(day, issues, actual):
    """Latest verified D0 before each start vs the last ledger curve, not page-view times."""
    if not issues:
        return []
    ordered = sorted(issues, key=lambda item: item[0])
    last = ordered[-1]
    rows = []
    for hour in range(5, 10):
        start = datetime.combine(day, datetime.min.time(), JST).replace(hour=hour)
        before = next((issue for issue in reversed(ordered) if issue[1] < start), None)
        if before is None:
            continue
        issued, ready, key, curves = before
        forecast = curves["official"][hour]["forecastMw"]
        row = dict(hour=hour, issuedAt=issued.isoformat(), readyAt=ready.isoformat(), receipt=key,
                   preStartMw=forecast, twMw=curves["TW"][hour]["forecastMw"] if "TW" in curves else None)
        if last[0] >= start:
            row.update(lastLedgerMw=last[3]["official"][hour]["forecastMw"], lastReceipt=last[2])
        if actual:
            row.update(actualMw=actual[hour], preStartErrorMw=round(forecast-actual[hour], 1))
        rows.append(row)
    return rows


def report(root, as_of):
    from python.forecast import d0_newyear as ny

    head, proofs, snapshots = evidence(root)
    ok = set(json.loads((root / ".etl_state.json").read_bytes())["okDates"])
    counts, actuals, receipts, coverage = Counter(), {}, {}, {}
    sunlight = []
    groups, used = defaultdict(list), set()
    trial = defaultdict(list)
    early_trial = defaultdict(list)
    early_e = defaultdict(list)
    rebound = defaultdict(lambda: defaultdict(list))
    morning = {}
    stop = min(as_of, LAST)
    if audit.START <= as_of+DAY <= audit.END:
        stop += DAY  # Include the previous evening's D-1 receipts, even without truth.
    for i in range((stop-FIRST).days+1):
        day = FIRST + i*DAY
        event = audit.START <= day <= audit.END
        actual = truth(root, day, ok) if day <= as_of else None
        if actual:
            actuals[day] = actual
        status = Counter()
        morning_issues = []
        for path in sorted((root / audit.ROOT / str(day)).glob("*.json")):
            proof = proofs.get(path.relative_to(root).as_posix())
            if not proof:
                status["unproven"] += 1
                continue
            sha, at = proof
            blob = shadow.read(path)
            r = blob["record"]
            try:
                t, ready, key = verify(r, path, day, sha, at, snapshots)
            except (KeyError, TypeError, ValueError):
                status["invalidReceipt"] += 1
                continue
            if key in used:
                raise ValueError("duplicate comparison")
            used.add(key)
            horizon = "D0" if t.date() == day else "D-1"
            if horizon == "D0":
                sunlight.append(r)
            status[horizon] += 1
            if "J10W" in r["curves"]:
                status["served:J10W" if r["longServed"] else "shadow:J10W"] += 1
                status["interval:" + str(r["longInterval"])] += 1
            receipts[blob["sha256"]] = dict(commit=sha, snapshot=snapshots[key], gitAt=at.isoformat())
            curves = r["curves"]
            for error in r["errors"]:
                status["error:"+error] += 1
            targets = []
            for hour in range(24):
                at_hour = datetime.combine(day, datetime.min.time(), JST).replace(hour=hour)
                if t < at_hour <= ready:
                    status["lateTargets"] += 1
                elif ready < at_hour:
                    targets.append(hour)
            pairs = []
            if horizon == "D0" and day in ny.LAST:
                morning_issues.append((t, ready, blob["sha256"], curves))
                event_info = r.get("newYear")
                is_rebound = event_info is not None and event_info["policy"] == ny.REBOUND_POLICY
                original = event_info["parent"] if is_rebound else event_info
                # Keep early and abstaining issues in the denominator. Only score
                # hours still in the future at the recorded Git availability time.
                if day == ny.EARLY_DAY:
                    early = [h for h in targets if h in ny.EARLY_HOURS]
                    if "TW" not in curves:
                        status["nyEarlyUnpairedRows"] += len(early)
                        status["nyReboundUnpairedRows"] += sum(h in ny.rebound.RAMPS for h in targets)
                    else:
                        before = ny.before_rebound(t, curves["TW"], event_info)
                        aligned = {**curves, "beforeRebound": before}
                        if is_rebound:
                            status["nyReboundEvaluatedIssues"] += 1
                            status["nyReboundStoppedIssues"] += int(event_info["halted"])
                        for label, hours in (("morning", ny.rebound.MORNING), ("afternoon", ny.rebound.AFTERNOON)):
                            for h in targets:
                                if h in hours:
                                    status["nyReboundPairedRows"] += 1
                                    status["nyReboundChangedRows"] += int(curves["official"][h] != before[h])
                                    if actual:
                                        rebound[str(day)][label].append((day, h, t, actual[h], aligned))
                        status["nyEarlyPairedRows"] += len(early)
                        status["nyEarlyChangedRows"] += sum(curves["official"][h] != curves["TW"][h] for h in early)
                        if original and original["policy"] == ny.EARLY_POLICY:
                            status["nyEarlyEvaluatedIssues"] += 1
                        if actual:
                            early_trial[str(day)].extend((day, h, t, actual[h], curves) for h in early)
                            early_e[str(day)].extend((day, h, t, actual[h], aligned) for h in early)
                slots = [h for h in targets if 8 <= h <= ny.LAST[day]]
                if "TW" not in curves:
                    status["nyUnpairedRows"] += len(slots)
                else:
                    status["nyPairedRows"] += len(slots)
                    status["nyChangedRows"] += sum(curves["official"][h] != curves["TW"][h] for h in slots)
                    if original:
                        status["nyEvaluatedIssues"] += 1
                        status["nyStoppedIssues"] += int(original["halted"])
                    if actual:
                        trial[str(day)].extend((day, h, t, actual[h], curves) for h in slots)
            if event:
                pairs.extend([("official", "auto"), ("auto", "exception"),
                              ("auto", "NYA"), ("auto", "NYB")])
                if day == date(2027, 1, 4):
                    pairs.append(("exception", "fullClosure"))
            if horizon == "D0":
                pairs.append(("TW", "J10W"))
            for base, candidate in pairs:
                if base not in curves or candidate not in curves:
                    status["missing:"+candidate] += 1
                    continue
                status["paired:"+candidate] += 1
                if not actual or not targets:
                    continue
                active = r.get("longServed") if candidate == "J10W" else None
                version = (horizon, base, candidate, r["versions"][base], r["versions"][candidate],
                           r["calendar"]["version"], active)
                groups[version].extend((day, h, t, actual[h], curves) for h in targets)
        if morning_issues:
            morning[str(day)] = morning_vintages(day, morning_issues, actual)
        coverage[str(day)] = dict(confirmed=bool(actual), counts=dict(status))
        counts.update(status)
    missing, earlier = [], []
    for key, path in snapshots.items():
        sha, d, _ = key
        if key in used or not str(FIRST) <= d <= str(stop):
            continue
        filename = Path(path).name
        if not (str(audit.START) <= d <= str(audit.END) or filename.startswith(d+"T")):
            continue
        # The filename records the JST origin, independent of Git push latency.
        target = earlier if filename[:19] < ACTIVATION.strftime("%Y-%m-%dT%H-%M-%S") else missing
        target.append(dict(commit=sha, path=path))
    scores = []
    for (horizon, base, candidate, a, b, cal, served), rows in groups.items():
        scores.append(dict(horizon=horizon, base=base, candidate=candidate, baseVersion=a,
                           version=b, calendarVersion=cal, longServed=served,
                           **summarize(rows, base, candidate)))
    if head != subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip():
        raise ValueError("checkout changed during audit")
    try:
        from scripts.sunlight_audit import summarize_sun
        sun = summarize_sun(sunlight, as_of)
    except Exception as exc:
        sun = {"unavailable": type(exc).__name__}
    return dict(asOf=str(as_of), dataSha=head, origins=receipts, counts=dict(counts), coverage=coverage,
                newYearTrial={d: summarize(items, "TW", "official") for d, items in trial.items() if items},
                newYearEarlyTrial={d: summarize(items, "TW", "official") for d, items in early_trial.items() if items},
                newYearEarlyEOnly={d: summarize(items, "TW", "beforeRebound") for d, items in early_e.items() if items},
                newYearReboundTrial={d: {s: summarize(v, "beforeRebound", "official")
                                          for s, v in sections.items()} for d, sections in rebound.items()},
                newYearMorning=morning,
                sunshine=sun,
                captureFrom=ACTIVATION.isoformat(), beforeCapture=earlier, missingReceipts=missing,
                confirmed=demand(actuals), scores=scores,
                milestones=milestones(scores, actuals, as_of),
                intervalNote="Calendar and NY estimates shift the published bands, not independent intervals.")


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("data", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(JST).date())
    args = cli.parse_args()
    result = report(args.data, args.as_of)
    args.output.write_text(json.dumps(result, allow_nan=False, separators=(",", ":")), encoding="utf8")
    print(result["dataSha"], result["counts"], "missing receipts:", len(result["missingReceipts"]))
    print("AMeDAS sunshine:", result["sunshine"].get("summary", result["sunshine"].get("unavailable")))
    if result["missingReceipts"] or any(k.startswith(("missing:", "error:", "unproven", "invalid")) for k in result["counts"]):
        print("::warning::Incomplete issue evidence; inspect forecast audit artifact")
    for name, event in result["milestones"].items():
        if event["due"] and (event["pendingTruth"] or event["missingPairedDays"]):
            print(f"::warning::Incomplete {name} year-end evidence; check milestones")
    for score in result["scores"]:
        print(score["horizon"], score["candidate"], score["all"]["rows"],
              "MAE change MW:", round(score["all"]["candidateMinusBaseMae"], 2))
        if "review_rollback" in (score.get("signal"), score.get("recentConfirmed", {}).get("signal")):
            print("::warning::J10+W review required; no automatic switch")


if __name__ == "__main__":
    main()
