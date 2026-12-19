import test from 'node:test'
import assert from 'node:assert/strict'
import { effectScope, ref } from 'vue'
import { setTimeout as wait } from 'node:timers/promises'
import { liveSource, useLiveAssist } from '../src/liveAssist.js'

test('只处理接入后新的顾客文字，跳过重连回放、排队和系统事件', () => {
  const event = { seq:102, sender_role:'CUSTOMER', event_type:'MESSAGE' }
  const packet = { assist_enabled:true, handoff:{ id:'r', last_seq:102, status:'ACTIVE' }, events:[event] }
  assert.deepEqual(liveSource(packet,102,101),{id:'r',seq:102})
  assert.equal(liveSource(packet,102,102),null)
  assert.equal(liveSource(packet,100,0),null)
  assert.equal(liveSource({...packet,assist_enabled:false},102,0),null)
  for (const sender_role of ['AGENT','SYSTEM'])
    assert.equal(liveSource({...packet,events:[{...event,sender_role}]},102,0),null)
  packet.handoff.status = 'WAITING'
  assert.equal(liveSource(packet,102,0),null)
})

test('合并连发、丢弃迟到回复，忽略和切换时清除', async t => {
  const source = ref(null), tab = ref('inbox'), scope = effectScope()
  t.after(() => scope.stop())
  const calls = []
  const request = (_, options) => new Promise(resolve => calls.push({options, resolve}))
  const { card, dismiss } = scope.run(() => useLiveAssist(source,tab,request,0))
  source.value = {id:'r',seq:1}
  source.value = {id:'r',seq:2}
  await wait(10)
  assert.equal(calls.length,1)
  assert.deepEqual(calls[0].options.body,{seq:2,refresh:false})
  source.value = {id:'r',seq:3}
  calls[0].resolve({seq:2,suggestion:{action:'SEND_REFUND_FORM'}})
  await wait(10)
  assert.equal(card.value,null)
  calls[1].resolve({seq:3,suggestion:{action:'CHECK_ORDER'}})
  await wait(0)
  assert.equal(card.value.action,'CHECK_ORDER')
  dismiss()
  assert.equal(card.value,null)
  source.value = {id:'r',seq:4}
  await wait(10)
  tab.value = 'ticket'
  assert.ok(calls[2].options.signal.aborted)
  assert.equal(card.value,null)
})

test('辅助接口失败时静默收起', async t => {
  const source = ref(null), scope = effectScope()
  t.after(() => scope.stop())
  const { card } = scope.run(() => useLiveAssist(source,ref('inbox'),async () => { throw Error('timeout') },0))
  source.value = {id:'r',seq:1}
  await wait(10)
  assert.equal(card.value,null)
  assert.equal(source.value,null)
})
