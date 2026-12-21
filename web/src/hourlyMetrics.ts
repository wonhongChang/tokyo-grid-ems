import type { HourlyComparison, HourlyIssue } from './types'

// Top-level forecastMw is always the original H1, including on a Pulse issue.
export function hourlyView(data: HourlyIssue[], date: string, now: number) {
  const rows = data.filter(r => r.targetStart.slice(0, 10) === date)
    .sort((a, b) => Date.parse(b.issuedAt) - Date.parse(a.issuedAt))
    .map(r => {
      const seen = Date.parse(r.confirmedAt ?? '')
      const target = Date.parse(r.targetStart)
      const confirmed = Date.parse(r.issuedAt) <= seen && seen < target && seen <= now
      return {
        ...r, confirmed, target,
        model: r.selection?.model ?? 'SD-H1-P50',
        servedMw: r.selection?.forecastMw ?? r.forecastMw,
      }
    })
  const active = rows.find(r => r.confirmed && now < r.target)
  const matched = new Map<string, typeof rows[number]>()
  for (const r of rows) {
    if (r.confirmed && Number.isFinite(r.actualMw) && Date.parse(r.targetEnd) <= now && !matched.has(r.targetStart)) {
      matched.set(r.targetStart, r)
    }
  }
  const scored = [...matched.values()]
  if (!scored.length) return { rows, active }
  const pulse = scored.filter(r => r.model === 'SD-Pulse-L/1')
  const mae = (field: 'forecastMw' | 'servedMw' | 'championMw', sample = scored) =>
    sample.reduce((sum, r) => sum + Math.abs(r[field] - r.actualMw!), 0) / sample.length
  const score: HourlyComparison = {
    sampleTargets: scored.length, issueIds: [...scored].sort((a,b) => a.target - b.target).map(r => r.id),
    championMaeMw: mae('championMw'), h1MaeMw: mae('forecastMw'),
    servedMaeMw: scored.some(r => r.selection) ? mae('servedMw') : undefined,
    levelTargets: pulse.length, levelMaeMw: pulse.length ? mae('servedMw', pulse) : undefined,
    matchedLegacyMaeMw: pulse.length ? mae('forecastMw', pulse) : undefined,
    fallbackTargets: scored.filter(r => r.selection?.fallback).length,
  }
  return { rows, active, score, finalized: scored.every(r => r.finalized) }
}
