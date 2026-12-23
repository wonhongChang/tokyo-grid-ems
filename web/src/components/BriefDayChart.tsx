import { useMemo, useState, type ReactNode } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceLine, XAxis, YAxis, ResponsiveContainer, Tooltip } from 'recharts'
import type { Slot } from '../briefEvidence'
import { briefCopy } from '../briefCopy'
import type { Locale } from '../i18n'
import { useFetch } from '../hooks/useFetch'
import { BriefWeather, WeatherDetails, WeatherFinding } from './BriefWeather'
import type { Focus } from '../reportFocus'
import { weatherHours } from './briefWeatherData'

const colors = {actual:'#bf510d', published:'#255ec4', tepco:'#7552b0', under:'#276692', over:'#a45227'}
const series = ['actual','published','tepco'] as const
export const hourText = (h:number) => String(h).padStart(2,'0')+':00'
const tick = { fontSize:11, fill:'#495e6a' }
const margin = {top:8, right:12, left:0, bottom:0}
export const fmt = (v:number, locale:Locale, sign=false) => v.toLocaleString(locale,{maximumFractionDigits:1, signDisplay:sign?'exceptZero':'auto'})

interface Props {
  date: string
  actualStatus: 'finalized' | 'provisional' | 'unknown'
  slots: (Slot|null)[]
  locale: Locale
  worst: Slot
  best: Slot
  focus: Focus|null
  demandNote?: ReactNode
}

export function BriefDayChart({date, actualStatus, slots, locale, worst, best, demandNote,focus}: Props) {
  const w=briefCopy[locale], [hour,setHour]=useState(worst.hour)
  const {data} = useFetch<unknown>(date >= '2026-12-22' ? import.meta.env.BASE_URL+'reports/weather/'+date+'.json' : null)
  const weather = useMemo(() => weatherHours(data, date, slots)?.map(r=>({...r,time:hourText(r.hour)})), [data,date,slots])
  const pick=slots[hour]
  const partial=slots.some(r=>r===null)
  const rows=slots.map((r,h)=>({actual:r?.actual??null,published:r?.published??null,tepco:r?.tepco??null,error:r?.error??null,time:hourText(h)}))
  const names={actual:w.actual,published:w.champion,tepco:w.tepco}
  const axis={tickLine:false,axisLine:false,tick, width:54}
  const x={dataKey:'time', ticks:['00:00','04:00','08:00','12:00','16:00','20:00','23:00'],tickLine:false,axisLine:false,tick,minTickGap:12}
  // The weather and error bars use 24 bands. Inset the point scale by half
  // a band so the line, ticks, hover targets and guides share their centres.
  const plotMargin=weather ? {...margin,right:36} : margin
  const [width,setWidth]=useState(0)
  const inset=weather ? Math.max(0,Math.round(width)-axis.width-plotMargin.right)/(2*rows.length) : 6
  const guide=weather && <ReferenceLine x={hourText(hour)} stroke="#526571" strokeDasharray="3 3"/>
  const onPoint=(e:{activeLabel?:string|number})=>{
    const h=Number(String(e.activeLabel).split(':')[0]);if(Number.isInteger(h)&&(slots[h]||weather?.[h]))setHour(h)
  }
  const tooltipValue=(v:unknown)=>typeof v==='number'?fmt(v,locale)+' MW':'—'
  return <figure className="brief-figure" aria-labelledby="ops-demand-title">
    <div className="brief-figure-head"><h2 id="ops-demand-title">{w.demand}</h2>
      <div className="brief-legend">{series.map((k,i)=><span key={k}><i style={{borderTopColor:colors[k],borderTopStyle:i===2?'dashed':i===1?'dotted':'solid'}}/>{names[k]}</span>)}</div>
    </div>
    {demandNote}
    <div className="brief-axis-title">MW</div>
    <div className="brief-curve" role="group" aria-label={w.demand}>
      <ResponsiveContainer width="100%" height="100%" onResize={setWidth}><LineChart data={rows} margin={plotMargin} onMouseMove={weather ? onPoint : undefined} onClick={onPoint} accessibilityLayer>
        <CartesianGrid vertical={false} stroke="#dbe4e9" strokeDasharray="3 4"/>
        <XAxis {...x} padding={{left:inset,right:inset}}/><YAxis {...axis} domain={['auto','auto']} tickCount={4} tickFormatter={v=>fmt(Number(v),locale)}/>
        <Tooltip cursor={!weather} formatter={tooltipValue} contentStyle={{fontSize:12}}/>
        {guide}
        {series.map((k,i)=><Line key={k} type="linear" dataKey={k} name={names[k]} stroke={colors[k]} strokeWidth={i===0?2.6:2}
          strokeDasharray={i===2?'7 4':i===1?'2 2':undefined} dot={partial?{r:2}:false} activeDot={{r:4}} connectNulls={false} isAnimationActive={false}/>)}
      </LineChart></ResponsiveContainer>
    </div>
    {weather && <BriefWeather rows={weather} active={hourText(hour)} x={x} axis={axis} locale={locale} onPoint={onPoint}/>}
    {weather && focus && <WeatherFinding rows={weather} focus={focus} locale={locale} date={date}/>}
    <div className="brief-error-head"><h3>{w.errors}</h3><span>{w.errorBasis}</span></div>
    <div className="brief-bars" role="group" aria-label={w.errors}>
      <ResponsiveContainer width="100%" height="100%"><BarChart data={rows} margin={plotMargin} onMouseMove={weather ? onPoint : undefined} onClick={onPoint} accessibilityLayer>
        <CartesianGrid vertical={false} stroke="#e1e8eb" strokeDasharray="3 4"/><XAxis {...x}/>
        <YAxis {...axis} domain={[(min:number)=>Math.min(0,min),(max:number)=>Math.max(0,max)]} tickCount={3} tickFormatter={v=>fmt(Number(v),locale)}/>
        <Tooltip cursor={!weather} formatter={tooltipValue} contentStyle={{fontSize:12}}/><ReferenceLine y={0} stroke="#546576"/>
        <Bar dataKey="error" name={w.errors} maxBarSize={23} isAnimationActive={false}>{rows.map(r=><Cell key={r.time} fill={(r.error??0)<0?colors.under:colors.over}/>)}</Bar>
        {guide}
      </BarChart></ResponsiveContainer>
    </div>
    <figcaption>
      <div className="brief-inspect"><label>{w.selectedHour} <select value={hour} onChange={e=>setHour(Number(e.target.value))}>
        {slots.map((r,h)=>(r||weather) && <option key={h} value={h}>{hourText(h)} JST</option>)}</select></label>
        <span>{w.nearest}: <button type="button" title={w.first} onClick={()=>setHour(best.hour)}>{hourText(best.hour)} ({fmt(best.error,locale,true)} MW)</button></span>
      </div>
      <div className="brief-readout" aria-live="polite">
        {series.map(k=><span key={k}>{names[k]} <b>{pick ? fmt(pick[k],locale)+' MW' : '—'}</b></span>)}
        <span>{w.errors} <b>{pick ? fmt(pick.error,locale,true)+' MW' : '—'}</b></span>
        {weather && <span>{w.observed}: {w[actualStatus]}</span>}
        {pick && <a href={'#ops-v8-row-point/'+hourText(hour)}>{w.evidence}</a>}
      </div>
      {weather && <WeatherDetails rows={weather} hour={hour} locale={locale}/>}
    </figcaption>
  </figure>
}
