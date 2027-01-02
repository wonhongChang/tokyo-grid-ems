# Year-end forecast audit, 2026/27

**Japan time. These are demand scenarios, not confirmed nationwide business closures.** The serving calendar stays on Japanese public holidays and weekends. No manual percentage correction is published. The D-1 model remains A; from December 28 through January 8 the D0 control remains T+W, even when J10 is enabled for other dates. A fallback or disabled overlay is not evidence of a successful model comparison.

| Target dates | Evaluation |
| --- | --- |
| Dec 28–29 | Possible slowdown. Keep normal day types. Start at the Dec 27 issue for Dec 28. |
| Dec 30–31 | Simulate shutdown. Keep the statutory holiday flag unchanged. |
| Jan 1–3 | New Year's Day and the weekend come from the ordinary calendar. |
| Jan 4 | Partial return preserves the ordinary Monday classification. A separate full-closure stress curve applies to Jan 4 only. |
| Jan 5–8 | Observe demand recovery, including changes in previous business dates and consecutive days off. |

Two earlier winters showed improved average error from the shutdown scenario, but also worse extremes, harmful revisions or recovery errors. Both historical January 4 dates were weekends, not a test of a Monday reopening. Do not infer that a full closure is safer.

## At each regular issue

[Issue capture](../../python/forecast/issue_audit.py) appends a checksummed numeric record at `ops/forecast-audit/YYYY-MM-DD/<issue>.json` on the public data branch, **outside the Pages artifact**. The issue uses the same cache, observed hours and weather as the writer. It records input and seal clocks, calendar identity, available temperatures and sources, model identities, intervals, errors and the normal snapshot identity. No new weather request, external service or research directory is needed.

| Curve | Interpretation |
| --- | --- |
| `official` / `auto` | Published forecast and ordinary calendar reference. On eligible [January 2–3 D0 trial](winter-release.md) issues, `official` includes the limited adjustment, while `auto` stays equal to `TW`. The calendar and activity comparisons still use `auto`. |
| `exception` | Same issue, calendar scenario in the native pipeline. No new law, weekend or measured demand is inferred. Recent reference days, guards and W can change. |
| `fullClosure` | Jan 4 only, compared with `exception`. Not a separate multi-day carry history. |
| `NYA` / `NYB` | Frozen activity estimate using hourly temperature and the trailing 24-hour mean; NY-B averages that estimate and `auto`. These and the calendar scenarios translate published bands, not independently calibrated intervals. |
| `TW` / `J10W` | Separate D0 pair when both are available. Check `longServed` before interpreting live versus shadow results. The T+W+S ledger is [separate](public-freshness-and-pages.md). |

Exception carries use the previous committed control where available. A cold start is marked in the issue record. Missing inputs, invalid calendars or model failures can remove a comparison, never establish zero error. Do not recreate an issue after observing its target.

## Reading the automatic evaluation

For the January 2027 trial, read `newYearTrial` by target date (January 2, 08:00–19:00; January 3, 08:00–11:00). It compares `official` **minus** `TW` in MAE (lower is better) across all matching D0 issues, first and closest. Only use confirmed dates; inspect `nyUnpairedRows`, `nyPairedRows`, `nyEvaluatedIssues`, `nyStoppedIssues` and `nyChangedRows` in daily counts (zero counts may be absent). The denominator includes unchanged and early issues in the approved target windows. The existing calendar comparison has a different scope and comparator order. Never infer a Pages arrival time from a Git timestamp.

The January 3 extension uses `newYearEarlyTrial` for 06:00 and 07:00 with the same denominator rules. This is the total published effect vs TW. `newYearEarlyEOnly` isolates K vs TW. Check `nyEarlyPairedRows`, `nyEarlyUnpairedRows`, `nyEarlyEvaluatedIssues` and `nyEarlyChangedRows` separately.

For January 3 only, `newYearReboundTrial` compares the published point to the previous policy reconstructed from the same issue, including K where applicable. Read `morning` (05:00–07:00) and `afternoon` (14:00–18:00) separately. The rollout only moves future points within three clock hours that K has not moved. Zero change is possible even with a valid decision. Inspect `nyReboundPairedRows`, `nyReboundUnpairedRows`, `nyReboundEvaluatedIssues`, `nyReboundStoppedIssues` and `nyReboundChangedRows`. Do not add overlapping scores across trials. Use the [independent stop switch](winter-release.md) rather than removing the reader for archived receipts.

On January 2 and 3, `newYearMorning` lists the latest verified pre-start issue for each 05:00–09:00 target (JST), its receipt and, when available, the point on the last verified ledger curve recorded after the target started. That curve may include later recalculations; it is not proof of what was on screen, nor a substitute for the pre-start forecast. Only confirmed actuals produce a signed error (pre-start forecast minus actual, MW).

The comparison ledger went live on December 22 after 01:46:06 JST (release 708830f084). Earlier same-day snapshots remain in `beforeCapture`, not `missingReceipts`. The clock boundary is fixed independently of the first successful pair. March 1–7 is for delayed confirmations only, not new winter issues.

After the scheduled 10:20 and 12:05 JST intraday runs (or manual dispatch), the read-only [tracking audit job](../../.github/workflows/intraday.yml) scores the data branch independently of publication. Look for `forecast-audit-<run>-<attempt>` in Actions, retained for 60 days. The winter comparison targets end February 28. The scoring step ends March 7, allowing late confirmations. No laptop session, separate scheduler or approval automation is needed.

1. Check `dataSha`, `origins`, `coverage`, `counts` and `missingReceipts` first. The scorer checks the record digest, the original snapshot Git blob added in the same commit, append-only history and input clocks. A target must start strictly after generation, sealing **and** the first Git addition. Git time does not prove Pages visibility. A shallow boundary, later edit, missing receipt or delayed commit cannot be repaired by using a newer forecast.
2. Only full confirmed days with 24 valid observations in `actual/` and `okDates` are scored. `milestones.interim` tracks Dec 30–Jan 4 from Jan 5; `milestones.final` tracks Dec 28–Jan 8 from Jan 9. Check `pendingTruth` and `missingPairedDays`; date coverage does not guarantee complete issue coverage. A blank score is not a pass. Recheck the next artifact if the ZIP is late.
3. In `scores`, inspect each horizon, model pair, policy version, calendar version and serving mode separately. For the isolated calendar effect select base `auto`, candidate `exception`. Negative `candidateMinusBaseMae` is better. Do not subtract scores from different samples. `all` weights each eligible issue-hour once. `first` and `closest` select the earliest and latest common pre-start issue for each target within that comparison. Inspect `daily` and `phases` for regressions.
4. Errors are forecast minus actual in MW. Morning covers 08–11 and evening 16–21 inclusive. Over/under biases are signed; maximum over/under are magnitudes. Coverage is a fraction. Harmful loss sums positive increases in absolute error across consecutive paired issues for the same target. `fullDayPeaks` uses complete pre-start curves only, not a partial D0 curve; ties use the earliest hour. `confirmed` reports actual peaks and daily means. Entry drop = Dec 29 minus Dec 30; recovery = Jan 5 minus Jan 4. These changes include weather effects and do not prove a business cause.
5. For J10+W check both cumulative and last seven confirmed paired dates. At seven dates, 100 distinct targets and available revisions, MAE or cumulative harmful loss above 105% of T+W triggers a rollback **review**, not a switch. Missing pairs and technical fallback require separate investigation. Never pool these rows into the S promotion gate.

To reproduce, use the matching code revision and a clean data checkout pinned at the reported SHA, with enough history before the first issue (the job uses 2,000 commits). Keep `/actual/`, `/.etl_state.json` and `/ops/forecast-audit/` in sparse checkouts. Run `python -m scripts.forecast_audit DATA_CHECKOUT result.json --as-of YYYY-MM-DD`. This date selects target days, not a reconstruction of a past Git checkout. Pin the SHA to reproduce the confirmed actuals used. If an audit fails, inspect history depth, the linked commit, candidate errors and confirmations. Rerun only the read-only scorer. Never edit an old record, rewrite history or rerun the ETL just to recover scores.
