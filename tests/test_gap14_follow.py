"""A hosted comparison must prove that only the issue inputs changed."""
from copy import deepcopy
from datetime import datetime

import pandas as pd
import pytest

from python.forecast import d0_refit as refit
from scripts import hosted_preview as hosted, sameday_refresh as sd

DAY = "2026-12-22"
PRIOR = DAY + "T13:30:00+09:00"
BASE, CODE = "b" * 40, "c" * 40
A, B, T = refit.REFERENCE, refit.ARTIFACT, refit.winter.ARTIFACT


def forecast(artifact, stamp=PRIOR):
    rows = [dict(ts=f"{DAY}T{hour:02d}:00:00+09:00", forecastMw=30000+hour,
                 p95LowerMw=28000, p95UpperMw=32000, p99LowerMw=27000, p99UpperMw=33000)
            for hour in range(24)]
    return dict(date=DAY, availability="ok", series=rows, model=dict(artifactSha256=artifact),
                servingPolicyFingerprint=refit.POLICY,
                intervalCalibration=dict(artifactSha256=artifact, issuedAt=stamp,
                                         servingPolicyFingerprint=refit.POLICY))


def issued(artifact, prior=PRIOR):
    doc = forecast(artifact, prior)
    if artifact != A:
        refit.attach(doc, forecast(A, prior), prior, set(range(datetime.fromisoformat(prior).hour)),
                     baseline=forecast(B, prior) if artifact == T else None)
    return doc


@pytest.mark.parametrize("artifact", [A, B, T])
def test_private_follows_served_not_switches_or_controls(artifact, monkeypatch):
    doc = issued(artifact)
    monkeypatch.setenv("TGEMS_D0_REFIT", "0" if artifact != A else "1")
    monkeypatch.setenv("TGEMS_D0_WINTER", "0" if artifact == T else "1")
    if artifact != T:
        doc["d0Fallback"] = {"reason": "unavailable"}
    assert sd.HOURS == {2, 4, 14, 16, 18, 20, 22}
    for slot in sd.HOURS:
        assert sd.preview_artifact(doc, slot, prestart_only=False) == artifact
        if slot != 14:
            with pytest.raises(ValueError, match="14 JST"):
                sd.preview_artifact(doc, slot, prestart_only=True)
    if artifact != A:
        with pytest.raises(ValueError, match="not approved"):
            sd.preview_artifact(doc, 14, prestart_only=True)
        doc["d0Refit"]["referenceSeries"][3]["forecastMw"] += 1
        with pytest.raises(ValueError, match="comparison_contract"):
            sd.preview_artifact(doc, 14, prestart_only=False)


@pytest.mark.parametrize("artifact", [B, T, "x"*64])
def test_unproven_weights_cannot_be_selected(artifact):
    with pytest.raises(ValueError, match="unproven"):
        sd.preview_artifact(forecast(artifact), 14, prestart_only=False)


def test_key_includes_selected_weights_and_winter_history():
    ts = pd.date_range(end=DAY+" 23:00", periods=192, tz=sd.src.JST, freq="h")
    cache = pd.DataFrame(dict(ts=ts, temp_c=10.))
    features = pd.DataFrame(dict(hour=range(24), temp_c=10.))
    def key(artifact):
        return sd.key([], features, refit.POLICY, artifact, cache=cache, day=ts[-1].date())
    a, b, t = map(key, (A, B, T))
    assert len({a, b, t}) == 3
    cache.loc[0, "temp_c"] = 6.
    assert (key(A), key(B)) == (a, b)
    assert key(T) != t


@pytest.mark.parametrize("slot", sorted(sd.HOURS))
@pytest.mark.parametrize("case,excluded", [
    ("matched", None), ("residual", None), ("missing", "unverified_public_baseline"),
    ("rotated", "unverified_public_baseline"), ("stale", "unverified_public_baseline"),
    ("code", "unverified_public_baseline"), ("other_curve", "unverified_public_baseline"),
    ("gap", "unverified_public_baseline"), ("late", "outside_comparison_window"),
    ("prior", "outside_comparison_window"), ("retry", "not_first_scheduled_run"),
    ("partial", "incomplete_actuals"), ("bands", "model_or_interval_mismatch"),
    ("weights", "model_or_interval_mismatch"), ("edition", "model_or_interval_mismatch"),
    ("repaint", "receipt_or_history_mismatch"), ("wrong_cron", "not_first_scheduled_run"),
    ("cutoff", None),
])
def test_private_evidence_does_not_enable_publication(monkeypatch, tmp_path, case, excluded, slot):
    base, out = tmp_path/"base", tmp_path/"out"
    target = slot + 1
    prior = slot - (2 if case == "prior" else 1)
    original = issued(T, f"{DAY}T{prior:02d}:30:00+09:00")
    minute = 45 if case == "cutoff" else 27
    stamp = f"{DAY}T{slot:02d}:{minute}:00+09:00"
    if case == "cutoff" and slot == 14:
        excluded = "outside_comparison_window"
    sd.write(base/"forecast"/f"{DAY}.json", original)
    marker = dict(schema=1, data=BASE, code=CODE)
    if case == "stale":
        marker["data"] = "0"*40
    if case == "code":
        marker["code"] = "0"*40
    if case == "gap":
        marker["gap14"] = {"date": DAY}
    before = dict(marker=None if case == "missing" else marker, sha256="d"*64,
                  forecast=deepcopy(original), receivedAt=stamp)
    if case == "other_curve":
        before["forecast"]["series"][target]["forecastMw"] += 1
    after = deepcopy(before)
    if case == "rotated":
        after["sha256"] = "e"*64
    views = iter([before, after])
    use_14_cron = (slot == 14) != (case == "wrong_cron")
    cron = "20 5 * * *" if use_14_cron else "20 7,9,11,13,17,19 * * *"
    for k, v in dict(GITHUB_EVENT_NAME="schedule", GAP_CRON=cron,
                     GITHUB_SHA=CODE, GITHUB_RUN_ID="42", GITHUB_REF="refs/heads/main",
                     GITHUB_RUN_ATTEMPT="2" if case=="retry" else "1",
                     TGEMS_EXTRA_MODE="preview", TGEMS_GAP14_DATE="2026-12-21",
                     TGEMS_PAGES_RECOVERY="1", TGEMS_WRITER_FENCING_CONFIRMED="1").items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(hosted, "site_view", lambda day: next(views))
    monkeypatch.setattr(sd, "git", lambda *a: BASE)
    clock = iter([stamp, stamp, f"{DAY}T{target:02d}:00:00+09:00" if case=="late" else stamp])
    monkeypatch.setattr(hosted, "now", lambda: datetime.fromisoformat(next(clock)))
    monkeypatch.setattr(hosted.gap14, "package", lambda *a: pytest.fail("public packaging"))
    calls = []
    monkeypatch.setattr(sd.src, "fetch_csv", lambda: calls.append(1))
    def compute(root, delta, sha, body, received, config, *, prestart_only):
        assert not prestart_only and sha == BASE
        preview = forecast(T, stamp)
        preview["model"] = original["model"].copy()
        preview["series"][target]["forecastMw"] += 100
        rows = [dict(actualSource="observed", actualMw=31000.) for _ in range(slot)] + [{}]*(24-slot)
        if case == "partial":
            rows[slot-1] = {}
        if case == "bands":
            preview["intervalCalibration"]["artifactSha256"] = B
        if case == "weights":
            preview["model"]["artifactSha256"] = A
        if case == "edition":
            preview["model"]["version"] = refit.EDITION
        if case == "residual":
            preview["model"]["name"] = "lgbm_quantile_q50_intraday_residual"
        if case == "repaint":
            preview["series"][slot]["forecastMw"] += 1
        sd.write(delta/"forecast"/f"{DAY}.json", preview)
        sd.write(delta/"actual"/f"{DAY}.json", dict(series=rows))
        sd.write(delta/"ops/same_day/latest.json", dict(baseSha=sha, date=DAY, slot=slot,
                 statusAt=stamp, receivedAt=stamp, weatherCheckedAt=stamp, model=T, policy=refit.POLICY,
                 forecastHash=sd.digest(preview), actualHash=sd.digest(rows)))
        return "changed"
    monkeypatch.setattr(sd, "compute", compute)
    hosted.run(base, out)
    evidence = sd.read(out/"evidence.json")
    assert evidence["comparison"] == dict(eligible=excluded is None, exclusion=excluded,
                                           baselineHash=sd.digest(original), firstTargetHour=target)
    if slot == 14:
        assert evidence["comparison14"] == evidence["comparison"]
    else:
        assert "comparison14" not in evidence
    assert (evidence["siteComparison"] == "observed_stable") == (excluded is None)
    assert calls == [1] and not (out/"gap14.json").exists()
