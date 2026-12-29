import { computed, ref } from 'vue'
import {
  ApiError, canConfirmApproval, consumeSse, createSelectionGuard, eventIdentity, mergeEvents, mergeMessages,
  publicApproval, publicCitation, publicEvent, publicMessage, readJson,
} from './conversationTransport.js'

export const SESSION_REFERENCE_KEY = 'after-sales.current-session'

const sessionFields = ['thread_id', 'title', 'status', 'state_version', 'last_activity_at', 'created_at', 'read_only']
function browserStorage() {
  try { return globalThis.localStorage } catch { return undefined }
}
function sessionProjection(value) {
  if (!value || typeof value !== 'object') return null
  return Object.fromEntries(sessionFields.filter(key => value[key] !== undefined).map(key => [key, value[key]]))
}

export function useConversations({
  fetchImpl = globalThis.fetch, storage = browserStorage(), storageKey = SESSION_REFERENCE_KEY, onLiveEvent = () => {}, onError = () => {},
} = {}) {
  const threadId = ref('')
  const session = ref(null)
  const sessions = ref([])
  const sessionCursor = ref(null)
  const sessionsLoading = ref(false)
  const sessionsError = ref('')
  const currentLoading = ref(false)
  const creating = ref(false)
  const streaming = ref(false)
  const liveTurnId = ref('')
  const recovering = ref(false)
  const preview = ref('')
  const progress = ref('')
  const syncError = ref('')
  const notice = ref('')
  const messages = ref([])
  const events = ref([])
  const approval = ref(null)
  const question = ref(null)
  const unresolvedOperation = ref(null)
  const taskStatus = ref('')
  const nextSequence = ref(0)
  const hasMoreHistory = ref(false)
  const selection = createSelectionGuard()
  let streamController = null
  let snapshotRequest = 0
  let listRequest = 0
  let pollTimer = null
  let disposed = false

  const remoteRunning = computed(() => ['RUNNING', 'EXECUTING'].includes(String(session.value?.status || '').toUpperCase()))
  const busy = computed(() => streaming.value || currentLoading.value || creating.value || remoteRunning.value)
  const readOnly = computed(() => session.value?.read_only || ['DELETING', 'READ_ONLY', 'INCOMPATIBLE', 'QUARANTINED'].includes(String(session.value?.status || '').toUpperCase()))
  const awaitingApproval = computed(() => ['WAITING_APPROVAL', 'WAITING_CONFIRMATION', 'AWAITING_CONFIRMATION'].includes(String(session.value?.status || '').toUpperCase()))
  const canChat = computed(() => Boolean(threadId.value) && !busy.value && !approval.value && !awaitingApproval.value && !readOnly.value && !syncError.value)

  function remember(id) {
    try {
      if (id) storage?.setItem(storageKey, id)
      else storage?.removeItem(storageKey)
    } catch { /* Browser storage can be disabled; server history remains usable. */ }
  }

  function stopView() {
    recovering.value = false
    streamController?.abort()
    streamController = null
    clearTimeout(pollTimer)
    pollTimer = null
    streaming.value = false
    liveTurnId.value = ''
    progress.value = preview.value = ''
  }

  function updateDirectory(value) {
    const clean = sessionProjection(value)
    if (!clean?.thread_id) return
    const index = sessions.value.findIndex(item => item.thread_id === clean.thread_id)
    if (index >= 0) sessions.value[index] = clean
    else sessions.value.unshift(clean)
  }

  function forgetMissing(token) {
    if (!selection.accepts(token)) return
    stopView()
    selection.select('')
    threadId.value = ''
    session.value = null
    messages.value = []
    events.value = []
    approval.value = null
    question.value = null
    unresolvedOperation.value = null
    syncError.value = ''
    currentLoading.value = false
    hasMoreHistory.value = false
    notice.value = '该会话不存在或已被清理，请选择其他历史会话或新建会话。'
    sessions.value = sessions.value.filter(item => item.thread_id !== token.threadId)
    remember('')
  }

  function scheduleRefresh() {
    clearTimeout(pollTimer)
    if (!disposed && threadId.value && remoteRunning.value && !streaming.value) {
      pollTimer = setTimeout(() => refreshCurrent({ quiet: true }), 2000)
    }
  }

  function applySnapshot(data, { replace = false, append = false } = {}) {
    session.value = sessionProjection(data.session) || session.value
    updateDirectory(session.value)
    const pageEvents = (Array.isArray(data.events) ? data.events : []).map(publicEvent)
    const pageMessages = (Array.isArray(data.messages) ? data.messages : [])
      .filter(item => ['user', 'assistant', 'operator', 'system'].includes(item.role)).map(publicMessage)
      .map(message => {
        const source = pageEvents.find(event => (event.id || event.event_id) === message.id)
        return source && Number.isInteger(source.sequence) ? { ...message, sequence: source.sequence } : message
      })
    if (replace) {
      messages.value = pageMessages
      events.value = mergeEvents([], pageEvents)
    } else {
      messages.value = mergeMessages(messages.value, pageMessages)
      events.value = mergeEvents(events.value, pageEvents)
    }
    // Once caught up with a completed server view, remove local renderings that
    // were not accepted/persisted. Until then keep them while history paginates.
    if (!data.has_more && !remoteRunning.value) messages.value = messages.value.filter(message => !message.transient)
    approval.value = publicApproval(data.approval)
    question.value = data.question ? { question_id: data.question.question_id, prompt: String(data.question.prompt || '') } : null
    unresolvedOperation.value = data.unresolved_operation
      ? { status: data.unresolved_operation.status, tool: data.unresolved_operation.tool } : null
    taskStatus.value = String(data.task_status || session.value?.status || '')
    nextSequence.value = Number.isInteger(data.next_sequence)
      ? (replace ? data.next_sequence : Math.max(nextSequence.value, data.next_sequence)) : nextSequence.value
    hasMoreHistory.value = Boolean(data.has_more)
    syncError.value = ''
  }

  async function refreshSessions({ append = false, quiet = false } = {}) {
    const request = ++listRequest
    sessionsLoading.value = true
    sessionsError.value = ''
    try {
      const query = new URLSearchParams({ limit: '20' })
      if (append && sessionCursor.value) query.set('cursor', sessionCursor.value)
      const data = await readJson(await fetchImpl(`/api/agent/sessions?${query}`, { cache: 'no-store' }))
      if (disposed || request !== listRequest) return
      const page = (Array.isArray(data?.items) ? data.items : []).map(sessionProjection).filter(item => item?.thread_id)
      const merged = append ? [...sessions.value] : []
      for (const item of page) {
        const index = merged.findIndex(existing => existing.thread_id === item.thread_id)
        if (index >= 0) merged[index] = item
        else merged.push(item)
      }
      sessions.value = merged
      sessionCursor.value = data?.next_cursor || null
    } catch (error) {
      if (request !== listRequest || disposed) return
      sessionsError.value = error.message || '历史会话暂不可用'
      if (!quiet) onError(sessionsError.value)
    } finally {
      if (request === listRequest) sessionsLoading.value = false
    }
  }

  async function refreshCurrent({ replace = false, append = false, quiet = false } = {}) {
    const token = selection.current()
    if (!token.threadId || disposed) return
    const request = ++snapshotRequest
    // Do not send commands with a stale version while a post-stream state read
    // is pending; quiet controls notification, not this command guard.
    currentLoading.value = true
    try {
      // Metadata refresh also reads forward from the loaded cursor. Restarting
      // at zero would rewind pagination and discard a fully loaded history.
      const after = replace ? 0 : nextSequence.value
      const data = await readJson(await fetchImpl(`/api/agent/sessions/${encodeURIComponent(token.threadId)}?after_sequence=${after}&limit=100`, { cache: 'no-store' }))
      if (!selection.accepts(token) || request !== snapshotRequest || disposed) return
      if (data?.session?.thread_id && data.session.thread_id !== token.threadId) throw new ApiError('会话状态不匹配，请重新选择会话', 0)
      applySnapshot(data || {}, { replace, append })
    } catch (error) {
      if (!selection.accepts(token) || request !== snapshotRequest || disposed) return
      if ([404, 410].includes(error.status)) forgetMissing(token)
      else {
        syncError.value = error.message || '会话状态同步失败，请重新读取后继续'
        if (!quiet) onError(syncError.value)
      }
    } finally {
      if (selection.accepts(token) && request === snapshotRequest) currentLoading.value = false
      scheduleRefresh()
    }
  }

  async function selectSession(id) {
    if (!id || disposed) return
    stopView()
    selection.select(id)
    threadId.value = id
    session.value = sessions.value.find(item => item.thread_id === id) || { thread_id: id, title: '历史会话' }
    messages.value = []
    events.value = []
    approval.value = null
    question.value = null
    unresolvedOperation.value = null
    taskStatus.value = ''
    nextSequence.value = 0
    hasMoreHistory.value = false
    syncError.value = ''
    notice.value = ''
    remember(id)
    await refreshCurrent({ replace: true })
  }

  async function createSession() {
    if (creating.value || disposed) return
    stopView()
    const before = selection.current()
    creating.value = true
    try {
      const data = await readJson(await fetchImpl('/api/agent/sessions', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
      }))
      if (disposed || !selection.accepts(before)) return
      const value = sessionProjection(data?.session || data)
      if (!value?.thread_id) throw new ApiError('服务未返回新会话编号', 0)
      updateDirectory(value)
      await selectSession(value.thread_id)
    } catch (error) {
      if (!disposed) onError(error.message || '新会话创建失败')
    } finally {
      creating.value = false
    }
  }

  function receiveEvent(raw, token) {
    if (!selection.accepts(token, raw) || disposed) return
    if (raw.type === 'assistant_preview') {
      preview.value = typeof raw.content === 'string' ? raw.content.slice(0, 500) : ''
      return
    }
    const event = publicEvent(raw)
    const identity = eventIdentity(event)
    if (identity && events.value.some(item => eventIdentity(item) === identity)) return
    events.value = mergeEvents(events.value, [event])
    if (event.type === 'tool_start' || event.type === 'business_check_tool_scheduled') {
      progress.value = ({query_order:'正在核对订单', query_logistics:'正在查询物流'})[event.tool] || '正在处理'
    }
    if (event.type === 'tool_result') progress.value = '正在整理回复'
    if (['assistant_message', 'error', 'done', 'approval_required'].includes(event.type)) {
      progress.value = preview.value = ''
    }
    onLiveEvent(event)
    if (event.turn_id) {
      liveTurnId.value = event.turn_id
      for (const message of messages.value) if (message.transient && !message.turn_id) message.turn_id = event.turn_id
    }
    if (['assistant_message', 'user_message'].includes(event.type) && event.content) {
      messages.value = mergeMessages(messages.value, [{
        id: event.message_id || event.id || event.event_id || `stream-${crypto.randomUUID()}`,
        role: event.type === 'user_message' ? 'user' : 'assistant', text: event.content,
        faqStatus: event.faq_status, citations: (event.citations || []).map(publicCitation),
        turn_id: event.turn_id, sequence: event.sequence, transient: true,
      }])
    }
    if (event.type === 'approval_required' && event.refund_draft) {
      approval.value = publicApproval({ ...event, validity: 'unknown' })
    }
    if (event.type === 'error') onError(event.summary || event.message || '处理未完成，请读取当前会话状态')
  }

  async function execute(path, payload, optimisticText) {
    const token = selection.current()
    if (!token.threadId || streaming.value || disposed) return false
    clearTimeout(pollTimer)
    const controller = new AbortController()
    streamController = controller
    liveTurnId.value = ''
    streaming.value = true
    progress.value = optimisticText ? "正在理解您的问题" : "正在处理"
    syncError.value = ''
    const cursor = hasMoreHistory.value ? null : nextSequence.value
    let finished = false
    let failure
    if (optimisticText) messages.value.push({ id: `pending-${crypto.randomUUID()}`, role: 'user', text: optimisticText, citations: [], transient: true })
    try {
      const started = performance.now()
      let firstResult = false
      const response = await fetchImpl(path, {
        method: 'POST', signal: controller.signal, headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...payload, thread_id: token.threadId }),
      })
      await consumeSse(response, event => {
        // 只保留最近一轮的浏览器计时，首个业务回执或已核验答复不包括进度帧。
        const done = event.type === 'done'
        if (done || (!firstResult && ['assistant_message', 'tool_result', 'approval_required',
          'knowledge_answer', 'clarification_required'].includes(event.type))) {
          const name = done ? 'shop:done' : 'shop:first-result'
          const end = performance.now()
          try {
            performance.clearMeasures(name)
            performance.measure(name, { start: started, end, detail: { turn_id: event.turn_id, run_id: event.run_id } })
          } catch { /* 旧浏览器不支持 User Timing L3 时仍需消费回执。 */ }
          firstResult = true
        }
        if (done) finished = true
        receiveEvent(event, token)
      }, event => selection.accepts(token, event) && !disposed)
    } catch (error) {
      failure = error
    }
    if (!selection.accepts(token) || disposed) return false

    // SSE 也可能以正常 EOF 提前结束。收到本轮编号后服务端已接收请求，
    // 仅通过 GET 对账，避免把原消息填回草稿引导用户重复发送。
    let accepted = finished || Boolean(liveTurnId.value)
    recovering.value = !finished && accepted
    streaming.value = false
    progress.value = preview.value = ''
    streamController = null
    await refreshCurrent({ quiet: true })
    if (!selection.accepts(token) || disposed) return false
    recovering.value = false
    // 首帧前断开时，历史已追平且新增的用户消息与本次一致才可判定接收。
    if (!accepted && optimisticText && cursor !== null && !syncError.value && !(failure instanceof ApiError)) {
      accepted = events.value.some(e => e.type === 'user_message' && e.sequence > cursor
        && e.turn_id && e.content === optimisticText)
    }
    if (!accepted && failure?.name !== 'AbortError') {
      onError(failure?.message || '未收到完整的会话事件，请核对会话记录')
    }
    await refreshSessions({ quiet: true })
    return accepted
  }

  async function sendMessage(text) {
    const content = String(text || '').trim()
    if (!canChat.value || !content) return false
    return execute('/api/agent/chat', {
      message: content, state_version: session.value?.state_version,
      ...(question.value?.question_id ? { question_id: question.value.question_id } : {}),
    }, content)
  }

  async function resume(action, reason, notes) {
    if (!approval.value || readOnly.value || streaming.value || currentLoading.value || !['confirm', 'cancel'].includes(action)) return false
    if (action === 'confirm' && (syncError.value || !canConfirmApproval(approval.value))) return false
    const payload = { action, approval_id: approval.value.approval_id, state_version: session.value?.state_version }
    if (action === 'confirm') Object.assign(payload, { reason: String(reason || '').trim(), notes: String(notes || '').trim() })
    // Keep the form until the server confirms its state, including network errors.
    return execute('/api/agent/resume', payload)
  }

  async function initialize() {
    await refreshSessions({ quiet: true })
    if (disposed) return
    let saved = ''
    try { saved = storage?.getItem(storageKey) || '' } catch { /* Optional browser storage. */ }
    if (saved) await selectSession(saved)
    else if (sessions.value[0]) await selectSession(sessions.value[0].thread_id)
  }

  function dispose() {
    disposed = true
    stopView()
    selection.select('')
    ++snapshotRequest
    ++listRequest
  }

  return {
    threadId, session, sessions, sessionCursor, sessionsLoading, sessionsError, currentLoading,
    creating, streaming, liveTurnId, recovering, progress, preview, busy, readOnly, remoteRunning, canChat, syncError, notice, messages, events,
    approval, question, unresolvedOperation, taskStatus, hasMoreHistory,
    initialize, dispose, refreshSessions, refreshCurrent, createSession, selectSession, sendMessage, resume,
  }
}
