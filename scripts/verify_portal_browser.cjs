const assert = require('node:assert/strict')
const { randomBytes } = require('node:crypto')
const { chromium } = require(process.env.S6_PLAYWRIGHT_MODULE)

async function verify(page, phase) {
  const button = name => page.getByRole('button', { name, exact: true })
  const passwords = {
    admin: process.env.PORTAL_ADMIN_PASSWORD,
    operator: process.env.PORTAL_OPERATOR_PASSWORD,
    'client-a': process.env.PORTAL_A_PASSWORD,
    'client-b': process.env.PORTAL_B_PASSWORD,
    'empty-client': process.env.PORTAL_EMPTY_PASSWORD,
  }
  const login = async username => {
    await page.getByRole('heading', { name: '欢迎回来，有求必应' }).waitFor()
    await page.getByLabel('账号', { exact: true }).fill(username)
    await page.getByLabel('口令', { exact: true }).fill(passwords[username])
    await button('登录').click()
  }
  const responseTo = async (path, action) => {
    const [response] = await Promise.all([
      page.waitForResponse(reply => reply.request().method() === 'POST' && new URL(reply.url()).pathname === path),
      action(),
    ])
    assert.equal(response.status(), 200)
    return response
  }
  const actOnDraft = async label => {
    const reply = await responseTo('/api/agent/resume', () => button(label).click())
    const events = (await reply.text()).split(/\r?\n/).filter(line => line.startsWith('data:'))
      .map(line => JSON.parse(line.slice(5)))
    assert.equal(events.at(-1).type, 'done')
    assert.ok(!events.some(event => ['error', 'write_outcome_unknown'].includes(event.type)))
    await page.locator('.approval-card').waitFor({ state: 'hidden' })
    return events
  }

  await page.goto(process.env.PORTAL_BASE_URL || 'http://127.0.0.1:5173/')
  if (phase === 'expiry') {
    await login('client-b')
    await page.getByText('订单 OD20261201002', { exact: true }).waitFor()
    const [cookie] = (await page.context().cookies()).filter(item => item.name === 'after_sales_session')
    const remaining = cookie.expires * 1000 - Date.now()
    assert.ok(remaining > 0 && remaining <= 5000)
    await new Promise(resolve => setTimeout(resolve, remaining + 500))
    assert.equal((await page.request.get(new URL('/api/auth/me', page.url()).href)).status(), 401)
    await page.reload()
    await page.getByRole('heading', { name: '欢迎回来，有求必应' }).waitFor()
    await login('client-b')
    await page.getByText('订单 OD20261201002', { exact: true }).waitFor()
    return { ttl_seconds: 4, reauthenticated: true }
  }
  if (phase === 'roles') {
    await login('admin')
    await page.getByRole('heading', { name: '有应 · 管理后台' }).waitFor()
    await page.getByRole('listitem').filter({ hasText: '测试客户乙' }).getByRole('button', { name: '查看对话' }).click()
    await page.locator('.session-pick').first().click()
    await page.getByRole('region', { name: '会话消息' }).getByText('请查订单状态', { exact: true }).waitFor()
    await page.keyboard.press('Escape')
    await button('新建账号').click()
    const sheet = page.getByRole('dialog', { name: '新建账号' })
    await sheet.getByRole('combobox', { name: '角色' }).press('Enter')
    await sheet.getByRole('option', { name: '坐席', exact: true }).click()
    await page.getByLabel('账号', { exact: true }).fill('browser-agent')
    await page.getByLabel('显示名称', { exact: true }).fill('浏览器创建坐席')
    await page.getByLabel('初始口令', { exact: true }).fill(randomBytes(16).toString('hex'))
    await button('创建账号').click()
    const row = page.getByRole('listitem').filter({ hasText: '浏览器创建坐席' })
    await row.getByRole('button', { name: '停用' }).click()
    await button('确认停用').click()
    await row.getByRole('button', { name: '启用' }).waitFor()
    await button('知识库').click()
    await button('新增演示 FAQ').first().click()
    await page.locator('[name=faq_title]').fill('登录模式演示政策')
    await page.locator('[name=faq_answer]').fill('本条合成政策用于验收管理流程。')
    await page.locator('[name=faq_confirmed]').check()
    await button('保存演示 FAQ').click()
    await button('删除此 FAQ').click()
    await button('确认删除').click()
    await page.locator('.faq-history-note').waitFor()
    await button('日志中心').click()
    const logs = page.getByRole('region', { name: '日志中心' })
    await logs.getByRole('table').getByRole('row').filter({ hasText: 'admin' }).first().waitFor()
    await logs.getByRole('row').filter({hasText:'admin'}).first().getByRole('button',{name:'查看'}).click()
    const drawer = page.getByRole('dialog',{name:'日志详情'})
    await drawer.getByRole('heading',{name:'环境信息'}).waitFor()
    await drawer.getByText('原始日志 JSON',{exact:true}).click()
    await drawer.locator('pre').waitFor()
    assert.match(JSON.parse(await drawer.locator('pre').innerText()).user_agent, /^Chrome · /)
    await drawer.getByRole('button',{name:'关闭'}).click()
    await button('操作日志').click()
    await logs.getByRole('table').getByRole('row').filter({ hasText: '删除 FAQ' }).waitFor()
    await button('智能体运行日志').click()
    const run = logs.getByRole('table').getByRole('row').filter({ hasText: 'client-b' }).first()
    await run.getByRole('button', { name: '查看', exact: true }).click()
    await page.getByRole('heading', { name: '执行时间线' }).waitFor()
    await drawer.getByText(/降级未发生/).waitFor()
    await drawer.getByText(/订单号.*值已隐藏/).first().waitFor()
    await button('查阅公开消息').click()
    await page.locator('.log-sheet .portal-messages article').first().waitFor()
    await page.keyboard.press('Escape')
    await button('退出登录').click()
    await login('empty-client')
    await page.getByRole('heading', { name: '暂无可查询的订单' }).waitFor()
    await button('退出登录').click()
    await login('client-b')
    await page.getByText('订单 OD20261201002', { exact: true }).waitFor()
    await page.reload()
    await page.getByText('订单 OD20261201002', { exact: true }).waitFor()
    return { admin_history: true, log_center: true, account_maintenance: true, faq_create_delete: true, no_order: true, customer_refresh: true }
  }

  await login('client-a')
  await page.getByText('订单 OD20261015001', { exact: true }).waitFor()
  const draft = page.locator('.approval-card')
  if (phase === 'preview' || phase === 'cancel') {
    const session = await responseTo('/api/agent/sessions', () => button('新会话').click())
    const { thread_id } = await session.json()
    if (phase === 'cancel') {
      await page.locator('.composer textarea').fill('快递没收到，帮我申请退款')
      await button('发送').click()
    } else {
      await button('快递没收到，帮我退款并投诉').click()
    }
    const amount = draft.locator('.approval-amount')
    await amount.waitFor()
    assert.equal(await amount.innerText(), '¥199.00')
    assert.equal(await amount.evaluate(field => !field.isContentEditable && field.matches("dd")), true)
    await page.reload()
    await draft.waitFor()
    if (phase === 'cancel') {
      const result = await actOnDraft('取消申请')
      assert.equal(result.at(-1).thread_id, thread_id)
    }
    return { thread_id }
  }

  assert.equal(phase, 'finish')
  await page.locator('.session-row').filter({ hasText: '快递没收到，帮我退款并投诉' }).first().click()
  await draft.waitFor()
  const events = await actOnDraft('确认并提交模拟申请')
  const receipt = tool => events.find(event => event.type === 'tool_result' && event.tool === tool && event.ok).result
  const refund = receipt('submit_refund')
  const ticket = receipt('create_ticket')
  assert.equal(refund.result_kind, 'created')
  assert.equal(ticket.result_kind, 'created')
  await page.reload()
  await page.getByLabel('技术事件').check()
  for (const id of [refund.refund_id, ticket.ticket_id]) {
    await page.locator('#execution-timeline .timeline-item').filter({ hasText: id }).first().waitFor()
  }
  await button('退出登录').click()
  await login('operator')
  const row = page.locator('.ticket-row').filter({ hasText: ticket.ticket_id })
  await button('接入').first().click()
  await Promise.all([
    page.waitForResponse(r => r.request().method()==='POST' && new URL(r.url()).pathname.endsWith('/end') && r.ok()),
    button('结束接待').click(),
  ])
  await page.getByRole('heading',{name:'工单列表'}).waitFor()
  await button('退款审核').click()
  const refundRow = page.locator('.refund-queue li').filter({ hasText: refund.refund_id })
  await refundRow.getByRole('button', { name: '领取审核' }).click()
  await page.getByLabel('顾客可见的审核意见').fill('已复核物流停滞及退款资料')
  await button('通过模拟申请').click()
  await page.locator('.refund-review-detail h3').filter({ hasText: '模拟退款申请审核通过' }).waitFor()
  await button('工单').click()
  await row.click()
  await page.getByLabel('工单处理结论').fill('模拟退款申请已完成审核')
  await button('标记已处理').click()
  await row.filter({ hasText: '已处理' }).waitFor()
  return { thread_id: events.at(-1).thread_id, refund_id: refund.refund_id, ticket_id: ticket.ticket_id }
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.S6_CHROMIUM_EXECUTABLE, headless: true })
  try {
    const page = await browser.newPage()
    page.setDefaultTimeout(12000)
    const errors = []
    page.on('pageerror', error => errors.push(error.name))
    const result = await verify(page, process.argv[2])
    assert.deepEqual(errors, [])
    console.log(JSON.stringify(result))
  } finally {
    await browser.close()
  }
}

main().catch(error => { console.error(error); process.exitCode = 1 })
