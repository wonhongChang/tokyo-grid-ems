"""Offline model parity, not accuracy: compare D0 paths with fixed weather."""
from datetime import datetime, timedelta
import json
import os
import socket
import subprocess

import pytest
import yaml

from python.etl import run_batch as rb
from python.forecast import d0_refit as refit
from scripts import gap14, sameday_refresh as sd

pytestmark = pytest.mark.skipif(os.getenv("TGEMS_GAP14_NATIVE") != "1", reason="needs pinned data objects")
BASE = "ee71ebd9b265621f291199fd5c5a3c9f9dc09518"
GAP = "aaa58a36061c834a2f50a70ff12558d8452fb93d"
EVENING = "8f97257970d64bc40528149e545563aa869560d3"
LATER = "1dd0611ec4d92c45d19484634dd78850af6554f2"
DAY = "2026-12-21"
_, ACTUAL, FORECAST, _, LEDGER = gap14.paths(DAY)


def _csv(rows):
    def num(x, scale=1):
        return "" if x is None else str(x / scale)

    return "DATE,TIME,ACTUAL,FC,PCT,SUPPLY\n" + "".join(",".join([
        DAY.replace("-", "/"), r["ts"][11:16], num(r["actualMw"], 10), num(r["tepcoForecastMw"], 10),
        num(r["usagePct"]), num(r["supplyMw"], 10)]) + "\n" for r in rows)


@pytest.mark.parametrize("base,artifact,tracking", [
    (BASE, refit.REFERENCE, False), (BASE, refit.ARTIFACT, False), (BASE, refit.winter.ARTIFACT, False),
    (EVENING, refit.winter.ARTIFACT, False), (BASE, refit.winter.ARTIFACT, True),
], ids=["original", "refit", "winter", "evening", "tracking"])
def test_private_preview_matches_regular_d0(tmp_path, monkeypatch, base, artifact, tracking):
    monkeypatch.setenv("TGEMS_D0_W", "1" if tracking else "0")
    monkeypatch.setattr(socket.socket, "connect", lambda *a: pytest.fail("network disabled"))
    monkeypatch.setenv("GIT_NO_LAZY_FETCH", "1")
    monkeypatch.setenv("GIT_ALTERNATE_OBJECT_DIRECTORIES",
                       sd.git(sd.ROOT, "rev-parse", "--path-format=absolute", "--git-path", "objects"))
    # Isolated fixture repository without a remote. No writes to the actual data branch.
    root = tmp_path / "data"
    subprocess.run(["git", "init", "-q", "--separate-git-dir", str(tmp_path / "admin"), str(root)], check=True)
    sd.git(root, "config", "core.autocrlf", "false")
    sd.git(root, "checkout", "-q", "--detach", base)
    prior = datetime.fromisoformat(sd.read(root / FORECAST)["intervalCalibration"]["issuedAt"])
    cfg = yaml.safe_load((sd.ROOT / "config.yaml").read_bytes())
    cache = rb.load_hourly_cache(root)
    model = rb._try_load_lgbm(root)
    assert model is not None

    def regular(at):
        day = at.date()
        monkeypatch.setenv("TGEMS_D0_REFIT", "0" if artifact == refit.REFERENCE else "1")
        monkeypatch.setenv("TGEMS_D0_WINTER", "1" if artifact == refit.winter.ARTIFACT else "0")
        monkeypatch.setattr(rb, "ts_now", at.isoformat)
        observed = rb._inject_today_actuals(root, day, cache, fallback_through=day - timedelta(days=1))
        effective = rb._apply_weather_forecast_bias_correction(observed, cfg, now=at)
        weeks = cfg["forecast"].get("n_weeks", 12)
        samples = cfg["forecast"].get("min_samples_per_slot", 4)
        control = rb._build_forecast_pipeline(
            model, effective, day, weeks, samples, cfg, rb._make_adjuster(cfg), rb._make_guard(cfg),
            rb._make_midday_guard(cfg), rb._make_localized_shape_spike_guard(cfg),
            rb._make_same_regime_calibrator(cfg, root))
        result = rb._serve_today(root, day, control, effective, cfg, weeks, samples, True)[3]
        assert result["model"]["artifactSha256"] == artifact and "d0Fallback" not in result
        return result

    if base == BASE:
        # Only A was actually issued at 13:26. Simulate B and T from the same input.
        ledger = json.loads(sd.git(root, "show", GAP + ":" + LEDGER))
        assert ledger["receipt"]["baseSha"] == BASE
        issue = datetime.fromisoformat(ledger["receipt"]["statusAt"])
        rows = ledger[ACTUAL]["series"]
        with monkeypatch.context() as m:
            m.setattr(rb, "_publish_calibration", lambda *args: None)
            baseline = regular(prior)
        sd.write(root / FORECAST, baseline)
        sd.git(root, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
               "commit", "--no-gpg-sign", "--allow-empty", "-qm", "isolated D0 fixture", "--", FORECAST)
    else:
        # Real 17h T curve. Add only the 17h observation as a fixture, not an as-issued score.
        baseline = sd.read(root / FORECAST)
        assert baseline["model"]["artifactSha256"] == artifact
        issue = prior.replace(hour=18, minute=27)
        rows = sd.read(root / ACTUAL)["series"]
        rows[17] = json.loads(sd.git(root, "show", LATER + ":" + ACTUAL))["series"][17]
    slot = issue.hour
    sha = sd.git(root, "rev-parse", "HEAD")
    monkeypatch.delenv("TGEMS_D0_REFIT", raising=False)
    monkeypatch.delenv("TGEMS_D0_WINTER", raising=False)
    monkeypatch.delenv("TGEMS_GAP14_DATE", raising=False)
    assert not gap14.enabled(os.environ, issue)

    def fixed_weather(probe, days):
        cols = ["temp_c", "apparent_temp_c", "humidity_pct", "discomfort_index", "weather_source"]
        fresh = probe.set_index("ts").copy()
        stored = cache.set_index("ts")
        fresh.loc[stored.index, cols] = stored[cols]
        return fresh.reset_index()

    delta = tmp_path / "delta"
    monkeypatch.setattr(rb, "ts_now", issue.isoformat)
    assert rows[slot-1]["actualSource"] == "observed"
    assert sd.compute(root, delta, sha, _csv(rows), issue, cfg, refresh_weather=fixed_weather,
                      clock=lambda: issue) == "changed"
    assert sd.git(root, "status", "--porcelain", "--untracked-files=all") == ""
    assert sd.git(root, "rev-parse", "HEAD") == sha
    assert not (root / f"ops/same_day/{DAY}/{slot:02d}.json").exists()
    preview = sd.read(delta / FORECAST)
    receipt = sd.read(delta / "ops/same_day/latest.json")
    assert receipt["model"] == artifact and receipt["forecastHash"] == sd.digest(preview)
    assert preview["intervalCalibration"]["preservedThroughHour"] == slot
    assert preview["series"][:slot+1] == baseline["series"][:slot+1]
    sd.write(root / ACTUAL, sd.read(delta / ACTUAL))
    expected = regular(issue)
    if tracking:
        assert expected["model"]["tracking"] == "applied"
        assert preview["model"].pop("trackingPolicy") == expected["d0Refit"]["tracking"]["policy"]
    assert preview["model"] == expected["model"]
    assert preview["servingPolicyFingerprint"] == expected["servingPolicyFingerprint"]
    assert preview["series"][slot+1:] == expected["series"][slot+1:]
