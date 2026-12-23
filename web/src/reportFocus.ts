import type { AIDailyReport } from './types'
import type { Slot } from './briefEvidence'
import { priorDate } from './reportFindings.ts'

const tenths = (n:number) => Math.round(n*10)
const rounded = (n:number) => tenths(n)/10
const validPower = (v: unknown): v is number => typeof v==='number' && Number.isFinite(v) && v>0

// Compare the public curve at adjacent target hours, never two issues for the same hour.
// This identity separates an inherited offset from a failure to track a change:
// error[h] = error[h-1] + (forecast change - actual change).
export function dailyFocus(points:Slot[], modelMae:number, tepcoMae:number, priority:boolean) {
  if (points.length!==24 || !points.every((p,i)=>p.hour===i &&
    [p.actual,p.published,p.tepco].every(validPower) &&
    tenths(p.published)-tenths(p.actual)===tenths(p.error) &&
    tenths(p.tepco)-tenths(p.actual)===tenths(p.tepcoError))) return null
  const total = (f:(s:Slot)=>number) => points.reduce((sum,s)=>sum+f(s),0)
  const abs = total(s=>Math.abs(s.error))
  if (![modelMae,tepcoMae].every(Number.isFinite) || Math.abs(abs/24-modelMae)>.050001 ||
      Math.abs(total(s=>Math.abs(s.tepcoError))/24-tepcoMae)>.050001) return null
  const worst=points.reduce((a,b)=>Math.abs(a.error)>=Math.abs(b.error)?a:b)
  const {hour,error}=worst, amount=Math.abs(error), prev=points[hour-1]
  const demand=prev ? rounded(worst.actual-prev.actual) : 0
  const forecast=prev ? rounded(worst.published-prev.published) : 0
  const changeGap=rounded(forecast-demand)
  let start=hour,end=hour
  if (error!==0) {
    while (start>0 && points[start-1].error*error>0) start--
    while (end<23 && points[end+1].error*error>0) end++
  }
  const peaks=(k:'actual'|'published')=>{
    const top=Math.max(...points.map(s=>s[k]))
    return points.filter(s=>s[k]===top)
  }
  const observed=peaks('actual'), published=peaks('published')
  const peak=observed.length===1 && published.length===1 ? {
    actual:observed[0], forecast:published[0], difference:rounded(published[0].published-observed[0].actual)
  } : null
  // Editorial thresholds only. Never change the operational verdict or suppress
  // interval checks. Stable means small both in aggregate and at every hour.
  const maxPct=Math.max(...points.map(p=>100*Math.abs(p.error)/p.actual))
  const steady=!priority && 100*abs/total(p=>p.actual)<=1.5 && maxPct<=3
  const inherited=prev && prev.error*error>0 && Math.abs(changeGap)<=amount*.2 &&
    demand*forecast>0 && Math.abs(changeGap)<=Math.abs(demand)*.2 && Math.abs(demand)>=modelMae
  // If at least half of the peak miss arose in this step, lead with the
  // difference between the two ramps rather than just a same-sign streak.
  const ramp=demand*forecast>0 && Math.abs(changeGap)>=amount*.5 && changeGap*error>0
  const kind=steady ? 'steady' : amount===0 ? 'exact' :
    inherited ? 'level' : demand*forecast<0 ? 'opposite' :
    ramp ? 'ramp' : peak?.actual.hour===hour ? 'peak' : end-start>=3 ? 'run' : 'point'
  return {kind,worst,prev,demand,forecast,changeGap,start,end,peak,maxPct,amount} as const
}
export type Focus = NonNullable<ReturnType<typeof dailyFocus>>

type Day = {
  date:string; generatedAt:string; createdAt:string; fingerprint:string; mae:number
  business?:boolean; holiday?:boolean
  revision?: {hour:number;firstAt:string;lastAt:string;firstMw:number;lastMw:number}
}
const stamp = (s:string) => typeof s==='string' && /(?:Z|[+-]\d\d:\d\d)$/.test(s) ? Date.parse(s) : NaN

export function reportContext(input:unknown, report:AIDailyReport, focus:Focus) {
  const index=input as {version?:number;days?:Day[]} | null
  if (index?.version!==1 || !Array.isArray(index.days)) return null
  const dates=new Map<string,Day>()
  for (const d of index.days) {
    if (!d || !priorDate(d.date) || dates.has(d.date) || !Number.isFinite(d.mae) || d.mae<0 ||
        !/^sha256:[0-9a-f]{64}$/.test(d.fingerprint) || !(stamp(d.createdAt)<=stamp(d.generatedAt))) return null
    dates.set(d.date,d)
  }
  const current=dates.get(report.date)
  if (!current || current.fingerprint!==report.inputSnapshot?.fingerprint || current.mae!==report.performance.modelMaeMw ||
      current.createdAt!==report.inputSnapshot?.createdAt || current.generatedAt!==report.generatedAt) return null
  const days:Day[]=[]
  let day=current.date
  for (let i=0;i<30;i++) {
    day=priorDate(day)!
    const record=dates.get(day)
    if (!record || stamp(record.generatedAt)>stamp(current.createdAt)) break
    days.push(record)
  }
  const mean=(n:number)=>days.length>=n ? days.slice(0,n).reduce((sum,d)=>sum+tenths(d.mae),0)/(10*n) : null
  const r=current.revision, {hour,actual}=focus.worst
  const midnight=Date.parse(current.date+'T00:00:00+09:00')
  const revision=r && report.operationsBrief?.actualStatus==='finalized' && r.hour===hour &&
    validPower(r.firstMw) && validPower(r.lastMw) &&
    midnight<=stamp(r.firstAt) && stamp(r.firstAt)<stamp(r.lastAt) &&
    stamp(r.lastAt)<Math.min(midnight+hour*3600000, stamp(current.createdAt)) ?
    {...r,before:rounded(Math.abs(r.firstMw-actual)),after:rounded(Math.abs(r.lastMw-actual))} : null
  const calendar=current.holiday===true && current.business===false ? 'holiday' :
    current.business===false && days[0]?.business===false ? 'break' :
    current.business===true && days[0]?.business===false ? 'return' : null
  return {week:mean(7),month:mean(30),revision,calendar} as const
}
export type Context = ReturnType<typeof reportContext>
