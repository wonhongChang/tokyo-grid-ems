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

// The daily retained comparison is not necessarily the live forecast.
export function comparisonPair(version?: string) {
  return version === winter ? 'T/B' : version === refit ? 'B/A' : null
}
