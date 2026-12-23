from datetime import datetime, timedelta

from python.etl.fetch_weather import _amedas_sun1h
from scripts import sunlight_audit as sun


def test_quality_and_windows(monkeypatch):
    t = datetime(2026, 12, 24, 10, 30, tzinfo=sun.JST)
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return t + timedelta(days=1)
    monkeypatch.setattr(sun, 'datetime', Clock)
    rejected = []
    samples = _amedas_sun1h({"20261224090000": {"sun1h": [0.2, 1]},
                            "20261224100000": {"sun1h": [0, 0]}}, t.date(), 9, t, rejected)
    assert rejected == [9]
    record = dict(generatedAt=t.isoformat(), weatherResponseAt=t.isoformat(),
                  amedasSun1h=dict(station="44132", unit="h", observations=samples,
                                  writer="github-intraday", rejectedHours=rejected))
    out = sun.summarize_sun([record, record], t.date()+timedelta(days=1),
                            {samples[0]["endAt"]: 0.3})
    s = out["summary"]
    assert s["uniqueEnds"] == s["confirmedPairs"] == 1 and s["finalMaeHours"] == 0.3
    assert s["firstReceivedMeanSeconds"] == s["latestAgeMeanSeconds"] == 1800
    assert s["missing"] == len(sun.SLOTS)-1 and s["acceptableRate"] == 0.5
    assert len(out["missingRuns"]) == 2
    assert sun.summarize_sun([{"generatedAt": t.isoformat()}], t.date())["summary"]["latestHourRate"] is None
