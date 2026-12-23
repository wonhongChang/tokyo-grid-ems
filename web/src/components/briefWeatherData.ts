import type { Slot } from '../briefEvidence'

const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value)
const temperature = (value: unknown) => finite(value) && value >= -100 && value <= 100 ? value : null

export type WeatherHour = {
  hour: number
  observedC: number | null
  forecastC: number | null
  errorC: number | null
  sunMinutes: number | null
  issuedAt: string | null
}

// The sidecar uses JST *start* hours, including sunshine already shifted from
// the previous-hour total. Never join forecast inputs by date and hour alone.
export function weatherHours(raw: unknown, date: string, slots: (Slot | null)[], now = Date.now()): WeatherHour[] | null {
  const start = Date.parse(date + 'T00:00:00+09:00')
  if (!Number.isFinite(start) || !raw || typeof raw !== 'object') return null
  const { schema, date: reportDate, hours } = raw as Record<string, unknown>
  if (schema !== 1 || reportDate !== date || !Array.isArray(hours) || hours.length !== 24) return null
  const rows: WeatherHour[] = []
  for (const [hour, row] of hours.entries()) {
    if (row?.hour !== hour) return null
    const t = start + hour * 3600000
    const observedC = t <= now ? temperature(row.observedC) : null
    const sunMinutes = t + 3600000 <= now && finite(row.sunMinutes) && row.sunMinutes >= 0 && row.sunMinutes <= 60
      ? row.sunMinutes : null
    const issued = typeof row.issuedAt === 'string' && /T\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(row.issuedAt)
      ? Date.parse(row.issuedAt) : NaN
    const slot = slots[hour]
    const forecastC = issued <= now && slot?.hour === hour && slot.published === row.forecastMw
      ? temperature(row.forecastC) : null
    const errorC = forecastC !== null && observedC !== null ? forecastC - observedC : null
    rows.push({hour, observedC, forecastC, errorC, sunMinutes, issuedAt: forecastC === null ? null : row.issuedAt})
  }
  return rows.some(r => r.observedC !== null || r.forecastC !== null || r.sunMinutes !== null) ? rows : null
}

export function weatherSummary(rows: WeatherHour[]) {
  const observations = rows.map(r => r.observedC).filter(finite)
  const sunshine = rows.map(r => r.sunMinutes).filter(finite)
  const errors = rows.map(r => r.errorC).filter(finite).map(Math.abs)
  const sum = (values: number[]) => values.reduce((a, b) => a + b, 0)
  return {
    observed: observations.length,
    forecast: rows.filter(r => r.forecastC !== null).length,
    sunshine: sunshine.length,
    paired: errors.length,
    // Incomplete observations do not establish daily extrema or totals.
    low: observations.length === 24 ? Math.min(...observations) : null,
    high: observations.length === 24 ? Math.max(...observations) : null,
    minutes: sunshine.length === 24 ? sum(sunshine) : null,
    mae: errors.length > 1 ? sum(errors) / errors.length : null,
    maxAbs: errors.length > 1 ? Math.max(...errors) : null,
  }
}
