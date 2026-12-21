import type { ForecastJSON, ForecastSummary } from './types'

// A release may switch or roll back within one day. Read each artifact's
// recorded identity, never infer the served policy from the dashboard date.
const refit = 'v14-r2-d0-20261122'
const winter = 'v14-r2-d0-heat-20261122'
const longWindow = 'v14-r2-d0-j10-20261122'

export function forecastLabel(model?: {version: string; tracking?: string}) {
  switch (model?.version) {
    case refit: return 'd0Refit'
    case winter: return model.tracking === 'applied' ? 'd0Tracking' : 'd0Winter'
    case longWindow: return model.tracking === 'applied' ? 'd0LongTracking' : 'd0Long'
    default: return null
  }
}

export function modelDescription(product: ForecastJSON) {
  if (product.d1PointPolicy?.mode === 'raw' && product.d1PointPolicy.scope === 'updates') return 'd1Raw'
  return forecastLabel(product.model) ?? (product.model?.name?.startsWith('lgbm') ? 'championForecast' : null)
}

// Pages matches the snapshot to this forecast. Neither a site update nor
// a next-hour prediction tells us when the daily curve was generated.
export function forecastTime(date: string, summary: ForecastSummary | null, product: ForecastJSON | null) {
  const stamp = summary?.forecastBuiltAt
  if (!stamp || summary?.date !== date || product?.date !== date ||
      product.availability !== 'ok' || !product.series.length) return null
  if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(stamp)) return null
  const instant = new Date(stamp)
  if (!Number.isFinite(instant.getTime())) return null
  return instant.toLocaleString('sv-SE', {
    timeZone: 'Asia/Tokyo', dateStyle: 'short', timeStyle: 'medium', hourCycle: 'h23',
  }) + ' JST'
}

// The daily retained comparison is not necessarily the live forecast.
export function comparisonPair(version?: string) {
  return version === winter ? 'T/B' : version === refit ? 'B/A' : null
}
