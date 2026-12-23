"""Summarize only proven D0 receipts; never fetch observations during scoring."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from statistics import fmean

from python.forecast.hourly_next import JST, moment

# Compare only full days after rollout. A slot is the window until the next
# scheduled run, not proof that the scheduler fired at its nominal time.
FIRST_FULL = date(2026, 12, 24)
SLOTS = ("00:10", "01:20", "03:20", "05:20", "06:20", "07:30", "08:30", "09:30",
         "10:20", "11:20", "12:05", "13:20", "15:20", "17:20", "19:20", "21:20", "23:50")


def summarize_sun(records, as_of, confirmed=None):
    """Optional confirmed: {JST hourly end ISO: final sunshine duration in hours}."""
    stats = defaultdict(Counter)
    delays, ages, differences = [], [], []
    seen, successes, unique = set(), set(), set()
    now = datetime.now(JST)
    complete = min(as_of, now.date())
    for r in sorted(records, key=lambda v: v["generatedAt"]):
        t = moment(r["generatedAt"])
        if t.date() > as_of:
            continue
        slot = max((s for s in SLOTS if s <= t.strftime("%H:%M")), default=None)
        data = r.get("amedasSun1h") or {}
        writer = data.get("writer", "unverified")
        counts = stats[writer]
        counts["issued"] += 1
        key = (str(t.date()), slot)
        scheduled = writer in ("github-intraday", "windows-etl") and slot is not None
        if scheduled:
            seen.add(key)
        if not data or data.get("station") != "44132" or data.get("unit") != "h":
            continue
        counts["instrumented"] += 1
        counts["rejected"] += len(data.get("rejectedHours", []))
        valid = {}
        for row in data["observations"]:
            end, recv = moment(row["endAt"]), moment(row["receivedAt"])
            value = row["value"]
            if (end.date() == t.date() and end <= recv <= moment(r["weatherResponseAt"]) <= t
                    and not (end.minute or end.second or end.microsecond)
                    and row["quality"] == 0 and type(value) in (int, float) and 0 <= value <= 1):
                valid[end] = (recv, value)
        counts["valid"] += len(valid)
        if not valid:
            continue
        latest = max(valid)
        counts["withObservation"] += 1
        ages.append((t - latest).total_seconds())
        if latest.hour == t.hour:
            counts["currentHour"] += 1
            if scheduled:
                successes.add(key)
        for end, (recv, value) in valid.items():
            if end in unique:
                continue
            unique.add(end)
            delays.append((recv - end).total_seconds())
            if confirmed is not None and end.isoformat() in confirmed:
                ref = confirmed[end.isoformat()]
                if type(ref) in (int, float) and 0 <= ref <= 1:
                    differences.append(abs(value - ref))

    expected = [(str(FIRST_FULL + timedelta(days=i)), slot)
                for i in range((complete - FIRST_FULL).days) for slot in SLOTS]
    missing = [k for k in expected if k not in successes]
    runs = []
    previous_missing = False
    for key in expected:
        if key not in successes:
            if previous_missing:
                runs[-1]["last"] = key
                runs[-1]["slots"] += 1
            else:
                runs.append(dict(first=key, last=key, slots=1))
        previous_missing = key not in successes
    total = sum(stats.values(), Counter())
    valid = total["valid"]
    n = len(expected)
    summary = dict(completeSlots=n, missing=len(missing), observedWindows=sum(k in seen for k in expected),
                   latestHourRate=1-len(missing)/n if n else None,
                   missingRate=len(missing)/n if n else None,
                   acceptableRate=valid/(valid+total["rejected"]) if valid+total["rejected"] else None,
                   uniqueEnds=len(unique), confirmedPairs=len(differences),
                   finalMaeHours=fmean(differences) if differences else None,
                   firstReceivedMeanSeconds=fmean(delays) if delays else None,
                   latestAgeMeanSeconds=fmean(ages) if ages else None)
    return dict(summary=summary, byWriter=dict(stats), missingRuns=runs,
                firstReceivedSeconds=sorted(delays), latestAgeSeconds=sorted(ages))
