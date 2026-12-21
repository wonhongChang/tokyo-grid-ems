import test from 'node:test'
import assert from 'node:assert/strict'
import { comparisonPair, forecastLabel } from '../src/d0Display.ts'

const j10 = 'v14-r2-d0-j10-20261122'
const t = 'v14-r2-d0-heat-20261122'
const b = 'v14-r2-d0-20261122'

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
