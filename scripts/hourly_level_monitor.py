"""Read-only paired H1 audit. Needs the data tree, not a model, secret or API."""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
import json
from pathlib import Path

import numpy as np

from scripts import hourly_delivery as ledger

START = date(2026, 12, 21)
# Regular attempts, including 12:05 which is often too early for an H1 issue.
SLOTS = (1, 3, *range(5, 14), 15, 17, 19, 21)


def errors(rows, field):
    e = np.array([r[field]-r["y"] for r in rows])
    a = abs(e)
    return dict(mae=float(a.mean()), rmse=float(np.sqrt((e**2).mean())), bias=float(e.mean()),
                p90=float(np.percentile(a,90)), p95=float(np.percentile(a,95)), maximum=float(a.max()),
                absoluteSum=float(a.sum()), largeErrors=int((a>=2500).sum()))


def change(rows, old, new):
    if not rows:
        return {"n":0}
    gain = np.array([abs(r[old]-r["y"])-abs(r[new]-r["y"]) for r in rows])
    step = np.array([abs(r[old]-r[new]) for r in rows])
    return dict(n=len(rows), mean=float(step.mean()), p95=float(np.percentile(step,95)),
                saved=float(gain.sum()), harmful=int((gain<0).sum()),
                harmMw=float(-gain[gain<0].sum()), worstLossMw=float(max(0,-gain.min())))


def paired(rows):
    if not rows:
        return dict(n=0)
    daily = Counter()
    for r in rows:
        daily[r["date"]] += abs(r["legacy"]-r["y"])-abs(r["served"]-r["y"])
    return dict(n=len(rows),days=len(daily), wins=sum(x>0 for x in daily.values()),
                losses=sum(x<0 for x in daily.values()), dailySavedMw=daily,
                legacy=errors(rows,"legacy"), served=errors(rows,"served"), champion=errors(rows,"champion"),
                substitution=change(rows,"legacy","served"))


def alert(rows, final_days):
    if not final_days:
        return "pending"
    end=max(final_days)
    days={end-timedelta(days=i) for i in range(7)}
    keys=set(map(str,days))
    window=[r for r in rows if r["date"] in keys]
    if not days.issubset(final_days) or len(window)<40 or len({r["date"] for r in window})<7:
        return "pending"
    stats=paired(window)
    if stats["losses"]>=4 and stats["served"]["mae"]>1.05*stats["legacy"]["mae"]:
        return "rollback_sustained"
    severe={r["date"] for r in window if abs(r["served"]-r["y"])-abs(r["legacy"]-r["y"])>1000}
    if len(severe)>=2 and stats["served"]["p95"]>1.1*stats["legacy"]["p95"]:
        return "rollback_tail"
    return "monitor"


def profile(root, day, ok):
    def full(d):
        path=root/"actual"/(str(d)+".json")
        if str(d) not in ok or not path.is_file():
            return None
        data=json.loads(path.read_bytes())
        if (data["date"]!=str(d) or data.get("provisional") or data.get("finalized") is False
                or data.get("isFinal") is False or data.get("availability")!="ok"):
            return None
        points=data["series"]
        if len(points)!=24 or any(
            x["ts"]!=f"{d}T{i:02}:00:00+09:00" or x.get("actualSource") not in (None,"observed","observed_legacy")
            or x.get("provisional") or x.get("finalized") is False or not (x.get("actualMw") or 0)>0
            for i,x in enumerate(points)
        ):
            return None
        return np.array([x["actualMw"] for x in points])
    y,prev=full(day),full(day-timedelta(days=7))
    if y is None:
        return "unknown",set()
    # Frozen 2026-10-01..11-28 thresholds. Ex-post strata only, not selector inputs.
    decline=y[5:-1]-y[6:]
    hours=set(np.flatnonzero(decline>=1380)+6)
    if max(decline)>=1760:
        return "fallDay",hours
    if prev is not None and abs(y[6:].mean()/prev[6:].mean()-1)<0.07887473541705413:
        return "normal",hours
    return "other",hours


def audit(root, now, start=START):
    ok=set(json.loads((root/".etl_state.json").read_bytes())["okDates"])
    rows, revisions, delays, flags=[],[],[],[]
    final_days=set()
    reasons=Counter()
    daily={}
    prev_bad=None
    for i in range((now.date()-start).days+1):
        day=start+timedelta(days=i)
        key=str(day)
        folder=root/ledger.DIR/key
        slots={h+1 for h in SLOTS if (day!=START or h>=15) and (day<now.date() or h<now.hour)}
        attempts=[json.loads(p.read_bytes()) for p in folder.glob("attempt-*.json")]
        if any(x["levelIdentity"]!=ledger.LEVEL or x["runAt"][:10]!=key for x in attempts):
            raise ValueError("unexpected H1 attempt")
        ids={x["issueId"] for x in attempts if x.get("issueId")}
        attempts_by_hour={ledger._time(x["targetStart"]).hour for x in attempts}
        confirmed=defaultdict(list)
        issued, fallback=0,0
        for uid,rec in ledger.records(root,key):
            if "selection" not in rec:
                continue
            if uid not in ids:
                flags.append("missing_attempt:"+uid)
            s=rec["selection"]
            issued+=1
            fallback+=int(s["fallback"])
            reasons[s["reason"]]+=1
            if s["delaySeconds"] is not None and s["delaySeconds"]>=0:
                delays.append(s["delaySeconds"])
            proof=folder/("proof-"+uid+".json")
            if proof.is_file() and ledger.valid(json.loads(proof.read_bytes()),uid,rec):
                confirmed[rec["targetStart"]].append((uid,rec))
        hits=slots.intersection(ledger._time(t).hour for t in confirmed)
        daily[key]=dict(planned=len(slots),verifiedPlanned=len(hits),noAttempt=sorted(slots-attempts_by_hour),
                        attempts=len(attempts),issued=issued,proofTargets=len(confirmed),fallback=fallback)
        if day<now.date() and attempts and fallback>len(attempts)/2:
            if prev_bad==day-timedelta(days=1):
                flags.append("high_fallback:"+key)
            prev_bad=day
        if key not in ok or day>=now.date():
            continue
        path=root/"actual"/(key+".json")
        if not path.exists():
            continue
        actual=json.loads(path.read_bytes())
        result=ledger.finalized_comparison(root,key,actual)
        if not result:
            continue
        final_days.add(day)
        regime,falls=profile(root,day,ok)
        y={x["ts"]:x.get("actualMw") for x in actual["series"]}
        for target,pairs in confirmed.items():
            pairs.sort(key=lambda pair:ledger._time(pair[1]["issuedAt"]))
            uid,last=pairs[-1]
            if uid not in result["issueIds"]:
                continue
            hour=ledger._time(target).hour
            rows.append(dict(date=key,hour=hour,y=y[target],regime=regime,drop=hour in falls,
                             served=ledger.selected(last),legacy=last["forecastMw"],champion=last["championMw"],
                             pulse=not last["selection"]["fallback"]))
            for (_,a),(_,b) in zip(pairs,pairs[1:]):
                revisions.append(dict(y=y[target],previous=ledger.selected(a),next=ledger.selected(b),
                                      old=a["forecastMw"],new=b["forecastMw"]))
    totals=Counter()
    for info in daily.values():
        totals.update({k:v for k,v in info.items() if k!="noAttempt"})
    def ratio(n,d):
        return totals[n]/totals[d] if totals[d] else None
    return dict(model=ledger.LEVEL,asOf=now.isoformat(),units="MW, seconds; bias=forecast-actual",
                daily=daily,totals=totals,reasons=reasons,flags=flags,
                issuedRate=ratio("issued","attempts"),verifiedSlotRate=ratio("verifiedPlanned","planned"),
                fallbackRate=ratio("fallback","issued"),delayCount=len(delays),
                delayP50P95Max=np.percentile(delays,[50,95,100]).tolist() if delays else None,
                allIssuedFinal=paired(rows),levelOnly=paired([r for r in rows if r["pulse"]]),
                byHour={str(h):paired([r for r in rows if r["hour"]==h]) for h in sorted({r["hour"] for r in rows})},
                byRegime={k:paired([r for r in rows if r["regime"]==k]) for k in ("normal","fallDay","other","unknown")},
                dropHours=paired([r for r in rows if r["drop"]]),
                revision=change(revisions,"previous","next"),legacyRevision=change(revisions,"old","new"),
                action=alert(rows,final_days))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    data=audit(parser.parse_args().root, datetime.now(ledger.JST))
    print(json.dumps(data,allow_nan=False,indent=2))
    if data["flags"] or data["action"].startswith("rollback"):
        print("::warning::Check H1 paired evidence, flags and rollback runbook")
