import test from 'node:test'
import assert from 'node:assert/strict'
import {
  approvalPreviewStatus, businessReceipt, canConfirmApproval, consumeSse, createSelectionGuard, eventTimeLabel,
  mergeEvents, mergeMessages, publicApproval, publicEvent,
} from '../src/conversationTransport.js'
import { SESSION_REFERENCE_KEY, useConversations } from '../src/useConversations.js'

const json = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
const tick = () => new Promise(resolve => setImmediate(resolve))
const receipt = () => ({ approval_id: 'approval-a', validity: 'valid', refund_draft: {
  order_id: 'order-a', amount: 199, reason: '物流停滞', notes: '', amount_read_only: true,
  expires_at: new Date(Date.now() + 60_000).toISOString(),
} })
function storage(initial) {
  const values = new Map(initial ? [[SESSION_REFERENCE_KEY, initial]] : [])
  return { writes: [], getItem: key => values.get(key) || null,
    setItem(key, value) { this.writes.push([key, value]); values.set(key, value) },
    removeItem(key) { values.delete(key) } }
}
function snapshot(id, extra = {}) {
  return { session: { thread_id: id, title: id, status: 'IDLE', state_version: 1 },
    messages: [{ id: `${id}-message`, role: 'user', text: `message-${id}` }],
    events: [], approval: null, next_sequence: 0, has_more: false, ...extra }
}

test('complaint pending indicator survives SSE and approval recovery as a boolean', () => {
  const approval = { ...receipt(), complaint_pending: true }
  const event = publicEvent({ type: 'approval_required', ...approval })
  assert.equal(publicApproval(event).complaint_pending, true)
  assert.equal(publicApproval(approval).complaint_pending, true)
  assert.equal(publicApproval({ ...approval, complaint_pending: 'true' }).complaint_pending, false)
})

test('SSE handles CRLF, split unicode bytes, multiline data and a final unclosed frame', async () => {
  const bytes = new TextEncoder().encode('data: {"thread_id":"a",\r\ndata: "type":"assistant_message","content":"退款"}\r\n\r\ndata: broken\n\ndata: {"thread_id":"b","type":"done"}\n\ndata: {"thread_id":"a","type":"done"}')
  const stream = new ReadableStream({ start(controller) {
    for (let index = 0; index < bytes.length; index += 5) controller.enqueue(bytes.slice(index, index + 5))
    controller.close()
  } })
  const events = []
  await consumeSse(new Response(stream), value => events.push(value), value => value.thread_id === 'a')
  assert.deepEqual(events.map(value => value.type), ['assistant_message', 'done'])
  assert.equal(events[0].content, '退款')
})

test('view generation rejects late events even after selecting the original thread again', () => {
  const guard = createSelectionGuard()
  const original = guard.select('a')
  assert.equal(guard.accepts(original, { thread_id: 'b' }), false)
  guard.select('b')
  const current = guard.select('a')
  assert.equal(guard.accepts(original, { thread_id: 'a' }), false)
  assert.equal(guard.accepts(current, { thread_id: 'a' }), true)
})

test('persisted event IDs/sequences deduplicate while repeated user messages remain historical records', () => {
  const events = mergeEvents([{ id: 'x', sequence: 1, thread_id: 'a' }], [
    { id: 'x', sequence: 1, thread_id: 'a' }, { sequence: 2, thread_id: 'a' }, { sequence: 2, thread_id: 'a' },
  ])
  assert.equal(events.length, 2)
  const messages = mergeMessages([{ id: 'old', role: 'user', text: '查物流', turn_id: '1' },
    { id: 'pending', role: 'user', text: '查物流', turn_id: '2', transient: true }], [
    { id: 'new', role: 'user', text: '查物流', turn_id: '2' },
  ])
  assert.deepEqual(messages.map(value => value.id), ['old', 'new'])
  assert.equal(messages[1].transient, undefined)
})

test('browser event projection drops credential, payload and private candidate fields', () => {
  const event = publicEvent({ type: 'approval_required', id: 'a', preview_token: 'private',
    payload: { idempotency_key: 'private' }, result: { preview_token: 'private' },
    refund_draft: { amount: 199, preview_token: 'private', expires_at: 'future' },
    candidates: [{ doc_id: 'faq-a', title: '政策', content: 'internal', api_key: 'private' }],
  })
  assert.equal(JSON.stringify(event).includes('private'), false)
  assert.deepEqual(event.refund_draft, { amount: 199, expires_at: 'future' })
  assert.deepEqual(event.candidates, [{ doc_id: 'faq-a', title: '政策' }])
})

test('confirmation requires stable approval and a Java-derived unexpired time', () => {
  const approval = { approval_id: 'id', validity: 'valid', refund_draft: { expires_at: '2026-10-29T12:00:00Z' } }
  assert.equal(canConfirmApproval(approval, Date.parse('2026-10-29T11:59:59Z')), true)
  assert.equal(canConfirmApproval(approval, Date.parse('2026-10-29T12:00:00Z')), false)
  assert.equal(canConfirmApproval({ ...approval, validity: 'unknown' }, 0), false)
  assert.equal(canConfirmApproval({ ...approval, refund_draft: {} }, 0), false)
  assert.equal(canConfirmApproval({ ...approval, approval_id: undefined }, 0), false)
})

test('restored Java terminal states remain distinct and cannot submit a confirmation', async t => {
  const calls = []
  const expiredAt = '2026-10-29T12:00:00Z'
  let previewStatus = 'INVALIDATED'
  const client = useConversations({ storage: storage(), fetchImpl: async (url, options = {}) => {
    calls.push(options.method || 'GET')
    return json(snapshot('a', { approval: {
      ...receipt(), validity: 'expired', preview_status: previewStatus,
      refund_draft: { ...receipt().refund_draft, expires_at: expiredAt, preview_token: 'private' },
    } }))
  } })
  t.after(() => client.dispose())
  await client.selectSession('a')
  for (const state of ['INVALIDATED', 'CANCELLED', 'CONSUMED', 'EXPIRED', 'UNKNOWN']) {
    previewStatus = state
    await client.refreshCurrent()
    assert.equal(approvalPreviewStatus(client.approval.value, Date.parse(expiredAt) + 1), state)
    assert.equal(await client.resume('confirm', '原因'), false)
    assert.equal(Object.hasOwn(client.approval.value.refund_draft, 'preview_token'), false)
  }
  assert.ok(calls.every(method => method === 'GET'))
})

test('live and restored business receipts distinguish an existing refund and ticket outcomes', () => {
  const refund = publicEvent({ type: 'tool_result', tool: 'refund_preview', ok: true, result: {
    decision_code: 'ALREADY_HAS_PENDING', existing_application: { refund_id: 'RF-1', status: 'PENDING', preview_token: 'private' },
  } })
  assert.deepEqual(businessReceipt(refund), { title: '已有模拟退款申请', detail: '申请 RF-1 · 待处理' })
  assert.equal(JSON.stringify(refund).includes('private'), false)
  assert.deepEqual(businessReceipt(publicEvent({ type: 'tool_result', tool: 'submit_refund', ok: true,
    result_kind: 'already_exists', refund_id: 'RF-1', status: '待处理',
  })), businessReceipt(refund))
  for (const [kind, title] of [['created', '人工工单已创建'], ['reused', '已复用原工单'], ['follow_up', '后续工单已创建']]) {
    const event = publicEvent({ type: 'tool_result', tool: 'create_ticket', ok: true, result: {
      result_kind: kind, ticket_id: 'TK-2', status: '待处理', previous_ticket_id: 'TK-1',
      context_snapshot: { notes: 'private' },
    } })
    const restored = publicEvent(event)
    assert.deepEqual(restored, event)
    assert.equal(JSON.stringify(restored).includes('private'), false)
    assert.deepEqual(businessReceipt(restored), {
      title, detail: `工单 TK-2 · 待处理${kind === 'follow_up' ? ' · 关联前单 TK-1' : ''}`,
    })
  }
  assert.equal(businessReceipt({ ...refund, ok: false }), null)
  assert.deepEqual(businessReceipt(publicEvent({ type: 'tool_result', tool: 'cancel_refund', ok: true,
    result: { preview_status: 'CONSUMED', cancelled: false },
  })), { title: '退款预检已用于提交' })
})

test('legacy or invalid event timestamps remain unrecorded instead of displaying refresh time', () => {
  for (const timestamp of [undefined, null, '', '  ', 'invalid-date', 0]) {
    assert.equal(eventTimeLabel(timestamp), '时间未记录')
  }
  for (const type of ['user_message', 'done']) {
    const restored = publicEvent({ type, id: `legacy-${type}` })
    assert.equal(eventTimeLabel(restored.timestamp), '时间未记录')
    assert.equal(eventTimeLabel(restored.timestamp), '时间未记录')
  }
  const recorded = '2026-10-29T09:47:08.000000+00:00'
  assert.equal(eventTimeLabel(recorded), new Date(recorded).toLocaleTimeString())
})

test('page initialization restores history/HITL using GET only and stores just the thread reference', async t => {
  const calls = []
  const local = storage('a')
  const client = useConversations({ storage: local, fetchImpl: async (url, options = {}) => {
    calls.push([url, options.method || 'GET'])
    if (url.startsWith('/api/agent/sessions?')) return json({ items: [{ thread_id: 'a', title: '退款' }] })
    return json(snapshot('a', { approval: receipt() }))
  } })
  t.after(() => client.dispose())
  await client.initialize()
  assert.equal(client.threadId.value, 'a')
  assert.equal(client.messages.value[0].text, 'message-a')
  assert.equal(client.approval.value.approval_id, 'approval-a')
  assert.equal(client.canChat.value, false)
  assert.ok(calls.every(([, method]) => method === 'GET'))
  assert.deepEqual(local.writes, [[SESSION_REFERENCE_KEY, 'a']])
})

test('switching views prevents the old stream and its finalizer from changing the new session', async t => {
  let stream
  const calls = []
  const client = useConversations({ storage: storage(), fetchImpl: async (url, options = {}) => {
    calls.push([url, options.method || 'GET'])
    if (url === '/api/agent/chat') return new Response(new ReadableStream({ start(controller) { stream = controller } }))
    if (url.startsWith('/api/agent/sessions?')) return json({ items: [] })
    return json(snapshot(url.includes('/b?') ? 'b' : 'a'))
  } })
  t.after(() => client.dispose())
  await client.selectSession('a')
  const sending = client.sendMessage('request-a')
  await tick()
  await client.selectSession('b')
  const before = calls.length
  stream.enqueue(new TextEncoder().encode('data: {"thread_id":"a","id":"late","type":"assistant_message","content":"late-a"}\n\n'))
  stream.close()
  await sending
  assert.equal(client.threadId.value, 'b')
  assert.equal(client.streaming.value, false)
  assert.deepEqual(client.messages.value.map(value => value.text), ['message-b'])
  assert.equal(client.events.value.some(value => value.id === 'late'), false)
  assert.equal(calls.length, before)
})

test('failed resume rereads authoritative state and retains approval instead of declaring failure', async t => {
  const original = receipt()
  const posts = []
  let reads = 0
  const client = useConversations({ storage: storage(), fetchImpl: async (url, options = {}) => {
    if (url === '/api/agent/resume') { posts.push(JSON.parse(options.body)); throw new TypeError('connection lost') }
    if (url.startsWith('/api/agent/sessions?')) return json({ items: [] })
    reads += 1
    return json(snapshot('a', { approval: original }))
  } })
  t.after(() => client.dispose())
  await client.selectSession('a')
  await client.resume('confirm', '物流停滞', '补充')
  assert.equal(reads, 2)
  assert.equal(client.approval.value.approval_id, original.approval_id)
  assert.equal(posts.length, 1)
  assert.deepEqual(Object.keys(posts[0]).sort(), ['action', 'approval_id', 'notes', 'reason', 'state_version', 'thread_id'])
  assert.equal(posts[0].action, 'confirm')
})

test('an unknown or expired approval cannot be confirmed but may be cancelled', async t => {
  const original = { ...receipt(), validity: 'unknown' }
  const posts = []
  const client = useConversations({ storage: storage(), fetchImpl: async (url, options = {}) => {
    if (url === '/api/agent/resume') {
      posts.push(JSON.parse(options.body))
      return new Response('data: {"thread_id":"a","type":"done"}\n\n')
    }
    if (url.startsWith('/api/agent/sessions?')) return json({ items: [] })
    return json(snapshot('a', { approval: original }))
  } })
  t.after(() => client.dispose())
  await client.selectSession('a')
  assert.equal(await client.resume('confirm', '原因'), false)
  await client.resume('cancel')
  assert.deepEqual(posts.map(value => value.action), ['cancel'])
})

test('a cleaned session clears its saved reference without recreating it or running the graph', async t => {
  const local = storage('deleted')
  const calls = []
  const client = useConversations({ storage: local, fetchImpl: async (url, options = {}) => {
    calls.push([url, options.method || 'GET'])
    if (url.startsWith('/api/agent/sessions?')) return json({ items: [] })
    return json({ detail: 'not found' }, 404)
  } })
  t.after(() => client.dispose())
  await client.initialize()
  assert.equal(client.threadId.value, '')
  assert.equal(local.getItem(SESSION_REFERENCE_KEY), null)
  assert.match(client.notice.value, /已被清理/)
  assert.ok(calls.every(([, method]) => method === 'GET'))
})

test('a later failed state read disables confirmation without suppressing explicit cancellation', async t => {
  let reads = 0
  const posts = []
  const client = useConversations({ storage: storage(), fetchImpl: async (url, options = {}) => {
    if (url === '/api/agent/resume') {
      posts.push(JSON.parse(options.body))
      return new Response('data: {"thread_id":"a","type":"done"}\n\n')
    }
    if (url.startsWith('/api/agent/sessions?')) return json({ items: [] })
    reads += 1
    return reads === 1 ? json(snapshot('a', { approval: receipt() })) : json({ detail: '暂时无法读取' }, 503)
  } })
  t.after(() => client.dispose())
  await client.selectSession('a')
  await client.refreshCurrent({ quiet: true })
  assert.ok(client.syncError.value)
  assert.equal(await client.resume('confirm', '原因'), false)
  await client.resume('cancel')
  assert.deepEqual(posts.map(value => value.action), ['cancel'])
})

test('a slow snapshot for the previous selection cannot overwrite the new selection', async t => {
  let resolveA
  const client = useConversations({ storage: storage(), fetchImpl: async url => {
    if (url.includes('/a?')) return new Promise(resolve => { resolveA = resolve })
    return json(snapshot('b'))
  } })
  t.after(() => client.dispose())
  const loadingA = client.selectSession('a')
  await tick()
  await client.selectSession('b')
  resolveA(json(snapshot('a', { approval: receipt() })))
  await loadingA
  assert.equal(client.threadId.value, 'b')
  assert.equal(client.session.value.thread_id, 'b')
  assert.equal(client.approval.value, null)
  assert.deepEqual(client.messages.value.map(value => value.text), ['message-b'])
})

test('refresh reads forward after loaded history instead of rewinding pagination or dropping earlier pages', async t => {
  const cursors = []
  const client = useConversations({ storage: storage(), fetchImpl: async url => {
    const after = Number(new URL(url, 'http://local.test').searchParams.get('after_sequence'))
    cursors.push(after)
    const sequence = after + 1
    return json(snapshot('a', {
      messages: [{ id: `m-${sequence}`, role: 'assistant', text: `answer-${sequence}` }],
      events: [{ id: `m-${sequence}`, sequence, thread_id: 'a', type: 'assistant_message', content: `answer-${sequence}` }],
      next_sequence: sequence, has_more: sequence < 2,
    }))
  } })
  t.after(() => client.dispose())
  await client.selectSession('a')
  await client.refreshCurrent({ append: true })
  await client.refreshCurrent()
  assert.deepEqual(cursors, [0, 1, 2])
  assert.deepEqual(client.messages.value.map(value => value.text), ['answer-1', 'answer-2', 'answer-3'])
  assert.equal(client.hasMoreHistory.value, false)
})

test('late history pages sort before the live tail and do not duplicate its message', () => {
  const history = [{ id: 'old', role: 'assistant', text: 'old', sequence: 1 },
    { id: 'live', role: 'assistant', text: 'latest', sequence: 50, transient: true }]
  const merged = mergeMessages(history, [
    { id: 'middle', role: 'assistant', text: 'middle', sequence: 20 },
    { id: 'live', role: 'assistant', text: 'latest', sequence: 50 },
  ])
  assert.deepEqual(merged.map(value => value.id), ['old', 'middle', 'live'])
  assert.equal(merged[2].transient, undefined)
})

test('quarantined or waiting-approval sessions cannot start a new task', async t => {
  let status = 'QUARANTINED'
  let posts = 0
  const client = useConversations({ storage: storage(), fetchImpl: async (url, options = {}) => {
    if (options.method === 'POST') posts += 1
    return json(snapshot('a', { session: { thread_id: 'a', status, state_version: 2 } }))
  } })
  t.after(() => client.dispose())
  await client.selectSession('a')
  assert.equal(client.readOnly.value, true)
  assert.equal(await client.sendMessage('不能执行'), false)
  status = 'WAITING_APPROVAL'
  await client.refreshCurrent()
  assert.equal(client.readOnly.value, false)
  assert.equal(client.canChat.value, false)
  assert.equal(posts, 0)
})

test('visible plans retain ordered tool steps but omit arguments and hidden reasoning', () => {
  const value = publicEvent({ type: 'plan_created', plan: { goal: '处理退款', hidden_reasoning: 'private',
    steps: [{ step_id: '1', tool: 'query_order', args: { preview_token: 'private' } },
      { step_id: '2', tool: 'query_logistics', depends_on: ['1'], payload: 'private' }] },
  })
  assert.equal(value.plan.goal, '处理退款')
  assert.deepEqual(value.plan.steps.map(step => step.tool), ['query_order', 'query_logistics'])
  assert.equal(JSON.stringify(value).includes('private'), false)
})

test('post-stream synchronization blocks new commands until the fresh version arrives', async t => {
  let resolveRead
  let reads = 0
  const client = useConversations({ storage: storage(), fetchImpl: async () => {
    reads += 1
    if (reads === 1) return json(snapshot('a'))
    return new Promise(resolve => { resolveRead = resolve })
  } })
  t.after(() => client.dispose())
  await client.selectSession('a')
  const syncing = client.refreshCurrent({ quiet: true })
  await tick()
  assert.equal(client.canChat.value, false)
  resolveRead(json(snapshot('a', { session: { thread_id: 'a', status: 'IDLE', state_version: 8 } })))
  await syncing
  assert.equal(client.canChat.value, true)
  assert.equal(client.session.value.state_version, 8)
})

test('server history still initializes when the browser denies localStorage access', async t => {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, get() { throw new Error('storage denied') } })
  let client
  try {
    client = useConversations({ fetchImpl: async url => url.startsWith('/api/agent/sessions?')
      ? json({ items: [{ thread_id: 'a' }] }) : json(snapshot('a')) })
  } finally {
    if (descriptor) Object.defineProperty(globalThis, 'localStorage', descriptor)
    else delete globalThis.localStorage
  }
  t.after(() => client.dispose())
  await client.initialize()
  assert.equal(client.threadId.value, 'a')
  assert.equal(client.messages.value[0].text, 'message-a')
})

test('live storefront previews replace each other, final answer is durable and cards run once', async t => {
  let stream
  const live = []
  const client = useConversations({storage:null, onLiveEvent:event => live.push(event),
    fetchImpl:async url => {
      if (url === '/api/agent/chat') return new Response(new ReadableStream({start(c) { stream = c }}))
      if (url.startsWith('/api/agent/sessions?')) return json({items:[]})
      return json(snapshot('a', stream ? {
        events:[{event_id:'logistics', type:'tool_result', tool:'query_logistics', ok:true}],
        messages:[{id:'final',role:'assistant',text:'已签收。'}],
      } : {}))
    }})
  t.after(() => client.dispose())
  await client.selectSession('a')
  const sending = client.sendMessage('查物流')
  const push = data => stream.enqueue(new TextEncoder().encode('data: ' + JSON.stringify(data) + '\n\n'))
  await tick()
  assert.ok(client.progress.value)
  push({type:'tool_start',tool:'query_logistics'})
  await tick()
  assert.match(client.progress.value, /物流/)
  const event = {event_id:'logistics',type:'tool_result',tool:'query_logistics',ok:true}
  push(event)
  push(event)
  push({type:'assistant_preview',content:'您好，'})
  await tick()
  assert.equal(client.preview.value, '您好，')
  push({type:'assistant_preview',content:'您好，已签收。'})
  await tick()
  assert.equal(client.preview.value, '您好，已签收。')
  push({type:'assistant_message',content:'已签收。',event_id:'final'})
  push({type:'done'})
  stream.close()
  await sending
  assert.equal(client.preview.value, '')
  assert.equal(client.progress.value, '')
  assert.equal(live.filter(e => e.type === 'tool_result').length, 1)
  assert.ok(!client.events.value.some(e => e.type === 'assistant_preview'))
})

test('order receipts expose only display fields', () => {
  const event = publicEvent({type:'assistant_message',order_receipt:{order_id:'1',amount:'10.00',token:'private'}})
  assert.deepEqual(event.order_receipt, {order_id:'1',amount:'10.00'})
})

for (const interrupted of ['eof', 'network']) {
  test('trace reconciles ' + interrupted + ' with GET only and no duplicate tool side effects', async t => {
    const { useAgentTrace } = await import('../src/customer/useAgentTrace.js')
    const call = {thread_id:'a', turn_id:'turn', tool:'query_logistics',call_id:'a'.repeat(32)}
    const frames = [
      {type:'agent_started'}, {...call,type:'tool_start'}, {...call,type:'tool_result',ok:true,duration_ms:8},
      {type:'assistant_message',content:'已签收'}, {type:'done',status:'IDLE'},
    ].map((e,i)=>({...e,thread_id:'a',turn_id:'turn',sequence:i+1,event_id:'frame-'+i}))
    let stream, resolveRead
    const posts = [], live = []
    const client = useConversations({storage:null, onLiveEvent:e=>live.push(e),
      fetchImpl:async (url, options={}) => {
        if (options.method === 'POST') {
          posts.push(url)
          return new Response(new ReadableStream({start(c) { stream = c }}))
        }
        if (url.startsWith('/api/agent/sessions?')) return json({items:[]})
        if (!stream) return json(snapshot('a',{messages:[]}))
        return new Promise(resolve=>{ resolveRead = resolve })
      }})
    t.after(()=>client.dispose())
    const rows = useAgentTrace(client,()=> 'order')
    await client.selectSession('a')
    const sending = client.sendMessage('查物流')
    await tick()
    for (const e of [...frames.slice(0,3), {...frames[2], event_id:'duplicate'}]) {
      stream.enqueue(new TextEncoder().encode('data: ' + JSON.stringify(e) + '\n\n'))
    }
    await tick()
    assert.equal(rows.value.at(-1).trace.status,'running')
    if (interrupted === 'network') stream.error(new TypeError('offline'))
    else stream.close()
    await tick()
    assert.equal(rows.value.at(-1).trace.syncing,true)
    assert.equal(client.canChat.value,false)
    resolveRead(json(snapshot('a',{events:frames,messages:[{id:'frame-3',turn_id:'turn',role:'assistant',text:'已签收'}]})))
    assert.equal(await sending,true)
    assert.equal(rows.value.length,1)
    assert.equal(rows.value[0].trace.summary,'已查询物流')
    assert.equal(rows.value[0].trace.status,'done')
    assert.equal(live.filter(e=>e.type==='tool_result').length,1)
    assert.deepEqual(posts,['/api/agent/chat'])
  })
}

test('loss before first frame only accepts a new matching user record after the known cursor', async t => {
  for (const isNew of [true,false]) {
    let reads = 0
    const client = useConversations({storage:null,fetchImpl:async url=>{
      if (url === '/api/agent/chat') throw new TypeError('offline')
      if (url.startsWith('/api/agent/sessions?')) return json({items:[]})
      const sequence = reads++ && isNew ? 4 : 3
      return json(snapshot('a',{next_sequence:sequence,events:[
        {sequence,type:'user_message',content:'查物流',turn_id:'t'+sequence},
      ]}))
    }})
    t.after(()=>client.dispose())
    await client.selectSession('a')
    assert.equal(await client.sendMessage('查物流'),isNew)
  }
})

test('browser measures first receipt and done separately without copying chat text', async t => {
  const client = useConversations({ storage: storage(), fetchImpl: async url => {
    if (url === '/api/agent/chat') return new Response(['agent_started', 'assistant_message', 'done']
      .map(type => `data: ${JSON.stringify({ type, thread_id: 'a', turn_id: 't1', content: 'private' })}\n\n`).join(''))
    if (url.startsWith('/api/agent/sessions?')) return json({ items: [] })
    return json(snapshot('a'))
  } })
  t.after(() => client.dispose())
  await client.selectSession('a')
  await client.sendMessage('private')
  const [first, done] = ['shop:first-result', 'shop:done'].map(name => performance.getEntriesByName(name).at(-1))
  assert.equal(first.detail.turn_id, 't1')
  assert.equal(first.startTime, done.startTime)
  assert.ok(done.duration >= first.duration)
  assert.ok(!JSON.stringify(first.detail).includes('private'))
})

test('a streamed answer stays after its optimistic question while history catches up', () => {
  const pending = { id: 'pending-a', transient: true, role: 'user', turn_id: 't', text: '容量多少' }
  const reply = { id: 'reply', transient: true, role: 'assistant', turn_id: 't', sequence: 108, text: '500 mL' }
  const live = mergeMessages([pending], [reply])
  assert.deepEqual(live.map(m => m.role), ['user', 'assistant'])
  const page = mergeMessages(live, [{ id: 'old', role: 'assistant', sequence: 93, text: '旧消息' }])
  assert.deepEqual(page.map(m => m.id), ['old', 'pending-a', 'reply'])
  const complete = mergeMessages(page, [{ ...pending, id: 'question', sequence: 100, transient: false },
    { ...reply, transient: false }])
  assert.deepEqual(complete.map(m => m.id), ['old', 'question', 'reply'])
})

test('SSE before the question snapshot keeps turn order through two history pages', async t => {
  let stream
  const turn = { thread_id: 'a', turn_id: 'new' }
  const reply = { ...turn, type: 'assistant_message', id: 'r', content: '500 mL', sequence: 104 }
  const client = useConversations({ storage: storage(), fetchImpl: async url => {
    if (url === '/api/agent/chat') return new Response(new ReadableStream({ start(c) { stream = c } }))
    if (url.startsWith('/api/agent/sessions?')) return json({ items: [] })
    const after = Number(new URL(url, 'http://local.test').searchParams.get('after_sequence'))
    if (!after) return json(snapshot('a', { messages: [], next_sequence: 90, has_more: true }))
    if (after === 90) return json(snapshot('a', {
      messages: [{id:'old', role:'assistant', sequence:91, text:'旧回复'}], next_sequence:99, has_more:true,
    }))
    return json(snapshot('a', { messages: [
      { ...turn, id:'q', role:'user', text:'容量多少', sequence:100 },
      { ...turn, id:'r', role:'assistant', text:'500 mL', sequence:104 },
    ], events:[reply], next_sequence:105 }))
  } })
  t.after(() => client.dispose())
  await client.selectSession('a')
  const sending = client.sendMessage('容量多少')
  await tick()
  const emit = e => stream.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(e)}\n\n`))
  emit(reply)
  await tick()
  const texts = () => client.messages.value.map(m => m.text)
  assert.deepEqual(texts(), ['容量多少', '500 mL'])
  emit({ ...turn, type:'done', sequence:105 })
  stream.close()
  await sending
  assert.deepEqual(texts(), ['旧回复', '容量多少', '500 mL'])
  await client.refreshCurrent({ append:true })
  assert.deepEqual(texts(), ['旧回复', '容量多少', '500 mL'])
  assert.ok(client.messages.value.every(m => !m.transient))
})
