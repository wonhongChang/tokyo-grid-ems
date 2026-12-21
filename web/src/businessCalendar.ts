import type { Locale } from './i18n'

const types = ['business', 'weekend', 'holiday', 'shutdown', 'partial_business', 'special_business'] as const
export type DayType = typeof types[number]
export interface CalendarDay {
  date: string
  weekday: number // Monday = 0, as emitted by Python
  isPublicHoliday: boolean
  publicHolidayName: string | null
  isWeekend: boolean
  defaultDayType: DayType
  effectiveDayType: DayType
  isBusinessDay: boolean
  comparisonIsBusinessDay: boolean
  isOverride: boolean
  overrideName: string | null
  overrideReason: string | null
  overrideDisplay?: Partial<Record<Locale, { name: string; reason: string }>>
  calendarSource: string
  application: 'default' | 'evaluation_only' | 'applied'
}

export interface CalendarJSON {
  schemaVersion: 1
  version: string
  generatedAt: string
  timezone: 'Asia/Tokyo'
  fallback: boolean
  days: CalendarDay[]
}

export function tokyoDate(now = new Date()) {
  return now.toLocaleDateString('sv-SE', { timeZone: 'Asia/Tokyo' })
}

// No holiday calculations in the browser. Reject a broken date axis instead of shifting days.
export function calendarMonths(data: CalendarJSON | null) {
  if (data?.schemaVersion !== 1 || data.timezone !== 'Asia/Tokyo' ||
      typeof data.version !== 'string' || !data.version || !Number.isFinite(Date.parse(data.generatedAt)) ||
      !Array.isArray(data.days) || !data.days.length) return null
  const months = new Map<string, CalendarDay[]>()
  let previous = NaN
  for (const d of data.days) {
    const time = Date.parse(d?.date + 'T00:00:00Z')
    if (!Number.isFinite(time) || new Date(time).toISOString().slice(0, 10) !== d.date ||
        d.weekday !== (new Date(time).getUTCDay() + 6) % 7 ||
        (Number.isFinite(previous) && time - previous !== 86400000) ||
        !types.includes(d.defaultDayType) || !types.includes(d.effectiveDayType) ||
        ![d.isBusinessDay, d.comparisonIsBusinessDay, d.isOverride, d.isPublicHoliday, d.isWeekend].every(v => typeof v === 'boolean') ||
        !['default', 'evaluation_only', 'applied'].includes(d.application) ||
        d.isOverride !== (d.application !== 'default') ||
        typeof d.calendarSource !== 'string' ||
        (d.isPublicHoliday && typeof d.publicHolidayName !== 'string') ||
        (d.isOverride && (typeof d.overrideName !== 'string' || typeof d.overrideReason !== 'string'))) return null
    previous = time
    const key = d.date.slice(0, 7)
    if (!months.has(key)) months.set(key, [])
    months.get(key)!.push(d)
  }
  return months
}

export function inMonth(days: CalendarDay[], date: string) {
  const dd = date.slice(-2)
  return days.find(d => d.date.slice(-2) >= dd) ?? days[days.length - 1]
}

export function overrideText(day: CalendarDay, locale: Locale) {
  const display = day.overrideDisplay?.[locale]
  return typeof display?.name === 'string' && typeof display.reason === 'string'
    ? display : { name: day.overrideName, reason: day.overrideReason }
}
