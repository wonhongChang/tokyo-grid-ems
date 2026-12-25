"""End-to-end synthetic first-add evidence, outside any operational branch."""
import base64
from datetime import datetime, timedelta
import json
import os
import sys

import pytest

from scripts import innovation_monitor as m
from tests.test_forecast_audit import git, save

pytest.importorskip("nacl.secret")
D = m.n.FIRST
T = datetime.combine(D, datetime.min.time(), m.JST)
MINUTE = timedelta(minutes=1)


def _commit(root, when):
    git(root, "add", ".")
    git(root, "commit", "-qm", "simulated issue", at=when)


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    monkeypatch.setenv("TGEMS_INNOVATION_KEY", base64.b64encode(os.urandom(32)).decode())
    root = tmp_path / "proof"
    root.mkdir()
    git(root, "init", "-q")
    save(root / ".etl_state.json", {"okDates": []})
    _commit(root, T - MINUTE)
    return root


def _actual(root, provisional=False):
    save(root / ".etl_state.json", {"okDates": [str(D)]})
    save(root / "actual" / f"{D}.json", dict(date=str(D), availability="ok", provisional=provisional,
                                           series=[dict(ts=f"{D}T{h:02d}:00:00+09:00", actualMw=32000+h,
                                                        actualSource="observed") for h in range(24)]))
    _commit(root, T + m.audit.DAY)


def _issue(root, t, *, parent=None, write=True, wrong=False, holiday=False):
    d = str(t.date())
    h = t.hour
    stem = t.strftime("%Y%m%d-%H%M%S-%f")
    series = [dict(ts=f"{d}T{k:02d}:00:00+09:00", forecastMw=32100, p95LowerMw=31600,
                   p95UpperMw=32600, p99LowerMw=31100, p99UpperMw=33100) for k in range(24)]
    snapshot = root / "forecast_snapshots" / d / t.strftime("%Y-%m-%dT%H-%M-%S-09-00.json")
    save(snapshot, dict(series=series, generatedAt=t.isoformat(), targetDate=d, runType="intraday",
                        forecastBuild={"series": [dict(forecastMwByStage={"raw_lgbm":32100})]*24}))
    policy = m.d0_long.POLICY
    version = m.d0_long.winter.LONG + ":" + m.d0_long.tw.W
    record = dict(schemaVersion=1, targetDate=d, calendar={"version": "a"*64}, generatedAt=t.isoformat(),
                  inputCutoff=t.isoformat(), sealedAt=(t+MINUTE).isoformat(), weatherResponseAt=t.isoformat(),
                  snapshot=m.n.digest(json.loads(snapshot.read_bytes())),
                  snapshotBlob=git(root, "hash-object", str(snapshot)), longServed=not holiday,
                  curves=dict(official=series, TW=series, J10W=series), errors={}, policy="sample",
                  observations={str(i):32180 for i in range(h)}, tracking="ok",
                  versions=dict(official=version, TW="tw", J10W=policy), tempCFromPrevious01=[2]*47,
                  weatherHourlySources=["AMEDAS_ACTUAL+H"]*24,
                  amedasSun1h=dict(station="44132", unit="h", writer="github-intraday",
                                   observations=[dict(endAt=t.replace(minute=0).isoformat(), receivedAt=t.isoformat(),
                                                      value=.5, quality=0)]))
    digest = m.n.digest(record)
    save(root / m.audit.audit.ROOT / d / f"{stem}.json", dict(record=record, sha256=digest))
    private = root / m.n.ROOT / d / f"{stem}.json"
    marks = git(root, "log", "-1", "--format=%H:%ct")
    points = m.n.estimate(t, series, [32100]*24, {h-1: 32000}, {}, -1, ([0]*24, [100000]*24), {})
    data = dict(day=d, version=m.n.VERSION, policy=m.n.POLICY, audit="b"*64 if wrong else digest,
                snapshot=record["snapshot"], snapshotBlob=record["snapshotBlob"], official=version, serving="sample",
                weatherResponseAt=t.isoformat(), calculatedAt=(t+MINUTE).isoformat(),
                issue=t.isoformat(), cutoff=t.isoformat(), sealedAt=(t+2*MINUTE).isoformat(),
                id=stem, parent=parent, parentProof=marks, code="c"*40, run="actions",
                status="holiday" if holiday else "ok", state="restored" if parent else "reset",
                points={} if holiday else points, interval=dict(status="insufficient_history"))
    if parent and parent != "wrong":
        data["parentHash"] = m.n.digest(m.n.read(private.with_name(parent+".json")))
    if write:
        private.parent.mkdir(exist_ok=True, parents=True)
        private.write_bytes(m.n.pack(data))
    return private, data


def test_accepted_prior_and_shared_commit_and_late_partial(checkout):
    root = checkout
    a, _ = _issue(root, T.replace(hour=7, minute=30))
    _commit(root, T.replace(hour=7, minute=33))
    b, _ = _issue(root, T.replace(hour=8, minute=30), parent=a.stem)
    c, _ = _issue(root, T.replace(hour=8, minute=45), parent=a.stem)
    _commit(root, T.replace(hour=9, minute=2))  # Both 09:00 targets are ineligible.
    assert m.report(root, D)["scores"]["near"]["rows"] == 0
    assert m.report(root, D + m.audit.DAY)["schedule"]["pendingDays"] == [str(D)]
    _actual(root)
    result = m.report(root, D + m.audit.DAY)
    assert result["schedule"]["integrityOk"]
    assert result["schedule"]["totals"]["lateRows"] == 2
    assert result["schedule"]["totals"]["actualIssues"] == 3
    assert result["schedule"]["totals"]["state:restored"] == 2
    assert result["schedule"]["successfulSlots"] == 1
    assert result["origins"][b.stem]["commit"] == result["origins"][c.stem]["commit"]
    assert result["evidence"]["fallbackRows"] == result["scores"]["near"]["rows"] == 3
    assert result["intervals"]["extremeDays"]["thresholdMw"] == 32023
    assert result["intervals"]["own"]["A"]["hours"] == 0
    assert result["decision"] == "collecting"
    assert m.n.unpack(m.n.pack(result)) == result


@pytest.mark.parametrize("failure", ["missingShadowProof", "commitMismatch", "mismatch", "badParent", "damaged"])
def test_invalid_proof_does_not_erase_good_cohorts_or_pass(checkout, failure):
    root = checkout
    a, _ = _issue(root, T.replace(hour=7, minute=30))
    _commit(root, T.replace(hour=7, minute=40))
    p, data = _issue(root, T.replace(hour=8, minute=30), parent="wrong" if failure == "badParent" else a.stem,
                     write=failure not in ("missingShadowProof", "commitMismatch"), wrong=failure=="mismatch")
    if failure == "damaged":
        p.write_bytes(b"not a receipt")
    _commit(root, T.replace(hour=8, minute=33))
    if failure == "commitMismatch":
        p.write_bytes(m.n.pack(data))
        _commit(root, T.replace(hour=8, minute=35))
    _actual(root)
    result = m.report(root, D + m.audit.DAY)
    assert not result["minimum"]["integrity"]
    assert result["decision"] == "insufficient"
    key = failure if failure in ("missingShadowProof", "commitMismatch") else "invalidShadow"
    assert result["schedule"]["totals"][key] == 1
    assert result["scores"]["near"]["rows"] == 1


def test_separate_blackout_provisional_and_refusal_of_dirty_data(checkout):
    root = checkout
    _issue(root, T.replace(hour=8, minute=30))
    _commit(root, T.replace(hour=8, minute=33))
    _actual(root, provisional=True)
    holiday = T.replace(day=28, hour=8, minute=30)
    _issue(root, holiday, holiday=True)
    _commit(root, holiday + 3*MINUTE)
    result = m.report(root, holiday.date() + m.audit.DAY)
    assert result["schedule"]["expectedDays"] == 4
    assert result["schedule"]["holiday"]["status:holiday"] == 1
    assert result["scores"]["all"]["rows"] == 0
    assert str(D) in result["schedule"]["pendingDays"]
    save(root / ".etl_state.json", {"okDates": []})
    with pytest.raises(ValueError, match="dirty"):
        m.report(root, holiday.date() + m.audit.DAY)


def test_cli_sealed_only_never_public_metrics(checkout, tmp_path, monkeypatch, capsys):
    output = tmp_path / "review.sealed"
    monkeypatch.setattr(sys, "argv", ["monitor", str(checkout), str(output)])
    m.main()
    plain = output.read_bytes()
    assert "decision" in m.n.unpack(plain)
    assert set(json.loads(plain)) == {"v", "sealed"}
    text = capsys.readouterr().out
    assert "Review sealed" in text
    assert not any(key in text for key in ("MAE", "mae", "N3", "decision", str(output), "collecting"))
    with pytest.raises(SystemExit):
        m.main()
    assert output.read_bytes() == plain
    monkeypatch.setattr(sys, "argv", ["monitor", str(checkout), str(checkout / "forbidden")])
    with pytest.raises(SystemExit):
        m.main()
    assert not (checkout / "forbidden").exists()


def test_health_counts_missing_receipts_before_actuals(checkout):
    _issue(checkout, T.replace(hour=8, minute=30), write=False)
    _commit(checkout, T.replace(hour=8, minute=33))
    result = m.report(checkout, D)
    assert result["health"]["counts"] == {"expected": 1, "missingOrInvalid": 1}
    assert result["health"]["lastHealthyGitAt"] is None
    assert result["health"]["consecutiveFailures"] == 1
    assert result["schedule"]["expectedDays"] == 0
    assert result["scores"]["all"]["rows"] == 0


def test_health_separates_exclusions_from_failures_and_recovery():
    day = str(D)
    later = str(D + 4 * m.audit.DAY)
    paths = {h: f"forecast_snapshots/{day}/{day}T{h:02}-30-00-09-00.json" for h in range(6, 14)}
    paths["future"] = f"forecast_snapshots/{later}/{later}T07-30-00-09-00.json"
    paths["d1"] = f"forecast_snapshots/{later}/{day}T11-30-00-09-00.json"
    statuses = {6: "outside_window", 7: "ok", 8: "recovered", 9: "missing_input", 10: "ok", 12: "inactive"}
    origins = {h: dict(snapshot=paths[h], status=status, gitAt=f"{day}T{h:02}:34:00+09:00",
                       inputFallback=h == 10) for h, status in statuses.items()}
    x = m._health(paths, origins, D + 4 * m.audit.DAY)
    assert x["lastHealthyGitAt"] == x["lastNearGitAt"] == origins[7]["gitAt"]
    assert x["counts"] == dict(excluded=2, expected=7, verified=5, degraded=3,
                               outside_window=1, ok=2, missing_input=1, recovered=1, missingOrInvalid=2)
    assert x["consecutiveFailures"] == 5
    origins[13] = dict(snapshot=paths[13], status="ok", gitAt="latest", inputFallback=False)
    assert m._health(paths, origins, D)["consecutiveFailures"] == 0


def test_independent_writer_and_reviewer_share_opt_out_on_main():
    from pathlib import Path
    import yaml
    workflows = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    enabled = "github.ref == 'refs/heads/main' && (vars.TGEMS_INNOVATION || '1') == '1'"
    for name in ("etl", "intraday"):
        jobs = yaml.safe_load((workflows / f"{name}.yml").read_bytes())["jobs"]
        writer, = [j for j in jobs.values() if "TGEMS_INNOVATION" in j.get("env", {})]
        assert writer["env"]["TGEMS_INNOVATION"] == "${{ " + enabled + " && '1' || '0' }}"
        assert "TGEMS_INNOVATION_KEY" not in writer["env"]
        for step in writer["steps"]:
            key = step.get("env", {}).get("TGEMS_INNOVATION_KEY")
            if key:
                assert "env.TGEMS_INNOVATION == '1' && secrets.TGEMS_INNOVATION_KEY" in key
    steps = {s["id"]: s for s in jobs["tracking-audit"]["steps"] if "id" in s}
    assert steps["winter-review"]["if"] == "steps.shadow-history.outcome == 'success' && " + enabled
    assert steps["winter-review"]["continue-on-error"] and steps["winter-archive"]["continue-on-error"]
    assert any("steps.winter-archive.outcome" in s.get("env", {}).get("ARCHIVE", "")
               for s in jobs["tracking-audit"]["steps"])


def test_record_to_git_to_automatic_review_and_slot_limit(checkout, monkeypatch):
    root = checkout
    monkeypatch.setenv("TGEMS_INNOVATION_SHA", "c"*40)
    monkeypatch.setattr(m.n, "limits", lambda *a: ([0]*24, [100000]*24))
    for hour, minute in [(5, 20), (8, 30), (14, 21)]:
        t = T.replace(hour=hour, minute=minute)
        path, _ = _issue(root, t, write=False)
        snap = root / "forecast_snapshots" / str(D) / t.strftime("%Y-%m-%dT%H-%M-%S-09-00.json")
        monkeypatch.setenv("TGEMS_INNOVATION_BASE", git(root, "log", "-1", "--format=%H:%ct"))
        receipt = m.n.record(root, json.loads(snap.read_bytes()), {}, {}, (t.isoformat(), t.isoformat()),
                             clock=lambda: t + 2*MINUTE)
        assert receipt == path
        _commit(root, t + 3*MINUTE)
    _actual(root)
    result = m.report(root, D + m.audit.DAY)
    assert result["minimum"]["integrity"]
    assert result["evidence"]["changedRows"] == 3
    assert result["schedule"]["successfulSlots"] == 2  # 14:21 does not satisfy 13:20.
    assert "13:20" in result["coverage"][str(D)]["missingSlots"]
    assert result["connections"]["exit"]["pairs"] == 2
    assert result["intervals"]["provisional"]["N3"]["hours"] == 3
