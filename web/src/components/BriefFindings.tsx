import type { Locale } from '../i18n'
import type { Band } from '../reportFindings'
import { bandContrast, largestRise, missCluster, priorComparison, vintageContext } from '../reportFindings'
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

export function DayReading({locale, bands, prior, cluster}: {locale:Locale; bands:Band[];
  prior:ReturnType<typeof priorComparison>; cluster:ReturnType<typeof missCluster>}) {
  const contrast=bandContrast(bands), n=(v:number)=>fmt(v,locale)
  let headline=''
  if (contrast?.kind==='split') {
    const a=windowText(contrast.low.key), b=windowText(contrast.high.key)
    headline={
      ko:`시간대 평균으로 보면 ${a}시에는 Champion이, ${b}시에는 TEPCO가 실측에 더 가까웠습니다.`,
      ja:`${a}時はChampion、${b}時はTEPCOのほうが平均誤差は小さくなりました。`,
      en:`Champion was closer on average at ${a} JST; TEPCO was closer at ${b} JST.`,
    }[locale]
  } else if (contrast?.kind==='sweep') {
    const b=windowText(contrast.widest.key), m=contrast.winner
    headline={
      ko:`다섯 시간대 모두 ${m}의 평균 오차가 더 작았습니다. 평균 오차 차이가 가장 컸던 구간은 ${b}시였습니다.`,
      ja:`五つの時間帯すべてで${m}の平均誤差が小さく、差が最も開いたのは${b}時でした。`,
      en:`${m} had the smaller average miss in all five periods. The largest gap in accuracy was at ${b} JST.`,
    }[locale]
  }
  let comparison=''
  if (prior) {
    const {previous:p,today:t}=prior, a=n(p), b=n(t)
    comparison={
      ko:`Champion의 일간 MAE는 전일 ${a} MW에서 이날 ${b} MW로 ${t<p?'줄었습니다':t>p?'늘었습니다':'같았습니다'}.`,
      ja:`Championの日別MAEは前日の${a} MWに対し、この日は${b} MW${t<p?'に縮小しました':t>p?'に拡大しました':'で変わりませんでした'}。`,
      en:`Champion’s daily MAE ${t<p?'fell':t>p?'rose':'was unchanged'}, from ${a} MW the previous day to ${b} MW.`,
    }[locale]
  }
  let event=''
  if (cluster) {
    const h=hourText(cluster.start)+'–'+hourText(cluster.end), range=n(cluster.min)+'–'+n(cluster.max)+' MW'
    event={
      ko:`절대오차가 가장 큰 세 시간은 ${h}에 이어졌습니다. 모두 실측보다 ${range} ${cluster.over?'높게':'낮게'} 예측했습니다.`,
      ja:`誤差の大きい上位3時刻は${h}に集中し、いずれも実績を${range}${cluster.over?'上回りました':'下回りました'}。`,
      en:`The three largest misses were consecutive, ${h} JST. All were ${range} ${cluster.over?'above':'below'} actual demand.`,
    }[locale]
  }
  if (!headline && !comparison && !event) return null
  return <div className="brief-day-reading" aria-label={words[locale].heading}>
    {headline && <p className="brief-lead">{headline}</p>}
    {(comparison || event) && <p>{[comparison,event].filter(Boolean).join(' ')}</p>}
  </div>
}

export function BandFigure({rows,locale}: {rows:Band[];locale:Locale}) {
  if (!rows.length) return null
  const w=words[locale], scale=Math.max(1,...rows.flatMap(r=>[r.champion,r.tepco]))
  return <figure className="brief-periods"><figcaption><h2>{w.bands}</h2><p>{w.basis}</p></figcaption>
    <table><caption className="brief-unit">{w.measure}</caption>
      <thead><tr><th scope="col">{w.period}</th><th scope="col">Champion</th><th scope="col">TEPCO</th></tr></thead>
      <tbody>{rows.map(r=><tr key={r.key}><th scope="row"><a href={ref('band/'+r.key)}>{windowText(r.key)}</a></th>
        {[r.champion,r.tepco].map((v,i)=><td key={i}><span>{fmt(v,locale)}</span>
          <i aria-hidden="true" style={{width:(100*v/scale)+'%'}}/></td>)}</tr>)}</tbody>
    </table></figure>
}

export function DemandNote({rise,locale}: {rise:ReturnType<typeof largestRise>;locale:Locale}) {
  if (!rise) return null
  const h=hourText(rise.start)+'–'+hourText(rise.end), value=fmt(rise.delta,locale)+' MW'
  return <p className="brief-demand-note"><a href={ref(rise.id)}>{h}</a>{{
    ko:`에 실측 수요가 ${value} 늘었습니다. 이날 가장 큰 시간당 상승폭입니다.`,
    ja:`の需要実績は${value}増加し、この日最大の1時間の伸びとなりました。`,
    en:` JST recorded the day’s largest hourly rise in actual demand: ${value}.`,
  }[locale]}</p>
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
