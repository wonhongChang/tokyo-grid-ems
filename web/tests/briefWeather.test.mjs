import assert from 'node:assert/strict'
import test from 'node:test'
import { weatherHours, weatherSummary } from '../src/components/briefWeatherData.ts'
import { weatherCopy } from '../src/components/briefWeatherCopy.ts'

const date = '2026-12-23'
const slots = Array.from({length:24}, (_,hour) => ({hour, published:35000+hour}))
const make = () => ({
  schema:1, date,
  hours:slots.map(({hour}) => ({hour, observedC:null, forecastC:null, sunMinutes:null, issuedAt:null, forecastMw:null})),
})
const read = data => weatherHours(data, date, slots, Date.parse('2026-12-24T00:00:00+09:00'))

test('missing, empty, stale and structurally invalid sidecars leave the archived report alone', () => {
  const valid = make()
  valid.hours[11].observedC = 0
  for (const raw of [null, {}, make(), {...valid,schema:2}, {...valid,date:'2026-12-22'},
    {...valid,hours:valid.hours.slice(1)}, {...valid,hours:valid.hours.toReversed()}]) {
    assert.equal(read(raw),null)
  }
  assert.equal(read(valid)[11].observedC,0)
})

test('sunshine is start-indexed, never shifted twice, and suppressed before completion in JST', () => {
  const raw = make()
  raw.hours[10].sunMinutes = 0
  raw.hours[11].sunMinutes = null
  raw.hours[12].sunMinutes = 60
  raw.hours[12].observedC = 5
  raw.hours[13].observedC = 4
  raw.hours[14].sunMinutes = 61
  raw.hours[15].sunMinutes = -2
  raw.hours[16].sunMinutes = '0'
  const inProgress = weatherHours(raw,date,slots,Date.parse('2026-12-23T03:59:59Z'))
  assert.equal(inProgress[12].observedC,5)
  assert.equal(inProgress[13].observedC,null)
  assert.equal(inProgress[12].sunMinutes,null)
  const end = weatherHours(raw,date,slots,Date.parse('2026-12-23T04:00:00Z'))
  assert.deepEqual(end.slice(10,14).map(r=>r.sunMinutes),[0,null,60,null])
  assert.equal(weatherSummary(read(raw)).sunshine,2)
})

test('a temperature forecast requires the report’s own demand point, timestamp and matching MW', () => {
  const raw = make()
  const h = 11
  Object.assign(raw.hours[h],{observedC:6.9,forecastC:6.88,forecastMw:35011,issuedAt:'2026-12-23T11:27:17+09:00'})
  const row = read(raw)[h]
  assert.equal(row.forecastC,6.88)
  assert.ok(Math.abs(row.errorC+0.02)<1e-10)
  assert.equal(row.issuedAt,raw.hours[h].issuedAt)
  assert.equal(weatherHours(raw,date,slots,Date.parse('2026-12-23T11:27:16+09:00'))[h].forecastC,null)
  assert.equal(weatherHours(raw,date,slots.with(h,null),Date.parse('2026-12-25'))[h].forecastC,null)
  for (const mod of [{forecastMw:35011.1},{issuedAt:null},{issuedAt:'2026-12-23T02:01:00'},{issuedAt:'bad'},{forecastC:Infinity}]) {
    const changed = structuredClone(raw)
    Object.assign(changed.hours[h],mod)
    const result = read(changed)[h]
    assert.deepEqual([result.forecastC,result.errorC,result.issuedAt,result.observedC],[null,null,null,6.9])
  }
})

test('daily extrema and totals require 24h independently; temperature accuracy uses only paired observations', () => {
  const raw = make()
  for (const r of raw.hours) Object.assign(r,{observedC:r.hour-3,sunMinutes:30})
  for (const r of raw.hours.slice(1,3)) Object.assign(r,{forecastC:-3,forecastMw:35000+r.hour,issuedAt:'2026-12-22T15:00:00Z'})
  assert.deepEqual(weatherSummary(read(raw)),{
    observed:24,forecast:2,sunshine:24,paired:2,low:-3,high:20,minutes:720,mae:1.5,maxAbs:2,
  })
  raw.hours[1].observedC=null
  raw.hours[5].sunMinutes=null
  assert.deepEqual(weatherSummary(read(raw)),{
    observed:23,forecast:2,sunshine:23,paired:1,low:null,high:null,minutes:null,mae:null,maxAbs:null,
  })
})

test('report-only labels stay complete in all three languages and distinguish sunshine from irradiance', () => {
  for (const copy of Object.values(weatherCopy)) {
    assert.deepEqual(Object.keys(copy).sort(),Object.keys(weatherCopy.ja).sort())
    assert.doesNotMatch(copy.sunMinutes,/日射量|일사량|irradiance/i)
  }
})
