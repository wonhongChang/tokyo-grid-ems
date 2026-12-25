"""Read-only morning issue experiment. No serving code imports this package."""
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path

from python.forecast.hourly_next import JST, digest, moment

IDENTITY = "SD-SolarAM/1"
RULE = "cef0e1651ef94523faefc5a011c152c3bb0175ef9f4423f088ccd01c46393f2b"
RD = "9050c34a6862721ec7f38925cb20aa06b79fb5e894c5404b0566c86289535a52"
PACKED = "44933f04e0e6b2f79b728ba3f1b187f8313ca16261cab5311cf3a041b0ff829b"
FIRST = date(2026, 12, 26)
LAST = date(2027, 2, 28)
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
FIELDS = ("forecastMw", "p95LowerMw", "p95UpperMw", "p99LowerMw", "p99UpperMw")


def eligible(day):
    return FIRST <= day <= LAST and not date(2026, 12, 28) <= day <= date(2027, 1, 8)


def targets(issue):
    return [h for h in range(7, 12) if h - issue.hour in (1, 2)]


def envelope(data):
    return {"record": data, "sha256": digest(data)}


def verified(blob):
    record = blob["record"]
    if digest(record) != blob["sha256"]:
        raise ValueError("corrupt receipt")
    return record


def write(folder, record):
    folder.mkdir(exist_ok=True, parents=True)
    with (folder / "receipt.json").open("x", encoding="utf8") as file:
        json.dump(envelope(record), file, sort_keys=True, separators=(",", ":"), allow_nan=False)


def code_hash():
    folder = Path(__file__).parent
    code = {p.name: sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for p in sorted(folder.glob("*.py"))}
    return digest([code, RULE, RD, PACKED])
