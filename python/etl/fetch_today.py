#!/usr/bin/env python3
"""
Fetch TEPCO juyo-d1-j.csv (today's intraday data) and write
web/public/actual/YYYY-MM-DD.json with today's hourly rows.

URL: https://www.tepco.co.jp/forecast/html/images/juyo-d1-j.csv
The same response contains hourly values and a separate five-minute section.

Hours whose actual value is not published yet are kept with actualMw=null.
At the final 23:00 hour, the late-day workflow has no later same-day retry,
so TEPCO's forecast is used as a marked fallback when the actual is still blank.

Usage:
    python python/etl/fetch_today.py
    python python/etl/fetch_today.py --out web/public
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path
from zoneinfo import ZoneInfo

_REPO_ROOT = Path(__file__).resolve().parents[2]
_JUYO_URL = "https://www.tepco.co.jp/forecast/html/images/juyo-d1-j.csv"
_HOURLY_HEADER_PREFIX = "DATE,TIME,"
_MAX_BYTES = 512 * 1024

JST = ZoneInfo("Asia/Tokyo")
OBSERVED_ACTUAL_SOURCE = "observed"
TEPCO_FORECAST_FALLBACK_SOURCE = "tepco_forecast_fallback"


def _retry_hint(headers) -> str:
    value = (headers or {}).get("Retry-After")
    if value is None:
        return "none"
    if value.isascii() and value.isdecimal() and len(value) <= 10:
        return f"{int(value)}s"
    try:
        return parsedate_to_datetime(value).isoformat()
    except (TypeError, ValueError, OverflowError):
        return "invalid"


def _check_response(text: str, received: datetime) -> None:
    # A mirror may return HTML, yesterday's file or a truncated CSV with HTTP 200.
    day, rows = parse_hourly(text, now=received, strict=True)
    start = received.replace(hour=0, minute=0, second=0, microsecond=0)
    if day != str(start.date()) or len(rows) != 24:
        raise ValueError("unexpected date or incomplete hourly section")
    for h, row in enumerate(rows):
        if row["ts"] != (start + timedelta(hours=h)).isoformat():
            raise ValueError("unexpected hourly timestamp")


def fetch_csv() -> str:
    """One request per attempt. Never replay a stale response as a new receipt."""
    req = urllib.request.Request(_JUYO_URL, headers={
        "User-Agent": "TokyoGridEMS/1.0 (+https://github.com/wonhongChang/tokyo-grid-ems)",
        "Accept": "text/csv,text/plain,application/octet-stream",
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(_MAX_BYTES + 1)
            if r.status != 200 or len(data) > _MAX_BYTES:
                raise ValueError("unexpected response")
            text = data.decode("shift-jis")
            received = datetime.now(JST)
            _check_response(text, received)
            return text
    except urllib.error.HTTPError as e:
        with e:
            reason = f"HTTP {e.code} fetching {_JUYO_URL} retry_after={_retry_hint(e.headers)}"
    except (OSError, HTTPException) as e:
        reason = f"transport={type(e).__name__}"
    except (ValueError, csv.Error, OverflowError):
        reason = "invalid_or_stale_csv"
    prefix = "::warning::" if os.getenv("GITHUB_ACTIONS") == "true" else ""
    print(f"{prefix}[TODAY] {reason} checked_at={datetime.now(JST).isoformat()} "
          "attempts=1 fresh_receipt=false", file=sys.stderr)
    raise SystemExit(1)


def subhour_observation(text: str, received: datetime, issued: datetime) -> dict | None:
    """Summarize only a contiguous prefix of the issue hour, never a completed hourly actual."""
    start = issued.replace(minute=0, second=0, microsecond=0)
    if not start <= received <= issued:
        return None

    active = False
    values = []
    for row in csv.reader(text.splitlines()):
        if not active:
            if row[:2] == ["DATE", "TIME"] and len(row) >= 3:
                active = unicodedata.normalize("NFKC", row[2]) == "当日実績(5分間隔値)(万kW)"
            continue
        if not row or not row[0].strip():
            break
        if len(row) < 3:
            return None
        value = row[2].strip()
        if not value or value == "0":
            continue  # Future slots in the same CSV are usually blank.
        ts = datetime.strptime(f"{row[0]} {row[1]}", "%Y/%m/%d %H:%M").replace(tzinfo=JST)
        if ts.date() != start.date() or ts > received:
            return None
        if ts < start:
            continue
        if ts != start + timedelta(minutes=5 * len(values)) or not value.isdecimal() or int(value) <= 0:
            return None
        values.append(int(value) * 10)

    if not values:
        return None
    return {
        "receivedAt": received.isoformat(),
        "latestAt": (start + timedelta(minutes=5 * (len(values) - 1))).isoformat(),
        "latestMw": values[-1],
        "partialMeanMw": sum(values) / len(values),
        "sampleCount": len(values),
    }


def _to_float(value: str) -> float | None:
    stripped = value.strip()
    if not stripped:
        return None
    try:
        return float(stripped)
    except ValueError:
        return None


def _use_final_hour_forecast_fallback(
    ts: datetime,
    actual_mankw: float | None,
    tepco_fc_mankw: float | None,
    now: datetime,
) -> bool:
    if actual_mankw is not None and actual_mankw > 0:
        return False
    if tepco_fc_mankw is None or tepco_fc_mankw <= 0:
        return False

    now_jst = now.astimezone(JST)
    age = now_jst - ts
    return ts.hour == 23 and timedelta(minutes=30) <= age <= timedelta(hours=2)


def parse_hourly(
    text: str, now: datetime | None = None, *, strict: bool = False
) -> tuple[str | None, list[dict]]:
    """
    Find the first DATE,TIME hourly block and return (date_iso, series).

    Values in the CSV are in 10 MW units; stored as MW (x10) to match ETL output.
    """
    now = now or datetime.now(tz=JST)
    lines = text.splitlines()

    header_idx = None
    for i, line in enumerate(lines):
        if line.startswith(_HOURLY_HEADER_PREFIX):
            header_idx = i
            break

    if header_idx is None:
        return None, []

    date_iso = None
    series: list[dict] = []

    for line in lines[header_idx + 1:]:
        stripped = line.strip()
        if not stripped or not stripped[:4].isdigit():
            break

        parts = next(csv.reader([stripped]), [])
        if len(parts) < 6:
            continue

        date_str, time_str, actual_str, forecast_str, pct_str, supply_str = parts[:6]

        try:
            y, m, d = (int(x) for x in date_str.split("/"))
            h, mi = (int(x) for x in time_str.split(":"))
        except ValueError:
            continue

        ts = datetime(y, m, d, h, mi, tzinfo=JST)
        if date_iso is None:
            date_iso = ts.date().isoformat()

        actual_mankw = _to_float(actual_str)
        tepco_fc_mankw = _to_float(forecast_str)
        usage_pct = _to_float(pct_str)
        supply_mankw = _to_float(supply_str)
        if strict:
            for field, value in zip(parts[2:6], (actual_mankw, tepco_fc_mankw, usage_pct, supply_mankw)):
                if field.strip() and (value is None or not math.isfinite(value * 10) or value < 0):
                    raise ValueError("invalid hourly field")

        actual_mw = None
        actual_source = None
        if actual_mankw is not None and actual_mankw > 0:
            actual_mw = round(actual_mankw * 10, 1)
            actual_source = OBSERVED_ACTUAL_SOURCE
        elif _use_final_hour_forecast_fallback(ts, actual_mankw, tepco_fc_mankw, now):
            actual_mw = round(tepco_fc_mankw * 10, 1)
            actual_source = TEPCO_FORECAST_FALLBACK_SOURCE

        series.append({
            "ts": ts.isoformat(timespec="seconds"),
            "actualMw": actual_mw,
            "actualSource": actual_source,
            "tepcoForecastMw": round(tepco_fc_mankw * 10, 1) if tepco_fc_mankw else None,
            "usagePct": usage_pct,
            "supplyMw": round(supply_mankw * 10, 1) if supply_mankw else None,
        })

    return date_iso, series


def _merge_existing_observed_series(series: list[dict], existing_series: list[dict]) -> list[dict]:
    existing_by_ts = {point.get("ts"): point for point in existing_series if point.get("ts")}
    merged: list[dict] = []
    for point in series:
        existing = existing_by_ts.get(point.get("ts"))
        if (
            point.get("actualMw") is None
            and existing
            and existing.get("actualMw") is not None
            and existing.get("actualSource")
        ):
            preserved = dict(point)
            for key in ("actualMw", "actualSource", "usagePct", "supplyMw"):
                preserved[key] = existing.get(key)
            merged.append(preserved)
        else:
            merged.append(point)
    return merged


def write_actual_json(date_iso: str, series: list[dict], out_dir: Path) -> None:
    path = out_dir / "actual" / f"{date_iso}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if existing.get("date") == date_iso:
                series = _merge_existing_observed_series(
                    series,
                    existing.get("series", []),
                )
        except Exception as e:
            print(f"[TODAY] Failed to merge existing actual JSON: {e}", file=sys.stderr)
    data = {
        "date": date_iso,
        "timezone": "Asia/Tokyo",
        "availability": "ok",
        "series": series,
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    observed = sum(1 for point in series if point.get("actualSource") == OBSERVED_ACTUAL_SOURCE)
    fallback = sum(1 for point in series if point.get("actualSource") == TEPCO_FORECAST_FALLBACK_SOURCE)
    print(f"[TODAY] {date_iso}: {observed} observed hours, {fallback} forecast fallback -> {path.name}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Fetch TEPCO today's intraday actual data")
    ap.add_argument("--out", default=str(_REPO_ROOT / "web" / "public"))
    args = ap.parse_args()

    out_dir = Path(args.out)
    print(f"[TODAY] Fetching {_JUYO_URL}")

    text = fetch_csv()
    date_iso, series = parse_hourly(text)

    if not date_iso or not series:
        print("[TODAY] No hourly data yet, nothing to write")
        sys.exit(0)

    write_actual_json(date_iso, series, out_dir)


if __name__ == "__main__":
    main()
