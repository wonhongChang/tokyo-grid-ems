export type Severity = 'info' | 'warning' | 'critical'
export type Availability = 'ok' | 'failed' | 'not_yet_available' | 'missing'

export interface LatestSummary {
  date: string
  peakActualMw: number | null
  peakActualAt: string | null
  peakUsagePct: number | null
  peakSupplyMw: number | null
  peakTempC?: number
}

export interface ForecastSummary {
  forecastBuiltAt?: string
  date: string
  peakForecastMw: number | null
  peakForecastAt: string | null
  severity: Severity
  peakTempC?: number
}

export interface StatusJSON {
  hourlyNext?: { model: 'SD-H1-P50'; rows: HourlyIssue[]; health?: {
    state: 'waiting' | 'disabled' | 'missed' | 'issued'; runAt: string; targetStart: string; switch: string
  } | null }
  project: string
  schemaVersion: string
  timezone: string
  lastUpdatedAt: string
  coverageTo: string | null
  lastFinalizedDate?: string | null
  availability: Availability
  missingDays: string[]
  failedDays: string[]
  latest: LatestSummary | null
  yesterday: string | null
  today: ForecastSummary | null
  tomorrow: ForecastSummary | null
}

export interface HourlyIssue {
  id: string; issuedAt: string; targetStart: string; targetEnd: string
  confirmedAt: string | null; forecastMw: number; championMw: number
  actualMw: number | null; finalized: boolean
  selection?: {
    model: 'SD-Pulse-L/1' | 'SD-H1-P50'; identity: string; forecastMw: number
    levelMw: number | null; levelIdentity: string; fallback: boolean; reason: string
    latestAt: string | null; receivedAt: string | null; delaySeconds: number | null; sampleCount: number
  }
}

export interface HourlyComparison {
  sampleTargets: number; h1MaeMw: number; championMaeMw: number; issueIds: string[]
  servedMaeMw?: number; levelMaeMw?: number; matchedLegacyMaeMw?: number
  levelTargets?: number; fallbackTargets?: number
}

export interface ForecastPoint {
  ts: string
  forecastMw: number
  p95LowerMw: number
  p95UpperMw: number
  p99LowerMw: number
  p99UpperMw: number
}

export interface ForecastJSON {
  date: string
  timezone: string
  availability: Availability
  model?: { name: string; version: string; nWeeks: number; tracking?: string }
  d1PointPolicy?: { mode?: string; scope?: string }
  peak?: {
    forecastMw: number
    at: string
    interval: { p95Lower: number; p95Upper: number }
  }
  series: ForecastPoint[]
  message?: string
}

export interface AlertEvent {
  id: string
  type: string
  severity: Severity
  startAt: string
  endAt: string
  metric: string
  reason: string
  usagePct?: number
  thresholdPct?: number
  supplyMw?: number | null
  actualMw?: number
  expectedMw?: number
  interval?: {
    p95Lower: number
    p95Upper: number
    p99Lower: number
    p99Upper: number
  }
  residualAvgMw?: number
  thresholdMw?: number
  method?: string
  contextNote?: string
  tags: string[]
}

export interface AlertsJSON {
  date: string
  timezone: string
  availability: Availability
  summary: { critical: number; warning: number; info: number }
  events: AlertEvent[]
}

export interface ActualPoint {
  ts: string
  actualMw: number | null
  actualSource?: 'observed' | 'tepco_forecast_fallback' | null
  tepcoForecastMw: number | null
  usagePct: number | null
  supplyMw: number | null
}

export interface ActualJSON {
  date: string
  timezone: string
  availability: Availability
  series: ActualPoint[]
}

export interface ForecastAccuracyDaily {
  date: string
  modelName?: string
  modelFamily?: string
  includedInSummary?: boolean
  hours: number
  modelMaeMw: number | null
  tepcoMaeMw: number | null
  modelWapePct?: number | null
  tepcoWapePct?: number | null
  modelRmseMw?: number | null
  tepcoRmseMw?: number | null
  modelMaxErrorMw?: number | null
  tepcoMaxErrorMw?: number | null
  modelMaxErrorHour?: number | null
  tepcoMaxErrorHour?: number | null
  maeGapMw?: number | null
  wapeGapPct?: number | null
  verdict?: 'model_better' | 'tepco_better' | 'close' | 'mixed' | 'insufficient'
  modelWins: number
  tepcoWins: number
  ties: number
  modelAdvantageHours?: number
  tepcoAdvantageHours?: number
  equalHours?: number
  modelAdvantageRate?: number | null
}

export interface ForecastAccuracyHourly {
  hour: number
  samples: number
  modelMaeMw: number | null
  tepcoMaeMw: number | null
  modelWapePct?: number | null
  tepcoWapePct?: number | null
  modelRmseMw?: number | null
  tepcoRmseMw?: number | null
  modelMaxErrorMw?: number | null
  tepcoMaxErrorMw?: number | null
  modelWins: number
  tepcoWins: number
  ties: number
  modelAdvantageHours?: number
  tepcoAdvantageHours?: number
  equalHours?: number
  modelAdvantageRate?: number | null
}

export interface ForecastAccuracyJSON {
  schemaVersion: string
  timezone: string
  generatedAt: string
  windowDays: number
  modelScope?: {
    summaryModelFamily: string | null
    summaryModelNames: string[]
    excludedDates: string[]
  }
  summary: {
    dates: number
    hours: number
    modelMaeMw: number | null
    tepcoMaeMw: number | null
    modelWapePct?: number | null
    tepcoWapePct?: number | null
    modelRmseMw?: number | null
    tepcoRmseMw?: number | null
    modelMaxErrorMw?: number | null
    tepcoMaxErrorMw?: number | null
    modelMaxErrorHour?: number | null
    tepcoMaxErrorHour?: number | null
    verdict?: 'model_better' | 'tepco_better' | 'close' | 'mixed' | 'insufficient'
    modelWins: number
    tepcoWins: number
    ties: number
    modelWinRate: number | null
    modelAdvantageHours?: number
    tepcoAdvantageHours?: number
    equalHours?: number
    modelAdvantageRate?: number | null
  }
  daily: ForecastAccuracyDaily[]
  hourly: ForecastAccuracyHourly[]
}

export type DailyOperationVerdict = 'model_better' | 'tepco_better' | 'close' | 'mixed' | 'insufficient'

export interface DailyOperationInsight {
  code: string
  severity: Severity
  title: string
  evidence?: Record<string, string | number | null>
}

export interface DailyOperationTopMiss {
  hour: number
  actualMw: number
  modelForecastMw: number
  tepcoForecastMw: number
  modelErrorMw: number
  tepcoErrorMw: number
  modelAbsErrorMw: number
  tepcoAbsErrorMw: number
}

export interface DailyOperationReport {
  schemaVersion: string
  timezone: string
  generatedAt: string
  date: string
  availability: Availability | 'insufficient'
  model: { name: string; family: string }
  summary: {
    comparableHours: number
    modelMaeMw?: number | null
    tepcoMaeMw?: number | null
    modelWapePct?: number | null
    tepcoWapePct?: number | null
    modelRmseMw?: number | null
    tepcoRmseMw?: number | null
    modelMaxErrorMw?: number | null
    tepcoMaxErrorMw?: number | null
    modelMaxErrorHour?: number | null
    tepcoMaxErrorHour?: number | null
    maeGapMw?: number | null
    wapeGapPct?: number | null
    verdict?: DailyOperationVerdict
    modelWins?: number
    tepcoWins?: number
    ties?: number
    modelAdvantageHours?: number
    tepcoAdvantageHours?: number
    equalHours?: number
    modelAdvantageRate?: number | null
  }
  peak?: {
    actual: { hour: number; actualMw: number }
    model: { hour: number; forecastMw: number; errorAtActualPeakMw: number; timeErrorHours: number }
    tepco: { hour: number; forecastMw: number; errorAtActualPeakMw: number; timeErrorHours: number }
  } | null
  topMisses?: DailyOperationTopMiss[]
  insights: DailyOperationInsight[]
}

export interface DailyOperationReportIndex {
  schemaVersion: string
  timezone: string
  generatedAt: string
  availability: Availability
  latest: DailyOperationReport | null
  reports: Array<{
    date: string
    availability: Availability | 'insufficient'
    model?: { name: string; family: string }
    summary?: DailyOperationReport['summary']
    insights: DailyOperationInsight[]
  }>
}

export type AIDailyReportConfidence = 'low' | 'medium' | 'high'
export type AIDailyReportEvidenceStatus = 'confirmed' | 'partial' | 'not_observed'
export type AIDailyReportPriority = 'low' | 'medium' | 'high'
export type AIDailyReportRecommendationType =
  | 'feature_engineering'
  | 'calibration'
  | 'data_quality'
  | 'evaluation'
  | 'monitoring'

export interface AIDailyReportEvidence {
  source: string
  metric: string
  value: string | number | null
  unit?: string
  hour?: number | null
  timeBand?: string | null
  note?: string
}

export interface AIDailyReportHypothesis {
  id: string
  severity: Severity
  confidence: AIDailyReportConfidence
  evidenceStatus: AIDailyReportEvidenceStatus
  title: string
  explanation: string
  mechanism?: string
  nextCheck?: string
  sourceEventIds?: string[]
  evidence: AIDailyReportEvidence[]
  relatedHours: number[]
  relatedTimeBands: string[]
  relatedFeatures: string[]
  counterEvidence?: string[]
}

export interface AIDailyReportFeatureRecommendation {
  id: string
  priority: AIDailyReportPriority
  type: AIDailyReportRecommendationType
  target: string
  suggestion: string
  expectedEffect: string
  risk: string
  validationPlan: string
  proposedReplayCommand?: string | null
  commandStatus?: 'implemented' | 'proposed_not_implemented' | 'manual_validation' | null
  linkedHypotheses: string[]
  autoApply: false
}

export interface AIDailyReportDiagnosticContext {
  coverageContext?: {
    finalActualCoverage?: {
      comparableHours?: number | null
      observedHours?: number | null
      fallbackActualHours?: number | null
      scope?: string
    }
    intradayCalibrationCoverage?: {
      observedHours?: number | null
      missingHours?: number | null
      lastObservedHour?: number | null
      sourceConfidence?: string | null
      scope?: string
    }
  }
  controllerDiagnosis?: {
    applied?: boolean
    baseAdjustmentMw?: number | null
    carryoverAdjustmentMw?: number | null
    maxAbsAdjustmentMw?: number | null
    capHitLikely?: boolean
    direction?: 'upward' | 'downward' | 'neutral'
    lastObservedHour?: number | null
    residualTrend?: {
      latestResidualMw?: number | null
      recentMeanResidualMw?: number | null
      sameDirectionHours?: number | null
    }
    slopeContext?: {
      latestActualSlopeMw?: number | null
      latestModelSlopeMw?: number | null
      mismatchedGradient?: boolean
    }
    guardSummary?: Record<string, string | number | boolean | null | undefined>
    flags?: string[]
  }
  stageAttribution?: {
    stageOrder?: string[]
    topDriver?: string | null
    largestStageShifts?: Array<{
      hour: number
      ts?: string
      actualMw?: number | null
      actualSource?: string
      stageImpactSummary: Array<{
        stage: string
        label?: string
        value_mw: number
        delta_mw: number
        delta_from?: string | null
      }>
      netStageShiftMw?: number | null
      largestStageDelta?: {
        stage?: string
        delta_mw?: number | null
        delta_from?: string | null
      }
      publishedVsLatestRecalculatedGapMw?: number | null
    }>
  }
  bandQuality?: {
    comparableHours?: number | null
    p95CoverageHours?: number | null
    p95CoverageRate?: number | null
    p99CoverageHours?: number | null
    p99CoverageRate?: number | null
    outsideP95Hours?: number[]
    outsideP99Hours?: number[]
    medianP95HalfWidthMw?: number | null
    medianP99HalfWidthMw?: number | null
    q50LargeMissCoveredByP95Hours?: number[]
  }
  rollingPatternContext?: {
    lookbackDays?: number | null
    recentTrendVerdict?: string | null
    sameBandRepeatedMisses?: Array<{
      band: string
      label?: string
      days?: number
      meanModelBiasMw?: number | null
      meanModelMaeMw?: number | null
      dominantDirection?: string | null
      sameDirectionMissDays?: number | null
      sampleDates?: string[]
    }>
  }
  freezeImpact?: {
    thresholdMw?: number | null
    largestGaps?: Array<{
      hour: number
      publishedForecastMw?: number | null
      latestRecalculatedForecastMw?: number | null
      freezeGapMw?: number | null
    }>
    interpretation?: string
  }
}

export interface AIDailyReport {
  operationsBrief?: {
    version: string
    date: string
    language: string
    fingerprint: string
    advisoryStatus: string
    selection?: { relation: string; claim: string }[]
    actualStatus?: 'finalized' | 'provisional' | 'unknown'
    sampleHours?: number | null
    comparisonBasis?: string
    hourlyComparison?: HourlyComparison
    d0Comparison?: {
      version: string; sampleTargets: number; basis: string; refitMaeMw: number; referenceMaeMw: number
      evidence: { ts: string; issuedAt: string; comparisonSha256: string }[]
    }
    nodes: unknown[]
  }
  schemaVersion: string
  reportType: 'ai_daily_operation_report'
  timezone: string
  date: string
  generatedAt: string
  availability: Availability | 'insufficient'
  language: 'en' | 'ko' | 'ja'
  contentLanguage?: 'en' | 'ko' | 'ja'
  generator: {
    provider: 'python' | 'openai' | 'fallback'
    advisory?: { provider: string; model: string; status: string; attempted: boolean | null }
    model: string | null
    localizationModel?: string | null
    localizationStatus?: 'ok' | 'fallback_en' | 'not_requested'
    localizationFallback?: 'en' | null
    promptVersion: string
    schemaVersion: string
  }
  inputRefs: {
    operationReport: string
    internalDiagnostics?: string | null
    operationalCalibration?: string | null
    operationalCalibrationHistory?: string | null
    alerts?: string | null
    forecast?: string | null
    actual?: string | null
    metrics?: string | null
  }
  inputSnapshot?: {
    schemaVersion: string
    createdAt: string
    fingerprint: string
    sources: Record<string, {
      path: string | null
      exists: boolean
      date: string | null
      generatedAt: string | null
      fingerprint: string | null
    }>
  }
  dataQuality: {
    comparableHours: number
    observedHours: number
    fallbackActualHours: number
    calibrationSnapshotCount?: number
    limitations: string[]
  }
  executiveSummary: {
    severity: Severity
    headline: string
    summary: string
    modelVerdict: DailyOperationVerdict
    confidence: AIDailyReportConfidence
  }
  performance: DailyOperationReport['summary']
  diagnosticContext?: AIDailyReportDiagnosticContext
  rootCauseHypotheses: AIDailyReportHypothesis[]
  featureRecommendations: AIDailyReportFeatureRecommendation[]
  operatorNotes: string[]
  limitations: string[]
}

export interface AIDailyReportIndex {
  schemaVersion: string
  timezone: string
  generatedAt: string
  availability: Availability
  latest: {
    date: string
    availability: Availability | 'insufficient'
    severity?: Severity
    headline?: string
    modelVerdict?: DailyOperationVerdict
  } | null
  reports: Array<{
    date: string
    availability: Availability | 'insufficient'
    severity?: Severity
    headline?: string
    modelVerdict?: DailyOperationVerdict
    modelMaeMw?: number | null
    tepcoMaeMw?: number | null
  }>
}

export interface BacktestMetrics {
  rmse: number | null
  mae: number | null
  mape: number | null
  n: number
}

export interface ModelBacktestJSON {
  schemaVersion: string
  timezone: string
  generatedAt: string
  methodology: {
    type: string
    target: string
    testStart: string
    minTrainDays: number
  }
  trainPeriod: {
    start: string
    end: string
    rows: number
  }
  testPeriod: {
    start: string
    end: string
    days: number
  }
  baseline: BacktestMetrics
  lightgbm: BacktestMetrics | null
  improvementPct: {
    rmse: number | null
    mae: number | null
  }
}
