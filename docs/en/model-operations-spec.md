# Model Operations Specification

> Operational reference for the TokyoGridEMS LightGBM forecast model, feature set, calibration layers, validation metrics, and maintenance runbook.

Languages: [한국어](../ko/model-operations-spec.md) · [日本語](../ja/model-operations-spec.md)

Architecture boundaries: [Production model design](lgbm-design.md) · [Read-only Review Bundle](review-bundle-cli.md) · [Challenger research](learned-intraday-challenger.md) · [Lead-aware shadow research](lead-aware-intraday-shadow.md) · [Docker shadow runtime](docker-intraday-shadow.md). Review Bundle is an optional local evidence tool, not a replay or promotion engine. Research and shadow outputs do not feed production forecasting or automatically promote a model.

---

## Same-day forecast and paired control

The standard same-day model (B) and its [winter variant (T)](lgbm-design.md) were trained through November 22, 2026. The original model (A) remains the day-ahead model and the reference input to H1. Only regular D0 runs from December 21, 2026 through February 28, 2027 (JST, inclusive) can select T. Both `TGEMS_D0_REFIT=1` and `TGEMS_D0_WINTER=1` are required in GitHub Actions and the Windows release overlay.

**Conditional D0 rollout (J10+W/1).** J10 trained on 2016-11-23 through 2026-11-22. With `TGEMS_J10_MODE=live` and `TGEMS_D0_W=1`, eligible runs from 2026-12-22 through 2027-02-28 JST can serve J10 alongside a retained T+W control. From 2026-12-28 through 2027-01-08 inclusive, or if J10 checks fail, retain the T+W path. W applies only with eligible readings. T+W+S remains a shadow of T+W. For a J10-only rollback, set `TGEMS_J10_MODE=off` on GitHub and create `data/raw/.j10.disabled` on Windows. Leave W enabled. [Winter operations](../operations/winter-release.md) · [Calendar and evaluation-only overrides](../operations/calendar-web.md) (both in Korean).

**New Year trial (`NY-Limited/1-E`).** Only future D0 hours starting at 08:00 through 19:00 on January 2 and 06:00 through 11:00 on January 3, 2027 (JST, inclusive) are eligible. A holiday model (K) can move T+W by at most 500 MW when the last three completed hours support that direction. The signal is the median of actual demand minus the last T+W forecast sealed before each hour. The T+W control and interval widths are retained. No valid evidence means no adjustment. This is a two-date trial based on historical simulations, not a permanent change. Disable it with `TGEMS_NY_E=off` on GitHub and `data/raw/.ny-e.disabled` on Windows.

The January 3 extension of K covers 06:00 and 07:00 at the 05:xx issue, and 07:00 only at 06:xx. In five historical January 3 simulations it only reduced overestimates. It cannot be relied on to catch rebounds. The stop rule for 08:00 onward is unchanged. Turning off this extension (`TGEMS_NY_EARLY=off` on GitHub and `data/raw/.ny-early.disabled` on Windows) also disables the following trial.

**January 3 only (`NY-Rebound/1-S`).** For 05:00–07:00 and 14:00–18:00 targets, look ahead one to three clock hours. Add the median change for the same hours on January 3 in 2017–2026 to each of the last three completed readings. Only if all three projections are above or all below T+W, move halfway towards the nearest projection, up to 500 MW. Never adjust a point already changed by K. Keep interval widths, controls and stop checks. [Historical replay and limitations](../operations/winter-release.md) are not live performance. To stop only this adjustment use `TGEMS_NY_REBOUND=off` and `data/raw/.ny-rebound.disabled`.

**Recording a forecast is separate from scoring it.** The winter correction candidate is recorded alongside regular J10+W issues. The morning candidate that uses solar irradiance forecasts runs after publication. Neither changes the public forecast. A weather receipt or a successful Pages deployment does not prove that a candidate was saved. Match the control to the original issue and verify that the candidate was stored before the target hour. Compare errors only after actual demand is final. Distinguish missing records, delays and fallback to the control under [each evaluation protocol](../operations/winter-release.md) (Korean).

Each run checks the model files, configuration, inputs and 24 hourly points and intervals. If T fails validation, use B from the same run. If B fails, retain A. Never replace already observed hours or their intervals. T issues preserve B as `d0Refit.baselineSeries` and A as `d0Refit.referenceSeries`, separating the comparison from the H1 input. Interval calibration starts with prior issues and then uses each model's own errors.

**Development replay, not observed service performance.** November 24 to December 20, 2026: 27 days, 457 issues and 6,090 pre-start predictions. Mean absolute error (MAE) was 1,096.35 MW for A, 1,017.76 MW for B and 960.82 MW for T. The 5.59% reduction versus B fell to 2.72% without December 20. T improved on 13 of 27 days; the day-level 95% confidence interval for its MAE ratio to B (0.8874–1.0067) includes 1. Future gains are uncertain.

**Short horizons (T+W/1).** With `TGEMS_D0_W=1`, combine T after its usual correction with SD-Departure/2-W. Compare the last three completed hours with eight previous days of the same business type. The last observation, not the wall clock, anchors the six leads. Only future full hours can change. Preserve T's interval widths, prior-day control, H1 input and the T vs B report. Missing inputs or a failed W check leave T in place. [Release and audit](../operations/public-freshness-and-pages.md#d0-tracking).

Development replay on the same 6,090 rows: T 960.82 → T+W 930.18 MW MAE. On 621 last pre-start forecasts: 669.45 → 499.92 MW. Revision p95 rose from 542.8 to 580.2 MW. These are not live results.

**J10 development replay.** With operational input delays on the same 27 days and 6,090 rows, MAE fell from 930.18 MW (T+W) to 820.57 MW (J10+W), but cumulative loss from harmful revisions rose 4.33%. This is not a live score or the T vs B comparison in the daily report.

**Review.** Where winter issues exist, the report compares T with B from the same run, using the last retained T forecast generated before each hour and finalized observations. It does not pool those pairs with B versus A, or certify when the page went live. Review after at least 7 finalized days and 100 paired target hours, not 100 repeated issues. Inspect non-business days, 08:00 and harmful revisions separately. This is not automatic renewal.

**Rollback.** To return to B, set GitHub variable `TGEMS_D0_WINTER=0` and create `data/raw/.d0-winter.disabled` in the Windows operations root. Leave the refit enabled. To return to A, set `TGEMS_D0_REFIT=0` and create `data/raw/.d0-refit.disabled`. Verify the model SHA, preserved hours and H1 ledger on the next regular issue. Do not rewrite past releases.

## Next-hour forecast (H1): SD-Pulse-L/1 and SD-H1-P50

Only a regular writer defaults on: missing or empty `TGEMS_H1_ISSUE` enables issuance; `0` disables it, and an invalid value fails closed. Waiting, disabled, missed and verified issuance are separate from the health of Pages. With no current run receipt the state is unknown. A late record is not scored or backfilled.


With `TGEMS_H1_LEVEL=1`, eligible H1 runs first compute SD-H1-P50. SD-Pulse-L/1 can serve only on regular `intraday` runs at 03, 05–13, 15, 17, 19 or 21 JST. It needs all completed hourly observations since midnight, valid weather (JMA forecasts for the next two hours), and at least one contiguous five-minute reading from the start of this hour in the existing TEPCO response. Receipt must precede or coincide with forecast generation. The latest reading must be ≤20 min old at receipt and <25 min old at generation. Missing or invalid inputs, unsupported hours and model failures leave the original H1 in service. H2 is unchanged.

Only regular same-day runs can issue the next whole JST hour, before it starts and with the preceding completed hour observed. D-1, preview, Champion state and interval learning are unchanged. The stored Champion value belongs to the **same issue**. Operational MAE uses the last confirmed pre-start issue per target and the same observed actual; provisional values may revise. No matched actual means no score.

`hourlyNext.rows[].selection` identifies the served model and value, fallback reason, receipt time and sample count. The outer `forecastMw` always holds SD-H1-P50 and is the served value when `selection` is absent. The Ops Report compares the service including fallbacks with the original H1 and Champion; the L-only comparison uses the same subset for both L and the original H1.

For issue hour m = 01–22 JST, minute ≥ 10, target m+1 is eligible only if hour m−1 has an observed mean. A late or unproven issue stays out of the matched sample; it does not replace an earlier issue.

## 1. Model Overview

### Timezone Principle

All pipeline logic is standardized on JST (UTC+9). TEPCO and JMA data are Japan-time sources, while GitHub Actions cron expressions are UTC-based, so scheduling and data interpretation must be kept separate.

Operational rules:

- data row timestamps, forecast dates, and actual dates are interpreted in JST,
- GitHub Actions cron is written in UTC, with JST comments or documentation beside it,
- ETL, intraday update, daily report, and snapshot generation are evaluated on JST dates,
- day-boundary residual carry-over uses the JST date boundary, not UTC midnight.

| Item | Current value |
|---|---|
| Model family | LightGBM quantile regression |
| Implementation | `python/forecast/lgbm_model.py` |
| Feature builder | `python/forecast/feature_builder.py` |
| Post-processing | `python/forecast/adjustment.py`, `python/forecast/intraday_correction.py` |
| Production contract | `v14-r2-source-robust-day-ahead` |
| Interval contract | `q025_q50_q975_p95_v14_source_robust_day_ahead` |
| D-1 / H1 reference | SHA-256 `c2914b699dc306c61c6eb8f777d99fdebf1f7336dbf83bd01d851156e8b0cdd3` |
| D0 (B) · `v14-r2-d0-20261122` | SHA-256 `b49443e66c1dcc5517aa2a1f33d0f8a860c5f4ec7dfe3811c9727e3d3c555f27` |
| D0 (T) · `v14-r2-d0-heat-20261122` | SHA-256 `0acd60c5520a8d81c2b7c99d7a2a5a85fd6404596459109887c57cecf0b8f31b` |
| D0 (J10) · `v14-r2-d0-j10-20261122` | SHA-256 `e7cfc9dd8fc42b336070426d6eaabe11993fd6db6a871a2f47c16dbf80070f06` |
| Rollback artifact | v11 SHA-256 `28b75352b8b13713aba04880111dd11b3450864a3580f355081072af4266a640` |
| Minimum training rows | `90 * 24 = 2160` hourly rows |
| Fallback | `baseline_dow_hour_mean` |

The model forecasts hourly Tokyo-area electricity demand and produces today's forecast, tomorrow's forecast, p95/p99 forecast bands, and expected demand values for anomaly detection.

The production v14-r2 artifact contains three absolute-demand quantile regressors and several q50 auxiliary paths:

| Model | alpha | Role |
|---|---:|---|
| `q025` | 0.025 | lower p95 estimate |
| `q50` | 0.50 | point forecast |
| `q975` | 0.975 | upper p95 estimate |
| `q50_lag24_residual` | 0.50 | median of `actual_mw - lag_24h` |
| `q50_non_business` | 0.50 | auxiliary center estimate for weekends and holidays |
| `q50_feature_views` | 0.50 | source-robust parallel estimates with reduced fragile-weather input sets |
| `q50_lag_unavailable` | 0.50 | D-1 estimate without unfinalized demand-lag features |
| `q50_lag_unavailable_non_business` | 0.50 | weekend/holiday D-1 specialist |

Normal D0 inference retains the absolute q50, lag-24 residual, and non-business structure. Source views are constrained to a 500MW trust region. When D-1 rows lack `lag_24h` or last-business-type demand, the lag-unavailable models use a reduced information set instead of relying on LightGBM missing-value branches. The non-business specialist receives full weight.

Same-regime calibration applies only to forecasts issued on the preceding JST date (D-1): 25% of the median daily residual from three recent finalized same-regime days, capped at +/-1,000MW. Evidence must have immutable D-1 origins. D0 seeds and stale matching cohorts are excluded; another regime's fresh entry cannot validate them. D0 retains ordinary intraday correction without this D-1 prior.

Final p95 targets use compatible pre-target issuance snapshots, grouped by lead bucket and target time band within 28 calendar days. Each eligible group needs 24 samples across four dates. The larger eligible same-regime/all-regime error q95 receives a 1.05 safety factor. Missing evidence, incompatible artifacts/policies, or targets exceeding 3,750MW retain native normalized/capped intervals. Old snapshots without policy fingerprints cannot initialize the new profile, so rollout can initially widen bands. Neither fallback nor the p95 label guarantees measured 95% coverage. See the [serving calibration contract update](model-improvements/model-improvement-2026-09-09-serving-calibration-contracts.md).

---

## 2. Data Sources and Priority

### Power demand data

| Priority | Source | Role | Operational note |
|---:|---|---|---|
| 1 | TEPCO monthly ZIP CSV | confirmed historical actuals and training target | usually updated next morning; GitHub-hosted runners may receive HTTP 403 |
| 2 | TEPCO intraday CSV | same-day actual refresh | used for live dashboard and intraday residual correction |
| 3 | `actual/YYYY-MM-DD.json` | cache gap filling before monthly ZIP refresh | protects ETL when confirmed CSV is delayed |
| 4 | TEPCO forecast fallback | temporary value for unconfirmed late hours such as 23:00 | may stabilize lag inputs, but must not count as validation actual |

TEPCO forecast fallback is a continuity input. It may support lag construction, but it is excluded from residual calculation, model validation, and anomaly actual checks.

### Weather data

| Time range | Temperature priority | Humidity priority | Operational note |
|---|---|---|---|
| recent observed fetch | JMA AMeDAS, then Open-Meteo archive gaps | JMA AMeDAS, then archive gaps | AMeDAS preference applies when end minus start is at most three days and end is no earlier than today minus two days |
| older/wider historical fetch | Open-Meteo archive | Open-Meteo archive | archive retrieval is distinct from future Open-Meteo JMA humidity fallback |
| near future | JMA official forecast | latest AMeDAS humidity forward fill | keep JMA forecast temperature authoritative |
| future humidity fallback | keep JMA forecast temperature | Open-Meteo JMA, then seasonal humidity | Open-Meteo JMA supplements forecast humidity only |
| official forecast fetch failure | retain existing cache in the ETL forecast extension | retain existing cache | no substitute forecast-temperature provider; missing future inputs can remain missing |

`fetch_forecast_temps` raises on failed or empty official temperature retrieval; the ETL forecast extension catches the error and retains its cache. Seasonal humidity is a fallback for missing forecast humidity, not a replacement temperature source. `weather_source` is a key diagnostic field when forecast shape changes unexpectedly.

### Observed input gaps and external benchmark context

The 2026-08-21 cache audit covered 31,897 hourly rows from 2023-01-01 through the current forecast horizon. Temperature was complete, but `humidity_pct`, `discomfort_index`, and `weather_source` were missing for 93.0% of the full history; all three were complete over the latest 60 days. LightGBM can accept missing values, but this history cannot teach a stable multi-season humidity response.

| Gap | Current project input | Public evidence of a richer operating context | Priority |
|---|---|---|---:|
| Temporal resolution | hourly demand | TEPCO AREA actual files contain 30-minute demand, generation, and renewable output | high |
| Weather field | one Tokyo AMeDAS point | wide-area demand can respond to spatial weather differences across the service area | high |
| Forecast vintage | final observed weather in historical replay | the weather forecast that was actually available at issuance time is not archived | highest |
| Renewable context | no production feature | AREA files expose renewable output; the first five lag-feature experiment improved 28 days but regressed 56/84 days and was rejected | medium, redesign required |
| Operational context | calendar and public holidays | industrial schedules, major events, demand response, and system-operation signals are absent | research |

TEPCO's private production features are unknown. Any claim that it uses a specific non-public input is an inference, not a fact. The actionable project gap is to archive point-in-time weather vintages first, then evaluate regional weather and 30-minute shape features under the same 28/56/84-day gates.

---

## 3. LightGBM Hyperparameters

The table records the main hourly trainer's defaults and interval configuration, not a parameter inventory for every auxiliary model or saved booster. Candidate overrides must be checked separately; the current production config does not override the main trainer's `subsample_freq`.

| Parameter | Current value | Intent |
|---|---:|---|
| `objective` | `quantile` | quantile regression for forecast bands |
| `alpha` | `0.025 / 0.50 / 0.975` | lower, point, and upper models |
| `n_estimators` | `500` | enough boosting rounds for nonlinear demand patterns |
| `learning_rate` | `0.05` | stable boosting step |
| `num_leaves` | `31` | moderate tree complexity |
| `min_child_samples` | `20` | avoid tiny overfit splits |
| `subsample` | `0.8` | configured row fraction; inactive while `subsample_freq` is zero |
| `subsample_freq` | `0` (LightGBM default) | row bagging is disabled; a positive frequency is needed to activate `subsample` |
| `colsample_bytree` | `0.8` | reduce dependence on a single lag group |
| `min_p95_half_width_mw` | `500` | prevent unrealistically narrow bands |

Operational tuning should start with data quality, lag regime, and calibration behavior before changing LightGBM complexity.

Candidate experiments may optionally set `forecast.training_window_days`, `forecast.n_estimators`, `forecast.learning_rate`, and `forecast.lightgbm_params`. These controls are for reproducible Challenger experiments and are not enabled in the current production configuration. `training_window_days` has a 90-day minimum, and `lightgbm_params` accepts only the regularization and complexity keys allowed by the implementation. A changed candidate must still pass same-cutoff Champion replay and the 28/56/84-day validation windows before it can serve.

---

## 4. Feature Catalog

The unified q50, lag-24 residual, and q025/q975 models use 63 explicit features. The dedicated non-business q50 uses 59 after removing four source-sensitive deltas. The implementation does not explicitly pass `categorical_feature` to LightGBM; most features are supplied as a numeric matrix. "Logical type" describes how humans should reason about the feature, while "model input type" describes how it is encoded for the model.

### Calendar

| No. | Feature | Logical Type | Model Input Type | Source | Meaning | Operational note |
|---:|---|---|---|---|---|---|
| 1 | `hour` | categorical-like integer | Integer/Numeric | timestamp | hour of day | primary daily rhythm |
| 2 | `dayofweek` | categorical-like integer | Integer/Numeric | timestamp | weekday index | weekday/weekend demand rhythm |
| 3 | `month` | categorical-like integer | Integer/Numeric | timestamp | month | seasonal pattern |
| 4 | `is_holiday` | binary flag | Integer/Numeric | `jpholiday` | Japanese public holiday | holiday demand shift |
| 5 | `is_weekend` | binary flag | Integer/Numeric | timestamp | Saturday/Sunday flag | non-business demand |
| 6 | `is_non_business_day` | binary flag | Integer/Numeric | weekend or holiday | combined non-business flag | key gate for transition logic |

### Lag and rolling statistics

| No. | Feature | Logical Type | Model Input Type | Source | Meaning | Operational note |
|---:|---|---|---|---|---|---|
| 7 | `lag_24h` | continuous lag | Float/Numeric | actual cache | previous-day same-hour demand | strongest short-term inertia; contaminated at business/non-business boundaries |
| 8 | `lag_48h` | continuous lag | Float/Numeric | actual cache | two-day same-hour demand | backup when yesterday is unusual |
| 9 | `lag_168h` | continuous lag | Float/Numeric | actual cache | one-week same-hour demand | weekly rhythm; sensitive to holidays/weather |
| 10 | `lag_336h` | continuous lag | Float/Numeric | actual cache | two-week same-hour demand | stable weekday/seasonal reference |
| 11 | `roll_4w_mean` | rolling statistic | Float/Numeric | actual cache | four-week same weekday/hour mean | robust baseline anchor |
| 12 | `roll_4w_std` | rolling statistic | Float/Numeric | actual cache | four-week variability | instability signal |

### Holiday and business-day context

| No. | Feature | Logical Type | Model Input Type | Source | Meaning | Operational note |
|---:|---|---|---|---|---|---|
| 13 | `lag_last_biz_hour` | continuous lag | Float/Numeric | actual + calendar | previous business-day same-hour demand | supports post-holiday return |
| 14 | `lag_last_nonhol_hour` | continuous lag | Float/Numeric | actual + calendar | previous non-public-holiday same-hour demand | reduces holiday distortion |
| 15 | `consec_holiday_len` | ordinal count | Integer/Numeric | calendar | length of preceding holiday sequence | Golden Week/long-holiday context |
| 16 | `days_since_holiday_end` | ordinal count | Integer/Numeric | calendar | days since holiday ended | separates first and second return days |
| 17 | `major_holiday_season` | categorical-like integer | Integer/Numeric | date range | GW/Obon/New Year zone | major seasonal holiday handling |

### Weather and environment

| No. | Feature | Logical Type | Model Input Type | Source | Meaning | Operational note |
|---:|---|---|---|---|---|---|
| 18 | `temp_c` | continuous weather | Float/Numeric | JMA/AMeDAS | temperature | core HVAC driver |
| 19 | `cooling_degree` | continuous derived | Float/Numeric | derived | `max(0, temp_c - 22)` | cooling demand |
| 20 | `heating_degree` | continuous derived | Float/Numeric | derived | `max(0, 18 - temp_c)` | heating demand |
| 21 | `apparent_temp_c` | continuous weather | Float/Numeric | humidity-derived | apparent temperature | humidity-aware comfort signal |
| 22 | `apparent_cooling_degree` | continuous derived | Float/Numeric | derived | apparent cooling degree | humid-day cooling signal |
| 23 | `temp_anomaly_7d` | continuous delta | Float/Numeric | weather history | temperature vs recent week | sudden warm/cold regime |
| 24 | `temp_anomaly_doy` | continuous delta | Float/Numeric | month/hour baseline | seasonal temperature anomaly | unusual temperature for season |
| 25 | `temp_delta_24h` | continuous delta | Float/Numeric | weather lag | temperature change vs yesterday | controls trust in `lag_24h` |
| 26 | `cooling_delta_24h` | continuous delta | Float/Numeric | weather lag | cooling change vs yesterday | breaks overheated yesterday inertia |
| 27 | `temp_delta_168h` | continuous delta | Float/Numeric | weather lag | temperature change vs last week | controls trust in `lag_168h` |
| 28 | `cooling_delta_168h` | continuous delta | Float/Numeric | weather lag | cooling change vs last week | weekly weather difference |
| 29 | `temp_delta_1h` | continuous delta | Float/Numeric | weather sequence | 1-hour temperature direction | morning rise / afternoon fall |
| 30 | `temp_delta_2h` | continuous delta | Float/Numeric | weather sequence | 2-hour temperature direction | stabilizes short-term direction |
| 31 | `apparent_temp_delta_1h` | continuous delta | Float/Numeric | weather sequence | 1-hour apparent temperature change | humidity-aware direction |
| 32 | `cooling_delta_1h` | continuous delta | Float/Numeric | weather sequence | 1-hour cooling degree change | cooling load direction |
| 33 | `cooling_degree_3h_mean` | rolling weather | Float/Numeric | rolling weather | short cooling accumulation | near-term thermal inertia |
| 34 | `cooling_degree_6h_mean` | rolling weather | Float/Numeric | rolling weather | half-day cooling accumulation | building heat retention |
| 35 | `heating_degree_3h_mean` | rolling weather | Float/Numeric | rolling weather | short heating accumulation | near-term cold inertia |
| 36 | `heating_degree_6h_mean` | rolling weather | Float/Numeric | rolling weather | half-day heating accumulation | sustained cold |
| 37 | `temp_72h_mean` | rolling weather | Float/Numeric | rolling weather | 72-hour average temperature | thermal memory |
| 38 | `cooling_degree_72h_mean` | rolling weather | Float/Numeric | rolling weather | 72-hour cooling accumulation | heat-wave persistence |
| 39 | `heating_degree_72h_mean` | rolling weather | Float/Numeric | rolling weather | 72-hour heating accumulation | cold-wave persistence |

### Interactions and lag context

| No. | Feature | Logical Type | Model Input Type | Source | Meaning | Operational note |
|---:|---|---|---|---|---|---|
| 40 | `business_morning_x_temp_delta_24h` | interaction | Float/Numeric | derived | business morning x 24h temp change | weather-sensitive morning ramp |
| 41 | `business_morning_x_temp_anomaly_7d` | interaction | Float/Numeric | derived | business morning x recent anomaly | sudden HVAC morning load |
| 42 | `business_morning_x_temp_anomaly_doy` | interaction | Float/Numeric | derived | business morning x seasonal anomaly | early/late seasonal HVAC |
| 43 | `business_late_afternoon_x_temp_delta_1h` | interaction | Float/Numeric | derived | business late afternoon x temp direction | separates warming and cooling afternoons |
| 44 | `business_late_afternoon_x_cooling_delta_1h` | interaction | Float/Numeric | derived | business late afternoon x cooling direction | cooling-load decay or growth |
| 45 | `holiday_x_heat` | interaction | Float/Numeric | derived | holiday length x heat | hot holiday demand distortion |
| 46 | `post_holiday_x_heat` | interaction | Float/Numeric | derived | post-holiday x heat | return-to-work heat load |
| 47 | `business_hour_x_post_holiday_heat` | interaction | Float/Numeric | derived | business hour x post-holiday x heat | daytime return demand |
| 48 | `lag_24h_dsh` | ordinal context | Integer/Numeric | calendar lag | yesterday's days-since-holiday-end | lag contamination context |
| 49 | `lag_24h_consec` | ordinal context | Integer/Numeric | calendar lag | yesterday's consecutive holiday length | prior-day holiday regime |
| 50 | `lag_168h_dsh` | ordinal context | Integer/Numeric | calendar lag | last week's days-since-holiday-end | weekly lag contamination |
| 51 | `lag_24h_business_type_mismatch` | binary flag | Integer/Numeric | calendar | target vs previous-day business type | Fri->Sat and Sun->Mon transitions |
| 52 | `lag_24h_mismatch_x_business_hour` | interaction | Float/Numeric | derived | mismatch focused on business hours | daytime transition impact |
| 53 | `recent_same_business_type_mean` | anchor statistic | Float/Numeric | actual history | same-hour business-type anchor | business/non-business anchor |
| 54 | `lag_24h_to_last_biz_gap` | continuous gap | Float/Numeric | derived | last business demand minus `lag_24h` | post-holiday return shortfall |
| 55 | `lag_24h_to_same_business_type_gap` | continuous gap | Float/Numeric | derived | same-business anchor minus `lag_24h` | business return guard input |
| 56 | `lag_24h_gap_x_business_hour` | interaction | Float/Numeric | derived | gap focused on business hours | daytime lag gap signal |
| 57 | `humidity_pct` | continuous weather | Float/Numeric | JMA/AMeDAS or fallback | relative humidity | direct humid-load signal |
| 58 | `discomfort_index` | continuous derived | Float/Numeric | temp + humidity | humidity-aware discomfort index | warm-humid demand signal |
| 59 | `humidity_delta_24h` | continuous delta | Float/Numeric | weather lag | humidity change vs yesterday | unified models only; excluded from dedicated non-business q50 |
| 60 | `discomfort_delta_24h` | continuous delta | Float/Numeric | weather lag | discomfort change vs yesterday | unified models only; excluded from dedicated non-business q50 |
| 61 | `business_morning_x_humidity_delta_24h` | interaction | Float/Numeric | derived | business morning x humidity change | unified models only; excluded from dedicated non-business q50 |
| 62 | `business_morning_x_discomfort_delta_24h` | interaction | Float/Numeric | derived | business morning x discomfort change | unified models only; excluded from dedicated non-business q50 |
| 63 | `business_daytime_x_discomfort_index` | interaction | Float/Numeric | derived | business daytime x discomfort level | humid daytime level context |

---

## 5. Inference-only Context and Guard Variables

These values are not LightGBM training features. They are generated at inference time for diagnostics and guard logic.

| Variable | Purpose |
|---|---|
| `lag_24h_hourly_delta` | previous-day hourly slope |
| `lag_168h_hourly_delta` | previous-week hourly slope |
| `recent_same_business_type_delta_mean` | recent same-business-type average hourly slope |
| `recent_same_business_type_delta_q25` | lower quantile for same-business-type slope |
| `same_day_latest_actual_hour` | latest same-day observed hour |
| `same_day_latest_actual_mw` | latest same-day observed demand used by near-term guard evidence |
| `same_day_latest_hourly_delta` | latest same-day observed slope |
| `same_day_recent_hourly_delta_mean` | recent same-day average slope |
| `business_midday_x_lag_24h_delta` | business midday x lag24 slope |
| `business_midday_x_recent_delta_mean` | business midday x recent average slope |
| `business_midday_x_recent_delta_q25` | business midday x lower-quantile slope |
| `business_midday_x_same_day_recent_delta_mean` | business midday x same-day recent slope |

Do not promote these into training features without checking time-band side effects.

---

## 6. Post-processing Layers

### Execution Order

Post-processing is a sequential pipeline. Each stage consumes the previous stage's output, so order directly affects the served forecast shape.

```text
Raw LightGBM Forecast
  -> Same-Regime D-1 Level Calibration (D-1 only)
  -> Analogous Day Adjustment
  -> Post-holiday / Timeband Guard
  -> Midday Transition Guard
  -> Localized Shape Spike Guard
  -> Intraday Residual Correction
  -> Observed-hour Preservation (D0, when enabled)
  -> Served Band Normalization / Lead-aware Interval Calibration
  -> Published Forecasts / Issuance Snapshots / Reports
```

The current `run_batch.py` stage names are `raw_lgbm`, `same_regime_level_calibrated`, `analog_adjusted`, `post_holiday_guarded`, `midday_guarded`, `localized_shape_guarded`, and `pre_calibration`. Intraday correction follows `pre_calibration`. Its terminal shape/ramp guards report separate `shapeGuardDeltaMw` and `rampGuardDeltaMw` values, which must not be attributed to residual carryover alone.

This is the serving sequence, not a claim that all evidence is captured at its endpoint. Same-run operational calibration snapshots are written during intraday correction, before observed-hour preservation and final serving-band construction. Published/issuance forecasts and same-run stages therefore remain distinct populations. D-1 forecasts skip same-day intraday correction, and interval calibration does not alter q50.

| Layer | Implementation | Purpose |
|---|---|---|
| Analogous day | `AnalogousDayAdjuster` | currently bypassed (`analogous_day.enabled: false`) after recent replay degradation; stage remains observable for shadow review |
| Post-holiday timeband | `PostHolidayTimeBandGuard` | blocks analogous-day shifts in the wrong direction |
| Observed weekend morning shape support | `PostHolidayTimeBandGuard` | On a business-type mismatch, use matching-type slope only when two consecutive pre-guard actuals support the forecast level within the existing 250MW slack; otherwise retain the floor ([September 13 contract](model-improvements/model-improvement-2026-09-13-observed-weekend-shape-support.md)) |
| Business return anchor shortfall | `PostHolidayTimeBandGuard` | protects Monday/business-return morning ramps from non-business lag drag only when the forecast shape is also short |
| Declining-shape analog uplift cap | `PostHolidayTimeBandGuard` | limits positive analog shifts on ordinary business afternoons when lag/recent shape and weather all fail to support an uplift |
| Midday transition guard | `MiddayTransitionGuard` | restores business-day 12:00 lunch dip shape |
| Localized shape spike guard | `LocalizedShapeSpikeGuard` | dampens unsupported one-hour afternoon peaks before intraday residuals are applied |
| Intraday residual correction | `IntradayResidualCorrector` | applies same-day actual residuals to future hours |
| Day-boundary carryover | intraday calibration | carries the last real residual across midnight |
| Business transition prior | intraday calibration | weak prior during business/non-business transition before observations accumulate |
| Negative residual recovery damping | intraday calibration | avoids over-propagating negative residuals during non-business recovery |
| Negative residual continuity floor | intraday calibration | prevents early negative residuals from pulling a stable non-business-day plateau too far below observed demand |
| Near-term negative residual floor | intraday calibration | bounds historical support by actual demand plus a magnitude-limited, corroborated ramp allowance; retains negative-only restoration capped at 700MW ([September 10 contract](model-improvements/model-improvement-2026-09-10-observed-support-floor.md)) |
| Sustained-decline restoration damping | same near-term floor | retains 25% of restoration after two genuine negative slopes totaling at least a 500MW fall, only when both historical deltas support every future interval; no new target hours ([September 11 review](model-improvements/model-improvement-2026-09-11-review-and-sustained-decline.md)) |
| Positive residual slope damping | intraday calibration | damps positive residuals when actual slope rolls over |
| Observed evening recovery | non-business positive residual damping | Bypass only this damping within three observed-hour steps when three consecutive actual-minus-pre residuals are positive, latest/mean slopes reach 600/300MW, and target historical support is nonnegative ([September 21 contract](model-improvements/model-improvement-2026-09-21-observed-evening-recovery.md)) |
| Morning ramp continuity guard | intraday calibration | avoids near-term dips during confirmed business morning ramps |
| Morning observed ramp floor | intraday calibration | supports the next one or two business-morning buckets when same-day actuals have already proven a strong ramp |
| Evening decline continuity guard | intraday calibration | limits near-term rebound spikes and high-level overhang during evening decline |

Every guard should have a cap, shrinkage, and metadata footprint.

---

## 7. Config and Validation

### Key config

| Area | Config Key | Current value | Operational guide |
|---|---|---:|---|
| forecast | `lag24_residual_ensemble.weight` | 0.5 | Higher values trust the day-over-day residual model more; lower values retain more absolute-level behavior. Retune only with version-aware rolling and frozen-origin holdouts. |
| forecast | `lag24_residual_ensemble.transition_cooling_attenuation` | enabled | Attenuates lag-24 residual influence on sharp cooling transitions. Any threshold change alters the production contract and requires a new fixed-origin replay. |
| forecast | `q50_regime_model.weight` | 0.5 | Controls the dedicated non-business q50 contribution. Higher values strengthen weekend specialization; lower values preserve more unified-q50 shape. Validate both non-business MAE and shape. |
| forecast | `q50_feature_view_ensemble` | enabled, 0.50 humidity-reduced share, 0.40 non-business full share, 500MW cap | Reduces dependence on source-fragile history without allowing a feature view to rewrite the center line. Raise the cap only after fixed-origin max-error evidence improves. |
| forecast | `partial_lag_q50_fallback.lag_unavailable_models_enabled` | true, non-business weight 1.0 | Routes D-1 rows with unavailable demand lags to models trained on the same reduced information set. Disabling it restores the structurally weak v11 missing-value path. |
| forecast | `same_regime_day_level_calibration` | 3 days, 0.25 shrinkage, 1000MW cap | Corrects persistent day-level bias from finalized same-regime days only. More history is smoother; higher shrinkage reacts faster but increases regime-change lag. |
| serving calibration | `same_regime_day_level.max_state_lag_days` | 2 days | Check global freshness relative to issue date and the actual matching cohort against recent Japanese business/holiday dates. Missing cohort dates skip the prior; increasing the limit permits older evidence. |
| serving calibration | `same_regime_day_level.application`, `require_day_ahead_origin` | `day_ahead_only`, true | Use immutable D-1 residuals only for D-1 forecasts. Do not restore D0 application or D0 seeds without horizon-matched validation. |
| promotion | `scheduled_challenger_training_enabled`, `retrain_weekday` | false, 0 (Monday) | Only the legacy in-ETL train-and-replace path is off. The [weekly review](model-promotion-policy.md) trains candidates separately. |
| promotion | `validation_window_days` | 28 | Uses the latest 28 complete days at every evaluation. This is a rolling evidence window, not a 28-day retraining interval. |
| promotion | absolute quality limits | MAE 1000, WAPE 3.0%, shape 750, max error 6500 MW | Rejects a challenger even when it beats a weak baseline but remains operationally poor. Segment limits are MAE 1500 and shape 1100 MW. |
| promotion | prediction drift limits | mean 900, hourly max 2500 MW | Rejects a full-data challenger whose today/tomorrow curve moves too far from the champion. |
| promotion | Champion-relative gate | MAE improvement 5%, critical-segment regression at most 5% | Prevents a candidate from passing only because the incumbent is weak or the absolute ceiling is loose. Both contracts are replayed at the same cutoff. |
| promotion | degraded-Champion recovery | 28-day MAE/WAPE improvement 8%, 56/84-day non-regression | The lower primary threshold is valid only with segment, max-error, shape, exact-artifact, smoke, and drift gates. It does not itself authorize deployment. |
| promotion | recovery shadow evidence | 72 forecast-hours, 2 finalized days | Missing or insufficient `metrics/model_shadow_evaluation.json` evidence fails closed. Explicit approval remains mandatory after this gate. |
| promotion | fixed-origin recovery | four D0/D-1 development/holdout reports; exact v11 holdout SHA | Large drift can be approved only when both exact-Champion holdouts use strict recovery and exceed 8% D0 / 20% D-1 MAE improvement. Rollback preservation and explicit approval remain mandatory. |
| benchmark | `forecast_vintages` qualification | 28/84 days, 80% coverage, MAE/WAPE 1.10 | Uses same-capture TEPCO/model values. RMSE ratio is capped at 1.15, maximum-error and segment ratios at 1.25, and the paired bootstrap MAE-ratio upper bound at 1.10. |
| weather | `cooling_base_temp_c` | 22.0 | Lower values activate cooling sensitivity earlier; higher values reduce early-summer overreaction. Validate across the full warm season. |
| weather | `heating_base_temp_c` | 18.0 | Higher values strengthen heating signals; lower values reduce winter over-sensitivity. |
| weather bias | `min_abs_bias_c` | 1.5 | Lower values apply AMeDAS-to-JMA continuity correction more often; too low may chase source-boundary noise. |
| weather bias | `max_abs_bias_c`, `shrinkage`, `decay_per_hour` | 2.5, 0.7, 0.6 | Caps, partially applies, and fades the source-boundary gap. Higher values react faster but may distort a valid JMA regime change. |
| interval | `min_p95_half_width_mw` | 500 | Prevents narrow bands. Raising it improves visual stability but may reduce alert sensitivity. |
| interval | `max_p95_half_width_mw`, `p95_half_width_scale` | 3000, 1.25 | Caps the sanity-calibrated half-width before applying the coverage scale; the final cap is 3,750MW. Lower scale narrows coverage, while a larger value can hide center-line error behind a wide band. |
| interval | `max_p95_asymmetry_ratio` | 2.5 | Limits upper/lower tail imbalance. Lower values make bands more symmetric; higher values preserve more model-estimated skew. |
| interval | `rolling_conformal_floor` | legacy configuration retained; target coverage 95% | The lead-aware branch takes precedence over the old final-served profile. Retrospective final-served coverage is not fixed-origin coverage; do not restore the old mode as a rollback shortcut. |
| served interval | `served_interval_calibration` | `lead_aware_conformal_target_width`, 28 days, 24 samples, 4 dates, safety 1.05, 3,750MW cap | Match artifact, q50 policy, lead bucket and time band. More evidence delays activation; lower safety narrows bands but increases misses. Insufficient evidence or cap-exceeding targets retain native width with explicit status. Outside the trained artifact fingerprint. |
| intraday | `lookback_hours` | 3 | Shorter windows react faster; longer windows are smoother but slower. |
| intraday | `decay_per_hour` | 0.92 | Higher values carry residuals farther into the day; lower values keep corrections near-term. Lower it when carryover contaminates shape. |
| intraday | `max_abs_adjustment_mw` | 1200 | Hard cap for same-day residual correction. Raising it follows large misses faster but increases overshoot risk. |
| intraday | `morning_observed_ramp_floor.max_lift_mw` | 1200 | Supports near-term 08-11 business-morning forecasts only after observed same-day ramp evidence is strong. Raising it helps sudden ramp underprediction but can over-lift if early actuals are a temporary surge. |
| intraday | `morning_observed_ramp_floor.non_business_floor_basis` | latest | Uses the latest observed slope, not the two-slope mean, for non-business late-start ramps after the latest slope exceeds 2,000 MW and the mean slope exceeds 1,200 MW. Keep `non_business_max_lift_mw` conservative to avoid forcing all weekend mornings upward. |
| intraday | `morning_warm_lag_overreaction_guard.max_reduction_mw` | 800 | Caps the extra morning q50 reduction when warm lag/weather signals are not confirmed by same-day actuals. Raising it reacts faster to overprediction but can suppress real heat-driven morning ramps. |
| intraday | `morning_positive_residual_carryover_damping.damping_factor` | 0.4 | Keeps only part of a positive morning residual when the target slot no longer has strong lag/recent ramp support. Lower values reduce post-ramp overextension faster; higher values preserve real ramp momentum. |
| intraday | `morning_observed_anchor_cap.max_reduction_mw` | 1000 | Caps near-term 09-13 forecasts only after same-day observations show the model is already high and the lag/recent shape path cannot justify the published level. Raising it reacts faster to late-morning overprediction; lowering it preserves more raw ramp energy. |
| intraday | `morning_observed_anchor_cap.non_business_extension` | enabled, 0.75 shrinkage, 1000 MW cap | Extends the observed anchor only to weekend/holiday mornings with a confirmed negative residual at hour 08 or 09. A 4,000 MW latest-ramp veto protects genuine late-start surges, and the extension hands off after hour 09. |
| intraday | `morning_observed_anchor_cap.support_overhang` | enabled | Allows a narrow 09-10 support cap when the latest observed residual is neutral but a hot-day forecast jump is far above observed ramp support. Keep the overhang threshold high to avoid suppressing genuine explosive morning ramps. |
| intraday | `morning_observed_anchor_cap.ramp_veto` | enabled | Skips the cap when the latest same-day ramp is explosive, the two-hour mean ramp is also strong, shape support is sufficient, and the latest overforecast is modest. This protects genuine morning ramp-up days without disabling the cap for severe overprediction. |
| intraday | `afternoon_observed_anchor_cap.max_reduction_mw` | 1200 | Caps near-term 14-16 afternoon plateau overhangs only after same-day observations show persistent overforecasting. Raising it reacts faster to unsupported daytime plateaus; lowering it preserves more raw/analog afternoon level. |
| intraday | `afternoon_observed_anchor_cap.severe_overforecast` | enabled | Relaxes the afternoon recovery-slope veto only when latest and mean residuals are both strongly negative. It lets the controller cap a hot plateau even after a lunch rebound, but remains gated by residual severity and a conservative slope ceiling. |
| intraday | `negative_residual_continuity_floor.max_restore_mw` | 900 | Upper bound for restoring a non-business-day forecast that has been pulled below a stable same-day plateau. Raising it protects Saturday plateaus more strongly but can hide real demand drops. |
| intraday | `negative_residual_continuity_floor.floor_slack_mw` | 500 | Buffer below the latest observed plateau before restoration begins. Lower values intervene sooner; higher values require a clearer undercut. |
| intraday | `evening_decline_continuity_guard.level_overhang_enabled` | true | Extends the evening guard from local rebound spikes to high-but-flat overhangs after observed demand is falling. Disable only if it suppresses genuine hot-evening demand. |
| intraday | `ramp_guard.observed_drop_relaxation` | `min_recent_drop_mw=500`, decline support `[2600, 4800, 6500]` | Relaxes the final near-term drop cap once actual demand has started a material decline and the target hour's lag/recent deltas both support that decline. Raising the caps preserves sharper evening drops; lowering them keeps the line closer to the latest observed level. |
| post-processing | `post_holiday_timeband_guard.daytime.lag24_warm_day_weather_allowance_mw_per_c` | 1200 | Adds extra headroom to the warm-day lag24 cap when the current day is materially hotter than yesterday. Raising it prevents false valleys on rapid warming days; lowering it restores a stricter yesterday-anchor cap. |
| post-processing | `analogous_day.enabled` | false | Recent stage replay degraded MAE and shape. Re-enable only after business/non-business and time-band shadow results improve consistently. |
| post-processing | `business_return_anchor_shortfall.min_shape_shortfall_mw` | 800 | Requires the forecast ramp to be materially weaker than the recent same-business ramp before lifting a Monday/business-return anchor shortfall. Lower values lift more often; higher values avoid over-helping an already healthy raw shape. |
| post-processing | `business_return_anchor_shortfall.observed_overforecast_veto` | `hour>=7`, lead `1..3`, error `>=1200 MW` | Cancels only the supplemental return-day lift after same-day observations confirm a large overforecast. Lowering the error threshold intervenes more often; extending the lead window risks suppressing a legitimate later recovery. |
| post-processing | `business_declining_analog_uplift_cap.max_allowed_shift_mw` | 100 | Maximum positive analog shift when both demand-shape references are flat/down and the day is not warmer than yesterday. Raising it trusts analogous-day residuals more; lowering it stays closer to raw LGBM. |
| post-processing | `localized_shape_spike_guard.max_reduction_mw` | 700 | Caps how much a single unsupported afternoon peak can be reduced before intraday correction. Raising it removes artifacts more aggressively; lowering it preserves more raw/analog peak shape. |
| post-processing | `localized_shape_spike_guard.min_neighbor_excess_mw` | 600 | Minimum one-hour excess over both neighboring hours before the guard evaluates. Lower values catch smaller artifacts but may touch legitimate local peaks. |
| forecast snapshots | `retention_days` | 21 | Public lead-time forecast history for operational review. |
| calibration snapshots | `retention_days` | 14 | Internal calibration history. Too short makes incident analysis harder. |
| reserve risk | warning | 92% | TEPCO reserve warning threshold. Lower values create more warnings; higher values reduce early warning behavior. |
| reserve risk | critical | 97% | TEPCO reserve critical threshold. Keep visually distinct from warning status. |

### Promotion and replay semantics

- Weekly training runs separately with read-only permissions. ETL never automatically replaces the weights.
- The legacy ETL validation window of 28 days is separate from the 27 scored dates in the weekly screen.
- Challenger training excludes partial target-day observations and uses only rows before `target_date`.
- Validation requires duplicate-free coverage of exactly `window_days × 24` hours.
- Today/tomorrow drift requires 48 finite values on production-equivalent weather and lag inputs; missing, `NaN`, or infinite values reject promotion.
- Fixed-origin validation removes target-day demand and masks every actual unavailable at the simulated capture time. Development and untouched holdout windows are evaluated separately for D0 and D-1.
- `metrics/operational_replay.json` evaluates forecasts that were actually served and reports TEPCO only as an external reference.
- `metrics/forecast_accuracy.json` uses the latest TEPCO value left in the data and is therefore a reference scorecard, not formal parity evidence.
- `metrics/forecast_vintage_accuracy.json` is the formal same-capture benchmark. It remains `collecting` until 28/84-day lead-bucket coverage and risk/confidence gates are complete.
- Stage replay uses the latest available calibration snapshot per date. It is diagnostic shadow evidence, not an exact reconstruction of every intraday publication.
- The default recovery path cannot advance beyond `shadow_required` without 72 shadow hours, two finalized days, and explicit approval. The v14-r2 degraded-Champion path instead requires four fixed-origin reports, exact v11 holdout identity, strict drift-override thresholds, rollback preservation, and a three-finalized-day review.
- TEPCO forecast fallback can support lag continuity, but it is excluded from training targets and all validation actuals.

### Metrics

| Metric | Definition | Use |
|---|---|---|
| MAE | mean absolute error in MW | intuitive average error |
| WAPE | `sum(abs(error)) / sum(actual)` | scale-aware daily error |
| RMSE | root mean squared error | large miss risk |
| Max Error MW | largest absolute error | operational tail risk |
| Dominance Hours | hours where model beats TEPCO error | auxiliary comparison |

### Known Risks

| Risk | Symptom | Response |
|---|---|---|
| Seasonal transition | lag regime disagrees with today's weather | inspect `temp_delta` and day-level scale |
| Lunch dip | 12:00 bucket is too flat or too low | inspect midday guard and q25 deltas |
| Evening rebound | forecast rebounds while actual demand declines | inspect evening decline guard |
| Monday morning | Sunday lag drags down business ramp | inspect business return anchor shortfall |
| Saturday morning | Friday lag overheats non-business morning | inspect business transition prior |
| Late-hour actual delay | previous day lacks final actuals | inspect fallback source flags |
| TEPCO ZIP 403 | GitHub Actions ETL cannot fetch monthly CSV | use local ETL or a separate runner |
| Weather API issue | NaN weather or excessive fallback | inspect `weather_source` ratios |
| Requested retraining failure / stale artifact risk | an explicitly requested or enabled scheduled training run fails, or artifact identity/freshness is inconsistent with its approved contract | Keeping the incumbent in ETL is not evidence of a missed review. Check the separate Actions run and report. |

---

## 8. Modification Runbook

Feature changes:

- decide whether the value belongs in `FEATURE_COLS` or inference-only context,
- check missing rates and training-row loss,
- keep training and inference feature generation aligned,
- avoid leakage from future actuals or post-confirmation values,
- evaluate time-band WAPE/RMSE and shape side effects,
- update `lgbm-design.md`, this document, and model-improvement notes when needed.

Guard changes:

- separate raw model changes from residual carryover changes,
- avoid date-specific hardcoding,
- keep caps, shrinkage, and max lead-time limits,
- do not follow TEPCO forecasts directly,
- preserve forecast freeze semantics for observed past hours,
- record `...Applied`, `...MaxMw`, and `appliedRegimeReason` metadata,
- add unit tests and inspect operational calibration snapshots.

First diagnostics:

| Symptom | First artifact to inspect |
|---|---|
| sudden forecast jump | `reports/internal/operational-calibration/YYYY-MM-DD.json` |
| model high/low all day vs TEPCO | `reports/internal/daily-diagnostics/YYYY-MM-DD.json` |
| lunch-only shape issue | forecast snapshot and midday context |
| evening spike | evening guard metadata |
| morning ramp miss | business return / morning ramp metadata |
| narrow forecast band | `interval_calibration` |
| AI report issue | `reports/ai/daily/` generator metadata |

The operating rule is to inspect data source quality and residual carryover first, then feature behavior, and only then model complexity.
