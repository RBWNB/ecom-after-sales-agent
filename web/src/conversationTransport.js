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
  // 重连后同一调用的外层事件编号可能不同，避免再次触发物流卡等实时副作用。
  if (event.turn_id && event.call_id && ['tool_start','tool_retry','tool_result'].includes(event.type)) {
    const attempt = event.type === 'tool_retry' ? event.attempt : null
    return JSON.stringify([event.thread_id, event.turn_id, event.call_id, event.type, attempt])
  }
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
  // 回复可能先取得服务端序号。仅把同轮待同步问题放回首条回复前，保留所有已落库消息的顺序。
  result.sort(sequenceOrder)
  for (const question of result.filter(m => m.transient && m.role === 'user' && m.turn_id
    && !Number.isInteger(m.sequence))) {
    const reply = result.findIndex(m => m.turn_id === question.turn_id && m.role === 'assistant')
    const index = result.indexOf(question)
    if (reply >= 0 && index > reply) {
      result.splice(index, 1)
      result.splice(reply, 0, question)
    }
  }
  return result
}

const previewStates = new Set(['ELIGIBLE', 'INELIGIBLE', 'EXPIRED', 'INVALIDATED', 'CANCELLED', 'CONSUMED'])

function publicPreviewStatus(value) {
  return previewStates.has(value) ? value : 'UNKNOWN'
}

export function previewStatusTitle(status) {
  return ({
    ELIGIBLE: '退款申请待确认', EXPIRED: '退款预检已过期', INVALIDATED: '退款预检已失效',
    CANCELLED: '退款预检已取消', CONSUMED: '退款预检已用于提交', INELIGIBLE: '退款预检未通过',
  })[publicPreviewStatus(status)] || '退款预检状态待核实'
}

/** Use Java's terminal state before considering the clock on a live draft. */
export function approvalPreviewStatus(approval, now = Date.now()) {
  if (!approval?.refund_draft) return 'UNKNOWN'
  const state = approval.preview_status === undefined ? undefined : publicPreviewStatus(approval.preview_status)
  if (state && state !== 'ELIGIBLE') return state
  if (approval.validity === 'expired') return 'EXPIRED'
  if (approval.validity !== 'valid') return 'UNKNOWN'
  const expires = Date.parse(approval.refund_draft.expires_at)
  if (!Number.isFinite(expires)) return 'UNKNOWN'
  return expires <= now ? 'EXPIRED' : 'ELIGIBLE'
}

export function canConfirmApproval(approval, now = Date.now()) {
  return Boolean(approval?.approval_id) && approvalPreviewStatus(approval, now) === 'ELIGIBLE'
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
  const result = fields(value, ['doc_id', 'title', 'version', 'content_version', 'content_hash', 'synthetic', 'index_fingerprint', 'quote', 'source', 'distance',
    'source_type', 'document_id', 'version_id', 'chunk_id', 'hash'])
  if (['document', 'faq'].includes(value?.source_type) && value.locator && typeof value.locator === 'object') {
    result.locator = Object.fromEntries(Object.entries(value.locator).filter(([key, n]) => ['page', 'paragraph', 'table', 'row'].includes(key) && Number.isInteger(n) && n > 0))
  }
  return result
}

export function publicDraft(value) {
  return fields(value, ['order_id', 'item', 'reason', 'notes', 'amount', 'amount_read_only', 'rule', 'expires_at', 'simulated'])
}

export function publicApproval(value) {
  if (!value?.refund_draft) return null
  return {
    approval_id: value.approval_id,
    validity: ['valid', 'expired', 'unknown'].includes(value.validity) ? value.validity : 'unknown',
    ...(value.preview_status === undefined ? {} : { preview_status: publicPreviewStatus(value.preview_status) }),
    complaint_pending: value.complaint_pending === true,
    refund_draft: publicDraft(value.refund_draft),
  }
}

function publicBusinessResult(event) {
  const result = event.result && typeof event.result === 'object' ? event.result : event
  const existing = result.decision_code === 'ALREADY_HAS_PENDING' ? result.existing_application : null
  const outcome = {}
  const kind = existing?.refund_id ? 'already_exists' : result.result_kind
  if (['created', 'already_exists', 'reused', 'follow_up', 'supplemented'].includes(kind)) outcome.result_kind = kind
  for (const key of ['refund_id', 'ticket_id', 'previous_ticket_id']) {
    const value = existing?.[key] ?? result[key]
    if (typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(value)) outcome[key] = value
  }
  const status = existing?.status ?? result.status
  if (['PENDING', 'PROCESSING', 'RESOLVED', '待处理', '处理中', '已处理'].includes(status)) outcome.status = status
  if (result.preview_status !== undefined) outcome.preview_status = publicPreviewStatus(result.preview_status)
  return outcome
}

/** Format the safe Java receipt for the execution timeline. */
export function businessReceipt(event) {
  if (event.type !== 'tool_result' || event.ok === false || !event.result) return null
  if (event.tool === 'cancel_refund' && event.result.preview_status && event.result.preview_status !== 'ELIGIBLE') {
    return { title: previewStatusTitle(event.result.preview_status) }
  }
  const { result_kind: kind, refund_id: refundId, ticket_id: ticketId, previous_ticket_id: previousId, status } = event.result
  const statusLabel = { PENDING: '待处理', PROCESSING: '处理中', RESOLVED: '已处理' }[status] || status
  if (refundId && ['refund_preview', 'submit_refund'].includes(event.tool)) {
    const title = { already_exists: '已有模拟退款申请', created: '模拟退款申请已创建', supplemented: '已提交退款补充资料' }[kind]
    if (title) return { title, detail: [`申请 ${refundId}`, statusLabel].filter(Boolean).join(' · ') }
  }
  if (ticketId && event.tool === 'create_ticket') {
    const title = { created: '人工工单已创建', reused: '已复用原工单', follow_up: '后续工单已创建' }[kind]
    if (title) return { title, detail: [
      `工单 ${ticketId}`, statusLabel, kind === 'follow_up' && previousId ? `关联前单 ${previousId}` : '',
    ].filter(Boolean).join(' · ') }
  }
  return null
}

export function publicEvent(event) {
  if (event.type === 'knowledge_answer') {
    return {
      ...fields(event, ['id', 'event_id', 'sequence', 'thread_id', 'task_id', 'turn_id', 'timestamp', 'type', 'schema', 'content', 'status']),
      citations: Array.isArray(event.citations) ? event.citations.map(publicCitation) : [],
    }
  }
  const visible = fields(event, [
    'id', 'event_id', 'sequence', 'thread_id', 'task_id', 'turn_id', 'type', 'timestamp',
    'summary', 'content', 'message', 'tool', 'ok', 'status', 'provider', 'model', 'action',
    'faq_status', 'faq_query_required', 'business_check_required', 'required_business_tools',
    'unsupported_aspects', 'interrupted', 'approval_id', 'state_version', 'validity', 'question_id',
    'message_id', 'goal', 'intent', 'prompt', 'question', 'attempt', 'schema', 'round', 'subquery_count', 'missing_aspects',
  ])
  for (const key of ['citations', 'candidates', 'evidence', 'source_refs']) {
    if (Array.isArray(event[key])) visible[key] = event[key].map(publicCitation)
  }
  if (event.refund_draft) visible.refund_draft = publicDraft(event.refund_draft)
  if (event.type === 'approval_required' && event.complaint_pending === true) visible.complaint_pending = true
  if (event.preview_status !== undefined) visible.preview_status = publicPreviewStatus(event.preview_status)
  if (event.type === 'assistant_message' && event.order_receipt) {
    visible.order_receipt = fields(event.order_receipt, ['order_id', 'item_name', 'order_status', 'paid_at', 'amount'])
  }
  if (['tool_start','tool_retry','tool_result'].includes(event.type) && typeof event.call_id === 'string'
      && /^[a-f0-9]{32}$/.test(event.call_id)) visible.call_id = event.call_id
  if (event.type === 'rule_result' && typeof event.eligible === 'boolean') visible.eligible = event.eligible
  if (event.type === 'tool_result') {
    if (event.dispatched === false) visible.dispatched = false
    if (Number.isSafeInteger(event.duration_ms) && event.duration_ms >= 0) visible.duration_ms = event.duration_ms
    const result = publicBusinessResult(event)
    if (event.result?.outcome_unknown === true) result.outcome_unknown = true
    if (Object.keys(result).length) visible.result = result
  }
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
    role: ['user', 'operator', 'system'].includes(message.role) ? message.role : 'assistant',
    ...(message.sender_name ? { sender_name: String(message.sender_name) } : {}),
    text: String(message.text ?? message.content ?? ''),
    faqStatus: message.faq_status || message.faqStatus,
    citations: Array.isArray(message.citations) ? message.citations.map(publicCitation) : [],
    turn_id: message.turn_id,
    ...(typeof message.timestamp === 'string' ? { timestamp: message.timestamp } : {}),
    ...(Number.isInteger(message.sequence) ? { sequence: message.sequence } : {}),
  }
}
