from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from python.forecast import d0_winter as winter


DAY = date(2026, 12, 21)
CONFIG = yaml.safe_load(Path("config.yaml").read_bytes())


def cache():
    start = pd.Timestamp(DAY, tz=winter.JST)
    ts = pd.date_range(start - pd.Timedelta(days=42), periods=43 * 24, freq="h")
    return pd.DataFrame({
        "ts": ts,
        "temp_c": 15.,
        "actual_mw": np.where(ts < start, 30000. + 100 * ts.hour, np.nan),
        "actual_source": "observed",
    })


def test_season_is_explicit_and_bounded(monkeypatch):
    monkeypatch.delenv("TGEMS_D0_WINTER", raising=False)
    assert not winter.enabled(DAY)
    monkeypatch.setenv("TGEMS_D0_WINTER", "1")
    assert not winter.enabled(date(2026, 12, 20))
    assert winter.enabled(DAY) and winter.enabled(date(2027, 2, 28))
    assert not winter.enabled(date(2027, 3, 1))
    monkeypatch.setenv("TGEMS_D0_WINTER", "0")
    assert not winter.enabled(DAY)


def test_heat_features_respect_elapsed_time_and_training_knot():
    frame = cache()
    frame.loc[frame.index[-24:], "temp_c"] = 9.
    frame.loc[frame.index[-23], "temp_c"] = 10.
    heat = winter._heat_features(DAY, frame.sample(frac=1, random_state=19))
    assert list(heat) == winter._EXTRA
    assert heat.iloc[0].tolist() == [6, 6, 6, 6, 6, 6, 4, 4, 0, 24]
    assert heat.iloc[1].F_thaw == 1 and heat.iloc[1].F_cont == 6
    assert heat.iloc[1].F_h1 == -1 and heat.iloc[1].F_h2 == 5
    assert heat.iloc[1].F_week == pytest.approx(5 - 6 / 168)
    frame["temp_c"] = 12.
    held = winter._heat_features(DAY, frame)
    assert held.F_cont.eq(48).all() and held.F_on.eq(0).all()


def test_missing_duplicate_or_shifted_weather_requires_fallback():
    df = cache()
    with pytest.raises(ValueError, match="winter_weather_clock"):
        winter._heat_features(DAY, df.drop(df.index[-131]))
    with pytest.raises(ValueError, match="winter_weather_clock"):
        winter._heat_features(DAY, pd.concat([df, df.tail(1)]))
    df.loc[df.index[-192], "temp_c"] = np.nan
    with pytest.raises(ValueError, match="winter_weather_gap"):
        winter._heat_features(DAY, df)
    with pytest.raises(ValueError, match="winter_weather_schema"):
        winter._heat_features(DAY, df.drop(columns=["temp_c"]))


def test_hashes_and_configuration_checked_before_deserialization(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="winter_config_contract"):
        winter.load({})
    monkeypatch.setattr(winter, "ARTIFACT", "0" * 64)
    with pytest.raises(ValueError, match="winter_artifact"):
        winter.load(CONFIG)
    monkeypatch.setattr(winter, "WEIGHTS", tmp_path / "invalid.gz")
    winter.WEIGHTS.write_bytes(b"not a model")
    with pytest.raises(ValueError, match="winter_package"):
        winter.load(CONFIG)


def test_pinned_model_ignores_all_humidity_related_inputs():
    df = cache()
    model = winter.load(CONFIG)
    original = model.predict(DAY, df)
    assert len(original) == 24
    assert all(r.p95_lower_mw <= r.forecast_mw <= r.p95_upper_mw for r in original)
    altered = df.assign(humidity_pct=90., apparent_temp_c=32., discomfort_index=95.)
    assert original == model.predict(DAY, altered)
    assert model.model.model_q50.booster_.feature_name() == winter._BASE + winter._EXTRA
