#!/usr/bin/env node
'use strict'

// Drives an already running isolated S6 browser scenario. It never starts the
// services, loads supplier credentials, retries a write or closes the ledger.
const assert = require('node:assert/strict')
const { execFileSync } = require('node:child_process')
const { createHash } = require('node:crypto')
const fs = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const readline = require('node:readline/promises')

const ROOT = fs.realpathSync(path.join(__dirname, '..'))
const WORK = path.join(ROOT, 'experiments', 'work', 's6-smoke')
const PYTHON = path.join(ROOT, 'agent', '.venv', 'bin', 'python')
const SERVICES = { java_url: 'http://127.0.0.1:8080', python_url: 'http://127.0.0.1:8000', web_url: 'http://127.0.0.1:5173' }
const WEB = SERVICES.web_url
const QUESTION = '快递没收到，帮我退款并投诉'
const OWNER = 'demo-user'
const ORDER = 'OD20261015001'
const HASH = /^[0-9a-f]{64}$/
const ID = /^[A-Za-z0-9_-]{1,96}$/
const RUN_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
const TIMEOUT = 60_000
const OPERATOR_TIMEOUT = 180_000
const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
const sha256 = value => createHash('sha256').update(value).digest('hex')
const environment = keys => Object.fromEntries(keys.filter(key => Object.hasOwn(process.env, key)).map(key => [key, process.env[key]]))
const BROWSER_ENV = environment(['PATH', 'HOME', 'LANG', 'TZ', 'TMPDIR'])
const SNAPSHOT_ENV = environment(['PATH', 'HOME', 'LANG', 'TZ', 'TMPDIR', 'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_CONFIG'])

function readJson(file) {
  assert.ok(fs.lstatSync(file).isFile(), 'S6 proof input must be a regular file')
  return JSON.parse(fs.readFileSync(file, 'utf8'))
}

function proofFile(run, name, value) {
  fs.writeFileSync(path.join(run, `${name}.json`), JSON.stringify(value, null, 2) + '\n', { flag: 'wx', mode: 0o600 })
}

function preflight(run, offline) {
  assert.equal(path.dirname(run), WORK, 'expected isolated experiments/work/s6-smoke/<run>')
  assert.equal(fs.realpathSync(run), run, 'linked S6 run directory refused')
  assert.match(path.basename(run), RUN_ID)
  const manifest = readJson(path.join(run, 'execution-manifest.json'))
  assert.equal(manifest.mode, 's6-smoke')
  assert.equal(manifest.run_id, path.basename(run))
  assert.equal(manifest.runtime_root, run)
  assert.deepEqual(manifest.services, SERVICES)
  assert.equal(manifest.paths.budget_db, path.join(run, 'budget.sqlite'))
  assert.match(manifest.database.schema, /^after_sales_s6_smoke_[0-9a-f]{12}$/)
  if (offline) {
    assert.equal(manifest.approvals.rate_checked_at, null)
  } else {
    const [approval] = manifest.approvals.reference
    const isFlash = approval === 'C53'
    const claim = readJson(path.join(WORK, { C49: 'c49-c50.claim.json', C51: 'c51.claim.json', C53: 'c53.claim.json' }[approval]))
    assert.equal(claim.run_id, manifest.run_id)
    assert.equal(claim.git_sha, manifest.freeze.head)
    assert.equal(claim.rate_checked_at, manifest.approvals.rate_checked_at)
    if (approval === 'C51' || isFlash) {
      const budget = readJson(path.join(run, 'retry-budget.json'))
      const parent = isFlash ? budget.previous : budget.first_run
      assert.equal(claim.workspace_host, manifest.approvals.workspace_host)
      assert.equal(budget.retry_run_id, manifest.run_id)
      assert.equal(parent.run_id, claim.parent_run_id)
      assert.equal(parent.ledger_sha256, claim.parent_ledger_sha256)
      assert.equal(budget.cumulative_limit_micros, parent.committed_upper_micros + claim.incremental_limit_micros)
      assert.equal(budget.cumulative_http_limit, parent.total_http_attempts + claim.incremental_http_limit)
      if (isFlash) {
        assert.equal(claim.model, manifest.model.name)
        assert.equal(claim.probe_sha256, parent.probe_sha256)
      }
    }
  }
  return manifest
}

function probeHealth() {
  return new Promise((resolve, reject) => {
    const request = http.get(`${SERVICES.python_url}/health`, { agent: false, signal: AbortSignal.timeout(5_000) }, response => {
      const chunks = []
      response.setEncoding('utf8')
      response.on('data', chunk => chunks.push(chunk))
      response.on('error', reject)
      response.on('end', () => {
        try {
          assert.equal(response.statusCode, 200)
          resolve(JSON.parse(chunks.join('')))
        } catch (error) { reject(error) }
      })
    })
    request.on('error', reject)
  })
}

function readBudget(run) {
  const code = `import json, sqlite3, sys
from pathlib import Path
db = sqlite3.connect(Path(sys.argv[1]).as_uri() + '?mode=ro', uri=True)
db.row_factory = sqlite3.Row
db.execute('BEGIN')
result = dict(db.execute('SELECT run_id, schema_version, halt_code FROM live_budget_run').fetchone())
result['calls'] = [dict(row) for row in db.execute('SELECT call_id, state, kind, error_code FROM live_budget_invocations ORDER BY call_id')]
print(json.dumps(result))
db.close()`
  return JSON.parse(execFileSync(PYTHON, ['-c', code, path.join(run, 'budget.sqlite')], {
    cwd: ROOT, env: SNAPSHOT_ENV, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'], timeout: 10_000,
  }))
}

function snapshot(run) {
  return JSON.parse(execFileSync(PYTHON, [path.join(ROOT, 'scripts', 'run_s6_smoke.py'), 'snapshot', run], {
    cwd: ROOT, env: SNAPSHOT_ENV, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'], timeout: 10_000,
  }))
}

async function reconciledSnapshot(run) {
  // The actual sink owns delivery. This read-only barrier prevents a pending
  // earlier log write from looking like a side effect of browser refresh.
  const deadline = performance.now() + 8_000
  while (performance.now() < deadline) {
    const ledger = readBudget(run)
    assert.equal(ledger.run_id, path.basename(run))
    assert.equal(ledger.schema_version, 2)
    assert.equal(ledger.halt_code, null, 'S6 ledger stopped')
    const state = snapshot(run)
    const found = state.ai_llm_call_log.map(row => row.call_id).sort()
    const expected = ledger.calls.map(row => row.call_id)
    assert.ok(found.every(callId => expected.includes(callId)), 'unexpected AI log ID')
    if (found.length === expected.length && ledger.calls.every(row => row.state === 'FINISHED' && row.error_code === null)) {
      assert.deepEqual(found, expected)
      return { state, calls: ledger.calls }
    }
    await wait(100)
  }
  throw new Error('s6_browser_log_barrier_timeout')
}

const successful = (sql, type) => sql.sys_operation_log.filter(row => row.operation_type === type && row.result === 'SUCCESS')
const currentResult = (events, tool) => events.find(event => event.type === 'tool_result' && event.tool === tool)

async function browserFlow(run, offline, operatorStdin, manifest, progress) {
  const health = await probeHealth()
  assert.equal(health.acceptance_mode, offline ? 'offline-preparation' : 'live-acceptance')

  const baseline = readJson(path.join(run, 'baseline.json'))
  const policy = readJson(path.join(run, 'policy.json')).sources
  const initial = await reconciledSnapshot(run)
  assert.equal(policy.length, 2)
  assert.deepEqual(initial.calls.map(row => row.kind), ['INDEX_EMBEDDING', 'INDEX_EMBEDDING'])
  assert.deepEqual({ ...initial.state, ai_llm_call_log: [] }, { ...baseline, ai_llm_call_log: [] })
  const { chromium } = require(process.env.S6_PLAYWRIGHT_MODULE || 'playwright')
  const executablePath = process.env.S6_CHROMIUM_EXECUTABLE
  const browser = await chromium.launch({ headless: offline, ...(executablePath ? { executablePath } : {}),
    env: BROWSER_ENV, args: ['--disable-background-networking', '--no-proxy-server'] })

  try {
    const viewport = { width: 1440, height: 1050 }
    const context = await browser.newContext({ viewport, serviceWorkers: 'block' })
    const requests = []
    const denied = []
    let permit = null
    await context.route('**/*', async route => {
      const request = route.request()
      const url = new URL(request.url())
      if (url.origin !== WEB) return route.abort()
      const method = request.method()
      if (url.pathname.startsWith('/api/')) requests.push({ method, path: url.pathname })
      if (method === 'GET' || method === 'HEAD') return route.continue()
      if (permit && method === permit.method && url.pathname === permit.pathname && !url.search) {
        let valid = false
        try { valid = permit.valid(request.postDataJSON()) } catch { /* Invalid body remains denied. */ }
        if (valid) {
          permit = null
          return route.continue()
        }
      }
      denied.push({ method, path: url.pathname })
      return route.abort()
    })

    const page = await context.newPage()
    page.setDefaultTimeout(TIMEOUT)
    const pageErrors = []
    page.on('pageerror', () => pageErrors.push('browser_page_error'))
    const at = (method, pathname, timeout) => page.waitForResponse(response => response.request().method() === method
      && new URL(response.url()).origin === WEB && new URL(response.url()).pathname === pathname, { timeout })
    const button = name => page.getByRole('button', { name, exact: true })

    async function writeResponse(method, pathname, valid, interact, timeout = TIMEOUT) {
      assert.equal(permit, null)
      assert.deepEqual(denied, [])
      permit = { method, pathname, valid }
      const [response] = await Promise.all([at(method, pathname, timeout), interact()])
      assert.equal(response.status(), 200)
      assert.equal(permit, null)
      assert.deepEqual(denied, [])
      return response
    }

    async function stream(endpoint, valid, interact, timeout) {
      const response = await writeResponse('POST', `/api/agent/${endpoint}`, valid, interact, timeout)
      assert.match(response.headers()['content-type'], /^text\/event-stream/)
      const events = (await response.text()).trim().split(/\r?\n\r?\n/).map(frame => {
        const payload = frame.split(/\r?\n/).filter(line => line.startsWith('data: ')).map(line => line.slice(6)).join('\n')
        return JSON.parse(payload)
      })
      assert.equal(events.filter(event => event.type === 'done').length, 1)
      assert.equal(events.at(-1).type, 'done')
      assert.ok(!events.some(event => ['error', 'write_outcome_unknown'].includes(event.type)))
      return events
    }

    async function readApi(pathname) {
      const response = await page.request.get(WEB + pathname, { timeout: 5_000, maxRedirects: 0 })
      assert.equal(response.status(), 200)
      return response.json()
    }

    const authority = new Map()
    for (const source of policy) {
      assert.match(source.faq_id, ID)
      const live = await readApi(`/api/faqs/${source.faq_id}`)
      for (const field of ['faq_id', 'version', 'content_version', 'source_location', 'content_hash', 'index_fingerprint']) {
        assert.equal(live[field], source[field])
      }
      assert.equal(live.version, 'demo-policy-v0.2')
      assert.match(live.content_hash, HASH)
      assert.equal(live.effective, true)
      assert.equal(live.sync_state, 'READY')
      assert.ok(live.index_fingerprint.endsWith(`|${manifest.index.collection}`))
      authority.set(live.faq_id, live)
    }
    assert.equal(authority.size, 2)

    progress.stage = 'waiting_approval'
    await page.goto(WEB + '/', { waitUntil: 'domcontentloaded' })
    const opened = await writeResponse('POST', '/api/agent/sessions', body => Object.keys(body).length === 0,
      () => button('新建会话').click())
    const payload = await opened.json()
    const thread = (payload.session ?? payload).thread_id
    assert.match(thread, ID)
    const waiting = await stream('chat', body => body.thread_id === thread && body.message === QUESTION && !body.question_id,
      () => button(QUESTION).click())
    const approvals = waiting.filter(event => event.type === 'approval_required')
    assert.equal(approvals.length, 1)
    const approval = approvals[0]
    assert.match(approval.approval_id, ID)
    assert.match(approval.turn_id, RUN_ID)
    assert.equal(approval.thread_id, thread)
    assert.equal(approval.complaint_pending, true)
    assert.equal(waiting.at(-1).status, 'WAITING_APPROVAL')
    assert.equal(Number(approval.refund_draft.amount), 199)
    assert.equal(approval.refund_draft.amount_read_only, true)
    assert.equal(approval.refund_draft.order_id, ORDER)
    for (const tool of ['query_order', 'query_logistics', 'refund_preview']) {
      const event = currentResult(waiting, tool)
      assert.ok(event?.ok && waiting.indexOf(event) < waiting.indexOf(approval), tool)
    }
    assert.ok(!waiting.some(event => ['submit_refund', 'create_ticket'].includes(event.tool)))
    await page.locator('.approval-card').getByText(/投诉待办理/).waitFor()
    const amount = page.locator('.approval-card').getByLabel(/退款金额/)
    assert.equal(await amount.inputValue(), '¥199.00')
    assert.equal(await amount.evaluate(input => input.readOnly), true)
    const before = (await reconciledSnapshot(run)).state
    assert.equal(before.refund_preview.length, 1)
    const preview = before.refund_preview[0]
    assert.deepEqual([preview.customer_id, preview.order_id, preview.agent_thread_id, preview.preview_status, Number(preview.amount_snapshot)],
      [OWNER, ORDER, thread, 'ELIGIBLE', 199])
    assert.equal(currentResult(waiting, 'refund_preview').result.preview_id, preview.preview_id)
    for (const table of ['refund_application', 'service_ticket', 'ticket_matter', 'ticket_supplement',
      'ticket_status_history', 'business_operation_receipt']) assert.deepEqual(before[table], [])
    for (const operation of ['QUERY_ORDER', 'QUERY_LOGISTICS', 'PREVIEW_REFUND']) assert.equal(successful(before, operation).length, 1)
    assert.deepEqual(successful(before, 'SUBMIT_REFUND'), [])
    assert.deepEqual(successful(before, 'CREATE_TICKET'), [])
    proofFile(run, 'sql-before-confirm', before)
    progress.checks.push('eligible_preview_only_before_confirm')

    progress.stage = 'confirm'
    const confirm = button('确认并提交模拟申请')
    if (operatorStdin) {
      const consoleInput = readline.createInterface({ input: process.stdin, output: process.stdout })
      try {
        const command = await consoleInput.question('S6 已核对确认前数据。输入 confirm 后在浏览器点击确认。\n',
          { signal: AbortSignal.timeout(OPERATOR_TIMEOUT) })
        assert.equal(command, 'confirm')
      } finally { consoleInput.close() }
    }
    const resume = await stream('resume', body => body.thread_id === thread && body.approval_id === approval.approval_id
      && body.action === 'confirm' && !Object.hasOwn(body, 'amount')
      && body.reason === approval.refund_draft.reason && body.notes === approval.refund_draft.notes, async () => {
      if (offline || operatorStdin) return confirm.click()
      process.stdout.write('S6 已核对确认前数据，请保留预填内容并点击浏览器中的「确认并提交模拟申请」。\n')
    }, offline || operatorStdin ? TIMEOUT : OPERATOR_TIMEOUT)
    const decision = resume.find(event => event.type === 'approval_decision' && event.action === 'confirm')
    const refund = currentResult(resume, 'submit_refund')
    const ticket = currentResult(resume, 'create_ticket')
    assert.ok(decision && refund?.ok && ticket?.ok)
    assert.ok(resume.indexOf(decision) < resume.indexOf(refund) && resume.indexOf(refund) < resume.indexOf(ticket))
    assert.match(decision.turn_id, RUN_ID)
    assert.notEqual(decision.turn_id, approval.turn_id)
    assert.ok([decision, refund, ticket, resume.at(-1)].every(event => event.thread_id === thread))
    assert.equal(refund.result.result_kind, 'created')
    assert.equal(ticket.result.result_kind, 'created')
    const refundId = refund.result.refund_id
    const ticketId = ticket.result.ticket_id
    assert.match(refundId, ID)
    assert.match(ticketId, ID)
    assert.notEqual(refundId, ticketId)
    assert.equal(refund.result.simulated, true)
    const answer = resume.findLast(event => event.type === 'assistant_message')
    assert.ok(answer?.content.includes(refundId) && answer.content.includes(ticketId) && answer.content.includes('199.00'))
    assert.ok(['supported', 'partial'].includes(answer.faq_status) && answer.citations.length > 0)
    const citations = answer.citations.map(citation => {
      const source = authority.get(citation.doc_id)
      assert.ok(source && citation.synthetic && citation.quote && source.answer.includes(citation.quote))
      for (const field of ['content_version', 'content_hash', 'index_fingerprint', 'version']) assert.equal(citation[field], source[field])
      return { faq_id: citation.doc_id, content_hash: citation.content_hash, quote_sha256: sha256(citation.quote) }
    })
    await page.locator('.approval-card').waitFor({ state: 'hidden' })
    const visibleReceipts = async () => {
      const timeline = page.locator('#execution-timeline')
      for (const [title, identifier] of [['模拟退款申请已创建', refundId], ['人工工单已创建', ticketId]]) {
        const row = timeline.locator('.timeline-item').filter({ hasText: title })
        await row.waitFor()
        assert.equal(await row.count(), 1)
        assert.ok((await row.innerText()).includes(identifier))
      }
    }
    await visibleReceipts()

    const after = (await reconciledSnapshot(run)).state
    assert.equal(after.refund_preview.length, 1)
    assert.deepEqual([after.refund_preview[0].preview_id, after.refund_preview[0].preview_status], [preview.preview_id, 'CONSUMED'])
    assert.equal(after.refund_application.length, 1)
    const application = after.refund_application[0]
    assert.deepEqual([application.refund_id, application.preview_id, application.agent_thread_id, application.customer_id,
      application.order_id, application.application_status, Number(application.amount), application.notes],
    [refundId, preview.preview_id, thread, OWNER, ORDER, 'PENDING', 199, approval.refund_draft.notes])
    assert.equal(after.service_ticket.length, 1)
    const complaint = after.service_ticket[0]
    assert.deepEqual([complaint.ticket_id, complaint.agent_thread_id, complaint.customer_id, complaint.order_id,
      complaint.status, complaint.issue_type], [ticketId, thread, OWNER, ORDER, 'PENDING', 'COMPLAINT'])
    assert.equal(after.ticket_matter.length, 1)
    assert.deepEqual([after.ticket_matter[0].matter_id, after.ticket_matter[0].current_ticket_id], [complaint.matter_id, ticketId])
    assert.deepEqual(after.ticket_supplement, [])
    assert.deepEqual(after.ticket_status_history.map(row => [row.ticket_id, row.from_status, row.to_status]), [[ticketId, null, 'PENDING']])
    for (const [operation, identifier] of [['SUBMIT_REFUND', refundId], ['CREATE_TICKET', ticketId]]) {
      assert.deepEqual(successful(after, operation).map(row => row.biz_id), [identifier])
    }
    const receiptHashes = after.business_operation_receipt.map(row => {
      assert.match(row.result_json_sha, HASH)
      assert.equal(Object.hasOwn(row, 'result_json'), false)
      assert.equal(row.customer_id, OWNER)
      return { operation_type: row.operation_type, result_json_sha: row.result_json_sha }
    }).sort((left, right) => left.operation_type.localeCompare(right.operation_type))
    assert.deepEqual(receiptHashes.map(row => row.operation_type), ['CREATE_TICKET', 'SUBMIT_REFUND'])
    assert.equal(new Set(receiptHashes.map(row => row.result_json_sha)).size, 2)
    proofFile(run, 'sql-after-confirm', after)
    progress.checks.push('one_refund_one_complaint_matching_browser_and_sql')

    progress.stage = 'refresh'
    const historyPath = `/api/agent/sessions/${thread}`
    const original = await readApi(historyPath)
    assert.equal(original.approval, null)
    assert.equal(original.has_more, false)
    const offset = requests.length
    const [restoredResponse] = await Promise.all([at('GET', historyPath), page.reload({ waitUntil: 'domcontentloaded' })])
    assert.equal(restoredResponse.status(), 200)
    const restored = await restoredResponse.json()
    assert.equal(restored.session.thread_id, thread)
    assert.equal(restored.approval, null)
    assert.equal(restored.has_more, false)
    assert.deepEqual(restored.messages, original.messages)
    assert.deepEqual(restored.events, original.events)
    assert.equal(new Set(restored.events.map(event => event.sequence)).size, restored.events.length)
    await visibleReceipts()
    assert.ok(requests.slice(offset).every(request => request.method === 'GET'))
    const refreshed = snapshot(run)
    assert.deepEqual(refreshed, after)
    proofFile(run, 'sql-after-refresh', refreshed)
    progress.checks.push('refresh_get_only_same_history_receipts_and_sql')

    progress.stage = 'seat'
    await page.getByRole('button', { name: /^坐席工单/ }).click()
    await page.locator('.ticket-row').filter({ hasText: ticketId }).click()
    assert.ok((await page.locator('.ticket-kicker').innerText()).includes(ticketId))
    const statusPath = `/api/tickets/${ticketId}/status`
    for (const [label, status] of [['开始处理', '处理中'], ['标记已处理', '已处理']]) {
      const response = await writeResponse('PATCH', statusPath, body => Object.keys(body).length === 1 && body.status === status,
        () => button(label).click())
      const updated = await response.json()
      assert.equal(updated.ticket_id, ticketId)
      assert.equal(updated.status, status)
    }
    await page.locator('.ticket-row').filter({ hasText: ticketId }).filter({ hasText: '已处理' }).waitFor()
    const final = snapshot(run)
    assert.equal(final.service_ticket.length, 1)
    assert.deepEqual(final.service_ticket[0], { ...complaint, status: 'RESOLVED' })
    const transitions = [...final.ticket_status_history].sort((a, b) => a.created_at.localeCompare(b.created_at))
    assert.deepEqual(transitions.map(row => [row.ticket_id, row.from_status, row.to_status]), [
      [ticketId, null, 'PENDING'], [ticketId, 'PENDING', 'PROCESSING'], [ticketId, 'PROCESSING', 'RESOLVED'],
    ])
    assert.deepEqual(successful(final, 'UPDATE_TICKET_STATUS').map(row => row.biz_id), [ticketId, ticketId])
    for (const table of Object.keys(final).filter(key => !['service_ticket', 'ticket_status_history', 'sys_operation_log'].includes(key))) {
      assert.deepEqual(final[table], after[table])
    }
    assert.deepEqual(requests.filter(request => request.method !== 'GET'), [
      { method: 'POST', path: '/api/agent/sessions' }, { method: 'POST', path: '/api/agent/chat' },
      { method: 'POST', path: '/api/agent/resume' }, { method: 'PATCH', path: statusPath }, { method: 'PATCH', path: statusPath },
    ])
    assert.deepEqual(denied, [])
    assert.deepEqual(pageErrors, [])
    proofFile(run, 'sql-after-seat', final)
    progress.checks.push('same_ticket_two_explicit_browser_status_changes')
    return { status: 'passed', run_id: manifest.run_id, offline, browser_version: browser.version(), viewport,
      thread_id: thread, refund_id: refundId, ticket_id: ticketId, answer_sha256: sha256(answer.content),
      chat_turn_id: approval.turn_id, resume_turn_id: decision.turn_id, refresh_sql_equal: true, receipt_hashes: receiptHashes,
      citations, checks: progress.checks, requests }
  } finally {
    await browser.close()
  }
}

async function main() {
  const args = process.argv.slice(2)
  if (args.length === 1 && args[0] === '--help') {
    process.stdout.write('Usage: node scripts/verify_s6_smoke_browser.cjs RUN_DIR [--offline | --operator-stdin]\n')
    return
  }
  const [directory, option] = args
  assert.ok(directory && (args.length === 1 || (args.length === 2 && ['--offline', '--operator-stdin'].includes(option))),
    'expected RUN_DIR [--offline | --operator-stdin]')
  const offline = option === '--offline'
  const operatorStdin = option === '--operator-stdin'
  const run = path.resolve(directory)
  const manifest = preflight(run, offline)
  const progress = { stage: 'preflight', checks: [] }
  // Failed and successful first attempts both retain the same exclusive marker.
  proofFile(run, 'browser-claimed', { run_id: manifest.run_id, offline })
  try {
    const result = await browserFlow(run, offline, operatorStdin, manifest, progress)
    proofFile(run, 'browser-result', result)
    process.stdout.write(JSON.stringify({ status: result.status, checks: result.checks, offline }) + '\n')
  } catch (error) {
    const code = typeof error.code === 'string' && /^[A-Z_]{1,60}$/.test(error.code) ? error.code : 'BROWSER_VERIFY_FAILED'
    const checkLine = Number(error.stack?.match(/verify_s6_smoke_browser\.cjs:(\d+):/)?.[1]) || null
    proofFile(run, 'browser-error', { status: 'failed', code, check_line: checkLine, ...progress })
    process.stderr.write(JSON.stringify({ status: 'failed', code, check_line: checkLine, stage: progress.stage }) + '\n')
    process.exitCode = 1
  }
}

main().catch(() => {
  process.stderr.write('{"status":"rejected","code":"BROWSER_PREFLIGHT_REJECTED"}\n')
  process.exitCode = 1
})
