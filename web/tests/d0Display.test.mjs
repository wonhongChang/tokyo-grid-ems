import test from 'node:test'
import assert from 'node:assert/strict'
import { comparisonPair, forecastLabel, forecastTime, modelDescription } from '../src/d0Display.ts'

const j10 = 'v14-r2-d0-j10-20261122'
const t = 'v14-r2-d0-heat-20261122'
const b = 'v14-r2-d0-20261122'

test('model details follow the served model and the D-1 update policy', () => {
  const model = { name: 'lgbm_quantile_q50', version: 'mvp-1' }
  assert.equal(modelDescription({model}), 'championForecast')
  assert.equal(modelDescription({model, d1PointPolicy: {mode: 'raw', scope: 'updates'}}), 'd1Raw')
  assert.equal(modelDescription({model: {...model, version: j10, tracking: 'applied'}}), 'd0LongTracking')
  assert.equal(modelDescription({}), null)
})

test('show the generation date, not the forecast target date or status update, in JST', () => {
  const date = '2026-12-23'
  const product = {date, availability: 'ok', series: [{}]}
  for (const forecastBuiltAt of ['2026-12-22T01:52:26+09:00', '2026-12-21T16:52:26Z']) {
    assert.equal(forecastTime(date, {date, forecastBuiltAt}, product), '2026-12-22 01:52:26 JST')
  }
  const summary = {date, forecastBuiltAt: '2026-12-22T00:00:00+09:00'}
  assert.equal(forecastTime(date, summary, product), '2026-12-22 00:00:00 JST')
  for (const forecastBuiltAt of [undefined, 'invalid', '2026-12-21T16:52:26', '2026-13-21T16:52:26Z']) {
    assert.equal(forecastTime(date, {date, forecastBuiltAt, lastUpdatedAt:summary.forecastBuiltAt}, product), null)
  }
  assert.equal(forecastTime(date, {...summary, date:'2026-12-22'}, product), null)
  for (const other of [null, {...product, date:'2026-12-22'}, {...product, series:[]}, {...product, availability:'failed'}]) {
    assert.equal(forecastTime(date, summary, other), null)
  }
})

test('tracking is claimed only when applied to the actual forecast version', () => {
  for (const [version, plain, tracked] of [[j10,'d0Long','d0LongTracking'], [t,'d0Winter','d0Tracking']]) {
    assert.equal(forecastLabel({version, tracking:'applied'}), tracked)
    for (const tracking of [undefined, 'missing_completed_hours', 'disabled', 'fallback']) {
      assert.equal(forecastLabel({version, tracking}), plain)
    }
  }
  assert.equal(forecastLabel({version:b}), 'd0Refit')
  assert.equal(forecastLabel({version:'other', tracking:'applied'}), null)
  assert.equal(forecastLabel(), null)
})

test('retained report pairs do not inherit J10 or W from the served model', () => {
  assert.equal(comparisonPair(t), 'T/B')
  assert.equal(comparisonPair(b), 'B/A')
  assert.equal(comparisonPair(j10), null)
  assert.equal(comparisonPair(), null)
})
