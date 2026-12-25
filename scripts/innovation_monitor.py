"""Read only proven data-branch D0 pairs. The only output file is a sealed review."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta
from math import isfinite
import json
from pathlib import Path
import re
import subprocess

from python.forecast import d0_long, innovation as n
from python.forecast.hourly_next import JST, moment
from scripts import forecast_audit as audit
from scripts.innovation_score import score
from scripts.report_weather import _sun
from scripts.sunlight_audit import SLOTS
from scripts.tracking_monitor import truth


def _weather(r, day, temperatures, sunshine):
    """Retrospective observations only. Never infer observations from a forecast."""
    if not r.get("weatherResponseAt") or "input" in r["errors"]:
        return
    at = moment(r["weatherResponseAt"])
    temps, tags = r.get("tempCFromPrevious01", []), r.get("weatherHourlySources", [])
    if len(temps) == 47 and len(tags) == 24:
        for h, source in enumerate(tags):
            t = datetime.combine(day, datetime.min.time(), JST).replace(hour=h)
            value = temps[23+h]
            if (t <= at and str(source).split("+")[0] == "AMEDAS_ACTUAL"
                    and type(value) in (float, int) and isfinite(value)):
                temperatures[h] = value
    for start, minutes in _sun(r, day, at):
        if start.date() == day:
            sunshine[start.hour] = minutes / 60


def _point(r):
    return dict(predicted=r["forecastMw"], p95Lower=r["p95LowerMw"], p95Upper=r["p95UpperMw"],
                p99Lower=r["p99LowerMw"], p99Upper=r["p99UpperMw"])


def _check(candidate, blob, day, path, git_at, commit, history, chain):
    r = blob["record"]
    issue, sealed = moment(candidate["issue"]), moment(candidate["sealedAt"])
    if (candidate["version"] != n.VERSION or candidate["policy"] != n.POLICY
            or candidate["id"] != path.stem or candidate["day"] != str(day)
            or candidate["audit"] != blob["sha256"] or issue != moment(r["generatedAt"])
            or candidate["snapshot"] != r["snapshot"] or candidate["snapshotBlob"] != r["snapshotBlob"]
            or candidate["official"] != r["versions"]["official"] or candidate["serving"] != r["policy"]
            or candidate["weatherResponseAt"] != r.get("weatherResponseAt")
            or moment(candidate["cutoff"]) != moment(r["inputCutoff"])
            or not issue <= moment(r["sealedAt"]) <= moment(candidate["calculatedAt"]) <= sealed
            or sealed.replace(microsecond=0) > git_at
            or not re.fullmatch("[a-f0-9]{40}", candidate["code"] or "")
            or candidate["run"] not in ("windows", "actions")):
        raise ValueError("receipt identity or clock")
    active = d0_long.allowed(day) and r.get("longServed") is True
    if not active:
        if candidate["points"] or candidate["status"] not in ("holiday", "inactive"):
            raise ValueError("wrong seasonal policy")
        return
    if (r["versions"].get("J10W") != d0_long.POLICY
            or r["versions"]["official"] != d0_long.winter.LONG + ":" + d0_long.tw.W
            or candidate["status"] not in ("ok", "outside_window", "missing_input", "recovered")
            or set(candidate["points"]) != {str(h) for h in range(issue.hour+1, 24)}):
        raise ValueError("incorrect anchor or incomplete curve")
    # Two issues within a single Windows push can share a restored base. Neither
    # can depend on its not-yet-committed sibling.
    previous = next(((item, sha) for item, sha in reversed(history) if sha != commit), None)
    if candidate["state"] == "restored":
        proof = candidate["parentProof"]
        tip = proof.split(":")[0]
        if (not previous or candidate["parent"] != previous[0]["id"]
                or candidate["parentHash"] != n.digest(previous[0])
                or moment(previous[0]["sealedAt"]) > issue or previous[0]["status"] in ("holiday", "inactive")
                or n.commit_time(proof) >= issue or chain[tip][1] != proof
                or not chain[previous[1]][0] <= chain[tip][0] < chain[commit][0]):
            raise ValueError("unverified parent")
    elif candidate["state"] not in ("reset", "recovered", "unavailable"):
        raise ValueError("unknown state")
    elif previous and previous[0]["status"] not in ("holiday", "inactive") and candidate["state"] == "reset":
        raise ValueError("unexplained reset")
    for key, point in candidate["points"].items():
        if (point["baseline"] != r["curves"]["official"][int(key)]["forecastMw"]
                or point["changed"] and candidate["state"] != "restored"):
            raise ValueError("mismatched champion point")
    profile = candidate["interval"]
    if profile["status"] == "calibrated" and (
            profile["days"] < n.MIN_DAYS or profile["rows"] < n.MIN_ROWS
            or moment(profile["cutoff"]) > moment(candidate["cutoff"])):
        raise ValueError("invalid calibration evidence")


def _issues(root, day, proofs, shadows, snapshots, used, counts, origins, chain):
    """Read the union, not just the candidates which managed to write a receipt."""
    base = root / audit.audit.ROOT / str(day)
    folder = root / n.ROOT / str(day)
    names = {p.name for parent in (base, folder) for p in parent.glob("*.json")
             if p.stem.startswith(day.strftime("%Y%m%d-"))}
    history, temperatures, sunshine = [], {}, {}
    verified = []
    for name in sorted(names):
        path, private = base / name, folder / name
        proof = proofs.get(path.relative_to(root).as_posix())
        shadow = shadows.get(private.relative_to(root).as_posix())
        if not proof:
            counts["missingAuditProof"] += 1
            continue
        sha, git_at = proof
        try:
            blob = audit.shadow.read(path)
            r = blob["record"]
            issue, ready, key = audit.verify(r, path, day, sha, git_at, snapshots)
            if issue.date() != day or key in used:
                raise ValueError("duplicate or incorrect horizon")
            used.add(key)
            _weather(r, day, temperatures, sunshine)
        except (ValueError, KeyError, TypeError, IndexError, OSError):
            counts["invalidAudit"] += 1
            continue
        counts["actualIssues"] += 1
        if shadow != proof:
            counts["missingShadowProof" if not shadow else "commitMismatch"] += 1
            continue
        try:
            candidate = n.read(private)
            _check(candidate, blob, day, private, git_at, sha, history, chain)
        except Exception:
            # Includes authenticated-decryption failure. Exclude and block
            # review; never print private contents or hide unaffected dates.
            counts["invalidShadow"] += 1
            continue
        history.append((candidate, sha))
        counts["state:"+candidate["state"]] += 1
        counts["status:"+candidate["status"]] += 1
        counts["writer:"+candidate["run"]] += 1
        origins[candidate["id"]] = dict(audit=blob["sha256"], commit=sha, gitAt=git_at.isoformat(),
                                        code=candidate["code"], run=candidate["run"], status=candidate["status"],
                                        parent=candidate["parent"], snapshot=snapshots[key],
                                        inputFallback=any(p["fallback"] for p in candidate["points"].values()
                                                          if p["eligible"]))
        if d0_long.allowed(day) and r.get("longServed") is True:
            counts["verifiedIssues"] += 1
            verified.append((issue, max(ready, moment(candidate["sealedAt"])), r, candidate, sha, git_at))
    return verified, temperatures, sunshine


def _rows(day, verified, temps, sunshine, actual, counts):
    successes = set()
    rows = []
    for issue, ready, r, candidate, sha, git_at in verified:
        slot = max((s for s in SLOTS if s <= issue.strftime("%H:%M")), default=None)
        status = candidate["status"]
        scheduled = (r.get("amedasSun1h") or {}).get("writer") != "github-manual-etl"
        if slot and issue >= datetime.fromisoformat(f"{day}T{slot}:00+09:00") + timedelta(hours=1):
            slot = None
        complete = status in ("ok", "outside_window")
        counts["computed"] += int(complete)
        interval = candidate["interval"]["status"]
        counts["interval:"+interval] += 1
        on_time = True
        for key, point in candidate["points"].items():
            h = int(key)
            counts["intendedRows"] += 1
            if ready.date() != day or h <= ready.hour:
                counts["lateRows"] += 1
                on_time = False
                continue
            counts["frozenRows"] += 1
            if point["eligible"] and not point["fallback"]:
                counts["readyNearRows"] += 1
            if not actual:
                continue
            rows.append(dict(day=str(day), issue=issue.isoformat(), sha=sha, gitAt=git_at.isoformat(), h=h,
                             actual=actual[h], dayPeak=max(actual), A=_point(r["curves"]["official"][h]),
                             N3=point, eligible=point["eligible"], changed=point["changed"],
                             fallback=point["fallback"], calibrated=interval == "calibrated",
                             temp=temps.get(h), sun=sunshine.get(h)))
        counts["onTime"] += int(on_time and complete)
        if scheduled and slot and on_time and complete:
            successes.add(slot)
    return rows, successes


def _health(snapshots, origins, through):
    """Include today's first-adds even before demand is final. Never score a missing pair."""
    receipts = {r["snapshot"]: r for r in origins.values()}
    counts = Counter()
    last_ok = last_near = None
    streak = 0
    for path in sorted(snapshots.values()):
        day = date.fromisoformat(Path(path).parent.name)
        if not n.FIRST <= day <= through or not Path(path).name.startswith(f"{day}T"):
            continue
        receipt = receipts.get(path)
        if not d0_long.allowed(day) or (receipt and receipt["status"] in ("holiday", "inactive")):
            counts["excluded"] += 1
            continue
        counts["expected"] += 1
        if not receipt:
            streak += 1
            counts["missingOrInvalid"] += 1
            continue
        counts["verified"] += 1
        status = receipt["status"]
        counts[status] += 1
        if status in ("missing_input", "recovered") or receipt["inputFallback"]:
            streak += 1
            counts["degraded"] += 1
        else:
            streak = 0
            last_ok = receipt["gitAt"]
            if status == "ok":
                last_near = last_ok
    return dict(counts=dict(counts), lastHealthyGitAt=last_ok, lastNearGitAt=last_near,
                consecutiveFailures=streak)


def report(root, as_of):
    head, proofs, snapshots = audit.evidence(root)
    other, shadows, _ = audit.evidence(root, prefix=n.ROOT.as_posix())
    if head != other:
        raise ValueError("concurrent data advance")
    marks = subprocess.check_output(
        ["git", "-C", str(root), "log", "--first-parent", "--format=%H:%ct", head], text=True).splitlines()
    chain = {mark.split(":")[0]: (i, mark) for i, mark in enumerate(reversed(marks))}
    ok = set(json.loads((root/".etl_state.json").read_bytes())["okDates"])
    used, origins, coverage, pending, rows = set(), {}, {}, [], []
    expected_days, successes, totals, holiday = 0, 0, Counter(), Counter()
    recovered = n.recovery_check()
    through = min(n.LAST, as_of)
    for i in range((through-n.FIRST).days+1):
        day = n.FIRST + timedelta(days=i)
        active, closed = d0_long.allowed(day), day < as_of
        actual = truth(root, day, ok) if active and closed else None
        counts = Counter()
        entries, temperatures, sunlight = _issues(root, day, proofs, shadows, snapshots, used, counts, origins, chain)
        pairs, slots = _rows(day, entries, temperatures, sunlight, actual, counts)
        if active and closed:
            expected_days += 1
            successes += len(slots)
            totals.update(counts)
            if actual:
                rows.extend(pairs)
            else:
                pending.append(str(day))
        if not active:
            holiday.update(counts)
        coverage[str(day)] = dict(active=active, closed=closed, confirmed=bool(actual),
                                  counts=dict(counts), missingSlots=sorted(set(SLOTS)-slots) if active and closed else [])
    missing = [path for key, path in snapshots.items() if key not in used
               and str(n.FIRST) <= key[1] <= str(through) and Path(path).name.startswith(key[1]+"T")]
    errors = ("missingAuditProof", "missingShadowProof", "commitMismatch", "invalidAudit", "invalidShadow")
    integrity = not missing and not any(v["counts"].get(k) for v in coverage.values() for k in errors)
    if head != subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip():
        raise ValueError("checkout changed during audit")
    def rate(key):
        return 100 * totals[key] / totals["actualIssues"] if totals["actualIssues"] else None
    readiness = dict(asOf=str(as_of), expectedDays=expected_days, expectedSlots=expected_days*len(SLOTS),
                     successfulSlots=successes, pendingDays=pending, recoveryVerified=recovered,
                     integrityOk=integrity, totals=dict(totals), holiday=dict(holiday),
                     computationPct=rate("computed"), onTimeIssuesPct=rate("onTime"),
                     preFrozenPct=100*totals["frozenRows"]/totals["intendedRows"] if totals["intendedRows"] else None,
                     missingInputPct=rate("status:missing_input"))
    return dict(dataSha=head, policy=n.POLICY, version=n.VERSION, origins=origins, coverage=coverage,
                health=_health(snapshots, origins, through),
                missingReceipts=missing, **score(rows, readiness))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if args.output.resolve().is_relative_to(args.data.resolve()):
            raise ValueError("never write into the data checkout")
        result = report(args.data, datetime.now(JST).date())
        packed = n.pack(result)
        if n.unpack(packed) != result:
            raise ValueError("sealed review verification failed")
        with args.output.open("xb") as f:
            f.write(packed)
        schedule = result["schedule"]
        health = result["health"]
        counts = Counter(health["counts"])
        print("Independent winter receipts verified / expected:", counts["verified"], "/", counts["expected"],
              "excluded:", counts["excluded"], "outside window:", counts["outside_window"],
              "missing inputs:", counts["missing_input"], "recovered:", counts["recovered"],
              "degraded:", counts["degraded"], "last healthy Git:", health["lastHealthyGitAt"],
              "last eligible Git:", health["lastNearGitAt"], "failure streak:", health["consecutiveFailures"])
        if health["consecutiveFailures"]:
            print("::warning::Latest regular issue lacks a healthy receipt. Inspect the optional writer and inputs.")
        first = any(v["counts"].get("readyNearRows") for v in result["coverage"].values())
        print("On-time eligible receipt:", bool(first), "Confirmed pairs:", bool(result["evidence"]["eligibleTargets"]))
        if not first:
            print("::warning::No eligible advance receipt yet; check optional writer and predecessor availability.")
        print("Review sealed. Confirmed days:", result["evidence"]["eligibleDays"],
              "Successful slots:", schedule["successfulSlots"], "/", schedule["expectedSlots"])
        if not schedule["integrityOk"] or not schedule["recoveryVerified"]:
            print("::warning::Incomplete evidence; inspect sealed review")
    except Exception:
        raise SystemExit("Review unavailable; check evidence and configuration") from None


if __name__ == "__main__":
    main()
