# LightGBM Forecast Model Design

> Current production design: LightGBM quantile regression with calendar, lag, holiday, weather, and operational calibration layers.

Languages: [한국어](../ko/lgbm-design.md) · [日本語](../ja/lgbm-design.md)

Operational reference: [Model operations specification](model-operations-spec.md)

---

## Same-day winter trial

The regular same-day model (B) and the winter variant (T) use the same LightGBM settings and training cutoff of November 22, 2026. T changes the inputs, not the model family. The day-ahead model (D-1) and the inputs to H1 are unchanged.

- T replaces ten humidity, discomfort-index and apparent-temperature features with ten temperature-based features. It does not reconstruct historical humidity. The shared intraday correction can still use humidity from that run.
- Heating demand is not metered separately. The model uses the temperature gap `max(18 − T°C, 0)` as a proxy. It compares the gap with 1, 2, 6, 24 and 168 hours earlier and with the preceding seven-day mean. Four further features describe cooling below 13°C, persistence (capped at 48 hours), recovery from the 48-hour minimum and the change since yesterday. The 13°C threshold was estimated on the training data; it is not an assumed switch for household heating.
- Each run needs the preceding 168 hours and all 24 target-day temperatures, using forecasts available at issuance for future hours. The model predicts the full curve. It does not insert H1, the W correction or the five-minute S model.

[Trial results, model identities and rollback](model-operations-spec.md)

## Next-hour forecast (H1): SD-Pulse-L/1 and SD-H1-P50

**SD-Pulse-L/1** uses completed hourly demand, similar historical days, temperature and the latest and mean five-minute readings so far this hour. It predicts the next hourly mean, not an instantaneous reading. The initial release freezes the 2026-12-13 model trained through 2026-12-11. It does not change the daily curve or intervals.

**Development replay, not live performance.** Next-hour MAE (SD-H1-P50 → L): 563.1 → 351.4 MW across 287 matched issues on 2026-11-29 to 12-19, using weekly model snapshots and monthly ZIP readings with a simulated 10-minute lag. On 2026-12-20, 13 matched issues with actual receipt records gave 1,473.7 → 350.3 MW. One day cannot establish live performance.

**SD-H1-P50 (reference and fallback).** A frozen hourly LightGBM (Huber loss) predicts the change from the last completed hourly mean using two recent hourly changes, the calendar, Japanese holidays and the issue clock. It averages its direct estimate and the original August model's post-correction point from that same run. This input stays fixed across the D0 switch. The public D0 value is the scoring comparator. No five-minute inputs are used. The mix stays 50:50; the original anchor has a training cutoff of 2026-08-01.

Historical replay (2026-10-15 to 2026-11-27): 651 pre-start issues over 44 dates, MAE 594.7 → 445.6 MW; lower on 40/44 dates. These are development results, not live scores. Replacing one point worsened adjacent ramps, so the estimate is not joined to the daily curve. Archived interval widths are inherited, not independently calibrated.

## Role in the System

The model forecasts hourly electricity demand for Tokyo Grid EMS. It is used to generate:

- today's forecast after intraday actuals are refreshed,
- tomorrow's forecast,
- forecast bands displayed on the dashboard,
- expected values used by anomaly detection.

The statistical baseline (`baseline_dow_hour_mean`) remains as a fallback when LightGBM is unavailable, lacks enough training rows, or fails during prediction.

---

## Model

The production v14-r2 artifact contains three absolute-demand quantile regressors plus q50 auxiliary models for lag-24 residuals, non-business regimes, source-robust feature views, and lag-unavailable D-1 inference.

| Model | Purpose |
|---|---|
| q025 | lower p95 interval estimate |
| q50 | point forecast |
| q975 | upper p95 interval estimate |
| q50 lag24 residual | median of `actual_mw - lag_24h` |
| q50 non-business | auxiliary center estimate for Saturdays, Sundays, and holidays |
| q50 source views | parallel estimates that exclude historical humidity deltas or other source-fragile fields |
| q50 lag-unavailable | D-1 estimate without unfinalized demand-lag inputs |
| q50 lag-unavailable non-business | weekend/holiday specialist for the same D-1 information set |

On a normal D0 row, q50 keeps the absolute-demand, `lag_24h + predicted residual`, and non-business structure. Two parallel source views reduce reliance on historically sparse humidity and short-horizon weather fields; their combined change is limited to 500MW from the legacy center line.

At a D-1 origin, target-day `lag_24h` and last-business-type demand can be unavailable by definition. v14-r2 detects those rows and uses dedicated models trained without six unfinalized demand-lag features and without weather inputs that cannot be reconstructed consistently at issuance time. The non-business specialist receives full weight. A separate same-regime calibrator applies 25% of the recent three-finalized-day residual with a +/-1,000MW cap. It is artifact-scoped and excludes the target day.

The dashboard uses the resulting q50 as the main forecast line. Native q025/q975 bands undergo sanity calibration and a fixed 1.25 width scale, with a pre-scale half-width cap of 3,000MW and a scaled cap of 3,750MW.

Final serving applies `served_interval_calibration` in `lead_aware_conformal_target_width` mode. Compatible pre-target issuance history is grouped by lead bucket and target time band over 28 days. An eligible group needs at least 24 samples across four dates; the larger eligible same-regime/all-regime error q95 receives a 1.05 safety factor and replaces the p95 half-width symmetrically. Missing/incompatible evidence or a required half-width above 3,750MW retains the native normalized/capped band. Already-observed bands can be preserved by the publication policy. A p99-style band is derived heuristically; interval processing does not change q50 or guarantee measured 95% coverage. See [Serving Calibration Contracts](model-improvements/model-improvement-2026-09-09-serving-calibration-contracts.md).

Minimum training data:

```text
90 days * 24 hourly rows
```

If this condition is not met, the pipeline falls back to the statistical baseline.

---

## Features

Feature engineering lives in `python/forecast/feature_builder.py`.

| Group | Examples | Why it matters |
|---|---|---|
| Calendar | hour, weekday, month, weekend, public holiday | captures daily and weekly demand rhythm |
| Lag | 24h, 48h, 168h, 336h | captures demand persistence |
| Rolling stats | 4-week same hour/weekday mean and std | provides stable local history |
| Holiday correction | last business day, consecutive holidays, days since holiday end | avoids underestimating post-holiday demand |
| Weather | temperature, humidity, apparent temperature, discomfort index, configurable cooling/heating degree, temperature anomalies, 1h/2h/24h/168h temperature and cooling deltas, 24h humidity/discomfort deltas, 3h/6h/72h thermal memory | captures HVAC-driven demand, warm-humid discomfort, weather direction, and day-over-day/week-over-week regime changes |
| Interactions | holiday x heat, post-holiday x heat | handles Golden Week and similar return-to-work spikes |
| Business/weather interactions | business-morning x temperature/humidity/discomfort delta, business-daytime x discomfort, late-afternoon x temperature/cooling delta | helps the model distinguish morning ramp-up, humid daytime load, afternoon cooling decay, and hysteresis-like demand behavior |
| Lag context | lag_24h_dsh, lag_24h_consec, lag_168h_dsh, lag_24h business-type mismatch, recent same business-type mean, lag-to-anchor gaps | tells the model when lag values are holiday-contaminated or crossed a business/non-business boundary |

The unified q50, lag-24 residual, and interval models use 63 features. The dedicated non-business q50 uses 59 of them.

Cooling/heating degree balance points are configured in `config.yaml`:

```yaml
weather_features:
  cooling_base_temp_c: 22.0
  heating_base_temp_c: 18.0
```

Weather enrichment prefers JMA AMeDAS for recent observations, with Open-Meteo archive filling gaps. Older or wider historical fetches use the Open-Meteo archive directly. Future temperature comes from the official JMA forecast; Open-Meteo JMA fills humidity only and does not overwrite that temperature. Humidity uses short AMeDAS persistence, then Open-Meteo JMA, then a seasonal mean. If official forecast retrieval fails, the ETL extension retains its existing cache rather than substituting Open-Meteo forecast temperatures. When the first same-day JMA forecast is materially discontinuous from the recent AMeDAS trend, a capped and decaying continuity correction is applied only to the in-memory model input.

`temp_delta_24h` and `cooling_delta_24h` help the model decide how much to trust yesterday's same-hour demand when today's weather has shifted. `temp_delta_168h` and `cooling_delta_168h` do the same for the same-hour value from one week ago. `temp_delta_1h`, `temp_delta_2h`, `apparent_temp_delta_1h`, and `cooling_delta_1h` capture short-term weather direction. `cooling_degree_3h_mean`, `cooling_degree_6h_mean`, `heating_degree_3h_mean`, `heating_degree_6h_mean`, `temp_72h_mean`, `cooling_degree_72h_mean`, and `heating_degree_72h_mean` capture sustained heat or cold. `apparent_temp_c` and `apparent_cooling_degree` add a feels-like temperature signal when the weather source provides one.

`humidity_pct`, `discomfort_index`, `humidity_delta_24h`, and `discomfort_delta_24h` expose warm-humid discomfort directly instead of relying only on apparent temperature. The 24h deltas are clipped before model input so fallback humidity noise cannot dominate a forecast.

`business_morning_x_temp_delta_24h`, `business_morning_x_temp_anomaly_7d`, and `business_morning_x_temp_anomaly_doy` help business-day morning ramps respond to weather regime changes. `business_morning_x_humidity_delta_24h`, `business_morning_x_discomfort_delta_24h`, and `business_daytime_x_discomfort_index` add direct humid-morning and humid-daytime context. `business_late_afternoon_x_temp_delta_1h` and `business_late_afternoon_x_cooling_delta_1h` help the model avoid treating a cooling afternoon and a warming afternoon as the same demand state.

`lag_24h_business_type_mismatch` and `lag_24h_mismatch_x_business_hour` help the model treat Friday-to-Saturday and Sunday-to-Monday lag values more carefully, especially during daytime business hours. `recent_same_business_type_mean`, `lag_24h_to_last_biz_gap`, `lag_24h_to_same_business_type_gap`, and `lag_24h_gap_x_business_hour` provide broader same-hour anchors and gap signals from recent business or non-business days.

`lag_24h_hourly_delta`, `lag_168h_hourly_delta`, `recent_same_business_type_delta_mean`, `recent_same_business_type_delta_q25`, same-day latest actual hour/delta, and midday interaction context are built as inference-only context for internal diagnostics and local shape guards. They are not part of the LightGBM training feature set because validation showed that global hourly-delta training features could disturb unrelated morning hours.

---

## Intraday Correction

`python/forecast/intraday_correction.py` adjusts the remaining hours of today's forecast using recent residuals:

```text
residual = actualMw - modelForecastMw
```

It uses the latest observed same-day hours, applies shrinkage, caps extreme adjustments, and decays the adjustment across future hours.

The correction layer is no longer a plain residual carry-over. It also includes operational calibration rules for:

- day-boundary residual carry-over that skips TEPCO forecast fallback rows,
- day-level scale bias when overheated lag values conflict with cooler same-day conditions,
- business/non-business transition priors and observed transition correction,
- positive residual mitigation for overheated weekend ramps,
- negative residual recovery damping when a non-business day recovers toward its anchor,
- positive residual slope damping when recent actual demand is rolling over,
- morning ramp continuity guard for business-day near-term dips,
- evening decline continuity guard for near-term rebound spikes after actual demand starts falling.

Per-hour residual carry-over and guard metadata are written into operational calibration snapshots so that daily AI/Ops reports can explain why a served forecast changed.

The late catch-up workflow is scheduled at 23:50 JST. If the final 23:00 actual is still unpublished when it runs, the pipeline may use TEPCO's forecast as a marked fallback:

```json
{
  "actualSource": "tepco_forecast_fallback"
}
```

This fallback is allowed as an operational forecast input, but is excluded from model validation metrics and anomaly actual checks.

## Daytime Heat Guard

`python/forecast/adjustment.py` applies a conservative post-processing guard before intraday correction. On business days, when the same-hour 168h lag points to a holiday/weekend and the current daytime temperature anomaly is high, the guard prevents analogous-day adjustment from pushing daytime forecasts downward. It also applies a smaller warm-business-day guard when daytime temperature is high for the season, even without holiday-lag contamination. Non-business-day heat is left to the LightGBM weather features rather than a manual upward guard.

The same post-processing stage also includes `LocalizedShapeSpikeGuard`, which dampens unsupported one-hour afternoon peaks after the midday guard but before intraday calibration. It only acts when neighboring hours, lag shape, recent same-business-type shape, same-day slope, and weather deltas do not support a real local peak.

See [Daytime Heat Guard Improvement](model-improvements/model-improvement-2026-05-13-daytime-heat-guard.md) for the incident analysis, implementation details, and validation result.

See [Warm Daytime Bias Guard](model-improvements/model-improvement-2026-05-14-warm-daytime-bias-guard.md) for the follow-up warm-day generalization.

See [Lag Temperature Regime Features](model-improvements/model-improvement-2026-05-14-lag-temperature-regime-features.md) for the feature-side follow-up.

See [24h Weather Delta and Apparent Temperature Features](model-improvements/model-improvement-2026-05-15-24h-weather-apparent-features.md) for the next feature-side follow-up.

See [Business-Type Lag Features](model-improvements/model-improvement-2026-05-16-business-type-lag-features.md) for the weekend/weekday transition follow-up.

See [Midday Transition Guard](model-improvements/model-improvement-2026-05-20-midday-transition-features.md) and [Midday Transition Guard Re-enabled](model-improvements/model-improvement-2026-05-27-midday-transition-guard-reenabled.md) for the 12:00 lag-shape follow-up.

See [Business Return Anchor Shortfall Guard](model-improvements/model-improvement-2026-05-25-business-return-anchor-shortfall.md), [Positive Residual Slope Damping](model-improvements/model-improvement-2026-05-25-positive-residual-slope-damping.md), [Morning Ramp Continuity Guard](model-improvements/model-improvement-2026-05-27-morning-ramp-continuity-guard.md), [Evening Decline Continuity Guard](model-improvements/model-improvement-2026-05-27-evening-decline-continuity-guard.md), [Negative Residual Continuity Floor](model-improvements/model-improvement-2026-05-30-negative-residual-continuity-floor.md), [Forecast Interval Tail Sanity Guard](model-improvements/model-improvement-2026-06-03-forecast-interval-tail-sanity-guard.md), [Morning Warm-Lag Overreaction Guard](model-improvements/model-improvement-2026-06-04-morning-warm-lag-overreaction-guard.md), [Morning Positive Residual Carryover Damping](model-improvements/model-improvement-2026-06-05-morning-positive-carryover-damping.md), [Actual JSON Cache Persistence](model-improvements/model-improvement-2026-06-07-actual-cache-persistence.md), [Business-Return Shape Veto](model-improvements/model-improvement-2026-06-08-business-return-shape-veto.md), [Humidity/Discomfort Features and Localized Shape Spike Guard](model-improvements/model-improvement-2026-06-11-humidity-discomfort-shape-spike-guard.md), [Morning Observed Ramp Floor and Band Tail Tightening](model-improvements/model-improvement-2026-06-12-morning-ramp-floor-and-band-tail-tightening.md), and [Non-Business Analog and Carryover Guards](model-improvements/model-improvement-2026-06-13-non-business-analog-and-carryover-guards.md) for the latest operational guard and data-continuity layers.

See [Regime-Aware Non-Business q50 Ensemble](model-improvements/model-improvement-2026-07-31-regime-aware-non-business-q50.md) for the dedicated non-business q50 contract and promotion evidence.

See [Transition Cooling Attenuation and Weather Continuity](model-improvements/model-improvement-2026-08-04-transition-cooling-and-weather-continuity.md) for the v13 business-transition contract, weather-source continuity replay, and promotion status at that time.

The rejected v14-r1 path is documented in [v14 Champion-Preserving Calibration](model-improvements/model-improvement-2026-08-21-v14-champion-preserving-calibration.md). The production contract and fixed-origin evidence are documented in [v14-r2 Source-Robust Day-Ahead Champion](model-improvements/model-improvement-2026-08-21-v14-r2-source-robust-day-ahead.md).

---

## Training and Inference Flow

1. ETL loads confirmed historical TEPCO data from monthly ZIP files.
2. Weather enrichment fills recent JMA AMeDAS observations, historical Open-Meteo archive values, official JMA forecast temperatures, and humidity fallback fields.
3. Weekly training runs separately with read-only permissions. ETL never automatically replaces the weights.
4. The D-1 and H1 anchor remains `web/public/.lgbm_model.pkl`. D0 loads a separate verified artifact.
5. Recent actual JSON files are injected into the cache and persisted to fill gaps before the monthly ZIP is updated.
6. Today's forecast is generated and adjusted with intraday residual correction.
7. Tomorrow's forecast is generated using the same enriched cache.
8. Publication preserves already-observed hours where required and normalizes the final bands with lead-aware calibration before writing JSON under `web/public/forecast/`.

## Separate Review, Research, and Shadow Paths

- [Review Bundle / read-only batch CLI](review-bundle-cli.md) prepares deterministic evidence from frozen local inputs; it neither runs replay nor decides promotion, and is not wired into normal review automation.
- [Learned Intraday Challenger](learned-intraday-challenger.md) and [Lead-Aware Intraday Shadow](lead-aware-intraday-shadow.md) document isolated training, chronological evaluation, and prospective challenger evidence, not production model replacement.
- [Docker Multi-Challenger Shadow](docker-intraday-shadow.md) reads retained issue-time calibration snapshots, actuals, and ETL state from the `data` branch. Predictions and evaluations stay in shadow-only storage and never feed the published forecast or automatically promote a model.

---

## Evaluation

Three reports are generated:

- `metrics/model_backtest.json`: offline LightGBM vs baseline backtest with train/test separation.
- `metrics/forecast_accuracy.json`: operational comparison against TEPCO's published forecast, including MAE, WAPE, RMSE, dominance hours, and max-error risk.
- `metrics/operational_replay.json`: rolling served-forecast, stage-shadow, interval-coverage, and TEPCO-reference diagnostics.

Model promotion decisions and their rolling validation evidence are stored in `metrics/model_promotion.json`.

Normal promotion and degraded-Champion recovery are separated by the [Model Promotion and Degraded Champion Policy](model-promotion-policy.md). The code implements same-cutoff contract replay, recovery gates, shadow/rollback artifacts, and explicit approval; matched-vintage TEPCO history is still collecting.

The operational comparison is a scorecard, not a claim that the project always beats TEPCO. TEPCO may use internal information unavailable to this project.
