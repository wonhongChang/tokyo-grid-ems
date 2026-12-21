import { useEffect, useState } from 'react'
import { TRANSLATIONS, useT, type Locale } from '../i18n'
import { hourlyView } from '../hourlyMetrics'
import type { HourlyIssue, HourlyComparison, StatusJSON } from '../types'

const stamp = (ts: string) => ts.slice(0, 10) + ' ' + ts.slice(11, 19)
const windowText = (r: HourlyIssue) => r.targetStart.slice(0, 10) + ' ' + r.targetStart.slice(11, 16) + ' – '
  + (r.targetStart.slice(0, 10) === r.targetEnd.slice(0, 10) ? '' : r.targetEnd.slice(0, 10) + ' ') + r.targetEnd.slice(11, 16) + ' JST'

function reasonKey(reason: string) {
  if (reason === 'missing' || reason === 'stale') return reason
  if (reason === 'model_error' || reason === 'invalid_output') return 'error'
  return 'ineligible'
}

export function HourlyScores({ score, locale }: { score: HourlyComparison; locale: Locale }) {
  const tr = TRANSLATIONS[locale].hourly
  const mw = (x: number) => x.toLocaleString(locale, { maximumFractionDigits: 1 }) + ' MW'
  const decisions = (score.levelTargets ?? 0) + (score.fallbackTargets ?? 0)
  const served = decisions > 0 && Number.isFinite(score.servedMaeMw)
  return <>
    {served && <><span className="score">{tr.served} {mw(score.servedMaeMw!)}</span> · </>}
    <span className="score">SD-H1-P50 {mw(score.h1MaeMw)}</span> · <span className="score">Champion {mw(score.championMaeMw)}</span>
    {served && !!score.levelTargets && Number.isFinite(score.levelMaeMw) &&
      <><br/>{tr.pulseOnly} (n={score.levelTargets}): <span className="score">SD-Pulse-L/1 {mw(score.levelMaeMw!)}</span>
        {Number.isFinite(score.matchedLegacyMaeMw) && <> · <span className="score">SD-H1-P50 {mw(score.matchedLegacyMaeMw!)}</span></>}</>}
    {served && score.fallbackTargets != null && <><br/>{tr.fallbackCount}: {score.fallbackTargets}/{decisions}</>}
  </>
}

export function NextHour({ data, date }: { data: StatusJSON['hourlyNext']; date: string }) {
  const { t, locale } = useT()
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const sync = () => setNow(Date.now())
    const edges = (data?.rows ?? []).flatMap(r => [Date.parse(r.confirmedAt ?? ''), Date.parse(r.targetStart), Date.parse(r.targetEnd)]).filter(n => n > Date.now())
    const timer = edges.length ? window.setTimeout(sync, Math.min(...edges) - Date.now() + 10) : undefined
    document.addEventListener('visibilitychange', sync)
    return () => { window.clearTimeout(timer); document.removeEventListener('visibilitychange', sync) }
  }, [data, now])
  if (!data || data.model !== 'SD-H1-P50') return null
  const tr = t.hourly
  const mw = (x: number) => x.toLocaleString(locale, { maximumFractionDigits: 1 }) + ' MW'
  const { rows, active, score, finalized } = hourlyView(data.rows, date, now)
  const health = data.health?.runAt.slice(0, 10) === date ? data.health : null
  const source = (r: HourlyIssue) => r.selection?.fallback ? tr.fallback[reasonKey(r.selection.reason)] : tr.pulse
  return <section className="card next-hour">
    <header><h3>{tr.title}</h3>{active && <small>{active.model}</small>}</header>
    {active ? <><strong>{mw(active.servedMw)}</strong><span className="estimate">Champion {mw(active.championMw)}</span><p>{windowText(active)}</p>
      {active.selection && <p>{source(active)}</p>}
      <p>{tr.issued}: {stamp(active.issuedAt)} JST · {tr.confirmed}: {stamp(active.confirmedAt!)} JST</p></>
      : <p>{health ? tr.states[health.state] : rows.length ? tr.noActive : tr.empty}
        {health && <> · {stamp(health.runAt)} JST</>}</p>}
    {active && health && health.state !== 'issued' && <p>{tr.states[health.state]} · {stamp(health.runAt)} JST</p>}
    {score && <p>
      {tr.comparison} ({finalized ? tr.final : tr.provisional}, n={score.sampleTargets}):{' '}
      <HourlyScores score={score} locale={locale}/>
    </p>}
    {rows.length > 0 && <details className="usage-comparison"><summary>{tr.history} ({rows.length})</summary><ul>
      {rows.map(r => <li key={r.id}><b>{windowText(r)}</b><p>{tr.issued}: {stamp(r.issuedAt)} JST</p>
        <p>{r.confirmed ? tr.confirmed + ': ' + stamp(r.confirmedAt!) + ' JST' : tr.unverified}</p>
        <p>{r.model} {mw(r.servedMw)} · Champion {mw(r.championMw)}</p>
        {r.selection && <p>{source(r)}{!r.selection.fallback && <> · {tr.baseline} SD-H1-P50 {mw(r.forecastMw)}</>}</p>}
        {r.confirmed && r.actualMw != null && Date.parse(r.targetEnd) <= now &&
          <p>{tr.actual} ({r.finalized ? tr.final : tr.provisional}): {mw(r.actualMw)}<br/>
          {tr.error}: {r.model} {mw(Math.abs(r.servedMw-r.actualMw))} · Champion {mw(Math.abs(r.championMw-r.actualMw))}</p>}</li>)}
    </ul></details>}
  </section>
}
