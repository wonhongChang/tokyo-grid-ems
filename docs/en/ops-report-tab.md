# Ops Report Tab

Newly generated reports for JST targets from 2026-11-26 use a short operational summary, expandable evidence, and a research worksheet only when warranted. Signed error means forecast minus observed demand. The published curve and a later recalculation are not consecutive stages of one issuance.

The dated JSON keeps its legacy fields. A compatible `operationsBrief` selects the new view exclusively; older reports keep their original presentation. The date index and the selected report are revalidated on entry or selection, not continuously polled. Python supplies all required content. When enabled and eligible, one optional GPT-6 Luna selection (none / 4000) is shared across the report languages. An unavailable or empty selection does not suppress the report.

The v8 body is Python even when GPT-6 Luna selects a reading suggestion. New records use `generator.provider=python`; `generator.advisory` and `operationsBrief.advisoryStatus` distinguish selection, abstention, no call and failure. Legacy v8 records may not distinguish failure from unavailable evidence. A normal deterministic report is not an AI fallback. Actual finality is recorded at generation, not inferred later from 24 rows. Daily MAE is retrospective, not issue- or lead-matched. A separate H1 result requires proof of pre-start publication and the same finalized actual and contemporary Champion; without a pair no score is shown.

## From a day’s result to a research question

The daily reading checks 24 archived actuals, public forecasts and errors against both MAEs. At the largest miss, **level and change** are distinct: current error = previous error + forecast change − actual change. A same-direction change at least as large in observed magnitude as daily MAE, with a gap within 20% of both the actual change and the current miss, highlights a pre-existing offset. Other cases include opposite movements, a same-direction ramp contributing at least half the largest miss, peak demand and sustained bias. Adjacent public points may come from different issues. The five-band table compares Champion and TEPCO.

Without priority checks or a recurring bias, a total absolute error within 1.5% of total demand and every miss within 3% of its actual allow a steady-day reading. These are editorial thresholds, not operational verdicts. GPT-6 Luna considers the 24-hour curve, recurring bands and counterexamples to select at most one reversal or retrospective recalculation comparison. A mismatched ID or claim suppresses the optional reading.

The Pages-only `reports/trend.json` supports means of daily MAEs over the preceding 7 and 30 calendar days, excluding the target. Each window must have all 24 hours on every day, reported by the current snapshot cutoff. Models may differ. For the largest miss, the first and last retained same-policy D0 calculations before the target hour can be compared against the same actual. These are neither verified publication times nor later recalculations. Calendar and weather context require trustworthy records and do not imply causation.

For a previous-day comparison, the dashboard reads at most one extra dated report in the selected language. Both days must have 24 paired, observed hours, no substituted actuals and dated source identities. The previous report must have been written by the selected snapshot’s cutoff. We do not substitute an older available day or use today’s index scores as history. A previous peak also requires verified peak rows. When GPT-6 Luna selects a published-versus-recalculated comparison, the report can show its absolute errors, adjacent matching hours and the nearest opposite example within that same saved run. This context is deterministic, not an AI explanation of the cause. Comparisons of pre-start H1 and D-1 policy trials require their own issue-matched evidence; neither is inferred from these daily curves.

The opening compares the observed peak, Champion and TEPCO mean absolute errors (MW), and the largest signed Champion miss. The demand lines and zero-centred error bars use only the saved hourly evidence in the selected language report. Select an hour or go to its original table row. Missing hours are gaps, not zero demand. A partial day does not receive a full-day verdict. The daily comparison is retrospective, not a matched issue/lead contest. Recalculations, intervals and the pre-start specialist retain their separate populations.

A reading suggestion is credited to **GPT-6 Luna** only if the archived selection, model identity, accepted claim and evidence link agree. Creation and call details are folded away. The model selects where to look; it cannot establish a cause, generate numbers or supply training labels.

The same actual, forecast, issue and calibration artifacts support the [read-only Review Bundle](review-bundle-cli.md) and [challenger research](learned-intraday-challenger.md). For the recurring 16–18 JST bias on November 26, first fix the data revision, actual cutoff and source paths from the report. In a bundle that includes that date, use `hour-review @query --scope primary --date 2026-11-26 --hours 16,17,18 --expand-provenance` with the documented CLI. Compare unchanged and opposite-sign days at matched positive lead; examine raw/pre/post only within the same run. A later recalculation is not an original issue. If the issue or its inputs are missing, leave causal attribution open. The report’s canonical JSON fingerprint is not the bundle’s file-byte hash. Viewing the report does not run a replay or change retention.

## v8

### Generation and cost

- **Python owns the report and verdict.** A `--status-only` run can refresh the Validation tab’s `reports/daily/` summaries without generating a v8 Ops Report.
- **Optional assistance:** Regular ETL requires both `TOKYO_GRID_EMS_OPENAI_API_KEY` and `OPENAI_DAILY_REPORT_AUTO_ENABLE=true` to enable calls. Keep credentials and the local `.env` out of Git.
- By default, only the latest target date is eligible. The report needs a full day of evidence, an eligible comparison of forecast vintages or curve shapes, allowed languages and remaining budget. GPT-6 Luna (`gpt-6-luna`, `none`, up to 4,000 output tokens) receives at most one request per date with no automatic retry. `OPENAI_DAILY_REPORT_TIMEOUT_SECONDS` defaults to 90 seconds.
- The shared run budget (`OPENAI_DAILY_REPORT_MAX_CALLS_PER_RUN`, default 2) is a ceiling, not a two-call workflow. Python verifies and accepts at most one observation for all three languages. There is no separate translation call. A skipped request, no selection and a failed request are distinct from a missing report.

### Recovering missing reports

With existing daily evidence, run this from the repository root to fill missing reports **without API calls**. This writes local files and indexes. It is not a read-only preview and does not run ETL or publish anything.

```bash
python -m python.eval.ai_daily_report --public-dir web/public --languages ko,en,ja --no-openai
```

Unlike ETL, the dedicated CLI may make calls if a key is present and neither flag is specified. Replace `--no-openai` with `--use-openai` only when charges are intended. The Windows host has a separate recovery path for finalized prior-day data and passes `--use-openai --openai-max-calls 2`.

The default path preserves archived daily files. A failed optional request does not trigger a rewrite of a complete v8 report. If a language is missing, recovery verifies the retained inputs and selection before reusing them without another call. A mismatch blocks repair for that date.

[Generation rules](../../python/eval/ai_daily_report.py) · [Evidence checks and language sharing](../../python/eval/luna_brief/dashboard.py) · [Windows recovery](../../scripts/local_etl.ps1)

## JSON Paths

```text
web/public/reports/ai/daily/index.json
web/public/reports/ai/daily/ko/index.json
web/public/reports/ai/daily/en/index.json
web/public/reports/ai/daily/ja/index.json
web/public/reports/ai/daily/{locale}/YYYY-MM-DD.json
```

The root `reports/ai/daily/YYYY-MM-DD.json` path remains the Korean report for backward compatibility.

## Reading archived v5 reports

The archived narrative format used English generation and translation. Its hypotheses and recommendations are not findings of causation. The workflow and model settings below do not apply to v8.

<details>
<summary>Show the v5 workflow and screen layout</summary>

## Purpose

The tab is designed for daily operational review.

- Summarize the previous day's model-vs-TEPCO performance
- Highlight the largest misses and affected time bands
- Present root-cause hypotheses related to lag, weather, business-day transitions, and intraday calibration
- Record feature or calibration recommendations as review candidates, not automatic changes

The Ops Report does not modify the forecast model.

---

## Data Flow

The report is generated during ETL.

```text
TEPCO CSV / forecast JSON / actual JSON
  -> reports/daily/YYYY-MM-DD.json
  -> reports/internal/daily-diagnostics/YYYY-MM-DD.json
  -> reports/internal/operational-calibration/YYYY-MM-DD.json
  -> reports/ai/daily/{ko,en,ja}/YYYY-MM-DD.json
  -> Dashboard Ops Report tab
```

By default, only the latest finalized daily report date, usually yesterday, is eligible for OpenAI generation. If a report already exists for the same date and language, ETL preserves it to avoid repeated API cost.

Intraday/status-only runs update same-day data and forecasts, but do not rewrite Ops Report bodies.

---

## Generation Modes

| Mode | Condition | Description |
|------|-----------|-------------|
| deterministic fallback | No OpenAI key or OpenAI disabled | Python rules summarize metrics and top misses |
| OpenAI narrative | `TOKYO_GRID_EMS_OPENAI_API_KEY` is available | OpenAI writes the narrative layer from a compact fact packet |

Even with OpenAI enabled, deterministic Python code owns the performance metrics, input references, data-quality fields, coverage separation, stage attribution, controller diagnosis, and band quality. OpenAI does not recompute metrics.

---

## Error Direction Rule

The fact packet explicitly marks signed error direction before the model writes the narrative.

- `modelErrorMw = modelForecastMw - actualMw`
- `modelBiasMw = mean(modelForecastMw - actualMw)`
- positive values mean overprediction, or forecast above actual
- negative values mean underprediction, or forecast below actual

If an OpenAI hypothesis contradicts this sign rule, the report generator rejects that hypothesis and falls back to deterministic wording.

---

## Localization

OpenAI reports use a two-step chain.

1. Generate an English master analysis
2. Localize the English master into Korean and Japanese

Example model settings used in v5:

```text
OPENAI_DAILY_REPORT_MODEL=gpt-4o-mini
OPENAI_DAILY_REPORT_LOCALIZATION_MODEL=gpt-4o-mini
```

If localization fails or times out, the localized report path falls back to the English master text.

```json
{
  "contentLanguage": "en",
  "generator": {
    "localizationStatus": "fallback_en",
    "localizationFallback": "en"
  }
}
```

The UI detects this state and shows an English-source badge.

---

## UI Sections

### Header

Shows the selected date, generation provider, severity, and model verdict.

- `provider: "fallback"`: system-generated diagnostic
- `provider: "openai"`: AI Ops Analysis
- `contentLanguage !== language`: English fallback text is being shown

### Metric Cards

Summarize model-vs-TEPCO performance.

- MAE
- WAPE
- RMSE
- Max error
- Model advantage hours versus TEPCO

Power units follow the current UI locale. Japanese UI uses `万kW` to match TEPCO convention.

### Ops Diagnostics

Reports with `diagnosticContext` show a compact operational diagnostics summary.

- Final actual coverage
- Controller/base adjustment
- Forecast band quality
- Published forecast freeze impact

This section avoids exposing long internal logs as the primary reading path. Operators get a quick explanation of why the served forecast curve looked the way it did, while stage attribution and freeze details stay in a collapsible detail area.

### Root-Cause Hypotheses

`rootCauseHypotheses[]` cards explain likely causes. Each hypothesis includes:

- Title and explanation
- Mechanism: how the input features, calibration layer, or serving policy could have produced the miss
- Next check: the replay, diagnostic field, or snapshot to inspect before changing code
- Related hours and time bands
- Related features or calibration layers
- `evidenceStatus`
- Counter-evidence

`evidenceStatus` indicates evidence quality.

| Value | Meaning |
|-------|---------|
| `confirmed` | Direct flags or control values exist in input JSON |
| `partial` | Metrics/features provide strong circumstantial evidence |
| `not_observed` | Intermediate history cannot be verified |

`not_observed` hypotheses use low confidence so the UI does not overstate unverified claims.

### Recommendations

`featureRecommendations[]` records model or calibration review candidates.

```json
{
  "autoApply": false
}
```

The report can suggest improvements, but never applies them automatically.

The UI renders each recommendation as an experiment-style ticket.

- Experiment candidate
- Expected effect
- Risk
- Validation plan

Recommendation copy should therefore stay in a backtest/replay candidate tone, not a production command tone.

### Date Selector

The tab reads `reports/ai/daily/{locale}/index.json` and lists report dates.

```text
2026-05-22
2026-05-23
2026-05-24
```

The UI does not scan the whole folder. The default index range is recent days, so the selector does not grow without bound.

---

### Operator Notes and Technical Details

Ordinary operator notes remain visible. Calibration signal catalogs appear in an initially collapsed `Technical details: calibration signals` section, accessible by keyboard. Long identifiers wrap on mobile. Known Korean, English and Japanese catalog labels are recognized; unknown notes stay visible. This presentation does not modify the source JSON or generated analysis.

</details>
