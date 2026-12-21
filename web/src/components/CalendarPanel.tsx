import { useMemo, useState } from 'react'
import { calendarMonths, inMonth, overrideText, tokyoDate, type CalendarDay, type CalendarJSON } from '../businessCalendar'
import { calendarCopy, holidayLabel } from '../calendarCopy'
import { useFetch } from '../hooks/useFetch'
import { useT, type Locale } from '../i18n'
import './calendar.css'

function label(day: CalendarDay, locale: Locale) {
  const text = overrideText(day, locale)
  const holiday = day.publicHolidayName && holidayLabel(day.publicHolidayName, locale)
  return [holiday, day.isOverride && text.name].filter(Boolean).join(' · ')
}

function DateDetails({ day }: { day: CalendarDay }) {
  const { locale, fmtDate } = useT()
  const c = calendarCopy[locale]
  const text = overrideText(day, locale)
  const holiday = day.publicHolidayName && holidayLabel(day.publicHolidayName, locale)
  const source = day.calendarSource
  const sourceLabel = source === 'operator' || source === 'jpholiday' || source === 'weekday' || source === 'weekend'
    ? c[source] : source

  return (
    <section className="calendar-details" aria-live="polite" aria-atomic="true">
      <h3>{fmtDate(day.date)}</h3>
      <p className="calendar-input">
        <span>{c.prediction}</span>
        <strong>{day.isBusinessDay ? c.business : c.nonBusiness}</strong>
      </p>
      <dl>
        <dt>{c.holiday}</dt>
        <dd>{holiday || c.none}{holiday && holiday !== day.publicHolidayName &&
          <> (<span lang="ja">{day.publicHolidayName}</span>)</>}</dd>
        <dt>{c.standard}</dt><dd>{c[day.defaultDayType]}</dd>
        <dt>{c.override}</dt><dd>{day.isOverride ? text.name : c.none}</dd>
        {day.isOverride && <>
          <dt>{c.effective}</dt>
          <dd>{c[day.effectiveDayType]}<strong className="calendar-application">{day.application === 'applied' ? c.applied : c.evaluation_only}</strong></dd>
          {day.application === 'evaluation_only' && <>
            <dt>{c.comparison}</dt><dd>{day.comparisonIsBusinessDay ? c.business : c.nonBusiness}</dd>
          </>}
          <dt>{c.reason}</dt><dd>{text.reason}</dd>
        </>}
        <dt>{c.source}</dt><dd>{sourceLabel}</dd>
      </dl>
    </section>
  )
}

function MonthView({ data, months }: { data: CalendarJSON; months: Map<string, CalendarDay[]> }) {
  const { locale, fmtDate } = useT()
  const c = calendarCopy[locale]
  const today = tokyoDate()
  const [chosen, setChosen] = useState(today)
  const start = data.days[0].date
  const end = data.days[data.days.length - 1].date
  const date = chosen < start ? start : chosen > end ? end : chosen
  const key = date.slice(0, 7)
  const year = key.slice(0, 4)
  const monthKeys = [...months.keys()]
  const years = [...new Set(monthKeys.map(m => m.slice(0, 4)))]
  const index = monthKeys.indexOf(key)
  const days = months.get(key)!
  const selected = inMonth(days, date)
  const next = months.get(monthKeys[index + 1]) ?? []
  const events = [...days, ...next].filter(d => d.isOverride || d.isPublicHoliday)
  const hasToday = start <= today && today <= end

  function selectMonth(m: string) {
    setChosen(inMonth(months.get(m)!, date).date)
  }
  function selectYear(y: string) {
    const target = y + key.slice(4)
    const candidates = monthKeys.filter(m => m.startsWith(y))
    selectMonth(candidates.find(m => m >= target) ?? candidates[candidates.length - 1])
  }

  return (
    <div className="tab-content calendar-panel">
      <div className="date-header">
        <h2>{c.title}</h2>
        <p>{c.scope}</p>
      </div>
      {data.fallback && <p className="error-msg" role="status">{c.fallback}</p>}
      <div className="card calendar-layout">
        <div className="calendar-month">
          <div className="calendar-controls">
            <button type="button" className="calendar-arrow" title={c.prev} aria-label={c.prev}
              disabled={index === 0} onClick={() => selectMonth(monthKeys[index - 1])}>‹</button>
            <select aria-label={c.year} value={year} onChange={e => selectYear(e.target.value)}>
              {years.map(y => <option value={y} key={y}>{y}{locale === 'ja' ? '年' : locale === 'ko' ? '년' : ''}</option>)}
            </select>
            <select aria-label={c.month} value={key} onChange={e => selectMonth(e.target.value)}>
              {monthKeys.filter(m => m.startsWith(year)).map(m =>
                <option key={m} value={m}>{new Date(m + '-01').toLocaleDateString(locale, { month: 'short', timeZone: data.timezone })}</option>)}
            </select>
            <button type="button" className="calendar-arrow" title={c.next} aria-label={c.next}
              disabled={!next.length} onClick={() => selectMonth(monthKeys[index + 1])}>›</button>
            <button type="button" disabled={!hasToday} onClick={() => setChosen(today)}>{c.today}</button>
          </div>
          {!hasToday && <p className="calendar-note">{c.outOfRange}</p>}
          <div className="calendar-grid" role="group" aria-label={key}>
            {c.days.map(w => <span className="calendar-dow" key={w}>{w}</span>)}
            {days.map((d, i) => {
              const name = label(d, locale)
              const type = d.isOverride ? 'override' : d.defaultDayType
              const weekend = d.isWeekend ? d.weekday === 5 ? ' sat' : ' sun' : ''
              return (
                <button key={d.date} type="button" className={'calendar-day ' + type + weekend}
                  style={i ? undefined : { gridColumnStart: (d.weekday + 1) % 7 + 1 }}
                  aria-current={d.date === today ? 'date' : undefined} aria-pressed={selected.date === d.date}
                  aria-label={[fmtDate(d.date), name, c[d.effectiveDayType]].filter(Boolean).join(' · ')}
                  title={name || fmtDate(d.date)} onClick={() => setChosen(d.date)}>
                  <span>{Number(d.date.slice(-2))}</span>
                  {name && <small>{d.isOverride ? c[d.effectiveDayType] : name}</small>}
                </button>
              )
            })}
          </div>
          <div className="calendar-key">
            {(['business', 'weekend', 'holiday', 'override'] as const).map(k =>
              <span key={k} className={k}>{c[k]}</span>)}
          </div>
        </div>
        <aside className="calendar-side">
          <DateDetails day={selected} />
          <section className="calendar-events">
            <h3>{c.events}</h3>
            {!events.length && <p className="calendar-note">{c.empty}</p>}
            {events.map(d => (
              <button type="button" key={d.date} onClick={() => setChosen(d.date)}
                className={d.isOverride ? 'override' : 'holiday'} aria-pressed={selected.date === d.date}>
                <time dateTime={d.date}>{d.date.slice(5).replace('-', '/')}</time>
                <span>{label(d, locale)}</span>
              </button>
            ))}
            {events.some(d => d.isOverride) && <p className="calendar-note">{c.note}</p>}
          </section>
        </aside>
      </div>
      <footer title={data.version}>
        {c.updated}: {new Date(data.generatedAt).toLocaleString(locale, { timeZone: data.timezone, dateStyle: 'medium', timeStyle: 'short' })} JST · {data.version.slice(0, 12)}
      </footer>
    </div>
  )
}

export function CalendarPanel({ baseUrl }: { baseUrl: string }) {
  const { t, locale } = useT()
  const { data, loading, error } = useFetch<CalendarJSON>(baseUrl + 'calendar.json')
  const months = useMemo(() => calendarMonths(data), [data])
  if (loading) return <div className="loading">{t.loading}</div>
  if (!data || !months || error) return <div className="error-msg" role="status">{calendarCopy[locale].unavailable}</div>
  return <MonthView data={data} months={months} />
}
