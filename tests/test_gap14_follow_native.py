"""Offline model parity, not accuracy: simulate each 13:00 D0 release using fixed weather."""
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
DAY = "2026-12-21"
_, ACTUAL, FORECAST, _, LEDGER = gap14.paths(DAY)


def _csv(rows):
    def num(x, scale=1):
        return "" if x is None else str(x / scale)

    return "DATE,TIME,ACTUAL,FC,PCT,SUPPLY\n" + "".join(",".join([
        DAY.replace("-", "/"), r["ts"][11:16], num(r["actualMw"], 10), num(r["tepcoForecastMw"], 10),
        num(r["usagePct"]), num(r["supplyMw"], 10)]) + "\n" for r in rows)


@pytest.mark.parametrize("artifact", [refit.REFERENCE, refit.ARTIFACT, refit.winter.ARTIFACT],
                         ids=["original", "refit", "winter"])
def test_private_preview_matches_regular_d0(tmp_path, monkeypatch, artifact):
    monkeypatch.setattr(socket.socket, "connect", lambda *a: pytest.fail("network disabled"))
    monkeypatch.setenv("GIT_NO_LAZY_FETCH", "1")
    monkeypatch.setenv("GIT_ALTERNATE_OBJECT_DIRECTORIES",
                       sd.git(sd.ROOT, "rev-parse", "--path-format=absolute", "--git-path", "objects"))
    # Isolated fixture repository without a remote. No writes to the actual data branch.
    root = tmp_path / "data"
    subprocess.run(["git", "init", "-q", "--separate-git-dir", str(tmp_path / "admin"), str(root)], check=True)
    sd.git(root, "config", "core.autocrlf", "false")
    sd.git(root, "checkout", "-q", "--detach", BASE)
    ledger = json.loads(sd.git(root, "show", GAP + ":" + LEDGER))
    issue = datetime.fromisoformat(ledger["receipt"]["statusAt"])
    prior = datetime.fromisoformat(sd.read(root / FORECAST)["intervalCalibration"]["issuedAt"])
    cfg = yaml.safe_load((sd.ROOT / "config.yaml").read_bytes())
    cache = rb.load_hourly_cache(root)
    model = rb._try_load_lgbm(root)
    assert model is not None and ledger["receipt"]["baseSha"] == BASE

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

    # Only the original A was actually issued at 13:26. Simulate B and T from that same input.
    with monkeypatch.context() as m:
        m.setattr(rb, "_publish_calibration", lambda *args: None)
        baseline = regular(prior)
    sd.write(root / FORECAST, baseline)
    sd.git(root, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
           "commit", "--no-gpg-sign", "--allow-empty", "-qm", "isolated D0 fixture", "--", FORECAST)
    sha = sd.git(root, "rev-parse", "HEAD")
    monkeypatch.delenv("TGEMS_D0_REFIT")
    monkeypatch.delenv("TGEMS_D0_WINTER")
    monkeypatch.delenv("TGEMS_GAP14_DATE", raising=False)
    assert not gap14.enabled(os.environ, issue)

    def fixed_weather(probe, days):
        cols = ["temp_c", "apparent_temp_c", "humidity_pct", "discomfort_index", "weather_source"]
        fresh = probe.set_index("ts").copy()
        stored = cache.set_index("ts")
        fresh.loc[stored.index, cols] = stored[cols]
        return fresh.reset_index()

    delta = tmp_path / "delta"
    rows = ledger[ACTUAL]["series"]
    assert rows[13]["actualSource"] == "observed"
    assert sd.compute(root, delta, sha, _csv(rows), issue, cfg, refresh_weather=fixed_weather,
                      clock=lambda: issue) == "changed"
    assert sd.git(root, "status", "--porcelain", "--untracked-files=all") == ""
    assert sd.git(root, "rev-parse", "HEAD") == sha and not (root / LEDGER).exists()
    preview = sd.read(delta / FORECAST)
    receipt = sd.read(delta / "ops/same_day/latest.json")
    assert receipt["model"] == artifact and receipt["forecastHash"] == sd.digest(preview)
    assert preview["series"][:14] == baseline["series"][:14]
    sd.write(root / ACTUAL, sd.read(delta / ACTUAL))
    expected = regular(issue)
    assert preview["model"] == expected["model"]
    assert preview["servingPolicyFingerprint"] == expected["servingPolicyFingerprint"]
    assert preview["series"][15:] == expected["series"][15:]
