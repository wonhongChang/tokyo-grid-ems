import test from 'node:test'
import assert from 'node:assert/strict'
import {dailyFocus,reportContext} from '../src/reportFocus.ts'
import {turningContext} from '../src/reportFindings.ts'

const curve=()=>Array.from({length:24},(_,hour)=>point(hour,35000,35000))
function point(hour,actual,published) {
  return {hour,actual,published,error:Math.round(10*(published-actual))/10,tepco:actual,tepcoError:0}
}
const focus=(p,check=false)=>dailyFocus(p,p.reduce((s,r)=>s+Math.abs(r.error),0)/24,0,check)
test('signed level and change are distinct: Dec 21 and Dec 22 hourly examples',()=>{
  const p=curve()
  p[9]=point(9,49810,45169.9)
  p[10]=point(10,50220,45009.8)
  const a=focus(p)
  assert.deepEqual([a.kind,a.worst.hour,a.worst.error,a.demand,a.forecast,a.changeGap],
    ['opposite',10,-5210.2,410,-160.1,-570.1])
  const q=curve()
  q[11]=point(11,43010,44867.3)
  q[12]=point(12,39910,41790)
  const b=focus(q)
  assert.deepEqual([b.kind,b.worst.hour,b.worst.error,b.demand,b.forecast,b.changeGap],
    ['level',12,1880,-3100,-3077.3,22.7])
})
test('quiet depends on both error scales and checks, not a win against TEPCO',()=>{
  const p=curve().map(s=>point(s.hour,35000,34700))
  assert.equal(focus(p).kind,'steady')
  assert.equal(focus(p,true).kind,'run')
  p[0]=point(0,35000,33000)
  assert.equal(focus(p).kind,'run')
  assert.equal(focus(p).peak,null)
  assert.equal(focus(p).prev,undefined)
  assert.equal(focus(p.slice(1)),null)
  assert.equal(dailyFocus(p,300,0,false),null)
  p[0].error=2000
  assert.equal(focus(p),null)
})
test('a large part of the miss can arise on a ramp even if both curves rose or both fell',()=>{
  for (const sign of [-1,1]) {
    const p=curve()
    p[7]=point(7,35000,35000+sign*350.4)
    p[8]=point(8,35000+sign*2980,35000+sign*1754.9)
    const event=focus(p)
    assert.equal(event.kind,'ramp')
    assert.equal(event.changeGap,-sign*1575.5)
  }
})
test('calendar, complete windows and pre-hour revision stay bound to the saved report',()=>{
  const days=Array.from({length:32},(_,i)=>{
    const date=new Date(Date.UTC(2026,11,22-i)).toISOString().slice(0,10)
    const time=date+'T23:59:00+09:00'
    return {date,mae:i,createdAt:time,generatedAt:time,fingerprint:'sha256:'+'a'.repeat(64)}
  })
  const d=days[0]
  d.mae=900
  d.business=true
  days[1].business=false
  d.revision={hour:12,firstAt:d.date+'T01:52:26+09:00',lastAt:d.date+'T11:27:17+09:00',
    firstMw:41434.1,lastMw:42208.5}
  const report={date:d.date,generatedAt:d.generatedAt,inputSnapshot:{createdAt:d.createdAt,fingerprint:d.fingerprint},
    performance:{modelMaeMw:900},operationsBrief:{actualStatus:'finalized'}}
  const get=()=>reportContext({version:1,days},report,{worst:{hour:12,actual:39910}})
  const a=get()
  assert.deepEqual([a.week,a.month,a.calendar,a.revision.before,a.revision.after],[4,15.5,'return',1524.1,2298.5])
  d.revision.lastAt=d.date+'T12:00:00+09:00'
  assert.equal(get().revision,null)
  days[10].generatedAt='2026-12-25T00:00:00Z'
  assert.equal(get().month,null)
  assert.equal(get().week,4)
  days.splice(2,1)
  assert.equal(get().week,null)
  report.inputSnapshot.fingerprint='bad'
  assert.equal(get(),null)
})
test('a reversal is not necessarily a worse miss, and an unsupported delta cannot be narrated',()=>{
  const p=curve()
  p[14]=point(14,38690,39689.8)
  p[15]=point(15,38840,38730)
  const id='change/14:00→15:00'
  const note=['details',{id:'luna'},['a',{href:'#row-'+id},'test']]
  const delta=(k,v)=>['td',{'data-field':k},String(v)]
  const group=['details',{id:'change'},['tr',{id:'row-'+id,'data-id':id},delta('actualDelta',150),delta('publishedDelta',-959.8)]]
  const c=turningContext([group],note,p)
  assert.equal(c.a.error,999.8)
  assert.equal(c.b.error,-110)
  p[15].published+=1
  assert.equal(turningContext([group],note,p),null)
})
