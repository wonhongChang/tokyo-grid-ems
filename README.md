# Tokyo Grid EMS

Tokyo Grid EMS forecasts **hourly electricity demand in the Tokyo service area** using public demand records from TEPCO Power Grid, weather observations and forecasts. As readings arrive, you can see when the forecast missed and by how much.

[Open the dashboard](https://wonhongchang.github.io/tokyo-grid-ems/) · [日本語](README_ja.md) · [한국어](README_ko.md)

**EMS** stands for **Energy Management System**. This project focuses on demand forecasting and monitoring. It does not control power plants or the grid.

## Reading the forecast

On **Today**, the blue line is the production model’s forecast (the **Champion**), the shaded band is its 95% prediction interval, and the orange line shows demand observed so far. When available, use **TEPCO forecast** to add the comparison line.

![Today’s demand, model forecast and prediction interval, with the next-hour forecast history expanded](docs/assets/forecast-dashboard.png)

*December 12, 2026 (JST), when SD-H1-P50 was the next-hour model. The forecast for average demand from 14:00 to 15:00 was issued at 13:29 and confirmed online at 13:33. The chart uses GW and the issue history uses MW (1 GW = 1,000 MW).*

The **same-day forecast** (D0) conditionally uses [J10+W](docs/en/model-operations-spec.md) from December 22, 2026 through February 28, 2027 (JST). J10 is a winter LightGBM model trained on ten years of data. Its predecessor T+W runs alongside it and is the baseline from December 28 through January 8. A [limited trial](docs/en/model-operations-spec.md) can adjust future hours starting at 08:00–19:00 on January 2 and 05:00–11:00 or 14:00–18:00 on January 3, 2027. It uses recent demand and never applies both adjustments to the same point. The day-ahead model (D-1) is unchanged.

W uses the last three completed hours of demand to update the next few hours. It cannot anticipate a cold morning before those readings arrive. Five-minute tracking across the full curve (T+W+S) remains a separate, unpublished comparison.

**Historical replay, not live results.** On the same 6,090 predictions over 27 days, using operational input delays, mean absolute error fell from 930.18 MW (T+W) to 820.57 MW (J10+W). The total error added by revisions that made forecasts worse rose by 4.33%. [Winter rollout and rollback (Korean)](docs/operations/winter-release.md).

The **Next-hour forecast** (H1) is separate from the daily curve. On eligible regular intraday runs, SD-Pulse-L/1 uses recent five-minute TEPCO readings to predict average demand for the next full hour. If the inputs or prediction fail checks, the original SD-H1-P50 takes over. We compare the last H1 issue confirmed before each target hour with the original H1 and **the Champion from that run**, against the same observed demand.

## Reviewing a day

**How could the forecast get the drop in demand almost right and still be 1,880 MW too high at noon?**

From 11:00 to noon on December 22, demand fell by 3,100 MW. The Champion’s published curve fell by 3,077.3 MW, a difference of just 22.7 MW. **The forecast was already 1,857.3 MW too high at 11:00.** That gap accounts for almost the entire miss at noon.

![December 22 Ops Report showing the noon overestimate, actual and forecast demand, and observed temperatures](docs/assets/operations-report.png)

*December 22, 2026, all 24 hours finalized. Mean absolute error (MAE) measures the average size of the miss, regardless of direction. It was 692.2 MW for the Champion and 483.3 MW for TEPCO. This compares final published values for the same target hours, not necessarily forecasts issued at the same time.*

The [Ops Report](docs/en/ops-report-tab.md) puts the day’s MAE alongside the previous day’s score and the average daily MAE over the preceding 7 and 30 days. Where records allow, it also shows whether updates reduced the error for the hour with the largest miss. It distinguishes temperature inputs from later observations of temperature and sunshine. A weather change coinciding with a miss does not establish its cause.

| Tab | What to look for |
|---|---|
| Yesterday | Observations, sudden changes in demand, sustained forecast errors and reserve alerts |
| Today | Provisional demand, prediction interval, peaks, next-hour forecast and issue history |
| Tomorrow | Day-ahead hourly forecast and expected peak |
| Validation | Daily accuracy trends, forecasts captured together at matched lead times, and historical backtests |
| Ops Report | Where the forecast diverged from demand, recurring bias, weather conditions and what to check next |
| [Calendar](docs/operations/calendar-web.md) | Japanese public holidays, the model’s business-day flag and operator scenarios for comparison only (guide in Korean) |

The status bar separates the **public data update time** from the **last day with finalized observations**. Today’s provisional readings can change.

## Architecture

![TEPCO and weather inputs feed the production forecast and Pages dashboard, with separate validation and monitoring](docs/assets/tokyo-grid-ems-architecture.png)

[Full-size diagram](docs/assets/tokyo-grid-ems-architecture.png) · [Architecture notes and editable source](docs/architecture/tokyo-grid-ems-architecture.md)

| Stage | How it works |
|---|---|
| Extract, transform, load (ETL) | A Windows host runs Docker to refresh finalized history from TEPCO’s monthly ZIP files. Python and pandas prepare demand and JMA weather data, with Open-Meteo for supplementary humidity and history. |
| Forecasting and alerts | LightGBM predicts hourly demand, with a statistical fallback. Intraday corrections use recent errors. Rules flag demand spikes, drops, drift and reserve conditions. |
| Intraday updates and delivery | GitHub Actions refreshes the intraday CSV and forecasts for today and tomorrow. GitHub Pages serves JSON from the `data` branch and the React/Vite dashboard without an inference API server. |
| Additional update trial | Checks are scheduled for 02:20, 04:20, 14:20, 16:20, 18:20, 20:20 and 22:20 JST. The preview automatically matches the model behind the latest published same-day forecast and runs it only if demand readings or weather inputs change. It does not update the public chart. |
| Deployment recovery | If Pages fails after a successful data push, automatic recovery checks the latest eligible revision and redeploys without recomputing forecasts. |
| Daily reports | Python computes the metrics and verdict and writes the reports in three languages. The dashboard explains the main misses using archived hourly values. |
| Independent evaluation | Replay reconstructs past forecasts from the inputs available at the time. Shadow evaluation records alternatives as forecasts are issued. For example, it tests whether solar irradiance forecasts help predict morning demand without changing the public forecast. |
| Observability | A separate read-only process checks data and Pages freshness and finalized forecast quality. OpenTelemetry feeds local Grafana dashboards independently of forecast execution. |

---

## TEPCO Data Format

| Item | Details |
|------|------|
| Source | TEPCO public electricity supply/demand data |
| Encoding | **cp932 (Shift-JIS)** |
| Unit | **万kW (= 10 MW)** |
| Format | **Multi-section CSV** with multiple tables separated by blank lines |

---

## Repository Structure

```
.
├── python/
│   ├── tepc_parser.py          # TEPCO multi-section CSV parser
│   ├── etl/
│   │   ├── run_batch.py        # Batch runner (CSV → JSON)
│   │   ├── fetch_tepco.py      # TEPCO monthly ZIP downloader
│   │   ├── fetch_today.py      # Intraday real-time data fetcher
│   │   └── quality_gate.py     # Data quality checks
│   ├── forecast/              # Demand models, calibration, and intervals
│   ├── anomaly/               # Anomaly detection
│   ├── eval/                  # Metrics, reports, replay, Review Bundle, and challenger tooling
│   └── observability/         # Read-only public data reader
├── scripts/                   # Local orchestration, data restore, and publication
├── ops/observability/         # Independent monitoring stack and Grafana dashboards
├── docker/                    # Isolated shadow runtime image
├── docker-compose.yml         # Local ETL and independent shadow services
├── web/                        # React/Vite dashboard
├── docs/
│   ├── en/                     # English documentation
│   ├── ko/                     # Korean documentation
│   ├── ja/                     # Japanese documentation
│   └── assets/                 # README and documentation images
└── data/
    └── raw/                    # Raw CSV data (normally fetched locally, git-ignored)
        └── YYYY/
            └── YYYYMM_power_usage/
```

---

## Quickstart

### Preview the dashboard

With Git, Python 3 and Node.js installed, run from the repository root:

```bash
python scripts/restore_public_from_data_branch.py
cd web
npm ci
npm run dev
```

The restore command replaces `web/public/` with the contents of `origin/data`. Preserve any unpublished local files first. This preview does not run ETL or call OpenAI.

**Local preview vs. Pages:** The Pages build adds H1 issue information (`hourlyNext`) and verifiable forecast generation times (`forecastBuiltAt`) to `status.json`. It also prepares weather and historical comparisons for the Ops Report. Restoring the `data` branch alone may leave these details unavailable.

### Run and publish operational ETL

The Windows host requires Docker Desktop, Python 3.14 via the `py` launcher, Git credentials and permission to dispatch GitHub Actions workflows. Run from the repository root. These commands publish data and are not preview commands.

```powershell
# First manual run: build the image if historical ETL is needed
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\local_etl.ps1 -Build -Publish -AllowOffSchedule

# Later manual runs
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\local_etl.ps1 -Publish -AllowOffSchedule
```

The host restores published data/model state, runs Docker ETL when yesterday is not finalized, validates and publishes outputs, and dispatches deployment/intraday workflows. If yesterday is already finalized, it skips historical ETL; a missing v8 report can be recovered without regenerating an archived body. `-AllowOffSchedule` allows manual runs outside the morning schedule. Publication uses host Git credentials, not container credentials.

For a Python-only local rebuild, install `requirements.txt`, then run `python python/etl/fetch_tepco.py` and `python python/etl/run_batch.py --input data/raw --out web/public`. Without restored model/state artifacts, a fresh rebuild is not guaranteed to reproduce the deployed Champion.

### GitHub Pages deployment

See [DEPLOY.md](DEPLOY.md).

---

## Static JSON Outputs

Common artifacts under `web/public/`, restored from `data` or generated by the relevant pipeline/tool:

| File | Contents |
|------|------|
| `status.json` | Data update time, finalized coverage, today/tomorrow forecast summaries and, on Pages, H1 status and history |
| `alerts/YYYY-MM-DD.json` | Anomaly detection event list |
| `forecast/YYYY-MM-DD.json` | Hourly forecast + prediction intervals (95/99%) |
| `actual/YYYY-MM-DD.json` | Hourly demand. If the 23:00 reading is missing, `actualMw` may hold a TEPCO forecast. Rows marked `actualSource=tepco_forecast_fallback` are not observations. |
| `ops/hourly-next/` | Next-hour issue records and the Champion forecast from the same run |
| `metrics/forecast_accuracy.json` | Retrospective comparison of final published values for the model and TEPCO |
| `metrics/forecast_vintage_accuracy.json` | Model and TEPCO forecasts captured together at the same lead time |
| `reports/daily/*.json` | Daily summaries for the Validation tab |
| `reports/ai/daily/{ko,en,ja}/*.json` | Archived daily reports. In v8 these contain the Python-generated text and any verified evidence selection |
| `reports/weather/YYYY-MM-DD.json` | Pages only. Temperature inputs matched to public forecasts, observed Tokyo temperatures and sunshine duration |
| `reports/trend.json` | Pages only. Daily MAEs and, when verified, the first and last pre-hour calculations for the target with the largest miss |
| `forecast_snapshots/`, `reports/internal/` | Retained forecast vintages, calibration stages, and diagnostics for review; not directly linked in the UI |

Backtest, replay, and promotion artifacts are documented in the [model operations specification](docs/en/model-operations-spec.md). In particular, `model_contract_comparison.json` is written by explicit promotion tools, not regenerated by every ETL. Files named `internal` are not an access-control boundary and may be included in static deployment.

> Target hours use Japan Standard Time (JST, UTC+09:00). One source unit of 10,000 kW equals 10 MW.

### How the Ops Report is generated

- With 24 paired hours, v8 distinguishes a gap in demand level from a mismatch in the hourly change. `--status-only` refreshes daily summaries for the Validation tab but does not generate v8 reports.
- GPT-6 Luna (`none` / `4000`) is optional. It reviews the daily curve, recurring biases and counterexamples, then selects one point for follow-up or abstains. Python checks the selection against the archive. All three languages share the verified result from at most one request per target date. The core analysis remains available if the request or verification fails.
- The older v5 workflow generated an English narrative and translated it. Neither version changes the demand forecast.
- To opt in during ETL, configure `TOKYO_GRID_EMS_OPENAI_API_KEY` and `OPENAI_DAILY_REPORT_AUTO_ENABLE=true` before launching it. The dedicated report CLI instead accepts `--use-openai`. Do not commit `.env` or keys, and do not use the generic `OPENAI_API_KEY` runtime variable for project reports.

[v8 setup, costs and missing-report recovery](docs/en/ops-report-tab.md#v8) · [Legacy v5 guardrails](docs/en/ai-report-guardrails.md)

---

## Documentation

- [Project walkthrough for first-time readers](docs/en/project-walkthrough.md)
- [LightGBM model design](docs/en/lgbm-design.md)
- [Model operations specification](docs/en/model-operations-spec.md)
- [Model promotion and degraded Champion policy](docs/en/model-promotion-policy.md)
- [Operations runbook](docs/en/operations-runbook.md)
- [Public observability runbook (Korean)](ops/observability/README.md): an independent OpenTelemetry reader feeds local Grafana dashboards from published artifacts; it does not enable tracing in scheduled ETL.
- Model review tooling: [evidence bundle and read-only CLI](docs/en/review-bundle-cli.md), [validation summary](docs/en/review-bundle-validation.md)
- Experimental [learned intraday challenger and isolated shadow evaluation](docs/en/learned-intraday-challenger.md)
- Independent [Docker multi-challenger shadow service](docs/en/docker-intraday-shadow.md)
- [Weather integration design](docs/en/weather-integration.md)
- [Data retention and archive strategy](docs/en/data-retention-strategy.md)
- [Model evaluation report](docs/en/model-evaluation.md)
- [Anomaly detection criteria](docs/en/anomaly-criteria.md)
- [Ops Report tab](docs/en/ops-report-tab.md)
- [JSON schema contract](docs/en/json_schema.md)

---

## Development milestones

| Date (JST) | Change |
|---|---|
| 2026-05 | Started the project, introduced LightGBM, retained issue-time forecasts and added local Docker ETL. |
| 2026-08 | Added comparisons at matched forecast times and [promoted v14-r2 to Champion](docs/en/model-improvements/model-improvement-2026-08-21-v14-r2-source-robust-day-ahead.md). |
| 2026-09 – 2026-10 | Improved [weekend evening corrections](docs/en/model-improvements/model-improvement-2026-09-21-observed-evening-recovery.md), then added the read-only Review Bundle and isolated shadow evaluation. |
| 2026-11-10 | Added OpenTelemetry monitoring of published data and Pages freshness. |
| 2026-11-26 | Introduced multilingual v8 Ops Reports. |
| 2026-11-28 – 29 | Added automatic Pages recovery, separate H1 forecasts and hourly error charts in the Ops Report. |
| 2026-12-12 | Made the model forecast visible by default and TEPCO an optional comparison. |
| 2026-12-21 | Added five-minute TEPCO readings to the next-hour forecast, with the original H1 model as a fallback. |
| 2026-12-21 | Deployed a winter model for same-day forecasts and kept the retrained standard model for comparison and rollback. |
| 2026-12-22 | Introduced a conditional J10+W rollout with T+W as the year-end fallback and added a read-only calendar. |
| 2026-12-23 | The Ops Report now distinguishes level errors from missed changes in demand and shows weather observations, 7- and 30-day comparisons and the effect of forecast updates. |
| 2026-12-25 – 26 | Set up a morning trial of solar irradiance forecasts and added [checks for missing shadow records](docs/operations/winter-release.md) (Korean), even when publication succeeds. |

[Model improvement archive](docs/en/model-improvements/README.md) · [Model review archive](docs/en/model-reviews/README.md)

---

## Author

- Chang Wonhong
- LinkedIn: https://www.linkedin.com/in/wonhong-chang-6660a0177/

---

## License

This project is licensed under the [MIT License](LICENSE).
