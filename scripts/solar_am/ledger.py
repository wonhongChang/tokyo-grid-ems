"""One immutable Git issue. No lookup via moving latest forecasts."""
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess

from . import FIELDS, IDENTITY, JST, PACKED, RULE, digest, eligible, moment, targets, verified
from .weather import vector


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], timeout=25,
                                    env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})


def source(root, commit):
    from scripts.forecast_audit import verify
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("commit")
    at = datetime.fromtimestamp(int(git(root, "show", "-s", "--format=%ct", commit)), JST)
    day = at.date()
    delta = git(root, "diff", "--no-renames", "--name-only", "--diff-filter=A", commit+"^", commit, "--",
                f"ops/forecast-audit/{day}/", f"forecast_snapshots/{day}/").decode().splitlines()
    audits = [path for path in delta if path.startswith("ops/")]
    if len(audits) != 1:
        raise ValueError("no single regular issue")
    def blob(name):
        return git(root, "show", commit+":"+name)
    record = verified(json.loads(blob(audits[0])))
    sha = record["snapshotBlob"]
    snapshots = {}
    for name in delta:
        if name.startswith("forecast_snapshots/") and git(root, "rev-parse", commit+":"+name).decode().strip() == sha:
            snap = json.loads(blob(name))
            if digest(snap) != record["snapshot"] or snap["series"] != record["curves"]["official"]:
                raise ValueError("inconsistent snapshot")
            snapshots[(commit, str(day), sha)] = name
    issue, _, _ = verify(record, Path(audits[0]), day, commit, at, snapshots)
    if issue.date() != day or issue.hour != at.hour or not targets(issue):
        raise ValueError("outside morning issue")
    return record, at, blob


def simulate(record, blob, solar):
    from .predict import infer
    day = record["targetDate"]
    forecast = json.loads(blob(f"forecast/{day}.json"))
    actual = json.loads(blob(f"actual/{day}.json"))
    cache = blob(".hourly_cache.parquet")
    points, proof = infer(record, forecast, actual, cache, solar)
    return points, dict(cache=sha256(cache).hexdigest(), actual=digest(actual),
                        forecast=digest(forecast), rd=proof)


def observe(root, commit, weather_reader, *, clock=lambda: datetime.now(JST)):
    record, at, blob = source(root, commit)
    issue = moment(record["generatedAt"])
    day = issue.date()
    cutoff = moment(record["inputCutoff"])
    if not eligible(day) or clock().date() != day or clock() < at:
        raise ValueError("not a live study day")
    controls = {str(h): {k: record["curves"]["official"][h][k] for k in FIELDS}
                for h in targets(issue)}
    data = dict(type="issue", identity=IDENTITY, policy=RULE, weights=PACKED,
                origin=commit, gitAt=at.isoformat(), target=str(day), issue=issue.isoformat(),
                cutoff=cutoff.isoformat(), audit=digest(record), control=controls)
    candidate = {}
    status = "no_input"
    try:
        if record.get("longServed") is not True:
            status = "not_j10"
        else:
            status = "weather_unavailable"
            inputs, data["solar"] = vector(day, cutoff, weather_reader(day, cutoff))
            if inputs is not None:
                status = "inference_unavailable"
                candidate, data["inputs"] = simulate(record, blob, inputs)
                status = "measured"
    except Exception as exc:
        # Never copy exception text (including URLs) into a public job or receipt.
        data["fault"] = type(exc).__name__
    sealed = clock()
    for h in list(candidate):
        if sealed >= issue.replace(hour=int(h), minute=0, second=0, microsecond=0):
            del candidate[h]
    if status == "measured" and not candidate:
        status = "late"
    data.update(status=status, prediction=candidate, sealedAt=sealed.isoformat(),
                fallback={h: ("late" if status == "measured" else status) for h in controls if h not in candidate})
    return data
