"""Pages-only day index. Read frozen reports, never the rebuilt daily tables."""

from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re

if __package__:
    from .report_weather import _receipt, _time as receipt_time
else:
    from report_weather import _receipt, _time as receipt_time

JST = timezone(timedelta(hours=9))
HASH = re.compile(r"sha256:[0-9a-f]{64}")
INVALID = (OSError, KeyError, TypeError, ValueError, OverflowError, AttributeError, RecursionError, IndexError)


def _time(stamp):
    if not re.search(r"(Z|[+-]\d\d:\d\d)$", stamp):
        raise ValueError("missing UTC offset")
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(JST)


def _day_score(day: str, report: dict, now: datetime):
    # Same full-day, retrospective comparison as reportFindings.dayScore.
    q, p, s = report["dataQuality"], report["performance"], report["inputSnapshot"]
    mae = p["modelMaeMw"]
    created, generated = _time(s["createdAt"]), _time(report["generatedAt"])
    if (report["reportType"] != "ai_daily_operation_report" or report["date"] != day
            or report["language"] != "en" or report["timezone"] != "Asia/Tokyo"
            or report["availability"] != "ok" or created.date() <= date.fromisoformat(day)
            or not created <= generated <= now or not HASH.fullmatch(s["fingerprint"])
            or q["observedHours"] != 24 or q["fallbackActualHours"] != 0
            or q["comparableHours"] != 24 or p["comparableHours"] != 24
            or type(mae) not in (float, int) or not math.isfinite(mae) or mae < 0):
        return None
    if "operationsBrief" in report:
        v = report["operationsBrief"]
        if (v["version"] != "tokyo-grid-ops/v8" or v["date"] != day or v["language"] != "en"
                or v["fingerprint"] != s["fingerprint"] or v.get("sampleHours", 24) != 24
                or v.get("actualStatus", "unknown") not in ("unknown", "finalized")
                or v.get("comparisonBasis", "retrospective_same_target") != "retrospective_same_target"):
            return None
    for key in ("actual", "forecast", "operationReport"):
        src = s["sources"][key]
        folder = "reports/daily" if key == "operationReport" else key
        if (src["exists"] is not True or src["date"] != day or src["path"] != f"{folder}/{day}.json"
                or not HASH.fullmatch(src["fingerprint"])
                or (src["generatedAt"] is not None and _time(src["generatedAt"]) > created)):
            return None
    return dict(date=day, generatedAt=report["generatedAt"], createdAt=s["createdAt"],
                fingerprint=s["fingerprint"], mae=mae)


def _audit(root, row, report):
    """Retained D0 calculations, not proof they reached the public dashboard."""
    if report.get("operationsBrief", {}).get("actualStatus") != "finalized":
        return {}
    day = date.fromisoformat(row["date"])
    folder = root / "ops" / "forecast-audit" / row["date"]
    if not folder.is_dir() or any(p.is_symlink() for p in (folder, folder.parent, root / "ops")):
        return {}
    cutoff = _time(row["createdAt"])
    hour = report["performance"].get("modelMaxErrorHour")
    target = (datetime(day.year, day.month, day.day, hour, tzinfo=JST)
              if type(hour) is int and 0 <= hour < 24 else None)
    calendar, policies, records = set(), set(), []
    for path in sorted(folder.glob("*.json")):
        validated = _receipt(path, day, cutoff)
        if not validated:
            continue
        r, issued, _ = validated
        cal = r.get("calendar") or {}
        business, holiday = cal.get("isBusinessDay"), cal.get("isPublicHoliday")
        if (cal.get("date") == row["date"] and cal.get("fallback") is False
                and cal.get("weekday") == day.weekday() and cal.get("isWeekend") is (day.weekday() >= 5)
                and type(business) is bool and type(holiday) is bool
                and cal.get("isNonBusinessDay") is (not business)
                and business == (day.weekday() < 5 and not holiday)
                and cal.get("defaultDayType") == ("holiday" if holiday else "business" if business else "weekend")
                and cal.get("isOverride") is False):
            calendar.add((business, holiday))
        else:
            calendar.add(None)
        if not target or receipt_time(r["sealedAt"]) >= min(target, cutoff):
            continue
        policy, version = r["policy"], r["versions"]["official"]
        curve, observed = r["curves"]["official"], r["observations"]
        if (not re.fullmatch("[0-9a-f]{64}", policy) or not isinstance(version, str) or not version
                or not isinstance(observed, dict) or str(hour) in observed or not isinstance(curve, list)
                or len(curve) != 24 or receipt_time(curve[hour]["ts"]) != target
                or (records and issued <= records[-1][0])):
            return {}
        mw = curve[hour]["forecastMw"]
        if type(mw) not in (float, int) or not math.isfinite(mw) or mw <= 0:
            return {}
        policies.add((policy, version))
        records.append((issued, mw))
    result = {}
    if len(calendar) == 1 and None not in calendar:
        result["business"], result["holiday"] = calendar.pop()
    if len(records) >= 2 and len(policies) == 1:
        first, last = records[0], records[-1]
        result["revision"] = dict(hour=hour, firstAt=first[0].isoformat(), lastAt=last[0].isoformat(),
                                  firstMw=first[1], lastMw=last[1])
    return result


def project(root: Path, dist: Path, *, now=None) -> int:
    now = now or datetime.now(JST)
    source = root / "reports" / "ai" / "daily" / "en"
    target = dist / "reports" / "trend.json"
    if (not source.is_dir() or any(p.is_symlink() for p in (source, *source.parents))
            or target.parent.is_symlink() or target.is_symlink()
            or target.resolve().is_relative_to(root.resolve())):
        return 0
    days = []
    for path in sorted(source.glob("????-??-??.json")):
        if not path.is_file() or path.is_symlink() or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.stem):
            continue
        try:
            report = json.loads(path.read_bytes())
            row = _day_score(path.stem, report, now)
        except INVALID:
            continue
        if row:
            try:
                row.update(_audit(root, row, report))
            except INVALID:
                pass  # A broken receipt cannot invalidate the archived day's MAE.
            days.append(row)
    if days:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({"version": 1, "days": days}, separators=(",", ":"), allow_nan=False),
                          encoding="utf-8")
    return len(days)
