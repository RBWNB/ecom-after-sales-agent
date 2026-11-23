'use strict'

const assert = require('node:assert/strict')
const { randomUUID } = require('node:crypto')
const http = require('node:http')
const { test } = require('node:test')
const { prepareS6Timing, measureUiRequest } = require('../s6_eval_browser.cjs')
const { captureS6Case } = require('../capture_s6_case.cjs')
const { captureFailure } = require('../capture_s6_rehearsal.cjs')

const browserModule = process.env.S6_PLAYWRIGHT_MODULE
const browserPath = process.env.S6_CHROMIUM_EXECUTABLE
const threadId = 's6-test-thread'
const utterance = '退款怎么确认？'
const approvalId = 'approval-for-timing-test'
const html = `<!doctype html><meta charset="utf-8">
<button id="chat">发送</button><section class="transcript"></section>
<script>
const clientFetch = globalThis.fetch
const thread = ${JSON.stringify(threadId)}
async function send(kind, body) {
  try {
    const controller = globalThis.testAbort ? new AbortController() : null
    const response = await clientFetch('/api/agent/' + kind, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...body, thread_id: thread }),
      signal: controller?.signal,
    })
    if (controller) setTimeout(() => controller.abort(), 100)
    const data = (await response.text()).split(/\\r?\\n/).filter(line => line.startsWith('data: '))
    for (const line of data) {
      let event
      try { event = JSON.parse(line.slice(6)) } catch { continue }
      if (event.type === 'approval_required') {
        const area = document.createElement('div'); area.className = 'approval-actions'
        const button = document.createElement('button'); button.textContent = '确认并提交模拟申请'
        button.onclick = () => { button.disabled = true; send('resume', { action: 'confirm', approval_id: event.approval_id }) }
        area.append(button); document.querySelector('.transcript').append(area)
      }
    }
  } catch { /* 夹具只模拟浏览器收到请求错误后的界面收尾。 */ }
}
document.querySelector('#chat').onclick = () => send('chat', { message: ${JSON.stringify(utterance)} })
</script>`

const frame = event => `data: ${JSON.stringify(event)}\r\n\r\n`

test('S6 浏览器诊断仅记录脱敏阶段和稳定错误码', () => {
  const failed = Object.assign(new Error('private request text'), {
    code: 'ETIMEDOUT', stderr: 'private fixture data',
  })
  assert.deepEqual(captureFailure('baseline_snapshot', failed), {
    phase: 'baseline_snapshot', code: 's6_capture_timeout',
  })
  assert.deepEqual(captureFailure('session_projection', new Error('s6_case_thread_invalid')), {
    phase: 'session_projection', code: 's6_case_thread_invalid',
  })
  assert.deepEqual(captureFailure('archive', { name: 'Error', message: 'private path', code: 'private code' }), {
    phase: 'archive', code: 's6_capture_unexpected_error',
  })
})

test('S6 会话创建后的前置快照错误不会被路由清理覆盖', async () => {
  const stages = []
  const failed = new Error('fixture unavailable')
  let guard
  // Playwright stub covers only the pre-dispatch evaluation boundary.
  const page = {
    addInitScript: async () => {},
    route: async (_pattern, handler) => { guard = handler },
    goto: async () => {},
    waitForResponse: async () => ({ status: () => 200, json: async () => ({ thread_id: threadId }) }),
    getByRole: () => ({ click: () => guard({
      request: () => ({
        url: () => 'http://127.0.0.1:5173/api/agent/sessions',
        method: () => 'POST', postDataJSON: () => ({}),
      }),
      continue: async () => {},
      abort: () => assert.fail('frozen session request was blocked'),
    }) }),
    waitForFunction: async () => {},
    unroute: async () => { throw new Error('cleanup failure') },
  }
  await assert.rejects(captureS6Case({
    page, webUrl: 'http://127.0.0.1:5173/',
    caseData: { origin: 'live', fixture: 'stalled_eligible', turns: [{ kind: 'chat', message: utterance }] },
    snapshot: async () => { throw failed },
    readAuthority: async () => { assert.fail('authority read reached after baseline failure') },
    onPhase: phase => stages.push(phase),
  }), error => error === failed)
  assert.deepEqual(stages, ['prepare_page', 'navigate', 'create_session', 'session_projection', 'baseline_snapshot'])
})

test('S6 浏览器计时覆盖完整 SSE 边界、HITL 和异常停止', {
  skip: !browserModule || !browserPath ? 'set S6_PLAYWRIGHT_MODULE and S6_CHROMIUM_EXECUTABLE for loopback Chrome' : false,
}, async t => {
  const { chromium } = require(browserModule)
  let requestCount = 0
  let scenario = 'approval'
  let aborted = false
  const server = http.createServer((request, response) => {
    if (request.url === '/') {
      response.setHeader('content-type', 'text/html; charset=utf-8')
      response.end(html)
      return
    }
    if (!['/api/agent/chat', '/api/agent/resume'].includes(request.url)) {
      response.writeHead(404).end()
      return
    }
    requestCount++
    response.setHeader('content-type', 'text/event-stream; charset=utf-8')
    const turnId = randomUUID()
    let ordinal = 0
    const sse = (type, fields) => frame({ type, thread_id: threadId, turn_id: turnId,
      event_id: `${turnId}:${++ordinal}`, ...fields })
    const done = sse('done', { interrupted: false, status: 'IDLE' })
    if (request.url.endsWith('/resume')) {
      response.end(sse('assistant_message', { content: '已收到确认。' }) + done)
      return
    }
    switch (scenario) {
      case 'approval': {
        const event = Buffer.from(sse('assistant_message', { content: '请核对。' }))
        const chinese = event.indexOf(Buffer.from('请'))
        // Split in the middle of one UTF-8 character and again inside CRLF.
        response.write(event.subarray(0, chinese + 1))
        setTimeout(() => response.write(event.subarray(chinese + 1, event.length - 1)), 15)
        setTimeout(() => response.write(event.subarray(event.length - 1)), 30)
        setTimeout(() => response.write(sse('approval_required', { approval_id: approvalId })
          + sse('done', { status: 'WAITING_APPROVAL', interrupted: true })), 45)
        setTimeout(() => response.end(), 125)
        break
      }
      case 'duplicate':
        response.end(done + done)
        break
      case 'wrong_thread':
        response.end(sse('done', { thread_id: 'other-thread', interrupted: false, status: 'IDLE' }))
        break
      case 'wrong_turn':
        response.end(sse('agent_started') + sse('done', { turn_id: randomUUID(), interrupted: false, status: 'IDLE' }))
        break
      case 'bad_json':
        response.end('data: {broken}\n\n' + done)
        break
      case 'truncated':
        response.end(done.trimEnd())
        break
      case 'unknown':
        response.end(sse('done', { interrupted: false, status: 'UNKNOWN' }))
        break
      case 'late_close':
        response.write(done)
        setTimeout(() => response.end(), 300)
        break
      case 'socket_destroy': {
        const socket = response.socket
        response.write(sse('agent_started'))
        setTimeout(() => socket.destroy(), 100)
        break
      }
      case 'bad_utf8':
        response.write(sse('agent_started'))
        setTimeout(() => response.end(Buffer.from([0xff])), 100)
        break
      case 'explicit_abort':
        response.write(sse('agent_started'))
        break
      case 'timeout':
        response.write(sse('agent_started'))
        response.on('close', () => { aborted = true })
        break
      default:
        response.end(done)
    }
  })
  t.after(() => { server.closeAllConnections(); server.close() })
  await new Promise((resolve, reject) => server.listen(0, '127.0.0.1', resolve).once('error', reject))

  const browser = await chromium.launch({ executablePath: browserPath, args: ['--no-proxy-server'] })
  t.after(() => browser.close())
  const page = await browser.newPage()
  await prepareS6Timing(page)
  await page.goto(`http://127.0.0.1:${server.address().port}/`)
  const chat = (timeoutMs = 2_000) => measureUiRequest(page, { kind: 'chat', threadId, expectedMessage: utterance, timeoutMs },
    () => page.locator('#chat').click())

  const waiting = await chat()
  assert.equal(waiting.status, 'done')
  assert.equal(waiting.terminal_status, 'WAITING_APPROVAL')
  assert.equal(waiting.events[0].content, '请核对。')
  assert.equal(waiting.elapsed_us, waiting.done_us)
  assert.ok(waiting.close_us > waiting.elapsed_us + 30_000)
  assert.ok(waiting.first_feedback_us <= waiting.elapsed_us)
  await page.getByRole('button', { name: '确认并提交模拟申请' }).waitFor()
  const resume = await measureUiRequest(page, { kind: 'resume', action: 'confirm', threadId },
    () => page.getByRole('button', { name: '确认并提交模拟申请' }).click())
  assert.equal(resume.status, 'done')
  assert.notEqual(resume.turn_id, waiting.turn_id)
  assert.equal(resume.hitl_evidence.source, 'vue_enabled_button_and_trusted_click')
  assert.ok(resume.hitl_wait_us > 0)
  assert.equal(waiting.case_elapsed_us, waiting.elapsed_us)
  assert.ok(resume.case_elapsed_us > waiting.elapsed_us + resume.elapsed_us)

  scenario = 'late_close'
  const lateClose = await chat(200)
  assert.equal(lateClose.status, 'done')
  assert.ok(lateClose.elapsed_us < 200_000)
  assert.ok(lateClose.close_us > 200_000)

  for (const [caseName, expected] of [
    ['duplicate', 'sse_after_done'], ['wrong_thread', 'sse_thread_mismatch'], ['wrong_turn', 'sse_turn_mismatch'],
    ['bad_json', 'sse_json_invalid'], ['truncated', 'sse_frame_truncated'], ['unknown', 'write_outcome_unknown'],
  ]) {
    scenario = caseName
    const result = await chat()
    assert.equal(result.status, 'error', caseName)
    assert.equal(result.error_code, expected, caseName)
  }

  scenario = 'socket_destroy'
  const disconnected = await chat()
  assert.equal(disconnected.status, 'error')
  assert.equal(disconnected.error_code, 'sse_read_failed')
  assert.equal(disconnected.done_us, null)
  assert.deepEqual(disconnected.events.map(event => event.type), ['agent_started'])
  assert.deepEqual(disconnected.browser_transport, {
    failure_kind: 'read', network_error: 'net::ERR_INCOMPLETE_CHUNKED_ENCODING',
  })

  scenario = 'bad_utf8'
  const undecodable = await chat()
  assert.equal(undecodable.error_code, 'sse_read_failed')
  assert.equal(undecodable.done_us, null)
  assert.deepEqual(undecodable.browser_transport, { failure_kind: 'decode' })

  scenario = 'explicit_abort'
  await page.evaluate(() => { globalThis.testAbort = true })
  const cancelled = await chat()
  await page.evaluate(() => { globalThis.testAbort = false })
  assert.equal(cancelled.error_code, 'sse_read_failed')
  assert.equal(cancelled.done_us, null)
  assert.equal(cancelled.browser_transport.failure_kind, 'abort')

  scenario = 'timeout'
  const timeout = await chat(250)
  assert.equal(timeout.status, 'timeout')
  assert.equal(timeout.error_code, 'sse_timeout')
  assert.equal(timeout.done_us, null)
  assert.equal(timeout.browser_transport, undefined)
  for (let index = 0; index < 20 && !aborted; index++) await new Promise(resolve => setTimeout(resolve, 10))
  assert.equal(aborted, true)

  await page.locator('#chat').click()
  assert.equal(requestCount, 13, 'unarmed UI command never reaches Java proxy')
})
