import type { Locale } from '../i18n'
import type { Band } from '../reportFindings'
import { bandContrast, largestRise, priorComparison, turningContext, vintageContext } from '../reportFindings'
import type { Focus, Context } from '../reportFocus'
import { fmt, hourText } from './BriefDayChart'

const words = {
  ko: {bands:'시간대에 따라 달랐던 예측 정확도', basis:'같은 시간대의 최종 공개 예측과 실측. 막대가 짧을수록 평균 오차가 작습니다.',
    period:'대상 시간 (JST)', measure:'평균 절대오차 (MW)', evidence:'근거 보기', heading:'이날의 특징'},
  ja: {bands:'時間帯別に見る予測精度', basis:'各時間帯の最終公表値と実績を比較しています。棒が短いほど平均のずれが小さいことを示します。',
    period:'対象時間帯（日本時間）', measure:'平均絶対誤差（MW）', evidence:'根拠を見る', heading:'この日のポイント'},
  en: {bands:'Accuracy by time of day', basis:'Final published forecasts against actuals for the same hours. Shorter bars mean smaller average misses.',
    period:'Hours (JST)', measure:'Mean absolute error (MW)', evidence:'View evidence', heading:'The day in brief'},
}
const windowText=(key:string)=>key.replace('-','–')
const ref=(id:string)=>'#ops-v8-row-'+id

export function DayReading({locale, focus:f}: {locale:Locale; focus:Focus}) {
  const {kind,worst,prev,demand,forecast,start,end,peak}=f
  const n=(v:number)=>fmt(Math.abs(v),locale)+' MW'
  const h=hourText(worst.hour), a=n(f.amount), over=worst.error>0
  const range=hourText(start)+'–'+hourText(end)
  const run=end-start>=3 ? {
    ko:`${range}의 ${end-start+1}시간 모두 실측보다 ${over?'높게':'낮게'} 예측했습니다.`,
    ja:`${range}の${end-start+1}時間にわたり、予測は実績を${over?'上回り':'下回り'}続けました。`,
    en:`The forecast stayed ${over?'above':'below'} demand for ${end-start+1} straight hours (${range} JST).`,
  }[locale] : ''
  const miss={
    ko:`${h}에 수요를 ${a} ${over?'과대':'과소'}예측했습니다.`,
    ja:`${h}の予測は実績を${a}${over?'上回りました':'下回りました'}。`,
    en:`At ${h} JST the forecast was ${a} ${over?'above':'below'} demand.`,
  }[locale]
  const pair=prev && hourText(prev.hour)+'–'+h
  let lead=miss, detail=run
  if (kind==='steady' || kind==='exact') {
    const limit=Math.ceil(f.maxPct*10)/10
    lead={
      ko:`24시간 내내 예측이 안정적이었습니다. 시간별 오차는 모두 실측 수요의 ${limit}% 이내였습니다.`,
      ja:`一日を通じて予測は安定し、各時刻の誤差は実績の${limit}%以内に収まりました。`,
      en:`The forecast tracked demand closely all day. Every hourly error was within ${limit}% of actual demand.`,
    }[locale]
    detail=peak && peak.actual.hour===peak.forecast.hour ? {
      ko:`수요가 가장 높았던 ${hourText(peak.actual.hour)}도 정확히 짚었습니다.`,
      ja:`需要のピーク時刻も予測どおり${hourText(peak.actual.hour)}でした。`,
      en:`Both curves peaked at ${hourText(peak.actual.hour)} JST.`,
    }[locale] : ''
  } else if (kind==='level') {
    lead={
      ko:`수요 ${demand>0?'상승':'하락'}폭은 비슷하게 예측했지만, ${h}에도 예측값은 실측보다 ${a} ${over?'높았습니다':'낮았습니다'}.`,
      ja:`需要の${demand>0?'増加':'減少'}幅はほぼ予測どおりでしたが、${h}も予測は実績を${a}${over?'上回りました':'下回りました'}。`,
      en:`The forecast closely tracked the ${demand>0?'rise':'fall'}, but was still ${a} ${over?'above':'below'} demand at ${h} JST.`,
    }[locale]
    detail={
      ko:`${pair}에 실제 수요는 ${n(demand)}, 공개 예측선은 ${n(forecast)} ${demand>0?'올랐습니다':'내렸습니다'}. 이미 ${hourText(prev.hour)}에 ${n(prev.error)} ${over?'과대':'과소'}예측한 상태였습니다.`,
      ja:`${pair}の${demand>0?'増加':'減少'}幅は実績が${n(demand)}、公表予測が${n(forecast)}でした。${hourText(prev.hour)}の時点ですでに予測は実績を${n(prev.error)}${over?'上回って':'下回って'}いました。`,
      en:`From ${pair} JST demand ${demand>0?'rose':'fell'} by ${n(demand)} and the published curve by ${n(forecast)}. The forecast was already ${n(prev.error)} too ${over?'high':'low'} at ${hourText(prev.hour)}.`,
    }[locale]
  } else if (kind==='opposite') {
    lead={
      ko:`${pair}에 수요는 ${n(demand)} ${demand>0?'늘었지만':'줄었지만'} 공개 예측선은 ${n(forecast)} ${forecast>0?'올랐습니다':'내렸습니다'}. ${miss}`,
      ja:`${pair}に需要は${n(demand)}${demand>0?'増え':'減り'}ましたが、公表予測は逆に${n(forecast)}${forecast>0?'増え':'減り'}ました。${miss}`,
      en:`From ${pair} JST demand ${demand>0?'rose':'fell'} by ${n(demand)} while the published curve ${forecast>0?'rose':'fell'} by ${n(forecast)}. ${miss}`,
    }[locale]
    if (prev.error*worst.error>0) detail={
      ko:`직전 ${hourText(prev.hour)}에도 예측은 실측보다 ${n(prev.error)} ${over?'높았습니다':'낮았습니다'}.`,
      ja:`${hourText(prev.hour)}の時点ですでに、予測は実績を${n(prev.error)}${over?'上回って':'下回って'}いました。`,
      en:`At ${hourText(prev.hour)} JST the forecast was already ${n(prev.error)} too ${over?'high':'low'}.`,
    }[locale]
  } else if (kind==='ramp') {
    const short=Math.abs(forecast)<Math.abs(demand)
    lead={
      ko:`${pair} 수요 ${demand>0?'상승':'감소'}폭이 예측보다 ${n(f.changeGap)} ${short?'컸습니다':'작았습니다'}. ${miss}`,
      ja:`${pair}の需要の${demand>0?'増加':'減少'}幅は、予測より${n(f.changeGap)}${short?'大きくなりました':'小さくなりました'}。${miss}`,
      en:`From ${pair} JST demand ${demand>0?'rose':'fell'} by ${n(f.changeGap)} ${short?'more':'less'} than forecast. ${miss}`,
    }[locale]
    detail={
      ko:`실제 수요는 ${n(demand)}, 공개 예측선은 ${n(forecast)} ${demand>0?'올랐습니다':'내렸습니다'}.`,
      ja:`${demand>0?'増加':'減少'}幅は実績が${n(demand)}、公表予測が${n(forecast)}でした。`,
      en:`Actual demand ${demand>0?'rose':'fell'} by ${n(demand)}, compared with ${n(forecast)} on the published curve.`,
    }[locale]
  } else if (kind==='peak') {
    lead={
      ko:`수요가 정점에 달한 ${h}에 예측 오차도 가장 컸습니다. 실측보다 ${a} ${over?'높게':'낮게'} 예측했습니다.`,
      ja:`需要がピークを迎えた${h}に誤差も最大となり、予測は実績を${a}${over?'上回りました':'下回りました'}。`,
      en:`The largest miss coincided with peak demand at ${h} JST. The forecast was ${a} too ${over?'high':'low'}.`,
    }[locale]
  } else if (kind==='run') {
    lead=run
    detail=miss
  } else if (prev) {
    detail={
      ko:`${pair}의 변화량은 실제 수요 ${fmt(demand,locale,true)} MW, 공개 예측 ${fmt(forecast,locale,true)} MW였습니다.`,
      ja:`${pair}の変化量は実績が${fmt(demand,locale,true)} MW、公表予測が${fmt(forecast,locale,true)} MWでした。`,
      en:`From ${pair} JST actual demand changed by ${fmt(demand,locale,true)} MW versus ${fmt(forecast,locale,true)} MW on the published curve.`,
    }[locale]
  }
  return <div className="brief-day-reading" aria-label={words[locale].heading}>
    <p className="brief-lead">{lead}</p>
    {detail && <p>{detail}{run && ['opposite','level','ramp'].includes(kind) && detail!==run && ' '+run}</p>}
  </div>
}

export function ComparisonNote({locale,prior,context}: {locale:Locale;prior:ReturnType<typeof priorComparison>;context:Context}) {
  const values=[prior?.previous,context?.week,context?.month]
  const labels={ja:['前日','直前7日平均','直前30日平均'],ko:['전일','직전 7일 평균','직전 30일 평균'],en:['Previous day','Prior 7-day mean','Prior 30-day mean']}[locale]
  const scores=values.map((v,i)=>v!=null ? labels[i]+' '+fmt(v,locale)+' MW' : '').filter(Boolean)
  if (!scores.length) return null
  return <p className="brief-method"><b>Champion · MAE</b> — {scores.join(' · ')}<br/>{{
    ko:'대상일을 제외한 공개 성적입니다. 날짜별 모델과 발행 조건은 다를 수 있습니다.',
    ja:'当日を除く公表予測の成績です。日によってモデルや発表条件が異なる場合があります。',
    en:'Published results before this date. Models and issue schedules may differ across days.',
  }[locale]}</p>
}

export function RevisionNote({locale,context}: {locale:Locale;context:Context}) {
  const r=context?.revision
  if (!r) return null
  const clock=(s:string)=>new Date(s).toLocaleTimeString(locale,{timeZone:'Asia/Tokyo',hourCycle:'h23',hour:'2-digit',minute:'2-digit',second:'2-digit'})
  const h=hourText(r.hour), a=clock(r.firstAt), b=clock(r.lastAt), v=fmt(r.before,locale)+' MW', w=fmt(r.after,locale)+' MW'
  return <p className="brief-demand-note">{{
    ko:`${h} 수요를 미리 계산한 기록 중 첫 값(${a})과 마지막 값(${b})을 비교하면 절대오차가 ${v}에서 ${w}로 ${r.before>r.after?'줄었습니다':r.before<r.after?'늘었습니다':'같았습니다'}. 계산 시각은 화면 공개 시각과 다를 수 있습니다.`,
    ja:`${h}を対象に、その前に保存された最初（${a}）と最後（${b}）の予測を比べると、絶対誤差は${v}から${w}に${r.before>r.after?'縮小しました':r.before<r.after?'拡大しました':'とどまりました'}。計算時刻は画面の公開時刻とは限りません。`,
    en:`For ${h} JST, absolute error ${r.before>r.after?'fell':r.before<r.after?'rose':'was unchanged'} from ${v} to ${w} between the first (${a}) and last (${b}) saved pre-hour calculations. These are not confirmed publication times.`,
  }[locale]}</p>
}

export function BandFigure({rows,locale}: {rows:Band[];locale:Locale}) {
  if (!rows.length) return null
  const w=words[locale], scale=Math.max(1,...rows.flatMap(r=>[r.champion,r.tepco]))
  const c=bandContrast(rows)
  const split=c?.kind==='split' && {
    ko:`평균 오차 기준으로 Champion이 가장 앞선 구간은 ${windowText(c.low.key)}시, TEPCO가 가장 앞선 구간은 ${windowText(c.high.key)}시입니다.`,
    ja:`平均誤差の差が最も大きかったのは、Championが優位な時間帯では${windowText(c.low.key)}時、TEPCOが優位な時間帯では${windowText(c.high.key)}時です。`,
    en:`Champion’s largest MAE advantage was at ${windowText(c.low.key)} JST and TEPCO’s at ${windowText(c.high.key)} JST.`,
  }[locale]
  return <figure className="brief-periods"><figcaption><h2>{w.bands}</h2><p>{w.basis}</p></figcaption>
    <table><caption className="brief-unit">{w.measure}</caption>
      <thead><tr><th scope="col">{w.period}</th><th scope="col">Champion</th><th scope="col">TEPCO</th></tr></thead>
      <tbody>{rows.map(r=><tr key={r.key}><th scope="row"><a href={ref('band/'+r.key)}>{windowText(r.key)}</a></th>
        {[r.champion,r.tepco].map((v,i)=><td key={i}><span>{fmt(v,locale)}</span>
          <i aria-hidden="true" style={{width:(100*v/scale)+'%'}}/></td>)}</tr>)}</tbody>
    </table>{split && <p className="brief-method">{split}</p>}</figure>
}

export function DemandNote({rise,focus,locale}: {rise:ReturnType<typeof largestRise>;focus:Focus|null;locale:Locale}) {
  const peak=focus?.peak
  if (!rise && !peak) return null
  const peakText=peak && peak.actual.hour!==peak.forecast.hour && {
    ko:`실측 피크는 ${hourText(peak.actual.hour)}, 공개 예측의 피크는 ${hourText(peak.forecast.hour)}였습니다. 두 최고 수요량의 차이(예측−실측)는 ${fmt(peak.difference,locale,true)} MW입니다.`,
    ja:`ピーク時刻は実績が${hourText(peak.actual.hour)}、公表予測が${hourText(peak.forecast.hour)}でした。最大需要の差（予測−実績）は${fmt(peak.difference,locale,true)} MWです。`,
    en:`Demand peaked at ${hourText(peak.actual.hour)} JST and the public forecast at ${hourText(peak.forecast.hour)} JST. The difference between maxima (forecast minus actual) was ${fmt(peak.difference,locale,true)} MW.`,
  }[locale]
  return <p className="brief-demand-note">{rise && <><a href={ref(rise.id)}>{hourText(rise.start)}–{hourText(rise.end)}</a>{{
    ko:`에 실측 수요가 ${fmt(rise.delta,locale)} MW 늘었습니다. 이날 가장 큰 시간당 상승폭입니다.`,
    ja:`の需要実績は${fmt(rise.delta,locale)} MW増加し、この日最大の1時間の伸びとなりました。`,
    en:` JST recorded the day’s largest hourly rise in actual demand: ${fmt(rise.delta,locale)} MW.`,
  }[locale]}</>} {peakText}</p>
}

export function TurningReading({context,locale}: {context:NonNullable<ReturnType<typeof turningContext>>;locale:Locale}) {
  const {id,a,b,demand,forecast}=context
  const mw=(v:number)=>fmt(v,locale,true)+' MW'
  const gap=Math.abs(b.error)-Math.abs(a.error)
  const change={
    ko:gap>0?'절대오차는 커졌습니다.':gap<0?'방향은 반대였지만 절대오차는 작아졌습니다.':'절대오차는 같았습니다.',
    ja:gap>0?'絶対誤差は拡大しました。':gap<0?'動きは逆でも絶対誤差は縮小しました。':'絶対誤差は変わりませんでした。',
    en:gap>0?'The absolute miss grew.':gap<0?'Despite opposite movements, the absolute miss shrank.':'The absolute miss was unchanged.',
  }[locale]
  return <p><a href={ref(id)}>{hourText(a.hour)}–{hourText(b.hour)}</a> · {{
    ko:`수요 변화 ${mw(demand)}, 공개 예측선 변화 ${mw(forecast)}. ${change} 두 시간의 예측 오차는 ${mw(a.error)} → ${mw(b.error)}입니다.`,
    ja:`需要の変化は${mw(demand)}、公表予測の変化は${mw(forecast)}でした。${change}予測誤差は${mw(a.error)} → ${mw(b.error)}です。`,
    en:`Demand changed by ${mw(demand)} versus ${mw(forecast)} on the published curve. ${change} Signed errors: ${mw(a.error)} → ${mw(b.error)}.`,
  }[locale]}</p>
}

export function NextCheck({focus,locale}: {focus:Focus;locale:Locale}) {
  const h=hourText(focus.worst.hour), p=focus.prev && hourText(focus.prev.hour)
  if (focus.kind==='level') return <p>{{
    ko:`${h}의 변화폭보다 ${p}부터 벌어진 수요 수준 차이를 먼저 확인하세요. 각 시간의 시작 전에 계산한 예측에서도 같은 차이가 있었는지 비교하세요.`,
    ja:`${h}の変化幅よりも、${p}ですでに生じていた水準のずれに注目してください。各時刻の直前に作成した予測でも同じ傾向だったか確認します。`,
    en:`Check the level gap already present at ${p} before investigating the change into ${h}. Compare the last forecasts made before each target hour.`,
  }[locale]}</p>
  if (focus.kind==='opposite') return <p>{{
    ko:`${p}와 ${h}를 함께 예측한 발행본에서도 수요 변화 방향이 반대였는지 확인하세요. 최종 공개선에는 서로 다른 시각에 만든 예측이 섞일 수 있습니다.`,
    ja:`${p}と${h}を同時に予測した記録でも、変化の方向が実績と逆だったか確認してください。公表値は時刻ごとに作成時点が異なる場合があります。`,
    en:`Check whether a single forecast covering both ${p} and ${h} also missed the direction. The final curve can combine different issue times.`,
  }[locale]}</p>
  return null
}

export function VintageReading({context,locale}: {context:NonNullable<ReturnType<typeof vintageContext>>;locale:Locale}) {
  const {selected,first,last,counter}=context, e=(v:number)=>fmt(v,locale)+' MW', h=hourText(selected.hour)
  const same=hourText(first)+'–'+hourText(last), a=e(selected.published), b=e(selected.latest)
  const stamp=new Date(selected.run).toLocaleString(locale,{timeZone:'Asia/Tokyo',hour12:false})+' JST'
  return <div className="brief-vintage"><p>{{
    ko:`${h}의 절대오차는 공개 예측 ${a}, 사후 재계산 ${b}였습니다.`,
    ja:`${h}の絶対誤差は、公表予測が${a}、事後の再計算値が${b}でした。`,
    en:`At ${h} JST the published forecast missed by ${a}; the retrospective recalculation missed by ${b}.`,
  }[locale]}{' '}{last>first && {
    ko:`같은 재계산과 비교하면 ${same}의 모든 시간에 공개 예측이 더 가까웠습니다.`,
    ja:`同じ再計算値と比べると、${same}の各時刻で公表予測のほうが実績に近い結果でした。`,
    en:`Against that same recalculation, the published forecast was closer every hour from ${same} JST.`,
  }[locale]}{' '}<a href={ref(selected.id)}>{words[locale].evidence}</a></p>
    {counter && <p><a href={ref(counter.id)}>{hourText(counter.hour)}</a>{{
      ko:`에는 반대였습니다. 공개 예측의 절대오차는 ${e(counter.published)}, 재계산은 ${e(counter.latest)}였습니다.`,
      ja:`は逆に、絶対誤差が公表予測の${e(counter.published)}に対し、再計算値は${e(counter.latest)}でした。`,
      en:` JST was a counterexample: the published miss was ${e(counter.published)}, versus ${e(counter.latest)} for the recalculation.`,
    }[locale]}</p>}
    <small>{{
      ko:`재계산 기록: ${stamp}. 각 대상시간 전에 발행된 두 예측의 비교가 아닙니다.`,
      ja:`再計算の記録日時：${stamp}。対象時刻の前に発表された予測同士の比較ではありません。`,
      en:`Recalculation recorded at ${stamp}. These are not two forecasts issued before the target hour.`,
    }[locale]}</small></div>
}
