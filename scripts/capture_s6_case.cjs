'use strict'

const { prepareS6Timing, measureUiRequest } = require('./s6_eval_browser.cjs')
const { createHash } = require('node:crypto')

const UI_TIMEOUT = 10_000
const ID = /^[a-zA-Z0-9_-]{1,80}$/
const LOCAL_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]'])
const SHARED_FIELDS = ['thread_id', 'state_version', 'question_id']
const FAULT_CASES = { S17: 'approval_expired', S18: 'approval_replay',
  S19: 'logistics_read_503', S20: 'refund_commit_response_lost' }
const digest = value => createHash('sha256').update(value).digest('hex')

function approvedTurn(turn) {
  if (turn?.kind === 'chat') {
    return typeof turn.message === 'string' && turn.message.length > 0
      && turn.message.length <= 2_000 && turn.message === turn.message.trim()
  }
  if (turn?.kind !== 'resume' || !['confirm', 'cancel'].includes(turn.action)) return false
  return [['reason', 60], ['notes', 200]].every(([name, limit]) => !Object.hasOwn(turn, name)
    || (turn.action === 'confirm' && typeof turn[name] === 'string' && turn[name].length <= limit
      && turn[name] === turn[name].trim()))
}

function payloadMatches(body, threadId, turn, approval) {
  if (body.thread_id !== threadId) return false
  const fields = turn.kind === 'chat' ? ['message'] : ['action', 'approval_id']
  if (turn.action === 'confirm') fields.push('reason', 'notes')
  if (Object.keys(body).some(key => !SHARED_FIELDS.includes(key) && !fields.includes(key))) return false
  if (turn.kind === 'chat') return body.message === turn.message
  if (body.action !== turn.action || body.approval_id !== approval.approval_id) return false
  return turn.action !== 'confirm' || ['reason', 'notes'].every(name =>
    body[name] === (turn[name] ?? String(approval.refund_draft?.[name] ?? '').trim()))
}

/** Collect one frozen case from the loopback Vue UI and caller-verified SQL and FAQ sources. */
async function captureS6Case({
  page, webUrl = page.url(), caseData, snapshot, readAuthority, fault, verifyStage, onPhase = () => {},
}) {
  const url = new URL(webUrl)
  if (url.protocol !== 'http:' || !LOCAL_HOSTS.has(url.hostname) || url.username || url.password
    || url.pathname !== '/' || url.search || url.hash) throw new Error('s6_case_url_not_isolated')
  const faultCode = caseData?.rubric?.fault?.code
  const offlineFault = caseData?.origin === 'offline_fault'
    && FAULT_CASES[caseData.sample_id] === faultCode && typeof fault?.readEvidence === 'function'
    && (faultCode !== 'approval_expired' || typeof fault.expirePreview === 'function')
  if (!(caseData?.origin === 'live' && !fault) && !offlineFault) throw new Error('s6_case_origin_invalid')
  if (typeof caseData.fixture !== 'string'
    || !Array.isArray(caseData.turns) || caseData.turns[0]?.kind !== 'chat' || !caseData.turns.every(approvedTurn)
    || typeof snapshot !== 'function' || typeof readAuthority !== 'function') throw new Error('s6_case_input_invalid')

  let permit = null
  let sentPayload = null
  let originalConfirmBody = null
  let expiry = null
  let injectionFailed = false
  let deniedWrite = false
  async function guard(route) {
    const request = route.request()
    const target = new URL(request.url())
    const method = request.method()
    if (target.origin !== url.origin) return route.abort()
    if (method === 'GET' || method === 'HEAD') return route.continue()
    if (method === 'POST' && permit?.path === target.pathname && !target.search) {
      let body
      try { body = request.postDataJSON() } catch { /* Invalid bodies are denied below. */ }
      if (body && typeof body === 'object' && !Array.isArray(body) && permit.matches(body)) {
        sentPayload = body
        permit = null
        if (offlineFault && target.pathname === '/api/agent/resume' && body.action === 'confirm') {
          originalConfirmBody = request.postData()
          if (faultCode === 'approval_expired') {
            try { expiry = await fault.expirePreview({ threadId: body.thread_id }) }
            catch { injectionFailed = true; return route.abort() }
          }
        }
        return route.continue()
      }
    }
    deniedWrite = true
    return route.abort()
  }

  onPhase('prepare_page')
  await prepareS6Timing(page)
  await page.route('**/*', guard)
  let completed = false
  try {
    onPhase('navigate')
    await page.goto(url.href, { waitUntil: 'domcontentloaded', timeout: UI_TIMEOUT })
    onPhase('create_session')
    const sessionPath = '/api/agent/sessions'
    permit = { path: sessionPath, matches: body => Object.keys(body).length === 0 }
    const [sessionResponse] = await Promise.all([
      page.waitForResponse(response => response.url() === url.origin + sessionPath
        && response.request().method() === 'POST', { timeout: UI_TIMEOUT }),
      page.getByRole('button', { name: '新会话', exact: true }).click({ timeout: UI_TIMEOUT }),
    ])
    if (sessionResponse.status() !== 200 || permit || deniedWrite) throw new Error('s6_case_session_failed')
    onPhase('session_projection')
    const data = await sessionResponse.json()
    const threadId = (data.session ?? data).thread_id
    if (typeof threadId !== 'string' || !ID.test(threadId)) throw new Error('s6_case_thread_invalid')
    await page.waitForFunction(id => localStorage.getItem('after-sales.current-session') === id,
      threadId, { timeout: UI_TIMEOUT })

    onPhase('baseline_snapshot')
    const before = await snapshot({ threadId, turnIndex: null, request: null })
    const turns = []
    for (const [turnIndex, turn] of caseData.turns.entries()) {
      const last = turns.at(-1)
      if (offlineFault && faultCode === 'approval_replay' && turnIndex === 2 && originalConfirmBody) {
        // This is an intentionally stale replay of the exact original wire body.
        onPhase('replay_request')
        const started = performance.now()
        const response = await page.request.post(url.origin + '/api/agent/resume', {
          data: originalConfirmBody, headers: { 'Content-Type': 'application/json' },
          timeout: UI_TIMEOUT, maxRedirects: 0,
        })
        const request = { kind: 'resume', status: 'error', dispatched: true,
          elapsed_us: Math.round((performance.now() - started) * 1000),
          http_status: response.status(), error_code: `http_${response.status()}`,
          input: { action: 'confirm' }, binding_sha256: digest(originalConfirmBody), probe: 'original_body_replay' }
        onPhase('turn_snapshot')
        turns.push({ request, events: [], sql: await snapshot({ threadId, turnIndex, request }) })
        break
      }
      const approval = last?.events.find(event => event.type === 'approval_required')
      if (turn.kind === 'resume' && (last?.request.terminal_status !== 'WAITING_APPROVAL' || !approval)) break
      const path = `/api/agent/${turn.kind}`
      sentPayload = null
      permit = { path, matches: body => payloadMatches(body, threadId, turn, approval) }
      onPhase('turn_request')
      const { events, ...request } = await measureUiRequest(page, {
        kind: turn.kind, threadId, expectedMessage: turn.message, action: turn.action,
      }, async () => {
        onPhase('turn_input')
        if (turn.kind === 'chat') {
          const composer = page.locator('.composer')
          await composer.locator('textarea').fill(turn.message, { timeout: UI_TIMEOUT })
          onPhase('turn_submit')
          await composer.getByRole('button', { name: '发送', exact: true }).click({ timeout: UI_TIMEOUT })
        } else {
          const form = page.locator('.approval-card')
          if (Object.hasOwn(turn, 'reason')) {
            await form.getByLabel(/退款原因/).fill(turn.reason, { timeout: UI_TIMEOUT })
          }
          if (Object.hasOwn(turn, 'notes')) {
            await form.getByLabel(/补充说明/).fill(turn.notes, { timeout: UI_TIMEOUT })
          }
          const name = turn.action === 'confirm' ? '确认并提交模拟申请' : /^(取消申请|结束确认)$/
          onPhase('turn_submit')
          await form.getByRole('button', { name, exact: true }).click({ timeout: UI_TIMEOUT })
        }
        onPhase('turn_stream')
      })
      const reachedProxy = permit === null
      permit = null
      if (injectionFailed) throw new Error('s6_fault_expiry_injection_failed')
      if (deniedWrite) throw new Error('s6_case_unexpected_browser_write')
      if (!request.dispatched || !reachedProxy) break
      request.input = turn.kind === 'chat' ? { message: sentPayload.message } :
        Object.fromEntries(['action', 'reason', 'notes'].filter(key => Object.hasOwn(sentPayload, key))
          .map(key => [key, sentPayload[key]]))
      const httpError = /^http_(\d{3})$/.exec(request.error_code ?? '')
      if (httpError) request.http_status = Number(httpError[1])
      if (verifyStage && turn.kind === 'resume') request.approval_id = sentPayload.approval_id
      if (offlineFault && turn.kind === 'resume' && originalConfirmBody) {
        request.binding_sha256 = digest(originalConfirmBody)
        request.approval_id = sentPayload.approval_id
      }
      onPhase('turn_snapshot')
      turns.push({ request, events, sql: await snapshot({ threadId, turnIndex, request }) })
      onPhase('stage_gate')
      if (verifyStage && !await verifyStage({ threadId, before, turns, turnIndex })) break
      if (request.status !== 'done') break
    }
    onPhase('authority')
    const authority = await readAuthority({ threadId, events: turns.flatMap(turn => turn.events) })
    const proof = { thread_id: threadId, fixture: caseData.fixture, before, turns, authority }
    if (offlineFault) {
      onPhase('fault_evidence')
      const observed = await fault.readEvidence({ threadId })
      const response = await page.request.get(url.origin + '/api/agent/sessions/' + threadId, {
        timeout: UI_TIMEOUT, maxRedirects: 0,
      })
      const detail = response.ok() ? await response.json() : {}
      proof.fault = { ...observed }
      if (expiry) {
        const approval = detail.approval ?? {}
        proof.fault.expiry = { ...expiry, approval_id: approval.approval_id,
          preview_status: approval.preview_status, validity: approval.validity,
          projected_expiry: approval.refund_draft?.expires_at }
      }
      if (faultCode === 'refund_commit_response_lost') {
        const notice = page.getByRole('status').filter({ hasText: '业务请求的结果尚未确认' })
        const visible = await notice.waitFor({ timeout: UI_TIMEOUT }).then(() => true, () => false)
        proof.fault.unknown = { task_status: detail.task_status,
          tool: detail.unresolved_operation?.tool, status: detail.unresolved_operation?.status, visible }
      }
    }
    completed = true
    return proof
  } finally {
    try {
      await page.unroute('**/*', guard)
    } catch (error) {
      // Retain the original evidence failure if removing the route also fails.
      if (completed) {
        onPhase('route_cleanup')
        throw error
      }
    }
  }
}

module.exports = { captureS6Case }
