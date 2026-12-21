"""Issue a research-only D0 forecast with a contemporaneous, independently read Pages comparator."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import sameday_refresh as sd
from scripts import gap14

SITE = "https://wonhongchang.github.io/tokyo-grid-ems/"


def now():
    return datetime.now(sd.src.JST)


def public_read(path):
    url = f"{SITE}{path}?preview={time.time_ns()}"
    with urllib.request.urlopen(url, timeout=12) as resp:
        raw = resp.read(500001)
    if len(raw) > 500000:
        raise ValueError("oversize public response")
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def site_view(day):
    try:
        forecast, sha = public_read(f"forecast/{day}.json")
        if forecast["date"] != day or forecast["availability"] != "ok" or len(forecast["series"]) != 24:
            raise ValueError("incomplete public curve")
        view = dict(sha256=sha, forecast=forecast, receivedAt=now().isoformat())
        try:
            view["marker"] = public_read("ops/pages_release.json")[0]
        except (OSError, ValueError):
            view["marker"] = None
        return view
    except (KeyError, OSError, ValueError) as exc:
        return {"unavailable":type(exc).__name__}


def comparison14_exclusion(record, actual, env):
    """Check the private pair only. A match is not a release permit or a score."""
    before, after = record["siteBefore"], record["siteAfter"]
    marker = before.get("marker")
    base, preview, r = record["dataBaseline"], record["preview"], record["receipt"]
    if (env.get("GITHUB_EVENT_NAME") != "schedule" or env.get("GAP_CRON") != "20 5 * * *"
            or record["attempt"] != "1" or env.get("GITHUB_REF") != "refs/heads/main"):
        return "not_first_scheduled_run"
    if (not isinstance(marker, dict) or marker.get("schema") != 1 or "gap14" in marker
            or marker.get("data") != record["baseSha"] or marker.get("code") != record["codeSha"]
            or marker != after.get("marker") or not before.get("sha256")
            or before["sha256"] != after.get("sha256") or before.get("forecast") != base):
        return "unverified_public_baseline"
    if (r["baseSha"] != record["baseSha"] or r["date"] != record["date"] or r["slot"] != 14
            or r["forecastHash"] != sd.digest(preview) or r["actualHash"] != sd.digest(actual)
            or preview["series"][:15] != base["series"][:15]):
        return "receipt_or_history_mismatch"
    if (len(actual) != 24 or any(p.get("actualSource") != "observed" or p.get("actualMw") is None
                                 for p in actual[:14])):
        return "incomplete_actuals"
    # The name can gain/lose the intraday-residual suffix as new observations arrive.
    identity = ("version", "trainingCutoff", "contract", "nWeeks")
    for doc in (base, preview):
        bands = doc.get("intervalCalibration") or {}
        if (doc["date"] != record["date"] or doc.get("availability") != "ok"
                or any(doc["model"].get(k) != base["model"].get(k) for k in identity)
                or doc["model"].get("artifactSha256") != r["model"]
                or doc.get("servingPolicyFingerprint") != r["policy"]
                or bands.get("artifactSha256") != r["model"]
                or bands.get("servingPolicyFingerprint") != r["policy"]):
            return "model_or_interval_mismatch"
    if preview["intervalCalibration"].get("issuedAt") != r["statusAt"]:
        return "issue_mismatch"
    times = [base["intervalCalibration"]["issuedAt"], before["receivedAt"], r["receivedAt"],
             r["weatherCheckedAt"], r["statusAt"], after["receivedAt"], record["completedAt"]]
    clocks = [datetime.fromisoformat(s) for s in times]
    if (any(t.tzinfo is None or str(t.date()) != record["date"]
            or t.utcoffset() != t.astimezone(sd.src.JST).utcoffset() for t in clocks)
            or clocks != sorted(clocks) or clocks[0].hour != 13 or clocks[-1].hour != 14
            or any(t.hour != 14 or not 20 <= t.minute < 45 for t in clocks[2:5])):
        return "outside_comparison_window"
    return None


def run(base, out):
    if out.exists() or base.resolve() in out.resolve().parents:
        raise ValueError("require new output outside source")
    out.mkdir(parents=True)
    sha = sd.oid(sd.git(base, "rev-parse", "HEAD"))
    start = now()
    limited = gap14.enabled(os.environ, start)
    record = dict(schema=1, codeSha=os.environ["GITHUB_SHA"], baseSha=sha,
                  run=os.environ["GITHUB_RUN_ID"], attempt=os.environ["GITHUB_RUN_ATTEMPT"],
                  start=start.isoformat(), date=str(start.date()), mode="preview")
    if start.hour not in sd.HOURS:
        record["status"] = "expired_slot"
    else:
        day = str(start.date())
        before = site_view(day)
        body = sd.src.fetch_csv()
        received = now()
        if received.hour != start.hour or received.date() != start.date():
            record["status"] = "expired_slot"
        else:
            config = sd.yaml.safe_load((sd.ROOT/"config.yaml").read_bytes())
            delta = out/"delta"
            record["status"] = sd.compute(base, delta, sha, body, received, config,
                                          prestart_only=limited)
            if record["status"] == "changed":
                pr = sd.read(delta/"forecast"/f"{day}.json")
                record["receipt"] = sd.read(delta/"ops/same_day/latest.json")
                record["preview"] = pr
                record["dataBaseline"] = sd.read(base/"forecast"/f"{day}.json")
                after = site_view(day)
                matched = (before.get("sha256") is not None and before["sha256"]==after.get("sha256")
                           and before.get("marker")==after.get("marker"))
                record["siteComparison"] = "observed_stable" if matched else "unavailable"
                record["siteBefore"] = before
                record["siteAfter"] = {k:v for k,v in after.items() if k!="forecast"}
    record["completedAt"] = now().isoformat()
    if start.hour == 14 and not limited and record["status"] == "changed":
        actual = sd.read(delta/"actual"/f"{day}.json")["series"]
        reason = comparison14_exclusion(record, actual, os.environ)
        record["comparison14"] = dict(firstTargetHour=15, baselineHash=sd.digest(record["dataBaseline"]),
                                      eligible=reason is None, exclusion=reason)
        if reason:
            record["siteComparison"] = "unavailable"
    sd.write(out/"evidence.json", record)
    if limited and gap14.enabled(os.environ, now()):
        gap14.package(out, record, os.environ)
    print(json.dumps({k:record.get(k) for k in ("run","baseSha","status","siteComparison","comparison14","completedAt")}))


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--base",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    run(args.base,args.out)
