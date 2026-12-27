import test from 'node:test'
import assert from 'node:assert/strict'
import { createInbox } from '../src/customer/inbox.js'

const position = (sequence, thread='chat') => ({source_type:'AI',source_id:thread,thread_id:thread,sequence})
const staff = {source_type:'AGENT',source_id:'room',thread_id:'chat',event_id:'handoff:18',sequence:3}
const inbox = (...positions) => ({items:[{shop_id:'a',unread:!!positions.length,read_snapshot:positions}]})
const tick = () => new Promise(resolve=>setImmediate(resolve))

test('opening the list or failing to load chat never sends receipts',async()=>{
  const requests=[]
  const state=createInbox(async path=>{requests.push(path);return inbox(position(1))},()=>true)
  await state.enter()
  await state.enter('a')
  await state.displayed('chat',['ai:1'])
  await state.loaded('b')
  assert.ok(state.unread.value)
  assert.ok(requests.every(path=>path==='/api/customer/inbox'))
})

test('entry freezes all existing threads, leaving later replies unread across visibility changes',async()=>{
  let visible=true
  const writes=[]
  let data=inbox(position(1),position(4,'older'))
  const state=createInbox(async (_,options)=>{
    if (!options) return data
    writes.push(options.body)
    return data=inbox(position(2),staff,position(6,'other'))
  },()=>visible)
  await state.enter('a')
  visible=false
  await state.loaded('a')
  await state.displayed('chat',['ai:2'])
  assert.equal(writes.length,0)
  visible=true
  data=inbox(position(2),staff,position(4,'older'),position(6,'other'))
  await state.refresh()
  assert.deepEqual(writes[0],{shop_id:'a',read_snapshot:[
    {source_type:'AI',source_id:'chat',sequence:1},
    {source_type:'AI',source_id:'older',sequence:4},
  ]})
  await state.displayed('chat',['ai:2','handoff:18'])
  assert.deepEqual(writes[1].read_snapshot,[
    {source_type:'AI',source_id:'chat',sequence:2},
    {source_type:'AGENT',source_id:'room',sequence:3},
  ])
})

test('failed writes keep the dot and never extend the frozen cursor to a newer reply',async()=>{
  let seq=8
  const writes=[]
  const state=createInbox(async (_,options)=>{
    if (!options) return inbox(position(seq))
    writes.push(options.body.read_snapshot[0].sequence)
    if (seq===8) throw new Error('offline')
    return inbox(position(seq))
  },()=>true)
  await state.enter('a')
  await state.loaded('a')
  assert.ok(state.error.value)
  assert.ok(state.unread.value)
  seq=9
  await state.refresh()
  assert.deepEqual(writes,[8,8])
  assert.ok(state.unread.value)
})

test('stale responses cannot restore cleared dots after navigation',async()=>{
  const pending=Promise.withResolvers()
  let calls=0
  const state=createInbox(async ()=>++calls===1 ? pending.promise : inbox(),()=>true)
  const stale=state.enter('a')
  await state.enter('b')
  pending.resolve(inbox(position(1)))
  await stale
  assert.equal(state.unread.value,false)
})

test('visible live reply during a pending receipt is reconciled after the write',async()=>{
  const pending=Promise.withResolvers()
  const writes=[]
  const state=createInbox(async (_,options)=>{
    if (!options) return writes.length ? inbox(staff) : inbox(position(1))
    writes.push(options.body.read_snapshot)
    return writes.length===1 ? pending.promise : inbox()
  },()=>true)
  await state.enter('a')
  const read=state.loaded('a')
  await state.displayed('chat',['handoff:18'])
  pending.resolve(inbox())
  await read
  await tick()
  assert.equal(writes.length,2)
  assert.equal(writes[1][0].source_id,'room')
  assert.equal(state.unread.value,false)
})

test('a hidden entry does not acknowledge unrelated replies that arrived in the background',async()=>{
  let foreground=false
  const writes=[]
  const state=createInbox(async (_,options)=>{
    if (options) writes.push(options.body)
    return inbox(position(4,'other'))
  },()=>foreground)
  await state.enter('a')
  await state.loaded('a')
  foreground=true
  await state.refresh()
  assert.deepEqual(writes,[])
  assert.ok(state.unread.value)
})

test('a read failure preserves the last known list and background polling stays paused',async()=>{
  let attempts=0
  let foreground=true
  const state=createInbox(async ()=>{
    if (++attempts>1) throw new Error('offline')
    return inbox(staff)
  },()=>foreground)
  await state.enter()
  foreground=false
  await state.refresh()
  assert.equal(attempts,1)
  foreground=true
  await state.refresh()
  assert.equal(attempts,2)
  assert.ok(state.error.value)
  assert.ok(state.unread.value)
})
