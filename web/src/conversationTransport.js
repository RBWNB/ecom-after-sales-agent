export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export async function readJson(response) {
  let data
  try { data = await response.json() } catch { data = null }
  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : data?.message
    throw new ApiError(typeof detail === 'string' ? detail.slice(0, 240) : `服务暂不可用（HTTP ${response.status}）`, response.status)
  }
  return data
}

// A generation identifies one selected view, even when the same thread is
// selected again. Late frames/finalizers from an older view cannot mutate it.
export function createSelectionGuard() {
  let generation = 0
  let selected = ''
  return {
    select(threadId) { selected = threadId; return { threadId, generation: ++generation } },
    current() { return { threadId: selected, generation } },
    accepts(token, event = {}) {
      return token.generation === generation && token.threadId === selected
        && (!event.thread_id || event.thread_id === selected)
    },
  }
}

export function eventIdentity(event) {
  if (event.id || event.event_id) return `id:${event.id || event.event_id}`
  if (Number.isInteger(event.sequence)) return `seq:${event.thread_id || ''}:${event.sequence}`
  return null
}

export function mergeEvents(current, incoming) {
  const seen = new Set(current.map(eventIdentity).filter(Boolean))
  const result = [...current]
  for (const event of incoming) {
    const key = eventIdentity(event)
    if (key && seen.has(key)) continue
    if (key) seen.add(key)
    result.push(event)
  }
  return result.sort(sequenceOrder)
}

function sequenceOrder(left, right) {
  if (Number.isInteger(left.sequence) && Number.isInteger(right.sequence)) return left.sequence - right.sequence
  if (Number.isInteger(left.sequence)) return -1
  if (Number.isInteger(right.sequence)) return 1
  return 0
}

export function mergeMessages(current, incoming) {
  const result = [...current]
  for (const message of incoming) {
    const exact = result.findIndex(item => item.id === message.id)
    if (exact >= 0) { result[exact] = message; continue }
    // Replace only a transient rendering of this same message. Identical
    // messages in two persisted turns must remain two historical messages.
    const temporary = result.findIndex(item => item.transient && item.role === message.role
      && item.text === message.text
      && (!item.turn_id || !message.turn_id || item.turn_id === message.turn_id))
    if (temporary >= 0) result[temporary] = message
    else result.push(message)
  }
  return result.sort(sequenceOrder)
}

export function canConfirmApproval(approval, now = Date.now()) {
  if (!approval?.approval_id || approval.validity !== 'valid') return false
  const expires = Date.parse(approval.refund_draft?.expires_at)
  return Number.isFinite(expires) && expires > now
}

export function eventTimeLabel(timestamp) {
  if (typeof timestamp !== 'string' || !timestamp.trim()) return '时间未记录'
  const time = Date.parse(timestamp)
  return Number.isFinite(time) ? new Date(time).toLocaleTimeString() : '时间未记录'
}

export async function consumeSse(response, onEvent, accepts = () => true) {
  if (!response.ok) await readJson(response)
  if (!response.body) throw new ApiError('服务未返回执行事件流', response.status)
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  function dispatch(frame) {
    const data = frame.split(/\r?\n/).filter(line => line.startsWith('data:'))
      .map(line => line.slice(5).replace(/^ /, '')).join('\n')
    if (!data || data === '[DONE]') return
    let event
    try { event = JSON.parse(data) } catch { return }
    if (event && typeof event === 'object' && accepts(event)) onEvent(event)
  }
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      if (buffer.length > 2_000_000) throw new ApiError('单条执行事件过大，请重新读取会话状态', 0)
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop() || ''
      for (const frame of frames) dispatch(frame)
    }
    buffer += decoder.decode()
    if (buffer.trim()) dispatch(buffer)
  } finally {
    reader.releaseLock()
  }
}

function fields(source, names) {
  if (!source || typeof source !== 'object') return {}
  return Object.fromEntries(names.filter(name => source[name] !== undefined).map(name => [name, source[name]]))
}

export function publicCitation(value) {
  return fields(value, ['doc_id', 'title', 'version', 'content_version', 'content_hash', 'synthetic', 'index_fingerprint', 'quote', 'source', 'distance'])
}

export function publicDraft(value) {
  return fields(value, ['order_id', 'item', 'reason', 'notes', 'amount', 'amount_read_only', 'expires_at', 'simulated'])
}

export function publicEvent(event) {
  const visible = fields(event, [
    'id', 'event_id', 'sequence', 'thread_id', 'task_id', 'turn_id', 'type', 'timestamp',
    'summary', 'content', 'message', 'tool', 'ok', 'status', 'provider', 'model', 'action',
    'faq_status', 'faq_query_required', 'business_check_required', 'required_business_tools',
    'unsupported_aspects', 'interrupted', 'approval_id', 'state_version', 'validity', 'question_id',
    'message_id', 'goal', 'intent', 'prompt', 'question', 'attempt',
  ])
  for (const key of ['citations', 'candidates', 'evidence']) {
    if (Array.isArray(event[key])) visible[key] = event[key].map(publicCitation)
  }
  if (event.refund_draft) visible.refund_draft = publicDraft(event.refund_draft)
  const plan = event.plan || (event.steps ? event : null)
  if (plan && typeof plan === 'object') {
    visible.plan = fields(plan, ['goal', 'intent', 'next_action'])
    if (Array.isArray(plan.steps)) visible.plan.steps = plan.steps.map(step => ({
      ...fields(step, ['step_id', 'tool', 'name', 'status']),
      ...(Array.isArray(step.depends_on) ? { depends_on: step.depends_on.filter(value => typeof value === 'string') } : {}),
    }))
  }
  if (Array.isArray(event.proposed_tools)) visible.proposed_tools = event.proposed_tools.filter(value => typeof value === 'string')
  return visible
}

export function publicMessage(message) {
  return {
    id: message.id || message.message_id,
    role: message.role === 'user' ? 'user' : 'assistant',
    text: String(message.text ?? message.content ?? ''),
    faqStatus: message.faq_status || message.faqStatus,
    citations: Array.isArray(message.citations) ? message.citations.map(publicCitation) : [],
    turn_id: message.turn_id,
    ...(Number.isInteger(message.sequence) ? { sequence: message.sequence } : {}),
  }
}
