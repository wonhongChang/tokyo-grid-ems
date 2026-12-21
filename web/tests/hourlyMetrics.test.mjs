import assert from 'node:assert/strict'
import test from 'node:test'
import { hourlyView } from '../src/hourlyMetrics.ts'

const date = '2026-12-20'
const time = (hour, minute = '00') => date + 'T' + String(hour).padStart(2, '0') + ':' + minute + ':00+09:00'
const at = (hour, minute) => Date.parse(time(hour, minute))
function issue(hour, extra = {}) {
  return { id: String(hour), issuedAt: time(hour - 1, '20'), confirmedAt: time(hour - 1, '25'),
    targetStart: time(hour), targetEnd: time(hour + 1), forecastMw: 32000, championMw: 33000,
    actualMw: 35000, finalized: true, ...extra }
}
const pulse = { model: 'SD-Pulse-L/1', forecastMw: 34900, fallback: false, reason: 'selected' }
const fallback = { model: 'SD-H1-P50', forecastMw: 32000, fallback: true, reason: 'stale' }

test('only the confirmed pre-start forecast is active and the reference H1 remains intact', () => {
  const rows = [issue(9, { selection: pulse })]
  assert.equal(hourlyView(rows, date, at(8, '24')).active, undefined)
  const { active, score } = hourlyView(rows, date, at(8, '25'))
  assert.equal(active.model, pulse.model)
  assert.equal(active.servedMw, 34900)
  assert.equal(active.forecastMw, 32000)
  assert.equal(score, undefined)
  assert.equal(hourlyView(rows, date, at(9)).active, undefined)
  assert.equal(hourlyView(rows, date, at(9, '59')).score, undefined)
})

test('mixed day: actual service includes fallback and legacy; Pulse alone has its own sample', () => {
  const rows = [issue(7, { forecastMw: 34100 }), issue(8, { selection: fallback }), issue(9, { selection: pulse, finalized: false })]
  const { score, finalized } = hourlyView(rows, date, at(10))
  assert.equal(finalized, false)
  assert.deepEqual(score.issueIds, ['7', '8', '9'])
  assert.equal(score.sampleTargets, 3)
  assert.equal(score.servedMaeMw, 4000 / 3)
  assert.equal(score.h1MaeMw, 2300)
  assert.equal(score.championMaeMw, 2000)
  assert.equal(score.levelTargets, 1)
  assert.equal(score.levelMaeMw, 100)
  assert.equal(score.matchedLegacyMaeMw, 3000)
  assert.equal(score.fallbackTargets, 1)
})

test('unconfirmed, late, wrong-day, missing and superseded targets do not enter the paired scores', () => {
  const rows = [issue(7, { confirmedAt: null }), issue(8, { confirmedAt: time(8) }),
    issue(9, { selection: pulse }), issue(9, { id: '9b', issuedAt: time(8, '22'), selection: fallback }),
    issue(10, { actualMw: null }), issue(11, { confirmedAt: time(10, '05') }),
    issue(12, { targetStart: '2026-12-19T12:00:00+09:00' })]
  const { score } = hourlyView(rows, date, at(13))
  assert.deepEqual(score.issueIds, ['9b'])
  assert.equal(score.servedMaeMw, score.h1MaeMw)
  assert.equal(score.fallbackTargets, 1)
  assert.equal(score.levelTargets, 0)
  assert.equal(score.levelMaeMw, undefined)
})

test('legacy H1 history and rollback do not imply a Pulse run or fallback', () => {
  const rows = [issue(9)]
  const { active } = hourlyView(rows, date, at(8, '30'))
  assert.equal(active.model, 'SD-H1-P50')
  assert.equal(active.servedMw, 32000)
  const { score, finalized } = hourlyView(rows, date, at(10))
  assert.equal(finalized, true)
  assert.equal(score.servedMaeMw, undefined)
  assert.equal(score.h1MaeMw, 3000)
  assert.equal(score.fallbackTargets, 0)
})
