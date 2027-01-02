"""Frozen within-day changes for the January 3 D0 trial (JST, MW)."""
from datetime import date

from .hourly_next import digest

DAY = date(2027, 1, 3)
VERSION = "NY-Rebound/1-S"
ENABLE = "jan03-rebound-v1"
MORNING = (5, 6, 7)
AFTERNOON = (14, 15, 16, 17, 18)

# For each target h, median of the ten *paired* changes y[h]-y[i] on
# Jan 3, 2017..2026, with i from max(0,h-7) through h-2 (inclusive).
RAMPS = {
    5: (-1660, -325, 215, 470),
    6: (100, 1435, 1925, 2165, 2305),
    7: (2395, 3680, 4190, 4555, 4670, 4085),
    14: (-2190, -4090, -3810, -2505, -1645, -825),
    15: (-3225, -2790, -1840, -885, -50, 530),
    16: (-625, 485, 1280, 2135, 2865, 3080),
    17: (3345, 4555, 5300, 6015, 6430, 5600),
    18: (5625, 6370, 7015, 7500, 6575, 4260),
}
ARTIFACT = digest(["Jan03:2017-2026:paired-median-MW", RAMPS])


def targets(t):
    if t.date() != DAY or t.hour < 3:
        return ()
    return tuple(h for h in RAMPS if t.hour < h <= t.hour + 3)


def adjustment(base, h, latest, observed):
    """Three completed-hour anchors must all disagree in the same direction."""
    first = max(0, h-7)
    if (not first + 2 <= latest <= h-2 or len(observed) != 3
            or any(type(v) not in (float, int) or not 1000 <= v <= 100000 for v in observed)):
        raise ValueError("ny_rebound_input")
    offsets = RAMPS[h][latest-2-first:latest+1-first]
    # W can return a NumPy scalar. Its rounding at half tenths differs from
    # Python's JSON reader; use the same arithmetic on both sides of the seal.
    level = float(base)
    gaps = [round(y + ramp - level, 1) for y, ramp in zip(observed, offsets, strict=True)]
    common = min(gaps) if min(gaps) > 0 else max(gaps) if max(gaps) < 0 else 0.
    return round(max(-500., min(500., common / 2)), 1)
