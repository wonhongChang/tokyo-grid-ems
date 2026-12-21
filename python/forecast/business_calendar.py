"""Japanese civil dates, operator annotations and opt-in counterfactual business types.

Released binary features always default to their original Japanese calendar.
An annotation is not permission to change a frozen predictor.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path

import jpholiday
import yaml

DIRECTORY = Path(__file__).resolve().parents[2] / "config" / "calendars"
KINDS = {"business", "special_business", "partial_business", "holiday", "weekend", "shutdown"}
LIB = version("jpholiday")
_ACTIVE = ContextVar("calendar_experiment", default=None)


@lru_cache(maxsize=8192)
def public_holiday(d: date) -> bool:
    return bool(jpholiday.is_holiday(d))


def default_off(d: date) -> bool:
    return d.weekday() >= 5 or public_holiday(d)


def nonworking(d: date) -> bool:
    override = _ACTIVE.get()
    return default_off(d) if override is None else override.off(d)


class _StrictLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        values = super().construct_mapping(node, deep)
        if len(values) != len(node.value) or not all(type(k) is str for k in values):
            raise ValueError("duplicate or invalid key")
        return values

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("calendar aliases are not allowed")
        return super().compose_node(parent, index)


def _text(s):
    if type(s) is not str or not s.strip() or len(s) > 240 or not s.isprintable():
        raise ValueError("expected printable text (1..240)")
    return s.strip()


def _entries(year, raw):
    if len(raw) > 256 * 1024:
        raise ValueError("file too large")
    doc = yaml.load(raw, Loader=_StrictLoader)
    if type(doc) is not dict or set(doc) != {"year", "schema_version", "timezone", "overrides"}:
        raise ValueError("invalid calendar keys")
    if type(doc["year"]) is not int or doc["year"] != year or not 1900 <= year <= 2099:
        raise ValueError("calendar year")
    if type(doc["schema_version"]) is not int or doc["schema_version"] != 1 or doc["timezone"] != "Asia/Tokyo":
        raise ValueError("schema or timezone")
    if type(doc["overrides"]) is not list:
        raise ValueError("overrides must be a list")
    for entry in doc["overrides"]:
        required = {"date", "name", "reason", "source", "day_type"}
        if type(entry) is not dict or set(entry) - {"display"} != required:
            raise ValueError("invalid entry fields")
        d = entry["date"]
        if type(d) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            d = date.fromisoformat(d)
        if type(d) is not date or d.year != year:
            raise ValueError("invalid date or year")
        item = {k: _text(entry[k]) for k in sorted(required - {"date"})}
        if item["day_type"] not in KINDS:
            raise ValueError("day_type")
        display = entry.get("display", {})
        if type(display) is not dict or set(display) - {"ko", "en", "ja"}:
            raise ValueError("invalid translation")
        for lang, fields in display.items():
            if type(fields) is not dict or set(fields) != {"name", "reason"}:
                raise ValueError("invalid localized fields")
            item.setdefault("display", {})[lang] = {k: _text(v) for k, v in fields.items()}
        yield d, item


@dataclass(frozen=True, eq=False)
class Calendar:
    entries: dict
    version: str
    fallback: bool = False

    def off(self, d):
        kind = self.entries.get(d, {}).get("day_type")
        if kind in (None, "partial_business"):
            return default_off(d)
        return kind in ("shutdown", "weekend", "holiday")

    def day(self, d):
        item = self.entries.get(d, {})
        name = jpholiday.is_holiday_name(d)
        default = "holiday" if name else "weekend" if d.weekday() >= 5 else "business"
        return dict(date=d.isoformat(), weekday=d.weekday(), isWeekend=d.weekday() >= 5,
                    isPublicHoliday=public_holiday(d), publicHolidayName=name, defaultDayType=default,
                    effectiveDayType=item.get("day_type", default), isBusinessDay=not default_off(d),
                    isNonBusinessDay=default_off(d), comparisonIsBusinessDay=not self.off(d), isOverride=bool(item),
                    overrideName=item.get("name"), overrideReason=item.get("reason"),
                    overrideDisplay=item.get("display", {}),
                    calendarSource=item.get("source", "jpholiday" if name else "weekend" if d.weekday() >= 5 else "weekday"),
                    application="evaluation_only" if item else "default")

    def receipt(self, d):
        return dict(version=self.version, library=LIB, fallback=self.fallback, **self.day(d))


def parse(files):
    entries = {}
    for filename, raw in files.items():
        if not re.fullmatch(r"[0-9]{4}\.yaml", filename):
            raise ValueError("expected YYYY.yaml")
        try:
            for d, item in _entries(int(filename[:4]), raw):
                if d in entries:
                    raise ValueError("duplicate date")
                entries[d] = item
        except Exception as exc:
            raise ValueError(f"Invalid {filename}: {type(exc).__name__}") from exc
    canonical = json.dumps([1, LIB, {str(k): v for k, v in entries.items()}], sort_keys=True, separators=(",", ":"))
    return Calendar(entries, hashlib.sha256(canonical.encode()).hexdigest())


def load(folder=DIRECTORY):
    if not folder.exists():
        return parse({})
    return parse({p.name: p.read_bytes() for p in folder.iterdir()})


@lru_cache(maxsize=1)
def current():
    try:
        return load(Path(os.getenv("TGEMS_CALENDAR_DIR") or DIRECTORY))
    except Exception:
        logging.error("Invalid business calendar. Using Japanese statutory calendar without exceptions.")
        return Calendar({}, parse({}).version, True)


@contextmanager
def scenario(calendar):
    """Only for isolated comparison. Never wrap a production decision or fit."""
    token = _ACTIVE.set(calendar)
    try:
        yield
    finally:
        _ACTIVE.reset(token)
