"""Closed, synthetic D0 ledgers: no production issue can enter these tests."""
import json
from datetime import date, timedelta

import pytest

from scripts.innovation_score import score


def _readiness(days=1, **kwargs):
    return dict(dict(asOf="2027-01-30", expectedDays=days, expectedSlots=2*days,
                     successfulSlots=2*days, integrityOk=True, recoveryVerified=True,
                     pendingDays=[]), **kwargs)


def _point(value, width=2000):
    return dict(predicted=value, p95Lower=value-width, p95Upper=value+width,
                p99Lower=value-2*width, p99Upper=value+2*width)


def _day(index=0, *, error=500, temp=9.0, start=date(2027, 1, 9)):
    day = (start + timedelta(days=index)).isoformat()
    rows = []
    for at in (8, 9):
        for h in range(at+1, 16):
            changed = at == 8 and h == 10
            actual = 35000 + h*100
            base = actual + (1000 if changed else 200)
            rows.append(dict(day=day, issue=f"{day}T{at:02d}:10:00+09:00",
                             gitAt=f"{day}T{at:02d}:12:00+09:00", sha=f"{day}-{at}",
                             h=h, actual=actual, A=_point(base),
                             N3=_point(actual+error if changed else base),
                             eligible=h-at in (1, 2), changed=changed, calibrated=True,
                             fallback=False, temp=temp, sun=.1 if h == 9 else .8))
    return rows


def _winter(error=500):
    rows = [r for i in range(21)
            for r in _day(i, error=error, temp=4.0 if i in {1, 2, 3, 7, 14, 15} else 10.0)]
    return rows + [dict(r, issue=r["day"]+"T11:20:00+09:00", gitAt=r["day"]+"T11:21:00+09:00",
                        sha=r["day"]+"-11", eligible=r["h"] in (12, 13))
                   for r in rows if r["h"] >= 12 and "T09:" in r["issue"]]


def test_empty_ledger_collecting_lower_bound_skips_blackout():
    result = score([], _readiness(0, asOf="2026-12-23"))
    assert result["decision"] == "collecting"
    assert result["earliestReviewOn"] == "2027-01-26"
    assert not result["minimum"]["schedule"]
    assert result["scores"]["near"]["A"] is None
    assert score([], _readiness(0, asOf="2027-02-21"))["earliestReviewOn"] is None
    json.dumps(result, allow_nan=False)


def test_target_equal_row_equal_and_closest_use_separate_denominators():
    rows = _day()
    rows[0].update(fallback=True, calibrated=False)
    result = score(rows[::-1], _readiness())
    near = result["scores"]["near"]
    assert (near["rows"], near["targets"], near["days"]) == (4, 3, 1)
    assert near["A"]["rowMaeMw"] == 400
    assert near["N3"]["rowMaeMw"] == 275
    assert near["A"]["targetMaeMw"] == pytest.approx((200 + 600 + 200)/3)
    assert near["N3"]["targetMaeMw"] == 250
    assert near["betterDays"] == 1
    assert result["evidence"]["fallbackPct"] == 25
    assert result["intervals"]["provisional"]["N3"]["hours"] == 1
    assert result["scores"]["closest"]["targetSavedMw"] == 0
    assert result["regimes"]["sunRising"]["rows"] == 2
    assert result["revisions"]["A"]["benefitMw"] == 800
    assert result["revisions"]["N3"]["benefitMw"] == 300
    assert result["connections"]["entry"]["A"] == result["connections"]["exit"]["A"] == 800
    assert result["connections"]["exit"]["N3"] == 300
    assert result["connections"]["afterExit"]["N3"] == 0
    assert result["regimes"]["return"]["status"] == "no_pairs"
    assert result["paired"]["fallbackOrOutOfScopeHours"] == 3


def test_revision_loss_is_not_a_curve_slope():
    result = score(_day(error=0), _readiness())
    assert result["revisions"]["newHarm"] == 1
    assert result["revisions"]["N3"]["harmMw"] == 200
    assert result["connections"]["exit"]["N3"] == 200
    assert not result["checks"]["harmMw"]
    assert result["checks"]["exitMw"]
    assert result["decision"] != "eligible_for_approval"


@pytest.mark.parametrize("bad", [
    {"fallback": True}, {"eligible": False}, {"changed": False},
    {"actual": float("nan")}, {"gitAt": "2027-01-09T10:00:00+09:00"},
    {"gitAt": "2027-01-09T08:09:59+09:00"}, {"issue": "2027-01-09T08:10:00"},
    {"sha": ""}, {"sun": 32}, {"N3": _point(35000, -20)}
])
def test_refuses_unverifiable_issues(bad):
    rows = _day()
    rows[1].update(bad)
    with pytest.raises(ValueError):
        score(rows, _readiness())


@pytest.mark.parametrize("day", [date(2026, 12, 23), date(2026, 12, 28),
                                 date(2027, 1, 8), date(2027, 3, 1)])
def test_never_mixes_development_holiday_or_non_winter_issues(day):
    with pytest.raises(ValueError):
        score(_day(start=day), _readiness(asOf="2027-03-10"))


def test_duplicate_or_conflicting_verdict_fails_closed():
    rows = _day()
    with pytest.raises(ValueError):
        score(rows + rows[:1], _readiness())
    rows[1]["actual"] += 1
    with pytest.raises(ValueError):
        score(rows, _readiness())


def test_unconfirmed_recovery_or_non_native_intervals_block_even_with_points_pass():
    rows = _winter()
    for r in rows:
        r["calibrated"] = False
    result = score(rows, _readiness(21, pendingDays=["2027-01-30"],
                                    recoveryVerified=False, successfulSlots=37))
    assert result["paired"]["decision"] == "eligible_for_approval"
    assert result["decision"] == "insufficient"
    assert {"confirmed", "recovery", "ownIntervals", "schedule"} <= set(result["reasons"])


def test_censored_or_missing_weather_cannot_create_extra_events():
    rows = _winter()
    for r in rows:
        if r["day"] == "2027-01-11" and r["h"] == 11:
            r["temp"] = None
    result = score(rows, _readiness(21))
    assert result["evidence"]["independentEvents"] == 2
    assert result["minimum"]["independentEvents"] is False
    assert result["decision"] == "insufficient"


@pytest.mark.parametrize("error, verdict", [(500, "eligible_for_approval"), (990, "hold"), (1400, "rejected")])
def test_review_never_installs_and_includes_event_sensitivity(error, verdict):
    result = score(_winter(error), _readiness(21))
    assert result["decision"] == verdict
    assert result["paired"]["pairedDaily"]["valid"]
    assert result["evidence"]["independentEvents"] == 3
    assert result["events"][0]["remainingDays"] == 17
    assert result["regimes"]["coldPersistent"]["days"] == 3
    assert result["evidence"]["changedDays"] == 21
    assert result["minimum"]["revisionEvidence"] and result["minimum"]["exitEvidence"]
    json.dumps(result, allow_nan=False)


def test_unknown_decision_and_noon_gap_never_approve(monkeypatch):
    rows = [r for r in _winter() if "T11:" not in r["issue"]]
    result = score(rows, _readiness(21))
    assert result["decision"] == "eligible_for_review"
    assert "missing:noon" in result["reasons"]
    assert result["advisory99"]["own"]["coverageMarginPp"] == 3
    monkeypatch.setattr("scripts.innovation_score.screen", lambda *args, **kwargs: dict(decision="new", reasons=[]))
    result = score(_winter(), _readiness(21))
    assert result["decision"] == "insufficient" and "unknown_paired_decision" in result["reasons"]


def test_major_time_segment_can_block_positive_total():
    rows = _winter()
    for r in rows:
        if r["h"] == 12 and r["eligible"]:
            r.update(changed=True, N3=_point(r["actual"] + 242))
    result = score(rows, _readiness(21))
    assert result["checks"]["nearGainPp"] and not result["checks"]["noonMaeMw"]
    assert "noonMaeMw" in result["reasons"] and result["decision"] == "hold"
