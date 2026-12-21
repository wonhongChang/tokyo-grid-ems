"""Offline W shadow on the last complete JST week; never imported by ETL."""
import argparse
from collections import defaultdict
from contextlib import chdir
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import subprocess

from python.eval import replay_departure as replay
from python.eval import weekly_challenger as weekly
from scripts.hourly_level_monitor import change, paired


def prefetch(repo, origins):
    """Materialize just the issue blobs in a disposable partial clone."""
    needed={replay._git("rev-parse", f"{replay.TRAINING_TREE}:{replay.CACHE}").decode().strip()}
    for day,sha in origins:
        paths=[f"forecast_snapshots/{day}", f"forecast/{day}.json", f"actual/{day}.json",
               f"reports/internal/operational-calibration/{day}.json", replay.CACHE]
        names=replay._git("diff-tree","--no-commit-id","--diff-filter=A","--no-renames",
                          "--name-only","-r",sha,"--",paths[0]).decode().splitlines()
        if not names:
            continue
        objects=replay._git("ls-tree","-r","--format=%(objectname)",sha,"--",*paths[1:],*names)
        needed.update(objects.decode().splitlines())
    materialize(repo, sorted(needed))


def materialize(repo, objects):
    git = ["git", "-C", str(repo)]

    def missing(ids):
        result = subprocess.run([*git, "--no-lazy-fetch", "cat-file", "--batch-check"],
                                input="".join(x+"\n" for x in ids), text=True, check=True,
                                stdout=subprocess.PIPE)
        return [oid for oid, line in zip(ids, result.stdout.splitlines(), strict=True)
                if not line.startswith(oid+" blob ")]

    pending = missing(objects)
    for i in range(0, len(pending), 32):
        chunk = pending[i:i+32]
        # Explicit blob wants can be refused by shallow servers. Never trust
        # fetch's exit code alone: check the exact local objects before replay.
        result = subprocess.run([*git, "-c", "fetch.negotiationAlgorithm=noop",
                                 "fetch","--no-tags","--no-write-fetch-head","--no-auto-maintenance",
                                 "--no-recurse-submodules","--refmap=","origin",*chunk],
                                stderr=subprocess.PIPE)
        unresolved = missing(chunk)
        if unresolved:
            print(f"::notice::Hydrating {len(unresolved)} blobs with the partial clone reader "
                  f"(batch status {result.returncode})", flush=True)
            subprocess.run([*git,"cat-file","--batch"], input="".join(x+"\n" for x in unresolved),
                           text=True, stdout=subprocess.DEVNULL, check=True)
            if missing(unresolved):
                raise RuntimeError("incomplete Git issue input; refusing partial shadow results")


def score(rows):
    by_target=defaultdict(list)
    for row in rows:
        by_target[row["date"],row["hour"]].append(row)
    revisions,closest=[],[]
    for group in by_target.values():
        group.sort(key=lambda x:x["gitAt"])
        closest.append(group[-1])
        for a,b in zip(group,group[1:]):
            if a["gitAt"]>=b["gitAt"] or a["y"]!=b["y"]:
                raise ValueError("ambiguous issue order or mixed actual vintage")
            revisions.append(dict(hour=b["hour"],y=b["y"],a=a["legacy"],b=b["legacy"],
                                  c=a["served"],d=b["served"]))
    def summary(sample,steps):
        result=paired(sample)
        result.pop("champion",None)
        return dict(**result,championRevision=change(steps,"a","b"),wRevision=change(steps,"c","d"))
    return dict(allIssues=summary(rows,revisions),closest=summary(closest,[]),
                byTarget={str(h):summary([r for r in rows if r["hour"]==h],
                                         [r for r in revisions if r["hour"]==h])
                          for h in sorted({r["hour"] for r in rows})})


def run(repo, out, fetch=False, standalone=False):
    if standalone:
        out.mkdir(parents=True, exist_ok=False)
        tip=weekly._git(repo,"rev-parse","HEAD")
    else:
        report=json.loads((out/"report.json").read_bytes())
        tip=report["dataSha"]
    origins=weekly._origins(repo,tip)
    if standalone:
        latest=datetime.fromtimestamp(int(weekly._git(repo,"log","-1","--format=%ct",tip)), replay.dp.JST)
        monday=latest.date()-timedelta(days=latest.weekday())
        anchor=weekly._last(origins,monday,7,11)
        if not anchor:
            raise ValueError("missing Monday snapshot")
        label_sha=anchor[1]
    else:
        monday=datetime.fromisoformat(report["latest"]["capturedAt"]).date()
        label_sha=report["labelSha"]
    labels=weekly._finalized(repo,label_sha,monday)
    days=[monday-timedelta(days=i) for i in range(7,0,-1)]
    commits=[(d,sha) for d in days for at,sha in origins.get(d,[]) if at.hour<23]
    missing={str(d):"missing_regular_origin" for d in days if not origins.get(d)}
    rows=[]
    with chdir(repo):
        if fetch:
            prefetch(repo,commits)
        model=replay.fit_baseline()
        for day,sha in commits:
            truth=weekly._actuals(labels,day)
            if len(truth)!=24:
                missing[sha]="not_final"
                continue
            try:
                issue=replay.from_commit(model,sha)
            except ValueError as exc:
                missing[sha]=str(exc)
                continue
            for point in issue["points"]:
                h=point["hour"]
                rows.append(dict(date=str(day),hour=h,gitAt=issue["gitAt"],originSha=sha,
                                 championSha256=issue["championSha256"],
                                 y=float(truth[h]),champion=point["controlMw"],legacy=point["controlMw"],
                                 issuedMw=point["championMw"],
                                 served=point["candidateMw"]))
    stats=score(rows)
    weekly._write(out/"departure-rows.json",rows)
    weekly._write(out/"departure.json",dict(
        scope="Git availability only; legacy=before W, served=simulated W, issuedMw=actual main point",
        model=replay.dp.MODEL,dataSha=tip,trainingTree=replay.TRAINING_TREE,labelSha=label_sha,
        hashes={j:hashlib.sha256(b.model_to_string().encode()).hexdigest() for j,b in model.boosters.items()},
        exclusions=missing,**stats))
    if missing:
        print(f"::warning::W excluded {len(missing)} origins/dates; inspect departure.json")
    if stats["allIssues"].get("days",0)!=7:
        raise RuntimeError("incomplete W shadow week")
    print("Weekly W paired issues:",len(rows),"08 JST:",stats["byTarget"].get("8"))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--prefetch",action="store_true")
    parser.add_argument("--standalone",action="store_true",help="Retry the W audit without fitting v14")
    args=parser.parse_args()
    run(args.repo.resolve(),args.out.resolve(),args.prefetch,args.standalone)
