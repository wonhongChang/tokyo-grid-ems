"""Opt-in extension of existing runs, without a publication token, clock or UI of its own."""
from datetime import datetime
import os
from pathlib import Path
import sys

from . import DAY, FIRST, JST, LAST, code_hash, eligible, write
from . import archive


def plan(task, now):
    d, h = now.date(), now.hour
    if task == "after-issue" and eligible(d) and h in range(5, 11):
        return "score-issue", d
    if task == "outside-issue":
        if h in (20, 22) and eligible(d + DAY):
            return "receive-06", d + DAY
        if h in (2, 4) and eligible(d):
            return "receive-12", d
        if h == 14 and FIRST < d <= LAST + 4*DAY and (eligible(d-DAY) or eligible(d-2*DAY)):
            return "review", d
    return "skip", d


def output(key, value):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as f:
        print(f"{key}={value}", file=f)


def run(task):
    if (os.environ.get("GITHUB_REF") != "refs/heads/main" or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"
            or os.environ.get("TGEMS_SOLAR_AM_SHADOW") != "1"):
        return
    now = datetime.now(JST)
    mode, day = plan(task, now)
    if mode == "skip":
        return
    if mode.startswith("receive-"):
        name = archive.weather_name(day, int(mode[-2:]))
        if sys.argv[1] == "plan" and next(archive.items(name), None):
            print("A solar receipt already exists.")
            return
    if sys.argv[1] == "plan":
        output("mode", mode)
        output("day", day)
        return
    if mode != os.environ["MODE"] or str(day) != os.environ["STUDY_DAY"]:
        raise ValueError("outside planned clock")
    if mode.startswith("receive-"):
        from .weather import collect
        record = collect(day, int(mode[-2:]))
    elif mode == "review":
        from .score import report, SUMMARY
        record = report(Path("evidence"), day)
        name = SUMMARY
    else:
        from .ledger import observe
        from .score import issue_name
        name = issue_name(day)
        record = observe(Path("evidence"), os.environ["ORIGIN_SHA"], archive.weather)
    record.update(commit=os.environ["GITHUB_SHA"], run=os.environ["GITHUB_RUN_ID"], code=code_hash())
    write(Path(os.environ["RUNNER_TEMP"]) / "solar-am", record)
    output("name", name)
    print("Solar AM:", record["type"], record.get("status", "recorded"))


if __name__ == "__main__":
    try:
        run(os.environ["SOLAR_TASK"])
    except Exception as exc:
        print(f"::warning::Solar AM evidence unavailable ({type(exc).__name__}); no publication changes.")
        sys.exit(1)
