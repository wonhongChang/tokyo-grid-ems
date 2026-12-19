"""One dated, pre-start D0 release. The writer imports only the standard library."""
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request
from zoneinfo import ZoneInfo

from scripts import pages_release as pages
from scripts.public_artifact_security import check_tree
from scripts.publish_data_branch import _push_with_retry

JST = ZoneInfo("Asia/Tokyo")
MODEL = "c2914b699dc306c61c6eb8f777d99fdebf1f7336dbf83bd01d851156e8b0cdd3"
POLICY = "ba4d14312e56659c46a87b8e9c13750b51e93334dcb59661b8d37e6f2d0647bc"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def enabled(env, at, *, delivery=False):
    return (
        env.get("GITHUB_EVENT_NAME") == "schedule"
        and env.get("GITHUB_REF") == "refs/heads/main"
        and env.get("GITHUB_RUN_ATTEMPT") == "1"
        and env.get("GAP_CRON") == "20 5 * * *"
        and env.get("TGEMS_EXTRA_MODE") == "preview"
        and env.get("TGEMS_PAGES_RECOVERY") == "1"
        and env.get("TGEMS_WRITER_FENCING_CONFIRMED") == "1"
        and at.tzinfo is not None
        and at.utcoffset() == at.astimezone(JST).utcoffset()
        and env.get("TGEMS_GAP14_DATE") == str(at.date())
        and at.hour == 14 and 20 <= at.minute < (55 if delivery else 45)
    )


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(obj):
    return sha(json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode())


def read(path):
    return json.loads(path.read_bytes())


def paths(day):
    return ["status.json", f"actual/{day}.json", f"forecast/{day}.json", f"alerts/{day}.json",
            f"ops/same_day/{day}/14.json"]


def package(root, record, env):
    """Never upload the private scratch delta or correction diagnostics."""
    if record.get("status") != "changed":
        return
    day = record["date"]
    before, after = record["siteBefore"], record["siteAfter"]
    marker = before.get("marker") or {}
    if not (record["siteComparison"] == "observed_stable" and before["sha256"] == after["sha256"]
            and marker == after["marker"] and marker.get("schema") == 1
            and marker.get("data") == record["baseSha"] and marker.get("code") == record["codeSha"]
            and before["forecast"] == record["dataBaseline"]):
        print("Preview retained; matching public baseline not proven.")
        return
    files = paths(day)
    payload = {rel: read(root / "delta" / rel) for rel in files[:4]}
    receipt = dict(record["receipt"], code=record["codeSha"], run=record["run"],
                   baselineHash=digest(before["forecast"]), firstTargetHour=15)
    require(payload[files[2]] == record["preview"] and record["run"] == env["GITHUB_RUN_ID"],
            "preview and release differ")
    payload["receipt"] = receipt
    raw = json.dumps(payload, allow_nan=False, separators=(",", ":")).encode()
    (root / "gap14.json").write_bytes(raw)
    pages.output("candidate", sha(raw))


def validate(root, payload, env, base, now, *, delivery=False):
    require(enabled(env, now, delivery=delivery), "not an approved 14:20 slot")
    day = str(now.date())
    files = paths(day)
    require(set(payload) == {*files[:4],"receipt"}, "unexpected release files")
    status, actual, forecast, alerts = (payload[p] for p in files[:4])
    r = payload["receipt"]
    if not delivery:
        require(not (root / files[-1]).exists(), "already published")
    require(r["run"] == env["GITHUB_RUN_ID"] and r["code"] == pages.oid(env["GITHUB_SHA"])
            and r["baseSha"] == base and r["scope"] == "same_day_only" and r["slot"] == 14
            and r["date"] == day and r["firstTargetHour"] == 15 and r["version"] == 1,
            "wrong receipt or attempt")
    old_status, old_actual, old = (read(root / rel) for rel in files[:3])
    generated = datetime.fromisoformat(r["statusAt"])
    received = datetime.fromisoformat(r["receivedAt"])
    checked = datetime.fromisoformat(r["weatherCheckedAt"])
    prior = datetime.fromisoformat(old["intervalCalibration"]["issuedAt"]).astimezone(JST)
    require(prior.date() == now.date() and prior.hour == 13 and prior < received <= checked <= generated <= now
            and enabled(env, received) and enabled(env, generated)
            and prior <= datetime.fromisoformat(old_status["lastUpdatedAt"]) < received,
            "stale or expired release")
    require(r["baselineHash"] == digest(old) and r["forecastHash"] == digest(forecast)
            and r["actualHash"] == digest(actual["series"])
            and re.fullmatch("[0-9a-f]{64}", r["inputKey"]), "receipt mismatch")
    require(old["model"] == forecast["model"] and forecast["model"]["artifactSha256"] == r["model"] == MODEL
            and old["servingPolicyFingerprint"] == forecast["servingPolicyFingerprint"] == r["policy"] == POLICY
            and forecast["intervalCalibration"]["issuedAt"] == r["statusAt"]
            and forecast["intervalCalibration"]["preservedThroughHour"] == 14, "incompatible forecast")
    require(all(x["date"] == day and x["availability"] == "ok" and x["timezone"] == "Asia/Tokyo"
                for x in (actual, forecast, alerts, old, old_actual)), "invalid public document")
    require({**old_status, "today": status["today"], "lastUpdatedAt": r["statusAt"]} == status
            and status["today"]["forecastBuiltAt"] == r["statusAt"]
            and status["today"]["date"] == old_status["today"]["date"] == day,
            "non-D0 status change")
    require(forecast["series"][:15] == old["series"][:15] and len(forecast["series"]) == 24
            and forecast["series"][15:] != old["series"][15:],
            "expected changes to future hours only")
    for hour, point in enumerate(forecast["series"]):
        bounds = [point[k] for k in ("p99LowerMw", "p95LowerMw", "forecastMw", "p95UpperMw", "p99UpperMw")]
        require(point["ts"] == f"{day}T{hour:02d}:00:00+09:00"
                and all(type(v) in (float, int) and math.isfinite(v) for v in bounds)
                and bounds == sorted(bounds), "invalid release point or interval")
    peak = max(forecast["series"], key=lambda p: p["forecastMw"])
    require(peak["forecastMw"] == forecast["peak"]["forecastMw"] == status["today"]["peakForecastMw"]
            and peak["ts"] == forecast["peak"]["at"] == status["today"]["peakForecastAt"],
            "inconsistent peak")
    require(len(actual["series"]) == len(old_actual["series"]) == 24, "invalid actual series")
    for i, (a, b) in enumerate(zip(old_actual["series"], actual["series"], strict=True)):
        require(a["ts"] == b["ts"] == f"{day}T{i:02d}:00:00+09:00", "invalid observation key")
        observed = b.get("actualSource") == "observed"
        require(a.get("actualSource") != "observed" or observed, "observation lost")
        if observed:
            require(i < 14 and math.isfinite(b["actualMw"]) and b["actualMw"] > 0, "invalid observation")
    require(all(p.get("actualSource") == "observed" for p in actual["series"][:14]),
            "missing completed hour")
    return files


def delivery_window(env, data, now):
    require(enabled(env, now, delivery=True) and pages.oid(env["GAP14_ANCHOR"]) == pages.oid(data),
            "superseded or late supplemental release")


def check_visible(env, data, fetch):
    """A regular deployment or rollback may have the exact same code/data pair."""
    day = env["TGEMS_GAP14_DATE"]
    require(re.fullmatch(r"\d{4}-\d{2}-\d{2}", day), "invalid day")
    mark = json.loads(fetch("ops/pages_release.json"))
    require(mark.get("schema") == 1 and mark.get("code") == pages.oid(env["GITHUB_SHA"])
            and mark.get("data") == pages.oid(data)
            and mark.get("gap14") == {"date": day, "sha256": env["GAP14_DIGEST"]},
            "supplement not visible")
    files = paths(day)
    raw = fetch(files[-1])
    require(sha(raw) == env["GAP14_DIGEST"], "different live supplement")
    bundle = json.loads(raw)
    receipt = bundle["receipt"]
    require(receipt["run"] == env["GITHUB_RUN_ID"] and receipt["date"] == day, "wrong issue")
    for path in files[:4]:
        doc = json.loads(fetch(path))
        if path == "status.json":
            # stamp also adds H1 health, finalization and tomorrow's issue metadata.
            require(doc["lastUpdatedAt"] == receipt["statusAt"] and doc["today"] == bundle[path]["today"],
                    "stale Pages status")
        else:
            require(doc == bundle[path], "live document differs from candidate")
    require(json.loads(fetch("ops/pages_release.json")) == mark, "release changed during verification")


def confirm(env, data):
    owner, repo = env["GITHUB_REPOSITORY"].split("/")

    def fetch(path):
        url = f"https://{owner}.github.io/{repo}/{path}?gap14={time.time_ns()}"
        with urllib.request.urlopen(url, timeout=6) as response:
            raw = response.read(500001)
        require(len(raw) <= 500000, "oversize response")
        return raw

    # No lock, credentials, re-deployment or provider calls while the CDN converges.
    for delay in (0, 8, 20):
        time.sleep(delay)
        try:
            check_visible(env, data, fetch)
            at = datetime.now(JST)
            print("Pages supplement and D0 documents verified at", at.isoformat())
            require(str(at.date()) == env["TGEMS_GAP14_DATE"] and at.hour == 14, "late visibility")
            return
        except (OSError, ValueError, TypeError, KeyError) as exc:
            print("Visibility not confirmed:", type(exc).__name__)
    raise SystemExit("No verified pre-start release; check the marker, do not backfill")


def project(dist, data, env, now):
    """Project only on a disposable build. A regular restore must never ingest the supplement."""
    delivery_window(env, data, now)
    require(dist.resolve().parts[-2:] == ("web", "dist"), "not Pages build output")
    check_tree(dist, pages=True, scan_text=False)
    day = str(now.date())
    record = dist / paths(day)[-1]
    raw = record.read_bytes()
    require(len(raw) <= 500000 and sha(raw) == env["GAP14_DIGEST"], "different supplement")
    payload = json.loads(raw)
    files = validate(dist, payload, env, pages.oid(payload["receipt"]["baseSha"]), now, delivery=True)
    for rel in files[:4]:
        (dist / rel).write_text(json.dumps(payload[rel], allow_nan=False, ensure_ascii=False), encoding="utf8")
    pages.verify_payload(dist, day)


def publish(root, raw, env, clock=lambda: datetime.now(JST)):
    """Only run in a disposable linked checkout of the exact data commit."""
    require(len(raw) <= 500000 and sha(raw) == env["CANDIDATE_SHA"], "artifact mismatch")
    require(enabled(env, clock()), "approval absent or expired")
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

    base = pages.oid(git("rev-parse", "HEAD"))
    require(not git("status", "--porcelain", "--untracked-files=all"), "dirty checkout")
    pages.plain_git_tree(root)
    check_tree(root, worktree=True, scan_text=False)
    payload = json.loads(raw)
    files = validate(root, payload, env, base, clock())
    # Do not alter actual/forecast, status, ETL state, or regular snapshot retention.
    # A later failed provider fetch reuses those files as tomorrow's lag inputs.
    ledger = root / files[-1]
    ledger.parent.mkdir(exist_ok=True, parents=True)
    with ledger.open("xb") as out:
        out.write(raw)
    pages.verify_payload(root, env["TGEMS_GAP14_DATE"])
    check_tree(root, worktree=True)
    git("add", "--", files[-1])
    staged = set(git("diff", "--cached", "--name-only", "--no-renames").splitlines())
    require(staged == {files[-1]}, "unexpected staged changes")
    git("-c", "user.name=github-actions[bot]", "-c",
        "user.email=github-actions[bot]@users.noreply.github.com", "commit", "-m",
        "chore: limited 14:20 JST same-day refresh")
    live = pages.marker()
    require(live and live.get("schema") == 1 and live.get("data") == base and live.get("code") == env["GITHUB_SHA"],
            "Pages advanced or behind")
    require(pages.remote_tip("main", cwd=root) == env["GITHUB_SHA"]
            and pages.remote_tip(cwd=root) == base, "stale input; skip without rebasing")
    require(enabled(env, clock()), "deadline passed")
    _push_with_retry(root, base, attempts=1)
    return pages.oid(git("rev-parse", "HEAD"))


if __name__ == "__main__":
    if sys.argv[1] == "project":
        project(Path("web/dist"), sys.argv[2], os.environ, datetime.now(JST))
    elif sys.argv[1] == "check-window":
        delivery_window(os.environ, sys.argv[2], datetime.now(JST))
    elif sys.argv[1] == "confirm":
        confirm(os.environ, sys.argv[2])
    elif sys.argv[1] == "publish":
        pages.output("sha", publish(Path(sys.argv[2]), Path(sys.argv[3]).read_bytes(), os.environ))
    else:
        raise SystemExit("expected publish, project or check-window")
