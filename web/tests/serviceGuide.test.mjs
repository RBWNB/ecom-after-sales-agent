import test from 'node:test'
import assert from 'node:assert/strict'
import { serviceGuide, serviceSteps, suggestedDraft, withWelcome } from '../src/customer/serviceGuide.js'

const lamp = { name:'阅读台灯', status:'已签收' }

test('shipping milestones use only observed progress and respect terminal orders', () => {
  assert.deepEqual(serviceSteps(lamp), ['已下单','已发货','已签收'])
  assert.deepEqual(serviceSteps({status:'待发货'}), ['已下单','待发货'])
  const stalled = { status:'待收货', shipment:{logistics_status:'STALLED'} }
  assert.deepEqual(serviceSteps({...stalled,refundPending:true}), ['已下单','已发货','运输停滞','退款审核中'])
  assert.deepEqual(serviceSteps({...stalled,returned:true}), ['已下单','已退款'])
  assert.deepEqual(serviceSteps({...stalled,status:'已取消'}), ['已下单','已取消'])
})

test('recommendations follow the order state and product', () => {
  assert.match(serviceGuide(lamp).prompts[0], /亮度/)
  assert.match(serviceGuide({...lamp,status:'待发货'}).prompts[0], /发货/)
  assert.match(serviceGuide({...lamp,refundPending:true}).prompts[0], /订单/)
  assert.match(serviceGuide({...lamp,name:'耳机'}).prompts[0], /连接/)
  assert.doesNotMatch(serviceGuide({...lamp,name:'收纳盒'}).prompts.join(''), /亮度|连接/)
})

test('choosing another prompt replaces a suggestion and retains edited text', () => {
  const [first,next] = serviceGuide(lamp).prompts
  assert.equal(suggestedDraft(lamp,first,next),next)
  const draft = '今天签收，' + first
  const combined = suggestedDraft(lamp,draft,next)
  assert.equal(combined,draft + ' ' + next)
  assert.equal(suggestedDraft(lamp,combined,next),combined)
})

test('restored shipment stays in history even if it arrives after a new message', () => {
  const old = { id:'old' }, next = { id:'next' }, guide = { id:'guide' }
  const card = { shipment:{}, restored:true }
  const messages = [old, next, card]
  assert.deepEqual(withWelcome(messages, { entering:true, after:old.id }, guide), [old,card,guide,next])
  assert.deepEqual(messages, [old,next,card])
  assert.deepEqual(withWelcome([card], { entering:true }, guide), [card,guide])
  assert.deepEqual(withWelcome([card,old], { entering:true, after:old.id }, guide), [card,old,guide])
})

test('an explicit lookup can replace a restored card without moving the welcome boundary', () => {
  const old = { id:'old' }, guide = { id:'guide' }
  const card = { shipment:{}, restored:false }
  const welcome = { entering:true, after:old.id }
  assert.deepEqual(withWelcome([card,old], welcome, guide), [old,guide,card])
  assert.deepEqual(withWelcome([old,card], welcome, guide), [old,guide,card])
  assert.deepEqual(withWelcome([old], welcome, guide), [old,guide])
})
