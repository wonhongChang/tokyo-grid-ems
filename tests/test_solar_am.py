from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
import yaml

from scripts.solar_am import (DAY, FIELDS, FIRST, HOUR, JST, LAST, archive, code_hash, digest,
                              eligible, envelope, ledger, predict, score, targets, weather)
from scripts.solar_am.__main__ import plan

START = datetime.combine(FIRST, datetime.min.time(), JST)
ISSUE = START + 7*HOUR + timedelta(minutes=30)
SHA = "a"*40


def point(x):
    return dict(zip(FIELDS, [x, x-30, x+30, x-50, x+50]))


def weather_pair(c, offset, today, previous):
    t = START + timedelta(minutes=offset)
    return (dict(type="weather", source=weather.SOURCE, variable=weather.VARIABLE,
                 target=str(FIRST), receivedAt=t.isoformat(), grid=weather.SITE, snapshot="ver",
                 initializedAt=weather.init(FIRST, c).isoformat(), referenceInit=weather.init(FIRST-DAY, c).isoformat(),
                 leadHours=weather.leads(c), cycle=c, mean=[today]*25, referenceMean=[previous]*25),
            t+timedelta(seconds=1))


def test_study_scope_does_not_create_a_special_08_rule():
    assert not eligible(FIRST-DAY) and eligible(FIRST) and eligible(FIRST+DAY)
    assert all(not eligible(FIRST+i*DAY) for i in range(2, 14))
    assert eligible(FIRST+14*DAY) and eligible(LAST) and not eligible(LAST+DAY)
    assert [targets(START+h*HOUR) for h in range(4, 12)] == [
        [], [7], [7, 8], [8, 9], [9, 10], [10, 11], [11], []]
    assert plan("outside-issue", START-2*HOUR) == ("receive-06", FIRST)
    assert plan("outside-issue", START+2*HOUR) == ("receive-12", FIRST)
    assert plan("outside-issue", START+DAY+14*HOUR)[0] == "review"
    assert plan("after-issue", ISSUE+2*DAY)[0] == "skip"
    assert plan("after-issue", ISSUE)[0] == "score-issue"


def test_hourly_flux_and_initialization_resets():
    m = [10.] * 25
    m[3:6] = [20., 1., 1.]
    assert weather.hourly(m, 12)[:5] == [10., 10., 70., 1., 1.]
    for c in (6, 12):
        assert weather.init(FIRST, c) + weather.leads(c)[1]*HOUR == START+HOUR
        assert weather.init(FIRST, c) + weather.leads(c)[-1]*HOUR == START+DAY
    for invalid in [m[:-1], [1., 400., 1.] + m[3:], m[:-1]+[float("nan")]]:
        with pytest.raises(ValueError):
            weather.hourly(invalid, 12)


def test_solar_never_backfills_hours_or_leaks_a_late_vintage():
    old = weather_pair(6, -100, 8., 6.)
    new = weather_pair(12, 120, 18., 14.)
    x, proof = weather.vector(FIRST, ISSUE, {12: new, 6: old})
    assert proof["cycles"] == [6]*3+[12]*21
    assert x[:3] == [[8., 2.]]*3 and x[3:] == [[18., 4.]]*21
    assert proof["updates"] == [10.]*24
    x1, _ = weather.vector(FIRST, START+HOUR, {12: new, 6: old})
    x2, _ = weather.vector(FIRST, START+HOUR, {6: old})
    assert x1 == x2
    assert weather.vector(FIRST, ISSUE, {12: new})[0] is None
    assert weather.vector(FIRST, ISSUE, {})[0] is None
    with pytest.raises(ValueError):
        weather.vector(FIRST, ISSUE, {6: new})
    with pytest.raises(ValueError):
        weather.vector(FIRST, ISSUE, {6: (old[0], old[1]-HOUR)})


def test_non_executable_tree_contract_and_blend():
    assert predict._load()[0].model_q50.booster.feature_name()[-2:] == ["sw_fc_wm2", "sw_fc_change"]
    a = point(41000)
    assert predict.blend(a, point(42050)) == point(41525)
    assert a == point(41000)
    for invalid in [dict(a, forecastMw=float("inf")), dict(a, p99LowerMw=41030)]:
        with pytest.raises(ValueError):
            predict.blend(a, invalid)
    with pytest.raises(ValueError, match="carry"):
        predict.native(ISSUE, [], None, [], {}, None)


def audit():
    return dict(targetDate=str(FIRST), generatedAt=ISSUE.isoformat(), inputCutoff=(ISSUE-timedelta(minutes=2)).isoformat(),
                longServed=True, curves={"official": [point(40000)]*24})


def test_outage_and_late_seal_leave_control_unchanged(monkeypatch):
    r = audit()
    fingerprint = digest(r)
    monkeypatch.setattr(ledger, "source", lambda *a: (r, ISSUE, None))
    observed = lambda fn, t: ledger.observe(None, SHA, fn, clock=lambda: t)
    assert observed(lambda *a: {}, ISSUE)["status"] == "weather_unavailable"

    def unavailable(*a):
        raise OSError("private_url")
    rec = observed(unavailable, ISSUE)
    assert "private_url" not in json.dumps(rec)
    assert rec["prediction"] == {} and set(rec["fallback"]) == {"8", "9"}
    sun = lambda *a: {6: weather_pair(6, -70, 9., 5.)}
    monkeypatch.setattr(ledger, "simulate", unavailable)
    assert observed(sun, ISSUE)["status"] == "inference_unavailable"
    monkeypatch.setattr(ledger, "simulate", lambda *a: ({"8": point(39900), "9": point(40100)}, {}))
    item = observed(sun, START+8*HOUR)
    assert set(item["prediction"]) == {"9"} and item["fallback"] == {"8": "late"}
    assert digest(r) == fingerprint
    with pytest.raises(ValueError):
        observed(sun, ISSUE+DAY)


def test_only_first_prestart_unchanged_pair_can_count():
    r = audit()
    control = digest({str(j): point(40000) for j in [8, 9]})
    entry = dict(audit=digest(r), control=control, storedBy=(START+8*HOUR).isoformat(),
                 prediction={"8": point(39900), "9": point(40100)}, status="measured")
    assert score.match(r, ISSUE, None, 8) == (None, "absent")
    assert score.match(r, ISSUE, entry, 8) == (None, "late")
    assert score.match(r, ISSUE, entry, 9) == (point(40100), "active")
    with pytest.raises(ValueError):
        score.match(r, ISSUE, dict(entry, control="tampered"), 9)


def test_review_counts_fallback_and_measures_return():
    rows = []
    for i, h in enumerate([8, 9, 10]):
        rows.append(dict(day=FIRST, issue=ISSUE, h=h, actual=40100, scope=i < 2, active=i == 1,
                         reason=["late", "active", "outside"][i], origin=SHA,
                         base=point(40000), candidate=point(40100 if i == 1 else 40000)))
    stat = score.metrics(rows, 1)
    assert (stat["scope"], stat["active"]) == (2, 1)
    assert stat["scores"]["candidate"]["scope"] == 50
    assert stat["scores"]["candidate"]["exit"] == 100
    assert stat["gate"]["decision"] == "insufficient"
    json.dumps(stat, allow_nan=False)


def test_archive_binds_file_to_exact_run_and_checksum():
    record = dict(run="1", commit=SHA, code=code_hash())
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr("receipt.json", json.dumps(envelope(record)))
    body = buf.getvalue()
    meta = dict(digest="sha256:"+sha256(body).hexdigest(), workflow_run={"id": 1, "head_sha": SHA})
    assert archive.unpack(meta, body) == record
    for doc, contents in [(meta, body+b"x"), (dict(meta, workflow_run={"id":2, "head_sha":SHA}), body)]:
        with pytest.raises(ValueError):
            archive.unpack(doc, contents)


def test_workflow_observation_is_read_only_and_has_no_scheduler():
    root = Path(".github/workflows")
    text = (root/"solar-am.yml").read_text(encoding="utf8")
    wf = yaml.safe_load(text)
    assert set(wf[True]) == {"workflow_call"}
    assert "secrets." not in json.dumps(wf) and wf["permissions"] == {"actions": "read", "contents": "read"}
    assert wf["jobs"]["observe"]["continue-on-error"] is True
    for step in wf["jobs"]["observe"]["steps"]:
        if "checkout@" in step.get("uses", ""):
            assert step["with"]["persist-credentials"] is False
    for workflow in ("deploy", "intraday", "etl", "sameday-gaps"):
        jobs = yaml.safe_load((root/(workflow+".yml")).read_bytes())["jobs"]
        job, = (j for j in jobs.values() if j.get("uses", "").endswith("solar-am.yml"))
        assert "secrets" not in job and job["permissions"] == {"actions":"read", "contents":"read"}
        assert "vars.TGEMS_SOLAR_AM_SHADOW == '1'" in job["if"]
        assert "solar-" not in str([j.get("needs") for j in jobs.values()])
