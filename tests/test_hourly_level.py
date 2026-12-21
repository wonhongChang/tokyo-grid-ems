"""Release-vector parity, coverage, integrity and temporal isolation of SD-Pulse-L/1."""
import pytest

from python.forecast import hourly_level as level
from python.forecast import hourly_next


def inputs(m=8, day="2026-12-27"):
    series = [
        dict(ts=f"{day}T{i:02}:00:00+09:00", actualSource="observed", actualMw=30000+100*i)
        for i in range(m)
    ]
    start = f"{day}T{m:02}"
    pulse = dict(latestAt=start+":20:00+09:00", receivedAt=start+":29:00+09:00",
                 sampleCount=5, latestMw=31780, partialMeanMw=31280.4)
    return (dict(date=day), dict(date=day, series=series),
            dict(targetDate=day, generatedAt=start+":31:00+09:00",
                 runType="intraday", subhourObservation=pulse),
            dict(date=day, hourlyDiagnostics=[r.copy() for r in series]))


TEMP = [2., 3., 5., 8.]


@pytest.mark.parametrize("hour,day,expected", [
    (3, "2026-12-23", 31973.63591917929),
    (8, "2026-12-27", 31943.75444254029),
    (21, "2026-12-24", 29863.613877155083),
])
def test_release_matches_frozen_l_on_synthetic_sequences(hour, day, expected):
    # Independent reference: SD-Pulse/1 L research code, fold 2026-12-13.
    result = level.level_prediction(*inputs(hour, day), temp=TEMP)
    assert result == pytest.approx(expected, abs=1e-7)


def test_bank_coverage_and_model_pins():
    artifact = level.load_level()
    assert (level.MODEL, level.IDENTITY) == (hourly_next.LEVEL_NAME, hourly_next.LEVEL_ID)
    assert artifact["trainingRef"] == "9f135c4e581c54cdbb88244fd5a188d4619c79ad"
    assert set(artifact["banks"]) == {
        f"{m}:{work}" for m in (3, *range(5, 14), 15, 17, 19, 21) for work in (0, 1)
    }
    for bank in artifact["banks"].values():
        assert len(bank["centers"]) == len(bank["contributions"]) >= 6
        assert all(len(row) == 12 for row in bank["contributions"])


def test_model_corruption_is_detected(monkeypatch, tmp_path):
    bad = tmp_path / "bad.json"
    monkeypatch.setattr(level, "WEIGHTS", bad)
    with pytest.raises(ValueError, match="level_load"):
        level.load_level()
    bad.write_bytes(b"{}")
    with pytest.raises(ValueError, match="level_integrity"):
        level.load_level()


@pytest.mark.parametrize("hour,day", [(4, "2026-12-23"), (7, "2026-12-12"), (22, "2026-12-23")])
def test_no_unsupported_donor_or_earlier_day(hour, day):
    with pytest.raises(ValueError, match="level_unsupported"):
        level.level_prediction(*inputs(hour, day), temp=TEMP)


@pytest.mark.parametrize("field,value", [
    ("latestAt", "2026-12-27T07:20:00+09:00"),
    ("receivedAt", "2026-12-27T08:32:00+09:00"),
    ("latestAt", "2026-12-27T08:19:00+09:00"),
    ("sampleCount", 4),
    ("partialMeanMw", float("nan")),
    ("latestMw", 0),
])
def test_reject_invalid_pulse(field, value):
    args = inputs()
    args[2]["subhourObservation"][field] = value
    with pytest.raises(ValueError):
        level.level_prediction(*args, temp=TEMP)


def test_no_inference_with_missing_input_or_mismatched_history():
    args = inputs()
    with pytest.raises(ValueError, match="level_weather"):
        level.level_prediction(*args, temp=None)
    args[3]["hourlyDiagnostics"].pop(1)
    with pytest.raises(ValueError, match="level_incomplete"):
        level.level_prediction(*args, temp=TEMP)
    args[1]["series"].pop(1)
    with pytest.raises(ValueError, match="level_incomplete"):
        level.level_prediction(*args, temp=TEMP)
