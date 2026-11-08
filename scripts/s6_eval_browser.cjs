// Evaluation-only instrumentation. It observes the Vue client's Java proxy fetches.
'use strict'

function installS6Timing() {
  const nativeFetch = globalThis.fetch.bind(globalThis)
  const priorTurns = new Set()
  let firstStartedAt = null
  let active = null
  let approval = null

  const now = () => performance.now()
  const micros = (end, start) => Math.max(0, Math.round((end - start) * 1_000))
  const id = /^[a-zA-Z0-9_-]{1,80}$/
  const turnId = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
  const usefulEvents = new Set(['assistant_message', 'approval_required', 'clarification_required'])

  function visible(element) {
    if (!element.isConnected || !element.getClientRects().length) return false
    const { visibility } = getComputedStyle(element)
    return visibility !== 'hidden' && visibility !== 'collapse'
  }

  function approvalAction(button) {
    const label = button.textContent.trim()
    if (label === '确认并提交模拟申请') return 'confirm'
    if (label === '取消申请' || label === '结束确认') return 'cancel'
    return null
  }

  function observeUi() {
    if (approval) {
      for (const button of document.querySelectorAll('.approval-actions button')) {
        const action = approvalAction(button)
        if (action && approval.ready[action] === undefined && !button.disabled && visible(button)) {
          approval.ready[action] = now()
        }
      }
    }
    if (active?.started !== null && active?.started !== undefined && !active.finished) {
      for (const bubble of document.querySelectorAll('.message-row.assistant .bubble')) {
        if (!active.baselineBubbles.has(bubble) && visible(bubble) && !active.visibleAnswers.has(bubble.textContent)) {
          active.visibleAnswers.set(bubble.textContent, now())
        }
      }
    }
  }

  new MutationObserver(observeUi).observe(document, {
    subtree: true, childList: true, attributes: true, characterData: true,
  })
  document.addEventListener('click', event => {
    if (!approval || !event.isTrusted) return
    const button = event.target instanceof Element && event.target.closest('.approval-actions button')
    const action = button && approvalAction(button)
    if (action && !button.disabled && visible(button) && approval.ready[action] !== undefined) {
      approval.click = { action, at: now() }
    }
  }, true)

  function finish(current, status, errorCode = null) {
    if (current.finished) return
    observeUi()
    current.finished = true
    clearTimeout(current.timer)
    if (status !== 'done') current.controller.abort()
    const { doneAt, closeAt, firstFeedback, firstAnswer, finalAnswer } = current
    const at = value => current.started === null || value === null ? null : micros(value, current.started)
    const finalVisible = current.visibleAnswers.get(finalAnswer)
    current.resolve({
      kind: current.kind, status, dispatched: current.started !== null,
      elapsed_us: at(status === 'done' ? doneAt : now()) ?? 0,
      ...(status === 'done' ? { case_elapsed_us: micros(doneAt, firstStartedAt) } : {}),
      ...(errorCode ? { error_code: errorCode } : {}),
      ...(current.transportFailure ? { browser_transport: { failure_kind: current.transportFailure } } : {}),
      ...(current.hitl ? { hitl_wait_us: current.hitl.elapsed_us, hitl_evidence: current.hitl } : {}),
      done_us: at(doneAt), close_us: at(closeAt), first_feedback_us: at(firstFeedback),
      first_answer_us: at(firstAnswer), final_visible_us: at(finalVisible ?? null),
      ...(current.closeTimedOut ? { close_status: 'timeout' } : {}),
      turn_id: current.turnId, terminal_status: current.terminalStatus, events: current.events,
    })
  }

  function readFrame(current, frame) {
    if (frame.length > 2_000_000) throw new Error('sse_frame_too_large')
    const lines = frame.split(/\r?\n/).filter(line => line && !line.startsWith(':'))
    if (lines.length === 0) return
    if (lines.some(line => !line.startsWith('data:'))) throw new Error('sse_frame_invalid')
    let event
    try { event = JSON.parse(lines.map(line => line.slice(5).replace(/^ /, '')).join('\n')) }
    catch { throw new Error('sse_json_invalid') }
    if (!event || typeof event !== 'object' || Array.isArray(event) || typeof event.type !== 'string' || !id.test(event.type)
      || typeof event.event_id !== 'string' || !event.event_id) throw new Error('sse_event_invalid')
    if (event.thread_id !== current.threadId) throw new Error('sse_thread_mismatch')
    if (typeof event.turn_id !== 'string' || !turnId.test(event.turn_id)
      || (current.turnId === null ? priorTurns.has(event.turn_id) : current.turnId !== event.turn_id)) {
      throw new Error('sse_turn_mismatch')
    }
    if (current.doneAt !== null) throw new Error('sse_after_done')
    if (current.eventIds.has(event.event_id)) throw new Error('sse_event_duplicate')
    if (current.events.length >= 2_000) throw new Error('sse_event_limit')
    current.eventIds.add(event.event_id)
    current.turnId = event.turn_id
    priorTurns.add(event.turn_id)
    current.events.push(event)

    if (event.type === 'done') {
      if (micros(now(), current.started) >= current.timeoutMs * 1_000) {
        finish(current, 'timeout', 'sse_timeout')
        return
      }
      const statuses = ['IDLE', 'WAITING_USER', 'WAITING_APPROVAL', 'UNKNOWN', 'INTERRUPTED']
      if (!statuses.includes(event.status) || typeof event.interrupted !== 'boolean'
        || (event.status !== 'UNKNOWN' && event.interrupted !== (event.status === 'WAITING_APPROVAL'))) {
        throw new Error('sse_done_invalid')
      }
      current.terminalStatus = event.status
      current.doneAt = now()
      if (event.status === 'WAITING_APPROVAL') {
        const approvals = current.events.filter(item => item.type === 'approval_required')
        if (approvals.length !== 1 || typeof approvals[0].approval_id !== 'string' || !id.test(approvals[0].approval_id)) {
          throw new Error('sse_approval_invalid')
        }
        approval = { id: approvals[0].approval_id, threadId: current.threadId, ready: {}, click: null }
        observeUi()
      }
      if (event.status === 'UNKNOWN') current.eventError = 'write_outcome_unknown'
      if (event.status === 'INTERRUPTED') current.eventError ||= 'sse_interrupted'
      clearTimeout(current.timer)
      // The primary time ends at done. Bound the independent drain window
      // while still rejecting duplicate or malformed trailing frames.
      current.timer = setTimeout(() => {
        current.closeTimedOut = true
        current.controller.abort()
        finish(current, current.eventError ? 'error' : 'done', current.eventError)
      }, 5_000)
      return
    }
    if (event.type === 'error' || event.type === 'write_outcome_unknown') {
      current.eventError = event.type === 'write_outcome_unknown' ? 'write_outcome_unknown'
        : typeof event.error_code === 'string' && id.test(event.error_code) ? event.error_code : 'sse_agent_error'
    }
    if (current.firstFeedback === null && (usefulEvents.has(event.type) || (event.type === 'tool_result' && event.ok === true))) {
      current.firstFeedback = now()
    }
    if (event.type === 'assistant_message' && typeof event.content === 'string' && event.content) {
      current.firstAnswer ??= now()
      current.finalAnswer = event.content
    }
  }

  async function observeResponse(current, response) {
    let reader
    try {
      if (response.status !== 200) throw new Error(`http_${response.status}`)
      if (!/^text\/event-stream(?:\s*;|$)/i.test(response.headers.get('content-type') ?? '') || !response.body) {
        throw new Error('sse_content_type_invalid')
      }
      reader = response.body.getReader()
      const decoder = new TextDecoder('utf-8', { fatal: true })
      function decode(bytes, options) {
        try { return decoder.decode(bytes, options) }
        catch (error) {
          current.transportFailure = 'decode'
          throw error
        }
      }
      let buffer = ''
      let bytes = 0
      while (!current.finished) {
        const { value, done } = await reader.read()
        if (done) {
          current.closeAt = now()
          buffer += decode()
          break
        }
        bytes += value.byteLength
        if (bytes > 8_000_000) throw new Error('sse_stream_too_large')
        buffer += decode(value, { stream: true })
        const frames = buffer.split(/(?:\r\n|\n){2}/)
        buffer = frames.pop()
        for (const frame of frames) readFrame(current, frame)
        if (buffer.length > 2_000_000) throw new Error('sse_frame_too_large')
      }
      if (current.finished) return
      if (buffer.trim()) throw new Error('sse_frame_truncated')
      if (current.doneAt === null) throw new Error('sse_done_missing')
      finish(current, current.eventError ? 'error' : 'done', current.eventError)
    } catch (error) {
      const code = /^(sse_[a-z_]+|http_\d{3})$/.test(error?.message) ? error.message : 'sse_read_failed'
      if (code === 'sse_read_failed' && !current.finished) {
        current.transportFailure ??= current.clientSignal?.aborted || error?.name === 'AbortError' ? 'abort' : 'read'
      }
      finish(current, 'error', code)
    } finally {
      reader?.releaseLock()
    }
  }

  globalThis.fetch = async function evaluateFetch(resource, init) {
    const url = new URL(resource instanceof Request ? resource.url : String(resource), location.href)
    const kind = url.origin === location.origin ? ({ '/api/agent/chat': 'chat', '/api/agent/resume': 'resume' })[url.pathname] : null
    const method = init?.method ?? (resource instanceof Request ? resource.method : 'GET')
    if (!kind || method.toUpperCase() !== 'POST') return nativeFetch(resource, init)

    const current = active
    if (!current || current.finished || current.started !== null || current.kind !== kind || url.search) {
      if (current && !current.finished) finish(current, 'error', 'sse_dispatch_unexpected')
      throw new Error('sse_dispatch_unexpected')
    }
    let body
    try { body = JSON.parse(init?.body) } catch { body = null }
    if (!body || body.thread_id !== current.threadId || (kind === 'chat' && (
      typeof body.message !== 'string' || (current.expectedMessage !== undefined && body.message !== current.expectedMessage)
    ))) {
      finish(current, 'error', 'sse_payload_mismatch')
      throw new Error('sse_payload_mismatch')
    }
    if (kind === 'resume') {
      const click = approval?.click
      if (!click || approval.threadId !== current.threadId || approval.id !== body.approval_id
        || click.action !== body.action || (current.action !== undefined && current.action !== body.action)) {
        finish(current, 'error', 'hitl_observation_missing')
        throw new Error('hitl_observation_missing')
      }
      current.hitl = { source: 'vue_enabled_button_and_trusted_click', action: click.action,
        elapsed_us: micros(click.at, approval.ready[click.action]) }
    }
    approval = null
    clearTimeout(current.timer)
    current.timer = setTimeout(() => finish(current, 'timeout', 'sse_timeout'), current.timeoutMs)
    current.clientSignal = init?.signal
    const signal = current.clientSignal ? AbortSignal.any([current.controller.signal, current.clientSignal]) : current.controller.signal
    try {
      current.started = now()
      firstStartedAt ??= current.started
      const response = await nativeFetch(resource, { ...init, signal })
      if (!current.finished) void observeResponse(current, response.clone())
      return response
    } catch (error) {
      if (!current.finished) {
        current.transportFailure = current.clientSignal?.aborted || error?.name === 'AbortError' ? 'abort' : 'fetch'
      }
      finish(current, 'error', 'sse_fetch_failed')
      throw error
    }
  }

  Object.defineProperty(globalThis, '__s6Timing', { value: {
    arm({ kind, threadId, timeoutMs, expectedMessage, action }) {
      if (active || !['chat', 'resume'].includes(kind) || typeof threadId !== 'string' || !id.test(threadId)
        || !Number.isInteger(timeoutMs) || timeoutMs <= 0 || timeoutMs > 60_000) throw new Error('sse_arm_invalid')
      const current = {
        kind, threadId, timeoutMs, expectedMessage, action, controller: new AbortController(),
        started: null, turnId: null, events: [], eventIds: new Set(), doneAt: null, closeAt: null,
        firstFeedback: null, firstAnswer: null, finalAnswer: null, terminalStatus: null, eventError: null,
        baselineBubbles: new Set(document.querySelectorAll('.message-row.assistant .bubble')), visibleAnswers: new Map(),
      }
      current.result = new Promise(resolve => { current.resolve = resolve })
      current.timer = setTimeout(() => finish(current, 'timeout', 'sse_not_dispatched'), timeoutMs)
      active = current
    },
    result() { return active.result },
    triggerFailed() { finish(active, 'error', 'sse_trigger_failed') },
    release() { active = null },
  } })
}

/** Install on a fresh Playwright page before navigation, before Vue captures fetch. */
async function prepareS6Timing(page) {
  await page.addInitScript(installS6Timing)
}

/** Time one real UI command. The caller supplies a Vue interaction, not a direct API request. */
async function measureUiRequest(page, options, trigger) {
  const endpoint = new URL(`/api/agent/${options.kind}`, page.url()).href
  let observedRequest
  let notifyFailure
  const failed = new Promise(resolve => { notifyFailure = resolve })
  const observe = request => {
    if (!observedRequest && request.method() === 'POST' && request.url() === endpoint) observedRequest = request
  }
  const observeFailure = request => {
    if (request !== observedRequest) return
    const code = request.failure()?.errorText
    notifyFailure(/^net::ERR_[A-Z0-9_]{1,80}$/.test(code ?? '') ? code : null)
  }
  await page.evaluate(spec => globalThis.__s6Timing.arm(spec), { timeoutMs: 60_000, ...options })
  page.on('request', observe)
  page.on('requestfailed', observeFailure)
  try {
    try { await trigger() }
    catch { await page.evaluate(() => globalThis.__s6Timing.triggerFailed()) }
    const result = await page.evaluate(() => globalThis.__s6Timing.result())
    if (observedRequest && result.browser_transport && result.browser_transport.failure_kind !== 'decode') {
      // Playwright may report transport failure just after the browser reader.
      // This diagnostic wait is outside the request's measured interval.
      let timer
      const code = await Promise.race([failed, new Promise(resolve => { timer = setTimeout(resolve, 125) })])
      clearTimeout(timer)
      if (code) result.browser_transport.network_error = code
    }
    return result
  } finally {
    page.off('request', observe)
    page.off('requestfailed', observeFailure)
    await page.evaluate(() => globalThis.__s6Timing.release())
  }
}

module.exports = { prepareS6Timing, measureUiRequest }
