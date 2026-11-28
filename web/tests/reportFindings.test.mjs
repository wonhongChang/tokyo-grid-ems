import test from 'node:test'
import assert from 'node:assert/strict'
import { bandContrast, dayBands, largestRise, missCluster, observedPeaks, priorComparison, priorDate, vintageContext } from '../src/reportFindings.ts'

const tag=(name,attrs,...kids)=>[name,attrs,...kids]
const group=(name,rows)=>tag('details',{id:name},tag('table',{},tag('tbody',{},...rows)))
const row=(key,values)=>tag('tr',{id:'row-'+key,'data-id':key},...Object.entries(values).map(([f,v])=>tag('td',{'data-field':f},String(v))))
const hh=h=>String(h).padStart(2,'0')+':00'
const points=Array.from({length:24},(_,hour)=>({hour,actual:500,published:510,tepco:490,error:10,tepcoError:-10}))
const windows=['00-05','06-10','11-15','16-18','19-23']
const rows=windows.map((b,i)=>row('band/'+b,{hours:[6,5,5,3,5][i],modelMaeMw:[31,10,20,15,40][i],tepcoMaeMw:25}))

test('all five disjoint complete bands use their archived MAEs; no partial-day headline',()=>{
  const result=dayBands([group('band',rows)],points), mixed=bandContrast(result)
  assert.equal(result.length,5);assert.equal(mixed.kind,'split')
  assert.equal(mixed.low.key,'06-10');assert.equal(mixed.high.key,'19-23')
  assert.equal(bandContrast(result.map(b=>({...b,tepco:0}))).winner,'TEPCO')
  assert.equal(bandContrast(result.map(b=>({...b,tepco:100}))).winner,'Champion')
  assert.equal(bandContrast(result.map(b=>({...b,tepco:b.champion}))),null)
  for(const r of [rows.slice(1),[row('band/00-05',{hours:5,modelMaeMw:2,tepcoMaeMw:20}),...rows.slice(1)]])
    assert.deepEqual(dayBands([group('band',r)],points),[])
  assert.deepEqual(dayBands([group('band',rows)],points.slice(1)),[])
})
test('no isolated hours, mixed signs or tied cutoff reported as a cluster',()=>{
  const scores=v=>points.map(p=>({...p,error:v[p.hour]??0}))
  assert.deepEqual(missCluster(scores({4:-2,5:-3,6:-4})),{start:4,end:6,over:false,min:2,max:4})
  for(const values of [{2:4,8:3,9:2},{5:-4,6:3,7:-2},{3:2,5:2,6:3,7:4},{}]) assert.equal(missCluster(scores(values)),null)
  assert.equal(missCluster(points.slice(1)),null)
})
test('demand movement needs all adjacent rows; tied observed peaks must all agree',()=>{
  const deltas=points.slice(1).map(p=>row('change/'+hh(p.hour-1)+'→'+hh(p.hour),{actualDelta:p.hour===7?400:5}))
  assert.equal(largestRise([group('change',deltas)],points).end,7)
  assert.equal(largestRise([group('change',deltas.slice(1))],points),null)
  const tied=points.map(p=>({...p,actual:[9,11].includes(p.hour)?600:500})), peaks=tied.filter(p=>p.actual===600).map(p=>row('peak/'+hh(p.hour),{actualPeak:600}))
  assert.deepEqual(observedPeaks([group('peak',peaks)],tied).map(p=>p.hour),[9,11])
  assert.deepEqual(observedPeaks([group('peak',peaks.slice(1))],tied),[])
})
const hash='sha256:'+'a'.repeat(64)
function archive(day,time,mae){
  const names={operationReport:'reports/daily',forecast:'forecast',actual:'actual'}
  return {reportType:'ai_daily_operation_report',language:'ja',timezone:'Asia/Tokyo',date:day,generatedAt:time,availability:'ok',
    performance:{comparableHours:24,modelMaeMw:mae},dataQuality:{comparableHours:24,observedHours:24,fallbackActualHours:0},
    inputSnapshot:{createdAt:time,fingerprint:hash,sources:Object.fromEntries(Object.entries(names).map(([k,dir])=>
      [k,{path:dir+'/'+day+'.json',date:day,exists:true,fingerprint:hash,generatedAt:null}]))}}
}
test('previous calendar day only, known before the selected input cutoff, matching sources and denominators',()=>{
  const prev=archive('2024-02-29','2024-03-01T08:00:00+09:00',500), cur=archive('2024-03-01','2024-03-02T08:00:00+09:00',320)
  assert.equal(priorDate(cur.date),prev.date);assert.equal(priorDate('2026-02-30'),null)
  assert.deepEqual(priorComparison(cur,prev),{previous:500,today:320,date:prev.date})
  for(const change of [
    p=>p.generatedAt='2024-03-02T08:01:00+09:00',p=>p.generatedAt='2024-03-01T07:00:00+09:00',
    p=>p.generatedAt='2024-03-01T08:00',p=>p.date='2024-02-28',p=>p.language='en',p=>p.dataQuality.fallbackActualHours=1,
    p=>p.dataQuality.observedHours=23,p=>p.performance.comparableHours=23,p=>p.inputSnapshot.sources.actual.path='actual/latest.json',
    p=>p.inputSnapshot.sources.forecast.generatedAt='2025-01-01T00:00:00Z',p=>p.inputSnapshot.sources.operationReport.fingerprint=null,
    p=>p.operationsBrief={version:'tokyo-grid-ops/v8',date:p.date,language:p.language,fingerprint:hash,actualStatus:'provisional'},
    p=>p.operationsBrief={version:'tokyo-grid-ops/v8',date:p.date,language:p.language,fingerprint:hash,comparisonBasis:'pre_start'},
  ]){
    const p=structuredClone(prev);change(p);assert.equal(priorComparison(cur,p),null)
  }
})
test('selected vintage, adjacent run and nearest strict counterexample stay on the same saved run and actual',()=>{
  const run='2026-11-27T23:53:00+09:00',asOf='2026-11-28T08:00:00+09:00'
  const note=tag('details',{id:'luna'},tag('a',{href:'#row-vintage/16:00'},'Evidence'))
  const vintage=(h,latest,r=run,a=500)=>row('vintage/'+hh(h),{actual:a,published:510,error:10,run:r,latestError:latest})
  const rows=[vintage(13,-4),vintage(15,30,run,501),vintage(16,-80),vintage(17,20),vintage(18,25),vintage(19,10),vintage(20,2)]
  const calc=r=>vintageContext([group('vintage',r)],note,points,asOf)
  const v=calc(rows);assert.equal(v.selected.latest,80);assert.equal(v.first,16);assert.equal(v.last,18);assert.equal(v.counter.hour,13)
  assert.equal(calc([vintage(16,7)]),null);assert.equal(calc([vintage(16,20,asOf.replace('28','29'))]),null)
  assert.equal(calc([vintage(16,20),vintage(17,22,'2026-11-27T22:00:00+09:00'),vintage(18,30)]).last,16)
  assert.equal(calc([vintage(16,20),vintage(17,10)]).counter,null)
})
