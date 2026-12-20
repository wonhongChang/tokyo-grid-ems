// View-only replay of frozen hourly model C, using the last pre-start run per
// target (2026-12-20 JST, data c0d413b6). Never an issued forecast or a score.
// The 19:22 run lacked 17:00/18:00 demand; only its two targets use those
// observations from a later snapshot (53e7c282), not their target actuals.
const hourlyMw = [
  25424.9, 26042.9, 27367.3, 29312.4, 30990.0, 33539.7, // 04-09
  35590.1, 35720.8, 35237.3, 35548.8, 36930.5, 37818.3, // 10-15
  39380.1, 40901.2, 41118.1, 40579.0, 40713.7, 39084.1, 36930.6, // 16-22
] as const

export function dec20Replay(ts: string) {
  const match = /^2026-12-20T(\d{2}):00:00\+09:00$/.exec(ts)
  if (!match) return null
  const hour = Number(match[1])
  const mw = hourlyMw[hour - 4]
  if (mw == null) return null
  return { mw, restored: hour === 20 || hour === 21 }
}
