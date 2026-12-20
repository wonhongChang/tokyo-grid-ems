import assert from 'node:assert/strict'
import test from 'node:test'
import { dec20Replay } from '../src/dec20Replay.ts'

const slot = (hour, day = '2026-12-20') =>
  day + 'T' + String(hour).padStart(2, '0') + ':00:00+09:00'

test('C is restricted to the replayed JST date and covered hourly slots', () => {
  for (const d of ['2026-12-19', '2026-12-21', '2027-12-20']) {
    for (let h = 0; h < 24; h++) assert.equal(dec20Replay(slot(h, d)), null)
  }
  for (const h of [0, 1, 2, 3, 23, 24]) assert.equal(dec20Replay(slot(h)), null)
  assert.equal(dec20Replay('2026-12-20T20:00:00Z'), null)
  assert.equal(dec20Replay('2026-12-20T20:30:00+09:00'), null)
})

test('only the two targets after the failed fetch use restored inputs', () => {
  for (let h = 4; h <= 22; h++) {
    const point = dec20Replay(slot(h))
    assert.ok(Number.isFinite(point.mw))
    assert.equal(point.restored, h === 20 || h === 21)
  }
  assert.deepEqual([9, 19, 20, 21, 22].map(h => dec20Replay(slot(h)).mw),
    [33539.7, 40579, 40713.7, 39084.1, 36930.6])
})
