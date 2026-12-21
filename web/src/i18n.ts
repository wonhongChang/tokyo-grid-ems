import { createContext, useContext } from 'react'

export type Locale = 'ko' | 'en' | 'ja'

interface Translations {
  hourly: { title: string; empty: string; issued: string; confirmed: string; unverified: string; history: string;
    served: string; baseline: string; pulseOnly: string; fallbackCount: string; pulse: string;
    fallback: Record<'missing' | 'stale' | 'ineligible' | 'error', string>;
    states: Record<"waiting" | "disabled" | "missed" | "issued", string>;
    actual: string; provisional: string; final: string; error: string; comparison: string; noActive: string }
  appSubtitle: string
  statusUpdated: string
  statusCoverage: string
  statusFinalized: string
  provisionalDay: string
  statusMissingDays: (n: number) => string
  statusFailedDays: (n: number) => string
  availOk: string
  availFailed: string
  availPending: string
  tabYesterday: string
  tabToday: string
  tabTomorrow: string
  tabValidation: string
  tabOpsReport: string
  tabCalendar: string
  peakActual: string
  peakForecast: string
  peakTepcoForecast: string
  peakUsage: string
  supply: string
  peakTemp: string
  alertEvents: string
  noEvents: string
  forecast: string
  modelForecast: string
  actual: string
  forecastRange: string
  tepcoForecast: string
  showTepcoForecast: string
  hideTepcoForecast: string
  loading: string
  noData: string
  insufficientData: string
  latestDataSubtitle: string
  forecastSubtitle: string
  championForecast: string; d1Raw: string; sameDayObserved: string; forecastBuilt: string; modelDetails: string
  d0Refit: string
  d0Winter: string
  d0Tracking: string
  d0Long: string
  d0LongTracking: string
  severityCritical: string
  severityWarning: string
  severityInfo: string
  criticalBadge: string
  warningBadge: string
  infoBadge: string
  okBadge: string
  eventReserveRisk: string
  eventSpike: string
  eventDrop: string
  eventDrift: string
  metricLabel: string
  metricUsagePct: string
  metricActualMw: string
  metricResidualMw: string
  noForecastData: string
  noHistoricalData: string
  failedLoad: string
  refreshUnverified: string
  through: string
  tomorrowNotReady: string
}

const KO: Translations = {
  hourly: { title: '다음 한 시간 예측', empty: '이 날짜의 H1 발행 기록 및 실행 상태를 확인할 수 없습니다.', issued: '발행',
    served: '실제 발행', baseline: '기존 모델', pulseOnly: '5분 수요 반영 시간만', fallbackCount: '기존 모델로 대체', pulse: '5분 수요 반영',
    fallback: { missing: '5분 수요 미수신으로 기존 모델 사용', stale: '5분 수요 지연으로 기존 모델 사용',
      ineligible: '입력 조건을 충족하지 않아 기존 모델 사용', error: '예측 계산 문제로 기존 모델 사용' },
    states: { waiting: '최근 실행: 발행 조건 대기', disabled: '최근 실행: H1 비활성', missed: '최근 실행: 시작 전 발행 미확인 · 채점 제외', issued: '시작 전 발행 확인 · 대상 시간 시작됨' },
    confirmed: '공개 데이터 확인', unverified: '시작 전 공개 미확인 · 채점 제외', history: '발행 이력', actual: '실측',
    provisional: '잠정', final: '확정', error: '절대오차', comparison: '대상별 마지막 적격 발행 MAE', noActive: '현재 적용할 사전 예측이 없습니다.' },
  appSubtitle: 'TEPCO 전력망 모니터',
  statusUpdated: '공개 데이터 갱신',
  statusCoverage: '최근 일간 데이터',
  statusFinalized: '실측 확정 기준일',
  provisionalDay: '잠정 실측입니다. 확정 시 값이 달라질 수 있습니다.',
  statusMissingDays: (n) => `${n}일 누락`,
  statusFailedDays: (n) => `${n}일 실패`,
  availOk: '데이터 준비됨',
  availFailed: '● 실패',
  availPending: '● 대기',
  tabYesterday: '어제',
  tabToday: '오늘',
  tabTomorrow: '내일',
  tabValidation: '검증',
  tabOpsReport: '운영 리포트',
  tabCalendar: '캘린더',
  peakActual: '최대 실적',
  peakForecast: '최대 예측',
  peakTepcoForecast: 'TEPCO 최대 예측',
  peakUsage: '최대 사용률',
  supply: '공급력',
  peakTemp: '피크 기온',
  alertEvents: '이상 감지 이벤트',
  noEvents: '이벤트 없음',
  forecast: '예측',
  modelForecast: '자체 모델',
  actual: '실적',
  forecastRange: '자체 모델 95% 구간',
  tepcoForecast: 'TEPCO 예측',
  showTepcoForecast: 'TEPCO 예측선 표시',
  hideTepcoForecast: 'TEPCO 예측선 숨기기',
  loading: '로딩 중…',
  noData: '데이터 없음',
  insufficientData: '예측에 충분한 과거 데이터가 없습니다',
  latestDataSubtitle: '실적 포함 최신 데이터',
  forecastSubtitle: '시간대별 전력 수요 예측',
  sameDayObserved: '전력 수요 실측치(잠정)와 예측치',
  forecastBuilt: '예측 생성 시각:',
  modelDetails: '자체 예측 모델 설명',
  championForecast: 'LightGBM으로 하루 24시간의 전력 수요를 예측합니다.',
  d1Raw: '이번 갱신에서는 LightGBM이 예측한 중앙값을 보정 없이 사용했습니다.',
  d0Refit: '2026년 11월 22일까지의 데이터로 학습한 LightGBM을 사용합니다.',
  d0Winter: '겨울철 기온 변화를 반영하는 LightGBM 모델입니다.',
  d0Tracking: '겨울철 기온 변화를 반영하는 모델(T)을 사용합니다. 앞으로 몇 시간의 예측에는 최근 수요 실측치도 반영했습니다.',
  d0Long: '겨울철 전력 수요를 예측하기 위해 10년간의 데이터로 학습한 모델(J10)입니다.',
  d0LongTracking: '10년간의 데이터로 학습한 겨울철 수요 예측 모델(J10)입니다. 앞으로 몇 시간의 예측에는 최근 수요 실측치도 반영했습니다.',
  severityCritical: '위험',
  severityWarning: '경고',
  severityInfo: '정보',
  criticalBadge: '● 위험',
  warningBadge: '▲ 경고',
  infoBadge: '● 정보',
  okBadge: '● 정상',
  eventReserveRisk: '예비율 위험',
  eventSpike: '급등',
  eventDrop: '급락',
  eventDrift: '편차 지속',
  metricLabel: '지표',
  metricUsagePct: '사용률',
  metricActualMw: '실적 전력',
  metricResidualMw: '예측 편차',
  noForecastData: '예측 데이터 없음',
  noHistoricalData: '아직 과거 데이터가 없습니다',
  failedLoad: '상태 로딩 실패',
  refreshUnverified: '일부 자료를 갱신하지 못했습니다. 표시 중인 값이 최신인지 확인되지 않았습니다.',
  through: '~',
  tomorrowNotReady: '오늘 실적 데이터 확인 후 표시됩니다',
}

const EN: Translations = {
  hourly: { title: 'Next-hour forecast', empty: 'No verified H1 issue or run status for this date.', issued: 'Issued',
    served: 'As issued', baseline: 'Reference', pulseOnly: 'Hours using 5-minute data', fallbackCount: 'Fallback to original model', pulse: 'Uses 5-minute demand',
    fallback: { missing: 'Original model used: no 5-minute data', stale: 'Original model used: delayed 5-minute data',
      ineligible: 'Original model used: input requirements not met', error: 'Original model used: forecast calculation failed' },
    states: { waiting: 'Last run: waiting for eligible inputs or issue window', disabled: 'Last run: H1 disabled', missed: 'Last run: pre-start issue unconfirmed; not scored', issued: 'Pre-start issue confirmed; target already started' },
    confirmed: 'Public data confirmed', unverified: 'Pre-start publication unverified · not scored', history: 'Issue history', actual: 'Actual',
    provisional: 'provisional', final: 'final', error: 'Absolute error', comparison: 'MAE at last eligible issue per target', noActive: 'No active pre-start estimate.' },
  appSubtitle: 'TEPCO Power Grid Monitor',
  statusUpdated: 'Public data updated',
  statusCoverage: 'Latest daily data',
  statusFinalized: 'Latest day with final readings',
  provisionalDay: 'These readings are provisional and may change.',
  statusMissingDays: (n) => `${n} missing day${n > 1 ? 's' : ''}`,
  statusFailedDays: (n) => `${n} failed day${n > 1 ? 's' : ''}`,
  availOk: 'Data available',
  availFailed: '● Failed',
  availPending: '● Pending',
  tabYesterday: 'Yesterday',
  tabToday: 'Today',
  tabTomorrow: 'Tomorrow',
  tabValidation: 'Validation',
  tabOpsReport: 'Ops Report',
  tabCalendar: 'Calendar',
  peakActual: 'Peak Actual',
  peakForecast: 'Peak Forecast',
  peakTepcoForecast: 'TEPCO Peak Forecast',
  peakUsage: 'Peak Usage',
  supply: 'Supply',
  peakTemp: 'Peak Temp',
  alertEvents: 'Alert Events',
  noEvents: 'No events',
  forecast: 'Forecast',
  modelForecast: 'Our model',
  actual: 'Actual',
  forecastRange: 'Our model’s 95% interval',
  tepcoForecast: 'TEPCO forecast',
  showTepcoForecast: 'Show TEPCO forecast',
  hideTepcoForecast: 'Hide TEPCO forecast',
  loading: 'Loading…',
  noData: 'No data available',
  insufficientData: 'Insufficient historical data for forecast',
  latestDataSubtitle: 'Latest data with actual measurements',
  forecastSubtitle: 'Hourly electricity demand forecast',
  sameDayObserved: 'Actual demand (provisional) and forecast',
  forecastBuilt: 'Forecast generated:',
  modelDetails: 'About our forecast model',
  championForecast: 'LightGBM forecasts electricity demand for each hour of the day.',
  d1Raw: 'This update uses the median LightGBM forecast without further adjustment.',
  d0Refit: 'This LightGBM model was trained on data through November 22, 2026.',
  d0Winter: 'This LightGBM model accounts for changes in winter temperatures.',
  d0Tracking: 'The winter model (T) accounts for temperature changes. The forecast for the next few hours also reflects recent demand readings.',
  d0Long: 'Our winter demand model (J10) was trained on 10 years of data.',
  d0LongTracking: 'Our winter demand model (J10) was trained on 10 years of data. The forecast for the next few hours also reflects recent demand readings.',
  severityCritical: 'Danger',
  severityWarning: 'Warning',
  severityInfo: 'Info',
  criticalBadge: '● Danger',
  warningBadge: '▲ Warning',
  infoBadge: '● Info',
  okBadge: '● OK',
  eventReserveRisk: 'Reserve Risk',
  eventSpike: 'Spike',
  eventDrop: 'Drop',
  eventDrift: 'Drift',
  metricLabel: 'metric',
  metricUsagePct: 'Usage rate',
  metricActualMw: 'Actual load',
  metricResidualMw: 'Forecast residual',
  noForecastData: 'No forecast data',
  noHistoricalData: 'No historical data available yet',
  failedLoad: 'Failed to load status',
  refreshUnverified: 'Some data could not be refreshed. Values shown may be from the previous update.',
  through: 'through',
  tomorrowNotReady: "Available after today's actuals are confirmed",
}

const JA: Translations = {
  hourly: { title: '次の1時間の需要予測', empty: 'この日のH1発行記録・実行状態は確認できません。', issued: '発行',
    served: '公表値', baseline: '従来モデル', pulseOnly: '5分値の採用時のみ', fallbackCount: '従来モデルへの切り替え', pulse: '5分ごとの需要実績を反映',
    fallback: { missing: '5分値を取得できなかったため、従来モデルを使用', stale: '5分値の取得が遅れたため、従来モデルを使用',
      ineligible: '入力条件を満たさないため、従来モデルを使用', error: '予測の計算に失敗したため、従来モデルを使用' },
    states: { waiting: '直近の実行：発行条件待ち', disabled: '直近の実行：H1無効', missed: '直近の実行：開始前の発行未確認・採点対象外', issued: '開始前の発行を確認済み・対象時間は開始済み' },
    confirmed: '公開データ確認', unverified: '開始前の公開未確認・集計対象外', history: '発行履歴', actual: '実績',
    provisional: '速報', final: '確定', error: '絶対誤差', comparison: '対象時間ごとの最終有効予測のMAE', noActive: '現在有効な事前予測はありません。' },
  appSubtitle: 'TEPCO電力網モニター',
  statusUpdated: '公開データ更新',
  statusCoverage: '最新の日別データ',
  statusFinalized: '実績確定済みの最新日',
  provisionalDay: '実績は速報値です。確定時に変更される場合があります。',
  statusMissingDays: (n) => `${n}日分欠損`,
  statusFailedDays: (n) => `${n}日分失敗`,
  availOk: 'データ取得済み',
  availFailed: '● 失敗',
  availPending: '● 待機',
  tabYesterday: '昨日',
  tabToday: '今日',
  tabTomorrow: '明日',
  tabValidation: '検証',
  tabOpsReport: '運用レポート',
  tabCalendar: 'カレンダー',
  peakActual: 'ピーク実績',
  peakForecast: 'ピーク予測',
  peakTepcoForecast: 'TEPCOピーク予測',
  peakUsage: '最大使用率',
  supply: '供給力',
  peakTemp: 'ピーク気温',
  alertEvents: '異常検知イベント',
  noEvents: 'イベントなし',
  forecast: '予測',
  modelForecast: '当モデル',
  actual: '実績',
  forecastRange: '当モデルの95%予測区間',
  tepcoForecast: 'TEPCO予測',
  showTepcoForecast: 'TEPCOの予測線を表示',
  hideTepcoForecast: 'TEPCOの予測線を非表示',
  loading: '読み込み中…',
  noData: 'データなし',
  insufficientData: '予測に必要な過去データが不足しています',
  latestDataSubtitle: '実績含む最新データ',
  forecastSubtitle: '時間帯別の電力需要予測',
  sameDayObserved: '電力需要の実績（速報値）と予測',
  forecastBuilt: '予測作成時刻：',
  modelDetails: '独自の需要予測モデルについて',
  championForecast: 'LightGBMを用いて、1時間ごとの電力需要を予測しています。',
  d1Raw: '今回の更新では、LightGBMの予測値（中央値）を補正せずに使用しています。',
  d0Refit: '2026年11月22日までのデータで学習したLightGBMを使用しています。',
  d0Winter: '冬の気温変化を考慮したLightGBMによる需要予測です。',
  d0Tracking: '冬の気温変化を考慮したモデル（T）を使用しています。数時間先までの予測には、直近の需要実績も反映しています。',
  d0Long: '過去10年分のデータで学習した冬季向けの需要予測モデル（J10）を使用しています。',
  d0LongTracking: '過去10年分のデータで学習した冬季向けの需要予測モデル（J10）を使用しています。数時間先までの予測には、直近の需要実績も反映しています。',
  severityCritical: '危険',
  severityWarning: '警告',
  severityInfo: '情報',
  criticalBadge: '● 危険',
  warningBadge: '▲ 警告',
  infoBadge: '● 情報',
  okBadge: '● 正常',
  eventReserveRisk: '予備率リスク',
  eventSpike: '急騰',
  eventDrop: '急落',
  eventDrift: 'ドリフト',
  metricLabel: '指標',
  metricUsagePct: '使用率',
  metricActualMw: '実績電力',
  metricResidualMw: '予測残差',
  noForecastData: '予測データなし',
  noHistoricalData: 'まだ過去データがありません',
  failedLoad: 'ステータス取得失敗',
  refreshUnverified: '一部の資料を更新できませんでした。表示値は前回の更新時点の可能性があります。',
  through: '〜',
  tomorrowNotReady: '本日の実績確認後に表示されます',
}

export const TRANSLATIONS: Record<Locale, Translations> = { ko: KO, en: EN, ja: JA }

export const LOCALE_LABELS: Record<Locale, string> = {
  ja: '日本語',
  en: 'English',
  ko: '한국어',
}

const DATE_LOCALES: Record<Locale, string> = {
  ko: 'ko-KR',
  en: 'en-US',
  ja: 'ja-JP',
}

export function fmtDate(isoDate: string, locale: Locale): string {
  return new Date(isoDate + 'T00:00:00+09:00').toLocaleDateString(DATE_LOCALES[locale], {
    year: 'numeric', month: 'long', day: 'numeric', weekday: 'short',
    timeZone: 'Asia/Tokyo',
  })
}

export const I18nContext = createContext<Locale>('ko')

export function useT() {
  const locale = useContext(I18nContext)
  return {
    t: TRANSLATIONS[locale],
    locale,
    fmtDate: (iso: string) => fmtDate(iso, locale),
  }
}
