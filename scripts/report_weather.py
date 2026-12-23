"""Project only report weather from the restored D0 audit into the Pages build.

No network, model imports, updates to the serving data tree or copying of audit
objects. This is a retrospective comparison, never another weather forecast.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path

JST = timezone(timedelta(hours=9))
HOUR = timedelta(hours=1)
INVALID = (OSError, ValueError, TypeError, KeyError, OverflowError, IndexError)


def _time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("missing UTC offset")
    return stamp.astimezone(JST)


def _read(path: Path) -> dict:
    if path.is_symlink():
        raise ValueError("unexpected link")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError("expected object")
    return data


def _finite(value) -> bool:
    return type(value) in (float, int) and math.isfinite(value)


def _receipt(path: Path, day: date, now: datetime):
    data = _read(path)
    r = data["record"]
    canonical = json.dumps(r, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if (not isinstance(r, dict) or r["schemaVersion"] != 1 or r["targetDate"] != str(day)
            or hashlib.sha256(canonical).hexdigest() != data["sha256"]):
        raise ValueError("invalid receipt")
    issued = _time(r["generatedAt"])
    if issued.date() != day:
        return None  # D-1 controls share these directories at year-end.
    received = _time(r["weatherResponseAt"])
    if (path.name != issued.strftime("%Y%m%d-%H%M%S-%f.json")
            or not (received <= _time(r["inputCutoff"]) <= issued <= _time(r["sealedAt"]) <= now)
            or "input" in r["errors"]):
        raise ValueError("invalid issue")
    return r, issued, received


def _sun(r: dict, day: date, received: datetime):
    sunshine = r.get("amedasSun1h")
    if (not isinstance(sunshine, dict) or sunshine.get("station") != "44132"
            or sunshine.get("unit") != "h" or not isinstance(sunshine.get("observations"), list)):
        return
    for item in sunshine["observations"]:
        try:
            end, value = _time(item["endAt"]), item["value"]
            if (end.date() == day and not (end.minute or end.second or end.microsecond)
                    and end <= _time(item["receivedAt"]) <= received
                    and type(item["quality"]) is int and item["quality"] == 0
                    and _finite(value) and 0 <= value <= 1):
                yield end - HOUR, round(value * 60, 4)
        except INVALID:
            continue


def _daily(root: Path, folder: Path, day: date, now: datetime, sunshine: dict) -> list[dict]:
    start = datetime.combine(day, datetime.min.time(), JST)
    hours = [dict(hour=h, observedC=None, forecastC=None, sunMinutes=None,
                  issuedAt=None, forecastMw=None) for h in range(24)]
    # The final public curve freezes hours as demand observations arrive.
    # Later copies are not new predictions; never attach their updated weather.
    origins = {}
    complete = True
    last_issue = None
    for path in sorted(folder.glob("*.json")):
        try:
            receipt = _receipt(path, day, now)
            if not receipt:
                continue
            r, issued, received = receipt
            last_issue = issued
            for ts, minutes in _sun(r, day, received):
                sunshine[ts.date(), ts.hour] = minutes
            temps, sources = r["tempCFromPrevious01"], r["weatherHourlySources"]
            rows, observed = r["curves"]["official"], r["observations"]
            if (not isinstance(observed, dict)
                    or not all(isinstance(v, list) for v in (temps, sources, rows))
                    or len(temps) != 47 or len(sources) != 24 or len(rows) != 24
                    or not all(isinstance(row, dict) for row in rows)):
                raise ValueError("invalid hourly vectors")
            for h, row in enumerate(rows):
                ts = start + h * HOUR
                if _time(row["ts"]) != ts:
                    raise ValueError("unexpected target")
                temp, source = temps[23 + h], sources[h]
                if str(h) not in observed:
                    origins.pop(h, None)
                if not isinstance(source, str) or not _finite(temp):
                    continue
                kind = source.split("+")[0]
                if kind == "AMEDAS_ACTUAL" and ts <= received:
                    hours[h]["observedC"] = temp
                if str(h) not in observed and kind == "JMA_FORECAST":
                    origins[h] = row, issued, r["policy"], temp
        except INVALID:
            complete = False  # A missing link can hide a newer generation.
    if complete and origins:
        try:
            public = _read(root / "forecast" / f"{day}.json")
            if (public["date"] == str(day) and public["timezone"] == "Asia/Tokyo"
                    and _time(public["d0Refit"]["issuedAt"]) == last_issue
                    and public["availability"] == "ok" and len(public["series"]) == 24):
                for h, (row, issued, policy, temp) in origins.items():
                    if (start + (h + 1) * HOUR <= now
                            and public["series"][h] == row and public["servingPolicyFingerprint"] == policy
                            and _finite(row.get("forecastMw"))):
                        hours[h].update(forecastC=temp, issuedAt=issued.isoformat(),
                                        forecastMw=row["forecastMw"])
        except INVALID:
            pass
    return hours


def project(root: Path, dist: Path, *, now: datetime | None = None) -> int:
    """Write lightweight sidecars only in a clean build, not the data branch."""
    now = now or datetime.now(JST)
    source = root / "ops" / "forecast-audit"
    target = dist / "reports" / "weather"
    if (not source.is_dir() or source.is_symlink() or source.parent.is_symlink()
            or (root / "forecast").is_symlink() or target.is_symlink() or target.parent.is_symlink()
            or target.resolve().is_relative_to(root.resolve())):
        return 0
    sunshine, count = {}, 0
    # Midnight's sun1h ends the PREVIOUS day's final interval. Read newest
    # directories first so this sample is available even across a year boundary.
    for folder in sorted(source.iterdir(), reverse=True):
        if not folder.is_dir() or folder.is_symlink():
            continue
        try:
            day = date.fromisoformat(folder.name)
        except ValueError:
            continue
        if str(day) != folder.name:
            continue
        hours = _daily(root, folder, day, now, sunshine)
        for h, row in enumerate(hours):
            row["sunMinutes"] = sunshine.pop((day, h), None)
        if not any(row[key] is not None for row in hours for key in ("observedC", "forecastC", "sunMinutes")):
            continue
        target.mkdir(parents=True, exist_ok=True)
        path = target / f"{day}.json"
        if path.is_symlink():
            continue
        payload = dict(schema=1, date=str(day), hours=hours)
        path.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False), encoding="utf-8")
        count += 1
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dist", type=Path)
    args = parser.parse_args()
    print(f"Report weather: {project(args.root, args.dist)} days")
