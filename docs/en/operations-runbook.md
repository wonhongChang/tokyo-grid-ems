# Operations Runbook

**English** | [한국어](../ko/operations-runbook.md) | [日本語](../ja/operations-runbook.md)

This runbook defines the standard procedures for operating TokyoGridEMS and recovering from failures. See the [Model Operations Specification](model-operations-spec.md) for model internals and feature details.

## Next-hour forecast (H1): SD-Pulse-L/1 and SD-H1-P50

The Windows publisher pins the exact data commit before computing; it only pushes a child of that commit using a Git lease. On a concurrent update, stop and restore before recomputing; never push the stale directory over the new tip. Use Deploy Only for a delivery-only failure. See [delivery and recovery](../operations/public-freshness-and-pages.md).


**Revert only L:** set the Actions repository variable `TGEMS_H1_LEVEL=0` and create `data/raw/.hourly-level.disabled` in the Windows operations checkout. The next eligible run should issue SD-H1-P50 without `selection`. To restore conditional use, set `TGEMS_H1_LEVEL=1` and remove that file. Check the new issue, not just the job status: `selection.model`, `fallback`, `reason` and `delaySeconds` distinguish an L prediction from automatic fallback.

**Stop all new H1 issues.** To stop new issues without stopping Champion, set the Actions repository variable `TGEMS_H1_ISSUE=0` and create `data/raw/.hourly-next.disabled` in the Windows operations checkout. Remove both overrides to resume. Preserve the immutable ledger. If the local release wrapper must be rolled back, restore the preceding task action, not an earlier task schedule. Deploy Only refreshes the dashboard without rerunning ETL.

## 1. Operating Principles

- All dates and operational decisions use JST (UTC+9).
- Finalized previous-day actuals and same-day intraday data are handled by separate ingestion paths.
- The TEPCO forecast is an external reference, not a model input or calibration target. A source-labelled fallback may be used only as a temporary lag input when the 23:00 actual is not yet published.
- Do not change model or guard thresholds from a single bad day unless the cause is a confirmed data or code defect. Compare multiple days in the same regime and the operational replay.
- A challenger never overwrites the champion automatically. It must pass temporal validation, absolute quality limits, segment regression checks, and prediction-drift gates.
- Luna is optional in v8. Do not rerun ETL or regenerate a complete language archive for an unavailable advisory.

## 2. Operating Flow

```mermaid
flowchart TD
    A["Local scheduler<br/>07:30 / 08:30 / 09:30 JST"] --> B{"Previous day has 24 finalized actuals?"}
    B -- "No" --> C["Fetch TEPCO monthly ZIP<br/>Docker historical ETL"]
    B -- "Yes" --> D["Skip heavy ETL"]
    C --> E["Generate model, evaluation, and Ops Report artifacts"]
    D --> F{"AI report recovery required?"}
    F -- "Yes" --> E
    F -- "No" --> G["Dispatch Intraday Update"]
    E --> H["Publish data branch"]
    H --> I["Dispatch Deploy Only"]
    I --> G
    G --> J["Refresh same-day actuals, forecasts, and status"]
    J --> K["Deploy GitHub Pages"]
```

Scheduled historical ETL runs locally in Docker because GitHub-hosted runners may receive HTTP 403 from the TEPCO monthly ZIP endpoint. The `Manual ETL + Deploy` workflow has no schedule and is reserved for emergency manual execution.

## 3. Daily Operations

### 3.1 Morning Finalization ETL

The local scheduler runs at 07:30, 08:30, and 09:30 JST.

1. Restore the latest public state from `origin/data` into `web/public`.
2. Check whether the previous-day actual JSON has 24 non-fallback observed hours.
3. If incomplete, refetch the TEPCO monthly ZIP and run historical ETL.
4. Generate the previous-day Ops Report and publish the `data` branch.
5. Dispatch `Deploy Only`, then `Intraday Update`, so the same-day chart is refreshed as well.

Once the first run finalizes the previous day, later runs skip heavy ETL. They retry only a degraded report when necessary; otherwise they dispatch intraday refresh only.

### 3.2 Same-Day Intraday Updates

The scheduled intraday runs serve these purposes:

- 00:10 JST: dashboard date rollover
- 01:20, 03:20, 05:20 JST: overnight refreshes
- 06:20 JST plus local ETL at 07:30, 08:30, 09:30 JST: morning-ramp coverage
- 10:20 through 21:20 JST: approximately two-hour refreshes
- 12:05 JST: catch-up for a delayed or missed 11:20 run
- 23:50 JST: late retry for the 22:00 actual

GitHub scheduled runs can be delayed or skipped. Do not classify one missed run as a model incident. Check the next run, workflow status, and public JSON `generatedAt` together.

### 3.3 End-of-Day Checks

- Confirm that the latest observed hour in today's actual data is plausible.
- Fallback values must remain distinguishable from actual observations through `actualSource`.
- A missing 23:00 actual must not stop the pipeline, but the next historical ETL must replace it with finalized data.
- Preserve `forecast_snapshots` and operational calibration snapshots when an unusual served curve appears.

## 4. Daily Artifacts

| Artifact | What to inspect | Healthy state |
|---|---|---|
| `status.json` | Public data coverage and generation state | `availability: ok`, current date range |
| `actual/YYYY-MM-DD.json` | Finalized previous-day actuals | 24 non-fallback hours |
| `forecast/YYYY-MM-DD.json` | Today and tomorrow forecasts | 24 hours each |
| `reports/ai/daily/YYYY-MM-DD.json` | Previous-day review | Match date, language, fingerprint and required content; advisory success is not required |
| `ops/local_etl_status.json` | Latest local batch state | publish, deploy, and intraday stages recorded |
| `metrics/model_promotion.json` | Champion/challenger outcome | Interpret using the status table below |
| `metrics/model_shadow_evaluation.json` | Recovery-candidate live evidence | `passed: true`, at least 72 hours and two finalized days before approval |
| `metrics/operational_replay.json` | Recent served performance | Period, segment error, and interval coverage reviewed |
| `metrics/forecast_vintage_accuracy.json` | Fair TEPCO benchmark | `collecting` until complete 28/84-day windows; never treat collecting as a pass |

The ETL container receives only the project report key and explicitly listed settings. Its mounts expose source/config read-only and only raw CSVs and generated public data read-write. Keep transcripts under the private `logs/` directory. Release security checks are mandatory even with `--skip-validation`: a rejected file, link or credential signature stops publication. Investigate privately, remove the offending input and rotate any exposed key before retrying; never bypass the check. Pages excludes the binary ETL cache/models; this does not make the separate data branch private or erase history.

## 5. Model Candidate Operations

`Weekly challenger review` runs Monday at 11:45 JST. `scheduled_challenger_training_enabled: false` prevents in-ETL replacement. Use the same read-only workflow for a manual review. On failure retain the incumbent and inspect issuance history, final labels, hashes and exclusions in `report.json`. Preserve required evidence and models before the 90-day expiry. Disable only this workflow to stop the reviews.

For `departure.json`, `legacy` is the same-issue forecast before W, `served` is simulated W, and `issuedMw` in the row file is the actual main point. Check 08:00 and the transition into the current hour. [Tracking switches and audit](../operations/public-freshness-and-pages.md#d0-tracking). The weekly refit's `latest` does not inherit `evaluated` performance.

If fitting and scoring completed and only W failed, dispatch with `shadow_only` in the same week. This archives just W evidence. Retain the original run for models and scores and verify matching `labelSha` across the two runs.

Degraded-Champion recovery criteria are defined in the [Model Promotion and Degraded Champion Policy](model-promotion-policy.md). Recovery is fail-closed: a candidate must pass temporal recovery gates, auxiliary windows, drift, shadow evidence, and explicit approval.

### 5.1 Promotion Status

| `status` | Meaning | Operator action |
|---|---|---|
| `promoted` | All validation and drift gates passed | Inspect the new champion curve and metadata |
| `recovery_promoted` | Approved degraded-Champion recovery completed | Verify rollback artifact and stabilization metrics immediately |
| `recovery_candidate_ready` | Replay and required shadow evidence passed; manual approval remains | Keep serving Champion until the operator explicitly approves recovery |
| `recovery_approval_rejected` | Approval was requested for missing, stale, or insufficient shadow evidence | Champion remains active; repair the evidence contract and never bypass it |
| `shadow_required` | Drift is high or recovery shadow evidence is missing/incomplete | Do not promote; inspect the preserved shadow artifact and evidence failures |
| `rejected` | A quality or drift gate failed | Keep the champion and record failed gates as experiment evidence |
| `champion_retained` | Retraining is not due | Normal state; do not force retraining |
| `gate_error` | Evaluation execution failed | Confirm champion continuity, then repair logs or input data |

### 5.2 Promotion Evidence

The current gate combines:

- temporal validation over the latest 28 finalized days;
- MAE improvement over the baseline;
- absolute limits for MAE, WAPE, shape-delta MAE, and maximum error;
- segment regressions across time bands and business-day types;
- mean and maximum today/tomorrow prediction drift versus the champion.
- separate D0 and D-1 development/holdout reports with target-day actuals removed;
- exact deployed-Champion artifact identity for both holdout baselines.

The active v14-r2 recovery is reviewed after three finalized operating days. Keep `.lgbm_model.rollback.pkl` and its metadata until this review is complete. Trigger rollback review immediately for data-source integrity failure, non-finite or incomplete forecasts, or material regression against the v11 shadow.

TEPCO is not a training or calibration target. `forecast_accuracy.json` is a latest-value reference; only the complete same-capture `forecast_vintage_accuracy.json` can support parity qualification.

### 5.3 Forced Retraining

`TOKYO_GRID_EMS_FORCE_MODEL_TRAIN=1` invokes the generic trainer, not the v14-r2 fixed-origin promotion path. Keep it unset in normal operation and use it only when:

- training features or model structure changed;
- the champion artifact is missing or corrupted; or
- the promotion path is being tested in a controlled experiment.

Do not force retraining merely because today's error is large, and do not promote its output without separate leakage-safe D0/D-1 contract replays.

## 6. Reading Operational Replay

`metrics/operational_replay.json` evaluates the forecasts that were actually served over recent finalized days.

- `served`: model MAE, WAPE, RMSE, and shape error
- `reference.tepco`: TEPCO values over matching hours
- `interval`: interval coverage and width
- `stages`: raw and post-processing performance for dates with snapshots
- `analogShadow`: shadow performance with Analogous Day adjustment
- `coverage`: evaluated hours and missing stage-snapshot dates

`missingStageSnapshotDates` does not mean daily actual coverage is incomplete. It means stage-level attribution is unavailable for those dates.

## 7. Change Policy

| Situation | Fix immediately | Observe first |
|---|---|---|
| Missing JSON, incorrect actual source, date-boundary defect | Yes | |
| Deployment, scheduling, or authentication failure | Yes | |
| Reproducible abnormal spike with confirmed code cause | Yes, with regression test | |
| One-day MAE regression or loss to TEPCO | | Review at least three comparable days and replay |
| New feature, guard, or threshold proposal | | Require temporal backtest and segment regression checks |
| One interval miss or unusual width | | Evaluate coverage and width over multiple finalized days |

Every model change should record its hypothesis, falsification condition, affected segment, and rollback criterion. Fitting an already-observed hour after the fact is not a forecast improvement.

## 8. Incident Response

| Symptom | Inspect first | Action |
|---|---|---|
| TEPCO historical fetch returns 403 | Local fetch log and URL access | Rerun local Docker ETL instead of proxying the hosted runner |
| Previous-day actuals remain incomplete | `.etl_state.json` and actual sources | Retry during the morning window; never mark them final manually |
| Intraday workflow fails | Actions status and data push conflict | Wait for the next run during a GitHub incident; dispatch manually if persistent |
| AI report fails | Provider, HTTP status, project-specific key | Publish forecast data first and regenerate only the report |
| Promotion reports `gate_error` | Training volume, config, artifact compatibility | Confirm champion continuity before repairing the cause |
| Pages serves stale data | Latest `data` commit and Deploy Only | Redeploy after successful data publication |
| Interval is too narrow or wide | Coverage and tail diagnostics | Evaluate calibration shadow instead of reshaping one day |

## 9. Recovery and Rollback

1. Separate collection, training, post-processing, and deployment failures.
2. Compare the latest healthy `data` commit with the current state.
3. For a model incident, restore `.lgbm_model.pkl` and `.lgbm_model_meta.json` from the last healthy Git revision.
4. Do not hand-edit public JSON; rerun ETL from the same inputs.
5. Republish only after promotion and public-artifact validation pass.
6. Document the root cause and add a regression test.

## 10. Public and Private Information

This runbook, promotion policy, schedule, and incident principles are public for reproducibility and operational trust.

Never commit:

- API keys, GitHub tokens, or credentials;
- personal usernames and absolute workstation paths;
- Windows scheduled-task accounts;
- local `.env` contents or authentication logs.

Machine-specific registration commands and log locations belong in a separate private local-operations note.
