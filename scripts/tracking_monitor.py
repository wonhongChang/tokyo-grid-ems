"""Read-only D0 audit of first Git additions, not a Pages delivery or timestamp authority."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd

from python.eval.promotion_routes import screen
from python.forecast import tracking_shadow as shadow
from python.forecast.hourly_next import JST, moment
from scripts.hourly_level_monitor import profile

FIRST = date(2026, 12, 22)
ARMS = ("T", "TW", "TS", "TWS")


def evidence(root):
    def git(*args):
        return subprocess.check_output(["git","-C",str(root),*args],text=True).strip()
    if Path(git("rev-parse","--show-toplevel")).resolve() != root.resolve():
        raise ValueError("supply a clean data checkout")
    if git("status","--porcelain","--",str(shadow.ROOT.as_posix()),"actual",".etl_state.json"):
        raise ValueError("dirty evaluation inputs")
    boundary = Path(git("rev-parse","--path-format=absolute","--git-path","shallow"))
    shallow = set(boundary.read_text().splitlines()) if boundary.exists() else set()
    changes = git("log","--first-parent","--no-renames","--format=#%H %ct","--name-status","--",
                  shadow.ROOT.as_posix()).splitlines()
    added = {}
    for line in changes:
        if line.startswith("#"):
            sha, stamp = line[1:].split()
        elif line:
            action, rel = line.split("\t",1)
            if action != "A" or rel in added:
                raise ValueError("non-append-only tracking history")
            if sha not in shallow:
                added[rel] = (sha,datetime.fromtimestamp(int(stamp), JST))
    return git("rev-parse","HEAD"), added


def truth(root, day, ok):
    if str(day) not in ok:
        return None
    path = root / "actual" / (str(day)+".json")
    if not path.exists():
        return None
    data = json.loads(path.read_bytes())
    rows = data["series"]
    if (data["date"] != str(day) or data["availability"] != "ok" or data.get("provisional")
            or data.get("finalized") is False or data.get("isFinal") is False or len(rows)!=24):
        return None
    for i,x in enumerate(rows):
        if (x["ts"] != f"{day}T{i:02}:00:00+09:00" or x.get("provisional") or x.get("finalized") is False
                or x.get("actualSource") not in (None,"observed","observed_legacy")
                or not 1000 <= (x.get("actualMw") or 0) <= 100000):
            return None
    return [x["actualMw"] for x in rows]


def metrics(group):
    out = {"rows":len(group)}
    if not len(group):
        return out
    for key in ARMS:
        error = (group[key]-group.actual).abs().astype(float)
        link = group["link"+key].dropna()
        delta = group["change"+key].dropna()
        out[key] = dict(mae=round(error.mean(),2),p95=round(error.quantile(.95),2),
                        max=round(error.max(),2),linkMAE=round(link.mean(),2) if len(link) else None,
                        revisions=len(delta),revisionP95=round(delta.quantile(.95),2) if len(delta) else None,
                        harmful=round(group["harm"+key].sum(),2))
    for a,b in (("T","TW"),("T","TWS"),("TW","TWS"),("T","TS")):
        out[b+"Minus"+a] = round(out[b]["mae"]-out[a]["mae"],2)
    return out


def report(root, proofs, start, stop):
    ok = set(json.loads((root/".etl_state.json").read_bytes())["okDates"])
    days = (stop-start).days+1
    if not 1 <= days <= 28:
        raise ValueError("evaluation window")
    expected = {f"{start+timedelta(days=d)}T{h:02}:{m:02}:00+09:00"
                for d in range(days) for h,m in shadow.SLOTS.items()}
    seen, success, states = set(),set(),Counter()
    rows, paired, unconfirmed, receipts = [], [], [], {}
    for day in (start+timedelta(days=i) for i in range(days)):
        actual = truth(root,day,ok)
        if not actual:
            unconfirmed.append(str(day))
        regime = profile(root,day,ok)[0]
        for path in sorted((root/shadow.ROOT/str(day)).glob("*.json")):
            proof = proofs.get(path.relative_to(root).as_posix())
            if not proof:
                states["noGitProof"] += 1
                continue
            sha, commit = proof
            blob = shadow.read(path)
            r = blob["record"]
            issued, sealed = map(moment,(r["issuedAt"],r["sealedAt"]))
            slot = r["scheduled"]
            if (issued.date()!=day or issued>sealed or moment(r["inputCutoff"])>issued
                    or path.stem != issued.strftime("%H%M%S-%f") or r["policy"]!=shadow.tw.POLICY
                    or r["tArtifact"]!=shadow.refit.winter.ARTIFACT or r["sArtifact"]!=shadow.S
                    or r["wArtifact"]!=shadow.tw.W or commit < sealed.replace(microsecond=0)):
                raise ValueError("unverified issue")
            receipts[blob["sha256"]] = sha
            if slot in expected:
                seen.add(slot)
            states[r["status"]] += 1
            states["served:"+r.get("servedArtifact",r["tArtifact"])] += 1
            states["calendar:"+(r.get("calendarVersion") or "statutory-original")] += 1
            if r["status"]!="ok":
                continue
            states["S:"+r["sStatus"]] += 1
            states["W:"+r["wStatus"]] += 1
            err = r["sStatus"].startswith("error") or r["wStatus"].startswith("fallback")
            if slot in expected and not err:
                success.add(slot)
            if not actual:
                continue
            # A cold-origin stratum, not an official cold-wave declaration.
            temp = [v for v in r["tempC"] if v is not None]
            cold = len(temp)==24 and min(temp)<=4
            for target in r["targets"]:
                at = moment(target["start"])
                h = at.hour
                if at.date()!=day or at.minute or at.second or at.microsecond or at<=issued:
                    raise ValueError("target clock")
                if target["late"] or at <= max(sealed,commit):
                    states["lateRows"] += 1
                    continue
                curve = r["curves"]
                active = r["sStatus"]=="applied"
                linked = r.get("h1") or {}
                row = dict(day=str(day),h=h,issue=issued,actual=actual[h],eligible=active,
                           cold=cold,regime=regime,sha=sha,origin=blob["sha256"],
                           publicW=r["served"]=="applied")
                if linked.get("target")==at.isoformat():
                    row.update(H1=linked["H1"],L=linked["L"])
                for k in ARMS:
                    row[k] = curve[k][h]
                    if h==issued.hour+1:
                        row["link"+k] = abs((row[k]-curve[k][h-1])-(actual[h]-actual[h-1]))
                rows.append(row)
                lo,hi,outer,upper = r["widths"][h]
                def point(y):
                    return dict(predicted=y,p95Lower=y-lo,p95Upper=y+hi,p99Lower=y-outer,p99Upper=y+upper)
                paired.append(dict(date=day,hour=h,horizon="D0",issuedAt=issued,actual=actual[h],
                                   originSha=sha,incumbent=point(row["TW"]),
                                   challenger=point(row["TWS"]) if active else None))
    quality = dict(expected=len(expected),scheduled=len(seen),succeeded=len(success),
                   missing=sorted(expected-seen),failed=sorted(seen-success),counts=dict(states))
    result = dict(start=str(start),stop=str(stop),schedule=quality,unconfirmed=unconfirmed,
                  origins=receipts,decision="insufficient",days=days)
    if not rows:
        return result
    df = pd.DataFrame(rows).sort_values("issue")
    if df.duplicated(["day","issue","h"]).any():
        raise ValueError("repeated target")
    for k in ARMS:
        if "link"+k not in df:
            df["link"+k]=np.nan
        change = df.groupby(["day","h"])[k].diff()
        df["change"+k]=change.abs()
        df["harm"+k]=((df[k]-df.actual).abs()-(df[k]-change-df.actual).abs()).clip(lower=0)
    closest = df.drop_duplicates(["day","h"],keep="last")
    scores = dict(all=metrics(df),eligible=metrics(df[df.eligible]),closest=metrics(closest),
                  servedW=metrics(df[df.publicW]),
                  hourly={str(h):metrics(g) for h,g in df.groupby("h")},
                  coldOrigin=metrics(df[df.cold]),daily={d:metrics(g) for d,g in df.groupby("day")},
                  regime={k:metrics(g) for k,g in df.groupby("regime")})
    for anchor in ("H1","L"):
        if anchor in df:
            match = df.dropna(subset=[anchor])
            if len(match):
                scores[anchor] = dict(**metrics(match),referenceMae=round((match[anchor]-match.actual).abs().mean(),2))
    gate = screen(paired,horizon="D0",route="general",expected_days=days)
    result.update(scores=scores,paired=gate)
    if days>=21 and gate["selectedDays"]>=21 and scores["eligible"]["rows"]>=1000:
        safe = (len(success)>=.9*len(expected) and not unconfirmed and gate["decision"]=="eligible_for_approval"
                and scores["closest"]["TWSMinusTW"]<=0 and scores["all"]["TWS"]["harmful"]<=scores["all"]["TW"]["harmful"])
        for stat in ("linkMAE","revisionP95"):
            a,b = (scores["all"][k][stat] for k in ("TW","TWS"))
            safe = safe and a is not None and b is not None and b<=1.1*a
        result["decision"] = "approval_review" if safe else "hold"
    return result


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("data",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("--through",type=date.fromisoformat,default=datetime.now(JST).date()-timedelta(days=1))
    args = cli.parse_args()
    sha, proofs = evidence(args.data)
    end = min(args.through,shadow.refit.winter.LAST_DAY)
    if end < FIRST:
        result = dict(decision="not_started")
    else:
        result = report(args.data,proofs,max(FIRST,end-timedelta(days=27)),end)
    result["dataSha"] = sha
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False),encoding="utf8")
    print(result["decision"],result.get("schedule"),result.get("scores",{}).get("all"))
    q = result.get("schedule",{})
    if q.get("missing") or q.get("failed") or result.get("unconfirmed"):
        print("::warning::Incomplete D0 shadow coverage; check tracking report")


if __name__ == "__main__":
    main()
