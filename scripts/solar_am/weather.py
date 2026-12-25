"""Receive two versioned, single-grid GFS vintages. No TEPCO or JMA requests."""
from datetime import date, datetime, timezone
import math

from . import DAY, HOUR, JST, digest, eligible, moment

SOURCE = "https://dynamical-noaa-gfs.s3.us-west-2.amazonaws.com/noaa-gfs-forecast/v0.2.7.icechunk"
VARIABLE = "downward_short_wave_radiation_flux_surface"
SITE = [35.75, 139.75]


def init(day, cycle):
    if cycle not in (6, 12):
        raise ValueError("unapproved cycle")
    return datetime.combine(day - DAY, datetime.min.time(), timezone.utc) + cycle * HOUR


def leads(cycle):
    return list(range(15-cycle, 40-cycle))


def hourly(means, cycle):
    """Convert the preceding 1-6 h averages to JST hour-start intervals."""
    if (len(means) != 25 or not all(type(x) in (int, float) and
                                    math.isfinite(x) and 0 <= x <= 1500 for x in means)):
        raise ValueError("incomplete or invalid GFS")

    def rounding(x):
        return (.0 if x == 0 else 2. ** (math.frexp(x)[1] - 9)) + .01

    out = []
    for lead, a, b in zip(leads(cycle)[1:], means[:-1], means[1:], strict=True):
        n = (lead-1) % 6 + 1
        value = n * b - (n-1) * a
        if not -(n * rounding(b) + (n-1) * rounding(a)) <= value <= 1500:
            raise ValueError("impossible hourly flux")
        out.append(max(value, 0.))
    return out


def collect(day, cycle):
    """One immutable provider version; only the capture job needs Icechunk/Xarray."""
    import icechunk
    import pandas as pd
    import xarray as xr

    if not eligible(day):
        raise ValueError("outside solar study")
    session = icechunk.Repository.open(icechunk.http_storage(SOURCE)).readonly_session("main")
    with xr.open_zarr(session.store, chunks=None, consolidated=False) as ds:
        block = ds[VARIABLE]
        if block.attrs.get("units") != "W m-2" or block.attrs.get("step_type") != "avg":
            raise ValueError("solar units")
        def means(d):
            point = block.sel(latitude=SITE[0], longitude=SITE[1],
                              init_time=pd.Timestamp(init(d, cycle)).tz_localize(None),
                              lead_time=pd.to_timedelta(leads(cycle), unit="h"))
            if point.dims != ("lead_time",):
                raise ValueError("grid")
            values = point.values.astype(float).tolist()
            hourly(values, cycle)
            return values

        new, reference = means(day), means(day-DAY)
    return dict(type="weather", target=str(day), source=SOURCE,
                attribution="NOAA GFS via dynamical.org (CC BY 4.0)", snapshot=session.snapshot_id,
                variable=VARIABLE, grid=SITE, leadHours=leads(cycle), cycle=cycle,
                initializedAt=init(day, cycle).isoformat(), referenceInit=init(day-DAY, cycle).isoformat(),
                mean=new, referenceMean=reference, receivedAt=datetime.now(JST).isoformat())


def vector(day, cutoff, receipts):
    """Use the newer input only if *both* publication proof and receipt precede each cutoff."""
    start = datetime.combine(day, datetime.min.time(), JST)
    if cutoff.tzinfo is None or cutoff.date() != day:
        raise ValueError("input cutoff")
    cycles = [None] * 24
    inputs = [None] * 24
    sources, levels = {}, {}
    for cycle in (6, 12):
        if cycle not in receipts:
            continue
        rec, stored = receipts[cycle]
        if (rec["type"] != "weather" or rec["source"] != SOURCE or rec["grid"] != SITE
                or rec["variable"] != VARIABLE or rec["cycle"] != cycle or not rec["snapshot"]
                or rec["target"] != str(day) or rec["leadHours"] != leads(cycle)
                or moment(rec["initializedAt"]) != init(day, cycle)
                or moment(rec["referenceInit"]) != init(day-DAY, cycle)):
            raise ValueError("wrong solar receipt")
        received = moment(rec["receivedAt"])
        # GitHub's created_at has one-second precision. Round up, never backdate.
        if not init(day, cycle) <= received <= stored:
            raise ValueError("solar chronology")
        if stored > cutoff:
            continue
        new = hourly(rec["mean"], cycle)
        previous = hourly(rec["referenceMean"], cycle)
        sources[str(cycle)] = dict(receipt=digest(rec), receivedAt=received.isoformat(),
                                   storedBy=stored.isoformat(), snapshot=rec["snapshot"])
        levels[cycle] = new
        for h in range(24):
            if stored <= start + HOUR*h:
                cycles[h] = cycle
                inputs[h] = [new[h], new[h]-previous[h]]
    meta = dict(cycles=cycles, sources=sources, inputs=inputs,
                updates=([b-a for a, b in zip(levels[6], levels[12], strict=True)] if len(levels) == 2 else None))
    return (inputs if None not in cycles else None), meta
