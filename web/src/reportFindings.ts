import type { AIDailyReport } from './types'
import { byId, cellNumber, cellText, children, isTag, type BriefNode, type Slot, type Tag } from './briefEvidence.ts'

const bands = ['00-05', '06-10', '11-15', '16-18', '19-23']
const clock = (h: number) => String(h).padStart(2, '0') + ':00'
const complete = (rows: Slot[]) => rows.length === 24 && rows.every((r, i) => r.hour === i)
export type Band = { key: string; champion: number; tepco: number }

function rowAt(group: Tag | undefined, key: string) {
  const row = group && byId(children(group), 'row-' + key)
  return row?.[0] === 'tr' && row[1]['data-id'] === key ? row : undefined
}

export function observedPeaks(nodes: BriefNode[], points: Slot[]) {
  if (!complete(points)) return []
  const peak=Math.max(...points.map(p=>p.actual)), group=byId(nodes,'peak')
  const tied=points.filter(p=>p.actual===peak)
  return tied.every(p=>{
    const row=rowAt(group,'peak/'+clock(p.hour))
    return row && cellNumber(row,'actualPeak')===p.actual
  }) ? tied : []
}

export function dayBands(nodes: BriefNode[], points: Slot[]): Band[] {
  if (!complete(points)) return []
  const group = byId(nodes, 'band'), result: Band[] = []
  for (const key of bands) {
    const [lo, hi] = key.split('-').map(Number)
    const row = rowAt(group, 'band/' + key)
    if (!row || cellNumber(row, 'hours') !== hi - lo + 1) return []
    const champion = cellNumber(row, 'modelMaeMw'), tepco = cellNumber(row, 'tepcoMaeMw')
    if (champion === null || tepco === null || Math.min(champion, tepco) < 0) return []
    result.push({key, champion, tepco})
  }
  return result
}

export function bandContrast(rows: Band[]) {
  if (!rows.length) return null
  const gap = (r: Band) => r.champion - r.tepco
  const ranked = [...rows].sort((a, b) => gap(a) - gap(b))
  const low = ranked[0], high = ranked[ranked.length - 1]
  if (gap(low) < 0 && gap(high) > 0) return {kind: 'split', low, high} as const
  if (gap(low) > 0 || gap(high) < 0) return {kind: 'sweep', winner: gap(low) > 0 ? 'TEPCO' : 'Champion',
    widest: gap(low) > 0 ? high : low} as const
  return null
}

// Same three absolute misses as the report ranking. A tie across the boundary
// is not evidence that the three hours formed a distinctive cluster.
export function missCluster(points: Slot[]) {
  if (!complete(points)) return null
  const rank = [...points].sort((a,b) => Math.abs(b.error) - Math.abs(a.error) || a.hour - b.hour)
  if (Math.abs(rank[2].error) === Math.abs(rank[3].error)) return null
  const [a,b,c] = rank.slice(0,3).sort((x,y) => x.hour - y.hour)
  return b.hour === a.hour+1 && c.hour === b.hour+1 && a.error !== 0 &&
    [b,c].every(r => Math.sign(r.error) === Math.sign(a.error)) ?
    {start:a.hour, end:c.hour, over:a.error>0, min:Math.abs(rank[2].error), max:Math.abs(rank[0].error)} : null
}

export function largestRise(nodes: BriefNode[], points: Slot[]) {
  if (!complete(points)) return null
  const group = byId(nodes,'change')
  let best: {start: number; end: number; delta: number; id: string} | null = null
  for (let h=1; h<24; h++) {
    const id='change/'+clock(h-1)+'→'+clock(h), row=rowAt(group,id)
    const delta=row && cellNumber(row,'actualDelta')
    if (delta == null) return null
    if (delta>0 && (!best || delta>best.delta)) best={start:h-1,end:h,delta,id}
  }
  return best
}

export function priorDate(day: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return null
  const ms=Date.parse(day+'T00:00:00Z')
  return Number.isFinite(ms) && new Date(ms).toISOString().startsWith(day)
    ? new Date(ms-86400000).toISOString().slice(0,10) : null
}
const timestamp = (s?: string | null) => s && /(?:Z|[+-]\d\d:\d\d)$/.test(s) ? Date.parse(s) : NaN
function dayScore(r: AIDailyReport) {
  const q=r.dataQuality, p=r.performance, s=r.inputSnapshot, v=r.operationsBrief
  const mw=p?.modelMaeMw
  if (r.reportType!=='ai_daily_operation_report' || r.timezone!=='Asia/Tokyo' || r.availability!=='ok' ||
      q?.observedHours!==24 || q?.fallbackActualHours!==0 || q?.comparableHours!==24 || p?.comparableHours!==24 ||
      typeof mw!=='number' || !Number.isFinite(mw) || mw<0 || !s?.fingerprint ||
      (v && (v.version!=='tokyo-grid-ops/v8' || v.fingerprint!==s.fingerprint || v.date!==r.date || v.language!==r.language || v.actualStatus==='provisional' ||
        (v.comparisonBasis!==undefined && v.comparisonBasis!=='retrospective_same_target') ||
        (v.sampleHours!==undefined && v.sampleHours!==24))) ||
      !['actual','forecast','operationReport'].every(k => { const src=s.sources?.[k]
        const dir=k==='operationReport'?'reports/daily':k
        return src?.exists===true && src.date===r.date && src.path===dir+'/'+r.date+'.json' &&
          /^sha256:[\da-f]{64}$/.test(src.fingerprint ?? '') &&
          (src.generatedAt===null || timestamp(src.generatedAt)<=timestamp(s.createdAt))
      })) return null
  return mw
}
export function priorComparison(today: AIDailyReport, prior: AIDailyReport | null) {
  if (!prior || prior.date!==priorDate(today.date) || today.language!==prior.language) return null
  const p=dayScore(prior), t=dayScore(today)
  const stamps=[prior.inputSnapshot?.createdAt,prior.generatedAt,today.inputSnapshot?.createdAt,today.generatedAt].map(timestamp)
  if (p===null || t===null || !stamps.every(Number.isFinite) || stamps.some((n,i)=>i>0 && n<stamps[i-1])) return null
  return {previous:p, today:t, date:prior.date}
}

export function turningContext(nodes: BriefNode[], note: Tag, points: Slot[]) {
  if (!complete(points)) return null
  const href=children(note).filter(isTag).find(n=>n[0]==='a')?.[1].href ?? ''
  const match=/^#row-(change\/([01]\d|2[0-3]):00→([01]\d|2[0-3]):00)$/.exec(href)
  if (!match || Number(match[3])!==Number(match[2])+1) return null
  const a=points[Number(match[2])], b=points[Number(match[3])]
  const row=rowAt(byId(nodes,'change'),match[1])
  if (!row) return null
  const demand=cellNumber(row,'actualDelta'), forecast=cellNumber(row,'publishedDelta')
  if (demand===null || forecast===null || demand*forecast>=0 ||
      Math.abs(b.actual-a.actual-demand)>0.000001 || Math.abs(b.published-a.published-forecast)>0.000001) return null
  return {id:match[1],a,b,demand,forecast}
}

export function vintageContext(nodes: BriefNode[], note: Tag | undefined, points: Slot[], asOf: string) {
  if (!note || !complete(points)) return null
  const href=children(note).filter(isTag).find(n=>n[0]==='a')?.[1].href ?? ''
  const match=/^#row-vintage\/([01]\d|2[0-3]):00$/.exec(href)
  if (!match) return null
  const group=byId(nodes,'vintage')
  const rows=points.map(p=>{
    const id='vintage/'+clock(p.hour), row=rowAt(group,id)
    if (!row || cellNumber(row,'actual')!==p.actual || cellNumber(row,'published')!==p.published ||
        cellNumber(row,'error')!==p.error) return null
    const run=cellText(row,'run'), latest=cellNumber(row,'latestError')
    if (!run || !(timestamp(run)<=timestamp(asOf)) || latest===null) return null
    return {id, hour:p.hour, run, published:Math.abs(p.error), latest:Math.abs(latest)}
  })
  const selected=rows[Number(match[1])]
  if (!selected || selected.published>=selected.latest) return null
  const same=(i:number)=>rows[i]?.run===selected.run && rows[i]!.published<rows[i]!.latest
  let first=selected.hour, last=first
  while (same(first-1)) first--
  while (same(last+1)) last++
  const counter=rows.filter(r=>r!==null && r.run===selected.run && r.latest<r.published)
    .sort((a,b)=>Math.abs(a!.hour-selected.hour)-Math.abs(b!.hour-selected.hour) || a!.hour-b!.hour)[0] ?? null
  return {selected,first,last,counter}
}
