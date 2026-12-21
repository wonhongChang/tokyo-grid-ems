"""Validate the operator calendar, or export the public read-only view."""
import argparse
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from python.forecast import business_calendar as bc


def export(cal, now):
    first = min([now.year - 1, *(d.year for d in cal.entries)])
    end = max([now.year + 1, *(d.year for d in cal.entries)]) + 1
    d = date(first, 1, 1)
    days = []
    while d < date(end, 1, 1):
        days.append(cal.day(d))
        d += timedelta(days=1)
    return dict(schemaVersion=1, version=cal.version, generatedAt=now.isoformat(), library=bc.LIB,
                timezone="Asia/Tokyo", fallback=cal.fallback, days=days)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("output", nargs="?", type=Path)
    opts = p.parse_args()
    cal = bc.current() if opts.output else bc.load()
    if bc.LIB != "1.0.3" or not bc.public_holiday(date(2027, 1, 1)):
        raise RuntimeError("Japanese holiday data contract changed")
    print("calendar", cal.version, "exceptions", len(cal.entries), "fallback", cal.fallback)
    if opts.output:
        opts.output.parent.mkdir(parents=True, exist_ok=True)
        payload = export(cal, datetime.now(ZoneInfo("Asia/Tokyo")))
        opts.output.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
