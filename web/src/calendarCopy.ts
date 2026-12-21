import type { Locale } from './i18n'

export const calendarCopy = {
  ja: {
    title: '需要予測カレンダー',
    scope: '現在の設定に基づく営業日区分です。過去の予測発表時点の設定とは異なる場合があります。',
    today: '今日', year: '年', month: '月', prev: '前月', next: '翌月', updated: '更新',
    days: ['日', '月', '火', '水', '木', '金', '土'],
    business: '営業日', nonBusiness: '非営業日', weekend: '土日', holiday: '祝日・休日',
    shutdown: '休業予定', partial_business: '一部営業', special_business: '特別営業',
    override: '個別設定', standard: '基本区分', effective: '登録区分', prediction: 'モデルの判定',
    comparison: '比較用の判定',
    none: 'なし', applied: 'モデルに反映', evaluation_only: '検証のみ・モデルには未反映',
    reason: '設定理由', source: '情報源', operator: '運用担当者', weekday: '曜日', jpholiday: '日本の祝日（jpholiday）',
    events: '今月と翌月の祝日・個別設定', empty: '対象の予定はありません。',
    note: '休業予定や一部営業は需要予測のための想定で、企業ごとの確定日程ではありません。',
    unavailable: 'カレンダーを取得できません。', outOfRange: '本日は公開範囲外です。',
    fallback: '個別設定を読み込めなかったため、基本の営業日区分を表示しています。',
  },
  ko: {
    title: '수요 예측 캘린더',
    scope: '현재 설정에 따른 영업일 구분입니다. 과거 예측을 발표한 당시의 설정과 다를 수 있습니다.',
    today: '오늘', year: '연도', month: '월', prev: '이전 달', next: '다음 달', updated: '갱신',
    days: ['일', '월', '화', '수', '목', '금', '토'],
    business: '영업일', nonBusiness: '비영업일', weekend: '주말', holiday: '일본 공휴일',
    shutdown: '휴업 예정', partial_business: '일부 영업', special_business: '특별 영업',
    override: '예외 일정', standard: '기본 구분', effective: '등록 구분', prediction: '모델 판정',
    comparison: '비교용 판정',
    none: '없음', applied: '모델에 반영', evaluation_only: '평가 전용 · 모델 미반영',
    reason: '등록 사유', source: '출처', operator: '운영자', weekday: '요일', jpholiday: '일본 공휴일(jpholiday)',
    events: '이번 달과 다음 달의 공휴일 및 예외 일정', empty: '해당 일정이 없습니다.',
    note: '휴업 예정 및 일부 영업은 수요 예측을 위한 가정이며 기업별 확정 일정이 아닙니다.',
    unavailable: '캘린더를 불러올 수 없습니다.', outOfRange: '오늘은 공개된 기간에 포함되지 않습니다.',
    fallback: '예외 일정을 불러오지 못해 기본 영업일 구분을 표시합니다.',
  },
  en: {
    title: 'Demand forecast calendar',
    scope: 'Day types reflect current settings. Past forecasts may have used different settings.',
    today: 'Today', year: 'Year', month: 'Month', prev: 'Previous month', next: 'Next month', updated: 'Updated',
    days: ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'],
    business: 'Business day', nonBusiness: 'Non-business day', weekend: 'Weekend', holiday: 'Public holiday',
    shutdown: 'Closure', partial_business: 'Partial opening', special_business: 'Special opening',
    override: 'Override', standard: 'Default', effective: 'Scheduled', prediction: 'Model input',
    comparison: 'Test scenario',
    none: 'None', applied: 'Applied to model', evaluation_only: 'Evaluation only · Not applied to model',
    reason: 'Reason', source: 'Source', operator: 'Operator', weekday: 'Day of week', jpholiday: 'Japanese holidays (jpholiday)',
    events: 'Holidays and overrides this month and next', empty: 'No holidays or overrides.',
    note: 'Closures and partial openings are demand assumptions, not confirmed schedules for individual businesses.',
    unavailable: 'The calendar is unavailable.', outOfRange: 'Today is outside the published range.',
    fallback: 'Overrides are unavailable. The calendar shows default day types.',
  },
}

// Translate labels only. Japanese legal names and dates always come from the export.
const holidayNames: Record<string, [string, string]> = {
  元日: ['신정', "New Year’s Day"], 成人の日: ['성인의 날', 'Coming of Age Day'],
  建国記念の日: ['건국기념일', 'National Foundation Day'], 天皇誕生日: ['천황 탄생일', 'Emperor’s Birthday'],
  春分の日: ['춘분의 날', 'Vernal Equinox Day'], 昭和の日: ['쇼와의 날', 'Shōwa Day'],
  憲法記念日: ['헌법기념일', 'Constitution Memorial Day'], みどりの日: ['녹색의 날', 'Greenery Day'],
  こどもの日: ['어린이날', 'Children’s Day'], 海の日: ['바다의 날', 'Marine Day'], 山の日: ['산의 날', 'Mountain Day'],
  敬老の日: ['경로의 날', 'Respect for the Aged Day'], 秋分の日: ['추분의 날', 'Autumnal Equinox Day'],
  スポーツの日: ['스포츠의 날', 'Sports Day'], 文化の日: ['문화의 날', 'Culture Day'],
  勤労感謝の日: ['근로감사의 날', 'Labor Thanksgiving Day'], 国民の休日: ['국민의 휴일', 'Citizens’ Holiday'],
  振替休日: ['대체공휴일', 'Substitute holiday'],
}

export function holidayLabel(name: string, locale: Locale) {
  if (locale === 'ja') return name
  const translation = holidayNames[name.endsWith('振替休日') ? '振替休日' : name]
  return translation?.[locale === 'ko' ? 0 : 1] ?? name
}
