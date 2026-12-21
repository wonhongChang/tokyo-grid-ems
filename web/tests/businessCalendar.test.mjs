import assert from 'node:assert/strict'
import test from 'node:test'
import { calendarMonths, inMonth, overrideText, tokyoDate } from '../src/businessCalendar.ts'
import { holidayLabel } from '../src/calendarCopy.ts'

const day = {
  date: '2026-12-31', weekday: 3, isPublicHoliday: false, isWeekend: false, publicHolidayName: null,
  defaultDayType: 'business', effectiveDayType: 'shutdown', isBusinessDay: true, isOverride: true,
  comparisonIsBusinessDay: false,
  overrideName: '休業の見込み', overrideReason: '年末年始', calendarSource: 'operator', application: 'evaluation_only',
}
const holiday = {
  ...day, date: '2027-01-01', weekday: 4, isPublicHoliday: true, publicHolidayName: '元日',
  defaultDayType: 'holiday', effectiveDayType: 'holiday', isBusinessDay: false, isOverride: false,
  overrideName: null, overrideReason: null, calendarSource: 'jpholiday', application: 'default',
}
const calendar = days => ({
  schemaVersion: 1, version: 'v', generatedAt: '2026-12-22T00:30:00+09:00', timezone: 'Asia/Tokyo',
  fallback: false, days,
})

test('model input and evaluation-only assumptions remain distinct across JST year changes', () => {
  const index = calendarMonths(calendar([day, holiday]))
  assert.deepEqual([...index.keys()], ['2026-12', '2027-01'])
  assert.equal(index.get('2026-12')[0].effectiveDayType, 'shutdown')
  assert.equal(index.get('2026-12')[0].isBusinessDay, true)
  assert.equal(index.get('2027-01')[0].isBusinessDay, false)
  assert.equal(tokyoDate(new Date('2026-12-31T15:00:00Z')), '2027-01-01')
  assert.equal(inMonth([holiday], day.date), holiday)
})

test('display accepts a special opening without erasing a Japanese public holiday', () => {
  const opened = { ...holiday, effectiveDayType: 'special_business', isBusinessDay: true, comparisonIsBusinessDay: true, isOverride: true,
    application: 'applied', overrideName: '特別営業', overrideReason: 'テスト', calendarSource: 'operator' }
  const index = calendarMonths(calendar([opened]))
  assert.equal(index.get('2027-01')[0].publicHolidayName, '元日')
  assert.equal(holidayLabel(opened.publicHolidayName, 'ko'), '신정')
  assert.equal(holidayLabel('天皇誕生日 振替休日', 'en'), 'Substitute holiday')
  assert.equal(holidayLabel('名称未登録', 'en'), '名称未登録')
  assert.equal(overrideText(opened, 'en').name, '特別営業')
  assert.equal(overrideText({ ...opened, overrideDisplay: { en: { name: 'Open', reason: 'Test' } } }, 'en').name, 'Open')
})

test('invalid or conflicting data cannot silently shift the calendar or imply a holiday policy', () => {
  for (const invalid of [null, calendar([]), calendar([day, day]), calendar([holiday, day]),
    calendar([{ ...day, date: '2026-02-29' }]), calendar([{ ...holiday, weekday: 5 }]),
    calendar([{ ...day, isBusinessDay: undefined }]), calendar([{ ...day, application: 'default' }]),
    calendar([{ ...day, application: 'unknown' }]), calendar([{ ...day, effectiveDayType: 'unset' }]),
    { ...calendar([day]), timezone: 'UTC' }, { ...calendar([day]), schemaVersion: 2 }]) {
    assert.equal(calendarMonths(invalid), null)
  }
})
