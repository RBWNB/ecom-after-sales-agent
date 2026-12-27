import test from 'node:test'
import assert from 'node:assert/strict'
import {sample,transition,advice} from '../src/staff/reviews/samples.js'

test('claim precedes review and demo decisions cannot mutate a shop record',()=>{
  const row=sample('review',0)
  assert.throws(()=>transition(row,'approve'))
  assert.throws(()=>transition({...row,demo:false},'claim'))
  const claimed=transition(row,'claim')
  const done=transition(claimed,'approve','已复核')
  assert.equal(done.state,'approved')
  assert.equal(done.history.at(-1).note,'已复核')
  assert.equal(row.history.length,2)
  assert.throws(()=>transition(done,'reject','重复操作'))
})
test('supplement updates the evidence and retains previous opinions',()=>{
  const row=transition(sample('review',1),'claim')
  assert.ok(advice(row).warn)
  assert.throws(()=>transition(row,'request_info','  '))
  const info=transition(row,'request_info','请提供物流凭证')
  assert.throws(()=>transition(info,'approve'))
  const active=transition(info,'supplement')
  assert.equal(active.state,'active')
  assert.ok(active.proof)
  assert.ok(!advice(active).warn)
  assert.equal(active.history.at(-2).note,'请提供物流凭证')
})
test('address approval and rejection are isolated from refund actions',()=>{
  const row=transition(sample('address',1),'claim')
  assert.ok(advice(row).warn)
  assert.throws(()=>transition(row,'request_info','资料不全'))
  assert.throws(()=>transition(row,'reject',''))
  assert.equal(transition(row,'reject','已发货').state,'rejected')
  assert.equal(transition(row,'approve').state,'approved')
})
