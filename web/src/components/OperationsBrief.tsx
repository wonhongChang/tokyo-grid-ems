import { createElement, type MouseEvent, type ReactNode } from 'react'
import type { AIDailyReport } from '../types'
import { TRANSLATIONS, type Locale } from '../i18n'
import { HourlyScores } from './NextHour'
import { byId, chartSlots, children, isTag, revisionOnlyCount, verifiedAdvice, type BriefNode as Node, type Slot } from '../briefEvidence'
import { briefCopy } from '../briefCopy'
import { comparisonPair } from '../d0Display'
import { BriefDayChart, fmt, hourText } from './BriefDayChart'
import { dayBands, largestRise, observedPeaks, priorComparison, turningContext, vintageContext } from '../reportFindings'
import { dailyFocus, reportContext } from '../reportFocus'
import { useFetch } from '../hooks/useFetch'
import { BandFigure, ComparisonNote, DayReading, DemandNote, NextCheck, RevisionNote, TurningReading, VintageReading } from './BriefFindings'
import './operationsBrief.css'

const tags = new Set('header small h1 h2 section p b details summary div table thead tbody tr th td a dl dt dd code'.split(' '))
const prefix = 'ops-v8-'

function validAttribute(tag: string, name: string, value: unknown): boolean {
  if (typeof value !== 'string') return false
  switch (name) {
    case 'id': case 'data-id': case 'data-field': return /^[A-Za-z0-9_:/→.-]{1,180}$/.test(value)
    case 'class': return value === 'scroll' || value === 'note'
    case 'scope': return tag === 'th' && value === 'row'
    case 'tabindex': return (tag === 'tr' && value === '-1') || (tag === 'div' && value === '0')
    case 'href': return tag === 'a' && /^#row-[A-Za-z0-9_:/→.-]{1,160}$/.test(value)
    default: return false
  }
}

export function briefNodes(report: AIDailyReport, date: string | null, locale: string): Node[] | null {
  const view = report.operationsBrief
  if (import.meta.env.VITE_OPS_REPORT_LAYOUT === 'legacy' || !view || view.version !== 'tokyo-grid-ops/v8'
    || report.date !== date || view.date !== date || report.language !== locale || view.language !== locale
    || !view.fingerprint || view.fingerprint !== report.inputSnapshot?.fingerprint || !Array.isArray(view.nodes)) return null
  const ids = new Set<string>()
  let count = 0
  function valid(n: unknown, depth: number): boolean {
    if (++count > 35000 || depth > 16) return false
    if (typeof n === 'string') return true
    if (!Array.isArray(n) || !tags.has(n[0]) || !n[1] || typeof n[1] !== 'object' || Array.isArray(n[1])) return false
    const attrs = n[1]
    if (!Object.entries(attrs).every(([key, value]) => validAttribute(n[0], key, value))) return false
    if (attrs.id) {
      if (ids.has(attrs.id)) return false
      ids.add(attrs.id)
    }
    return n.slice(2).every(child => valid(child, depth + 1))
  }
  return view.nodes.every(n => valid(n, 0)) && ids.has('brief') && ids.has('next') && ids.has('coverage')
    ? view.nodes as Node[] : null
}

function element(n: Node, key: number): ReactNode {
  if (typeof n === 'string') return n
  const [tag, attrs, ...children] = n
  const props: Record<string, string | number> = { key }
  for (const [name, value] of Object.entries(attrs)) {
    if (name === 'id') props.id = prefix + value
    else if (name === 'href') props.href = '#' + prefix + value.slice(1)
    else if (name === 'tabindex') props.tabIndex = Number(value)
    else if (name === 'class') props.className = value
    else props[name] = value
  }
  return createElement(tag, props, ...children.map(element))
}

const groups = {
  ko: ['시간대별 수요와 정확도','예측 수정과 보정 단계','구간·표본·진단 근거'],
  en: ['Demand and accuracy by hour','Forecast revisions and calibration','Intervals, samples and diagnostics'],
  ja: ['時間帯別の需要と予測精度','予測の更新と補正の内訳','予測区間・比較対象・診断結果'],
}
const groupIds = [
  ['rank','peak','band','point','change','shape_daily','daily','repeat'],
  ['vintage','stages','history','check','control'],
]

export function OperationsBrief({ nodes, locale, report, prior }: { nodes: Node[]; locale: Locale; report: AIDailyReport; prior:AIDailyReport|null }) {
  const w=briefCopy[locale], v=report.operationsBrief!, g=report.generator
  const section=byId(nodes,'brief')!, next=byId(nodes,'next')!, research=byId(nodes,'research')
  const repeat=byId(nodes,'repeat')
  const slots=chartSlots(nodes,report), points=slots?.filter((s):s is Slot=>s!==null) ?? []
  const full=points.length===24 && !!byId(nodes,'row-daily/day') &&
    (v.comparisonBasis===undefined || v.comparisonBasis==='retrospective_same_target')
  const ordered=[...points].sort((a,b)=>Math.abs(b.error)-Math.abs(a.error)||a.hour-b.hour)
  const worst=ordered[0], best=[...points].sort((a,b)=>Math.abs(a.error)-Math.abs(b.error)||a.hour-b.hour)[0]
  const peaks=observedPeaks(nodes,points)
  const peak=peaks[0], times=peaks.map(r=>hourText(r.hour)).join(', ')
  const direction=(s:Slot)=>s.error<0?w.under:s.error>0?w.over:w.exact
  const summary=report.performance
  const verdict=({model_better:w.publishedWins,tepco_better:w.utilityWins,close:w.close,mixed:w.mixed} as Record<string,string>)[summary.verdict??'']
  const maeOK=full && summary.comparableHours===points.length && typeof summary.modelMaeMw==='number' &&
    Number.isFinite(summary.modelMaeMw) && typeof summary.tepcoMaeMw==='number' && Number.isFinite(summary.tepcoMaeMw)
  const textTime=Date.parse(report.generatedAt)
  const created=Number.isFinite(textTime)?new Date(textTime).toLocaleString(locale,{timeZone:'Asia/Tokyo',hour12:false})+' JST':w.unknown
  const periods=maeOK ? dayBands(nodes,points) : []
  const advice=maeOK ? verifiedAdvice(nodes,report) : undefined
  const previous=maeOK ? priorComparison(report,prior) : null
  const priorNodes=previous && prior && briefNodes(prior,previous.date,locale)
  const priorPeak=priorNodes && prior && observedPeaks(priorNodes,
    chartSlots(priorNodes,prior)?.filter((s):s is Slot=>s!==null) ?? [])[0]
  const reading=advice && vintageContext(nodes,advice,points,report.inputSnapshot?.createdAt ?? '')
  const turn=advice && turningContext(nodes,advice,points)
  const rise=maeOK ? largestRise(nodes,points) : null
  const meta=g.advisory
  const states=['selected','abstained','not_requested','no_eligible_evidence','failed','input_unavailable'] as const
  const status=states.find(s=>s===v.advisoryStatus)??'unavailable'
  const attempted=meta ? meta.attempted : status==='unavailable'?null:['selected','abstained','failed'].includes(status)
  const model=meta?.model ?? (g.provider==='openai'?g.model:null)
  const score=v.hourlyComparison
  const d0=v.d0Comparison
  const pair=comparisonPair(d0?.version)
  const winter=pair==='T/B'
  const h1=score && score.sampleTargets>0 && score.issueIds?.length===score.sampleTargets && Number.isFinite(score.h1MaeMw) && Number.isFinite(score.championMaeMw)
  const archived=nodes.filter(isTag).filter(n=>n[0]==='details'&&!['luna','research','provenance'].includes(n[1].id))
  const buckets=[archived.filter(n=>groupIds[0].includes(n[1].id)),archived.filter(n=>groupIds[1].includes(n[1].id)),
    archived.filter(n=>!groupIds.some(ids=>ids.includes(n[1].id)))]
  const pattern=repeat && children(section).filter(isTag).find(n=>n[0]==='p'&&typeof n[2]==='string'&&/^\d{2}-\d{2}/.test(n[2]))
  const original=children(section).filter(n=>!isTag(n)||n[1].id!=='next')
  function showEvidence(event: MouseEvent<HTMLElement>) {
    const link=(event.target as Element).closest('a')
    if (!link || !link.hash.startsWith('#'+prefix+'row-')) return
    const row=document.getElementById(decodeURIComponent(link.hash.slice(1)))
    if (!row || !event.currentTarget.contains(row)) return
    event.preventDefault()
    for(let box=row.closest('details');box;box=box.parentElement?.closest('details')??null) box.open=true
    row.focus({preventScroll:true});row.scrollIntoView({block:'center'})
  }
  const check=children(next).filter(n=>!isTag(n)||n[0]!=='b').map(n=>typeof n==='string'?n.replace(/^\s*·\s*/,''):n)
  const revisions=maeOK ? revisionOnlyCount(check,byId(nodes,'check'),locale) : null
  const focus=maeOK && report.availability==='ok' && report.timezone==='Asia/Tokyo' &&
    report.dataQuality.observedHours===24 && report.dataQuality.fallbackActualHours===0 && v.actualStatus!=='provisional'
    ? dailyFocus(points,summary.modelMaeMw!,summary.tepcoMaeMw!,!!repeat || (!!byId(nodes,'check') && revisions===null)) : null
  const {data:trend}=useFetch<unknown>(focus ? import.meta.env.BASE_URL+'reports/trend.json' : null,'no-cache')
  const context=focus && reportContext(trend,report,focus)
  const showAdvice=!!focus && !!(reading || turn)
  const calendar=context?.calendar && {
    holiday:{ja:'祝日',ko:'공휴일',en:'Public holiday'},
    break:{ja:'連休中',ko:'연휴 중',en:'Consecutive non-business days'},
    return:{ja:'休み明けの営業日',ko:'휴일 후 첫 영업일',en:'First business day after a break'},
  }[context.calendar][locale]
  return <article lang={locale} className="ops-v8" data-report-layout="v8" onClick={showEvidence}>
    <header className="brief-heading"><div className="brief-dateline"><time dateTime={report.date}>{report.date}</time> · JST{calendar && ' · '+calendar}</div>
      <h1>{w.title}</h1><div className="brief-byline"><span>{w.created}: {created}</span><span>{w.observed}: {w[v.actualStatus??'unknown']}</span></div>
    </header>
    <section id="ops-v8-brief" aria-label={w.insights}>
      {focus && <DayReading locale={locale} focus={focus}/>}
      {maeOK && <><dl className="brief-metrics">
        {peak && <div><dt>{w.peak}</dt><dd>{fmt(peak.actual,locale)} <small>MW</small></dd><dd className="brief-metric-sub">{times} JST</dd>
          {priorPeak && <dd className="brief-metric-sub">{{ko:'전일',ja:'前日',en:'Previous day'}[locale]} {fmt(priorPeak.actual,locale)} MW</dd>}</div>}
        <div><dt>Champion · MAE</dt><dd>{fmt(summary.modelMaeMw!,locale)} <small>MW</small></dd><dd className="brief-metric-sub">{w.mae}</dd></div>
        <div><dt>TEPCO · MAE</dt><dd>{fmt(summary.tepcoMaeMw!,locale)} <small>MW</small></dd><dd className="brief-metric-sub">{w.mae}</dd></div>
        <div><dt>{w.largest}</dt><dd>{fmt(worst.error,locale,true)} <small>MW</small></dd><dd className="brief-metric-sub">{hourText(worst.hour)} · {direction(worst)}</dd></div>
      </dl><p className="brief-method"><b>{w.fullScope} · {w.hours} {points.length}/24{verdict?' · '+verdict:''}</b><br/>{w.compare}</p></>}
      {!maeOK && <p className="brief-finding">{slots && <strong>{w.hours}: {points.length}/24</strong>}{w.insufficient}</p>}
      {focus && <ComparisonNote locale={locale} prior={previous} context={context}/>}
    </section>
    {slots && <BriefDayChart date={report.date} actualStatus={v.actualStatus ?? 'unknown'} slots={slots} worst={worst} best={best} locale={locale} focus={focus} demandNote={<DemandNote rise={rise} focus={focus} locale={locale}/>}/>}
    <RevisionNote locale={locale} context={context}/>
    <BandFigure rows={periods} locale={locale}/>
    {pattern && maeOK && <div className="brief-finding"><strong>{w.repeat}{locale==='ja'?'：':': '}</strong>{children(pattern).map(element)}</div>}
    {showAdvice && <section className="brief-reading" id="ops-v8-luna"><h2>{w.reading}</h2>
      {reading && <VintageReading context={reading} locale={locale}/>}
      {turn && <TurningReading context={turn} locale={locale}/>}
    </section>}
    {v.actualStatus==='finalized' && d0 && pair && d0.basis==='last_retained_refit_before_start'
      && d0.sampleTargets>0 && d0.evidence?.length===d0.sampleTargets
      && Number.isFinite(d0.referenceMaeMw) && Number.isFinite(d0.refitMaeMw) &&
      <section className="brief-reading">
        <h2>{winter ? {ja:'冬季モデルTと通常モデルBの比較',ko:'겨울 모델 T와 기본 모델 B 비교',en:'Winter model T vs. standard model B'}[locale] :
          {ja:'当日予測の再学習効果',ko:'당일 예측 재학습 효과',en:'Same-day model comparison'}[locale]}</h2>
        {winter ? <>
          <p>{{ja:'各時間帯の開始前に保存された最後の冬季予測と、同時刻に算出した通常予測を比較します。画面への反映時刻は未確認です。',
            ko:'시간 시작 전 마지막으로 보존된 겨울 예측과 같은 시각의 기본 예측을 비교합니다. 화면 공개 시각은 확인되지 않았습니다.',
            en:'Last retained pre-hour winter forecast vs. the standard forecast calculated at the same time. Public delivery time not verified.'}[locale]} (n={d0.sampleTargets})</p>
          <p>MAE · T {fmt(d0.refitMaeMw,locale)} MW · B {fmt(d0.referenceMaeMw,locale)} MW</p>
        </> : <>
        <p>{{ja:'保存された再学習モデルのうち、各時間帯の開始前に最後に算出した予測と同時刻の旧モデルを比較。公開時刻は未検証です。',
          ko:'시간 시작 전 마지막으로 보존된 재학습 예측과 같은 시각의 기존 모델을 비교합니다. 화면 공개 시각은 확인되지 않았습니다.',
          en:'Last retained refit before each hour versus the original model at the same time. Public delivery time not verified.'}[locale]} (n={d0.sampleTargets})</p>
        <p>MAE · {{ja:'再学習後',ko:'재학습',en:'Refit'}[locale]} {fmt(d0.refitMaeMw,locale)} MW · {{ja:'旧モデル',ko:'기존 모델',en:'Original'}[locale]} {fmt(d0.referenceMaeMw,locale)} MW</p>
        </>}
      </section>}
    {h1 && <section className="brief-reading"><h2>{TRANSLATIONS[locale].hourly.title}</h2>
      <p>{w.h1} (n={score.sampleTargets})</p>
      <p>MAE · <HourlyScores score={score} locale={locale}/></p></section>}
    <section className="brief-actions" id="ops-v8-next"><h2>{w.follow}</h2>
      {focus && revisions===null && byId(nodes,'check') && <NextCheck focus={focus} locale={locale}/>}
      <p>{!maeOK ? w.checkPairs : revisions!==null ? w.noPriority : check.map(element)}</p>
      {revisions!==null && <details className="brief-revision-note"><summary>{w.issueHistory}</summary><p>{w.revisionNote(revisions)}</p></details>}
      {research && <div className="brief-research"><h3>{w.research}</h3>{element(research,0)}</div>}</section>
    <section className="brief-support"><h2>{w.more}</h2>
      <details><summary>{w.overview}</summary>{original.map(element)}{(!maeOK || revisions!==null) && <p>{check.map(element)}</p>}</details>
      {buckets.map((items,i)=>items.length>0 && <details className="brief-group" key={i}><summary>{groups[locale][i]}</summary>{items.map(element)}</details>)}
    </section>
    <footer><details className="brief-generation"><summary>{w.source}</summary>
      <dl>{[[w.body,'Python'],[w.created,created],[w.model,model??w.unknown],[w.attempt,attempted===true?w.yes:attempted===false?w.no:w.unavailable],
        [w.selection,w[status]]].map(([k,val])=><div key={k}><dt>{k}</dt><dd>{val}</dd></div>)}</dl>
      {byId(nodes,'provenance') && element(byId(nodes,'provenance')!,0)}
      <code>{v.fingerprint}</code>
      <p><a href={import.meta.env.BASE_URL+'reports/ai/daily/'+locale+'/'+report.date+'.json'}>JSON</a>
        {' · '}<a href={'https://github.com/wonhongChang/tokyo-grid-ems/blob/main/docs/'+locale+'/review-bundle-cli.md'}>Review Bundle CLI</a></p>
    </details>{showAdvice && <small className="brief-credit">{w.credit}</small>}</footer>
  </article>
}
