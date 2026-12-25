"""Pair all eligible regular Git issues, including missing/late shadow attempts."""
from collections import Counter
from datetime import datetime
import json

import pandas as pd

from python.eval.promotion_routes import screen
from scripts.forecast_audit import evidence, verify
from scripts.tracking_monitor import truth
from . import DAY, FIELDS, FIRST, HOUR, IDENTITY, JST, LAST, PACKED, RULE, digest, eligible, moment, targets, verified
from . import archive
from .predict import check_point

SUMMARY = "solar-am-review-v1"


def issue_name(day):
    return f"solar-am-issue-{day}"


def receipts(day):
    result = {}
    for item in archive.items(issue_name(day)):
        r = archive.download(item)
        if (r["identity"], r["policy"], r["weights"], r["type"], r["target"]) != (
                IDENTITY, RULE, PACKED, "issue", str(day)):
            raise ValueError("different cohort")
        sealed = moment(r["sealedAt"])
        stored = archive.stored(item)
        if not moment(r["cutoff"]) <= moment(r["issue"]) <= moment(r["gitAt"]) <= sealed <= stored:
            raise ValueError("unverified shadow clock")
        if r["prediction"]:
            solar = r["solar"]
            if (not r["inputs"]["rd"] or r["status"] != "measured"
                    or len(solar["cycles"]) != 24 or len(solar["inputs"]) != 24):
                raise ValueError("missing solar evidence")
            for h, cycle in enumerate(solar["cycles"]):
                src = solar["sources"][str(cycle)]
                end = datetime.combine(day, datetime.min.time(), JST) + h * HOUR
                if not moment(src["receivedAt"]) <= moment(src["storedBy"]) <= min(moment(r["cutoff"]), end):
                    raise ValueError("late weather")
        # First uploaded attempt only, including abstentions. No picking among reruns.
        result.setdefault(r["origin"], dict(audit=r["audit"], control=digest(r["control"]),
                         prediction=r["prediction"], storedBy=stored.isoformat(), receipt=item["digest"],
                         artifact=item["id"], status=r["status"]))
    return result


def match(r, at, item, h):
    if not item:
        return None, "absent"
    t = moment(r["generatedAt"])
    controls = {str(j): {k: r["curves"]["official"][j][k] for k in FIELDS} for j in targets(t)}
    if item["audit"] != digest(r) or item["control"] != digest(controls):
        raise ValueError("wrong operational pair")
    stored = moment(item["storedBy"])
    if not at <= stored < t.replace(hour=h, minute=0, second=0, microsecond=0):
        return None, "late"
    candidate = item["prediction"].get(str(h))
    if not candidate:
        return None, item["status"] if item["status"] != "measured" else "late"
    check_point(candidate)
    return candidate, "active"


def point(row):
    return dict(zip(("predicted", "p95Lower", "p95Upper", "p99Lower", "p99Upper"),
                    (row[k] for k in FIELDS), strict=True))


def metrics(rows, expected):
    if not rows:
        return {"status": "await_confirmed_pairs"}
    v = pd.DataFrame(rows).sort_values(["day", "issue", "h"])
    scope = v[v.scope].copy()
    if scope.empty:
        return {"status": "no_morning_origins"}
    pairs = [dict(date=q.day, hour=q.h, issuedAt=q.issue, horizon="D0", originSha=q.origin,
                  actual=q.actual, incumbent=point(q.base), challenger=point(q.candidate) if q.active else None)
             for q in scope.itertuples()]
    gate = screen(pairs, horizon="D0", route="general", expected_days=expected, intervals=True)
    per_target = v.groupby(["day", "h"], sort=False)
    per_issue = v.groupby("origin", sort=False)
    selected = v.scope | per_target.scope.shift(fill_value=False)
    prior = per_issue.scope.shift(fill_value=False)
    adjacent = per_issue.h.diff() == 1

    def mean(data):
        return float(data.mean()) if len(data) else None

    scores = {}
    for name in ("base", "candidate"):
        err = v[name].map(lambda p: p["forecastMw"]) - v.actual
        v["error"] = err
        v["ae"] = err.abs()
        v["level"] = err + v.actual
        v["link"] = per_issue.error.diff().abs()
        harm = per_target.ae.diff().clip(lower=0)
        rev = per_target["level"].diff().abs()[selected].dropna()
        ae = v[v.scope].groupby(["day", "h"]).ae.mean()
        scores[name] = dict(scope=float(ae.mean()), all=float(per_target.ae.mean().mean()),
                            last=float(per_target.ae.last().mean()), loss=float(harm.sum()),
                            affectedLoss=float(harm[selected].sum()),
                            affectedRevisionP95=float(rev.quantile(.95)) if len(rev) else None,
                            entry=mean(v[adjacent & v.scope & ~prior].groupby(["day", "h"]).link.mean()),
                            exit=mean(v[adjacent & ~v.scope & prior].groupby(["day", "h"]).link.mean()),
                            daily={str(d): float(x.mean()) for d, x in ae.groupby(level=0)})
    return dict(status="screen_only", rows=len(v), scope=len(scope), active=int(scope.active.sum()),
                outcomes=dict(Counter(scope.reason)), gate=gate, scores=scores)


def prior_book():
    prev = list(archive.items(SUMMARY))
    if not prev:
        return {}
    item = archive.download(prev[-1])
    if item["policy"] != RULE or item["type"] != "review":
        raise ValueError("changed study")
    return item["book"]


def report(root, today):
    head, proofs, snapshots = evidence(root)
    ok = set(json.loads((root / ".etl_state.json").read_bytes())["okDates"])
    stop = min(today-DAY, LAST)
    days = [FIRST+n*DAY for n in range((stop-FIRST).days+1) if eligible(FIRST+n*DAY)]
    book = prior_book()
    issues, pending, unexpected = [], [], []
    for day in days:
        actual = truth(root, day, ok)
        if not actual:
            pending.append(str(day))
            continue
        if str(day) not in book:
            book[str(day)] = dict(truth=actual, confirmedAt=head, receipts=receipts(day))
        first = book[str(day)]
        if first["truth"] != actual:
            unexpected.append(str(day))  # Preserve first confirmed truth rather than overwrite it.
        for path in sorted((root / "ops/forecast-audit" / str(day)).glob("*.json")):
            commit, at = proofs[path.relative_to(root).as_posix()]
            r = verified(json.loads(path.read_bytes()))
            t, ready, _ = verify(r, path, day, commit, at, snapshots)
            if t.date() != day:
                continue
            if r.get("longServed") is not True:
                unexpected.append(commit)
                continue
            for h, base in enumerate(r["curves"]["official"]):
                if ready >= datetime.combine(day, datetime.min.time(), JST) + h * HOUR:
                    continue
                decision, reason = None, "outside"
                scope = h in targets(t)
                if scope:
                    decision, reason = match(r, at, first["receipts"].get(commit), h)
                issues.append(dict(day=day, h=h, origin=commit, issue=t, base=base, candidate=decision or base,
                                   actual=first["truth"][h], scope=scope, active=decision is not None, reason=reason))
    return dict(type="review", identity=IDENTITY, policy=RULE, data=head, through=str(stop),
                days=len(days), pending=pending, exceptions=unexpected, book=book,
                comparison=metrics(issues, len(days)), autoPromote=False)
