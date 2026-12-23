import { useState } from 'react'
import { Bar, CartesianGrid, ComposedChart, Line, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis, type XAxisProps, type YAxisProps } from 'recharts'
import type { Locale } from '../i18n'
import { briefCopy } from '../briefCopy'
import { weatherCopy } from './briefWeatherCopy'
import { weatherSummary, type WeatherHour } from './briefWeatherData'
import type { Focus } from '../reportFocus'

const fields = ['observedC', 'forecastC', 'sunMinutes'] as const
const colors = { observedC: '#b0371a', forecastC: '#ce6417', sunMinutes: '#efb620' }
const temperature = (n: number, locale: Locale, signed = false) =>
  n.toLocaleString(locale, {maximumFractionDigits: 2, signDisplay: signed ? 'exceptZero' : 'auto'}) + ' °C'
const sunshine = (n: number, locale: Locale) =>
  n.toLocaleString(locale, {maximumFractionDigits: 1}) + (locale === 'en' ? ' ' : '') + weatherCopy[locale].unit

type WeatherProps = {
  rows: (WeatherHour & {time: string})[]
  locale: Locale
  active: string
  x: XAxisProps
  axis: YAxisProps
  onPoint: (e: {activeLabel?: string | number}) => void
}

export function BriefWeather({rows, locale, active, axis, x, onPoint}: WeatherProps) {
  const c = weatherCopy[locale]
  const stats = weatherSummary(rows)
  const [shown, setShown] = useState({observedC: true, forecastC: true, sunMinutes: true})
  const counts = {observedC: stats.observed, forecastC: stats.forecast, sunMinutes: stats.sunshine}
  const activeFields = fields.filter(key => counts[key] && shown[key])
  const hasTemp = !!(stats.observed || stats.forecast)
  const temp = (n: number) => temperature(n, locale)
  return <section className="brief-weather" aria-labelledby="ops-weather-title">
    <div className="brief-figure-head">
      <h3 id="ops-weather-title">{c.title}</h3>
      <div className="brief-legend">
        {fields.map(key =>
          <button key={key} type="button" aria-pressed={!!counts[key] && shown[key]}
            disabled={!counts[key] || (activeFields.length === 1 && shown[key])}
            onClick={() => setShown({...shown, [key]: !shown[key]})}>
            <i className={key} style={{color: colors[key]}}/>{c[key]}
            <small>{counts[key]}/24</small>
          </button>)}
      </div>
    </div>
    <div className="brief-weather-units"><span>{hasTemp && '°C'}</span><span>{!!stats.sunshine && c.unit}</span></div>
    <div className="brief-weather-chart" role="group" aria-label={c.title}>
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={rows} margin={{top: 8, right: 6, left: 0, bottom: 0}}
          onMouseMove={onPoint} onClick={onPoint} accessibilityLayer>
          <CartesianGrid vertical={false} stroke="#dbe4e9" strokeDasharray="3 4"/>
          <XAxis {...x}/>
          <YAxis {...axis} tick={hasTemp ? axis.tick : false} includeHidden domain={['auto','auto']} tickCount={4}/>
          <YAxis {...axis} yAxisId="sun" orientation="right" width={30} tick={stats.sunshine ? axis.tick : false}
            domain={[0, 60]} ticks={[0, 20, 40, 60]}/>
          <Tooltip cursor={false} contentStyle={{fontSize: 12}} itemStyle={{color: '#1d3742'}} formatter={(v, _name, item) =>
            item.dataKey === 'sunMinutes' ? sunshine(Number(v), locale) : temp(Number(v))}/>
          <Bar dataKey="sunMinutes" yAxisId="sun" hide={!shown.sunMinutes} name={c.sunMinutes}
            fill={colors.sunMinutes} fillOpacity={0.48} maxBarSize={23} isAnimationActive={false}/>
          {shown.sunMinutes && rows.filter(r => r.sunMinutes === 0).map(r =>
            <ReferenceDot key={r.time} yAxisId="sun" x={r.time} y={0} r={2.5} fill="#bc8100" stroke="none"/>)}
          <Line dataKey="observedC" hide={!shown.observedC} name={c.observedC} stroke={colors.observedC} strokeWidth={2.5}
            dot={stats.observed < 24 ? {r: 2} : false} connectNulls={false} isAnimationActive={false}/>
          <Line dataKey="forecastC" hide={!shown.forecastC} name={c.forecastC} stroke={colors.forecastC} strokeWidth={2}
            strokeDasharray="5 4" dot={{r: 3, strokeWidth: 2, strokeDasharray: 'none', fill: '#fff'}} connectNulls={false} isAnimationActive={false}/>
          <ReferenceLine x={active} stroke="#526571" strokeDasharray="3 3"/>
        </ComposedChart>
      </ResponsiveContainer>
    </div>
    <div className="brief-readout">
      {stats.low !== null && stats.high !== null && <>
        <span>{c.low} <b>{temp(stats.low)}</b></span>
        <span>{c.high} <b>{temp(stats.high)}</b></span>
        <span>{c.range} <b>{temp(stats.high - stats.low)}</b></span>
      </>}
      {stats.minutes !== null && <span>{c.total} <b>{sunshine(stats.minutes, locale)}</b></span>}
    </div>
    <p className="brief-method">{c.basis}</p>
  </section>
}

export function WeatherFinding({rows,focus,locale,date}: {rows:WeatherHour[];focus:Focus;locale:Locale;date:string}) {
  const {hour,error}=focus.worst
  const r=rows[hour], before=rows[hour-1]
  if (focus.kind==='steady' || focus.kind==='exact' || !before || r.observedC===null || before.observedC===null) return null
  const time=(h:number)=>String(h).padStart(2,'0')+':00', h=time(hour)
  const window=time(hour-1)+'–'+h
  const t=temperature(before.observedC,locale)+' → '+temperature(r.observedC,locale)
  const mw=(v:number)=>v.toLocaleString(locale,{maximumFractionDigits:1,signDisplay:'exceptZero'})+' MW'
  const available=r.forecastC!==null && r.issuedAt && Date.parse(r.issuedAt)<Date.parse(date+'T'+h+':00+09:00')
  const c=weatherCopy[locale]
  const extra=[available && {ko:'시간 시작 전 예보',ja:'対象時刻前の予報',en:'Pre-hour forecast'}[locale]+' '+temperature(r.forecastC!,locale),
    r.sunMinutes!==null && c.sunMinutes+' '+sunshine(r.sunMinutes,locale)+' ('+{ko:'사후 관측',ja:'事後の観測',en:'observed afterward'}[locale]+')'].filter(Boolean)
  return <p className="brief-demand-note">{{
    ko:`${window} 도쿄 관측 기온은 ${t}, 수요 변화는 ${mw(focus.demand)}였습니다. ${h} 예측 오차는 ${mw(error)}입니다. 같은 시간대의 관측만으로 원인을 알 수는 없습니다.`,
    ja:`${window}の東京の観測気温は${t}、需要の変化は${mw(focus.demand)}でした。${h}の予測誤差は${mw(error)}です。同じ時間帯の観測だけでは原因を特定できません。`,
    en:`${window} JST: observed Tokyo temperature ${t}; demand change ${mw(focus.demand)}. The forecast error at ${h} was ${mw(error)}. The timing alone does not establish a cause.`,
  }[locale]}{extra.length>0 && <> {h} · {extra.join(' · ')}</>}</p>
}

export function WeatherDetails({rows, hour, locale}: {rows: WeatherHour[]; hour: number; locale: Locale}) {
  const r = rows[hour], c = weatherCopy[locale], stats = weatherSummary(rows)
  return <>
    <div className="brief-readout brief-weather-details">
      <span>{c.observedC} <b>{r.observedC === null ? c.empty : temperature(r.observedC, locale)}</b></span>
      <span>{c.forecastC} <b>{r.forecastC === null ? c.unavailable : temperature(r.forecastC, locale)}</b></span>
      {r.errorC !== null && <span>{c.error} <b>{temperature(r.errorC, locale, true)}</b></span>}
      <span>{c.sunMinutes} <b>{r.sunMinutes === null ? c.empty : sunshine(r.sunMinutes, locale)}</b></span>
      {r.issuedAt && <span>{c.issue} <time dateTime={r.issuedAt}>{new Date(r.issuedAt).toLocaleString(locale, {
        timeZone: 'Asia/Tokyo', dateStyle: 'medium', timeStyle: 'medium', hourCycle: 'h23',
      })} JST</time></span>}
    </div>
    <details className="brief-weather-sources">
      <summary>{c.method}</summary>
      <p>{c.note} {c.sunshineNote}</p>
      {stats.mae !== null && stats.maxAbs !== null &&
        <p>{c.error} · {c.pairs}: {stats.paired}/24 · {briefCopy[locale].mae}: {temperature(stats.mae, locale)} · {c.max}: {temperature(stats.maxAbs, locale)}</p>}
      <p>{c.source} · <a href="https://www.jma.go.jp/bosai/amedas/">{c.station}</a> · <a href="https://www.jma.go.jp/bosai/forecast/">{c.jma}</a>. {c.processed}</p>
    </details>
  </>
}
