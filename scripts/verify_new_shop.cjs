// 由独立新店验收启动器分阶段调用。各角色单独登录，重复写入检查沿用原始请求。
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const env = process.env
const { chromium } = require(env.S6_PLAYWRIGHT_MODULE)
const base = env.STORE_WEB
const item = '雾岭随行保温杯'
const fixtures = path.join(__dirname, 'fixtures/new-shop')
const button = (scope, name) => scope.getByRole('button', { name, exact: true })
const shot = (page, name) => page.screenshot({ path: name + '.png', animations: 'disabled' })
const headers = { 'X-After-Sales-Request': '1' }
const [step, order, image, version] = process.argv.slice(2)

async function login(browser, name, password) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } })
  page.setDefaultTimeout(12000)
  await page.goto(base)
  await page.locator('[name=username]').fill(name)
  await page.locator('[name=password]').fill(password)
  await button(page, '登录').click()
  if (name === 'buyer-lin') await page.getByRole('heading', { name: '我的订单' }).waitFor()
  return page
}
const buyer = browser => login(browser, 'buyer-lin', env.STORE_PASSWORD)
const seat = browser => login(browser, 'lanyu-one', env.NEW_SEAT)
async function post(page, suffix, action) {
  const [r] = await Promise.all([
    page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname.endsWith(suffix)),
    action()
  ])
  assert.ok(r.ok(), suffix + ' ' + r.status())
  return r
}
async function visibleImage(scope, key) {
  const img = scope.locator('img[src*="/image?v=' + key + '"]').first()
  await img.waitFor()
  await img.evaluate(async el => { await el.decode() })
  assert.ok(await img.evaluate(el => el.naturalWidth > 0))
}

async function setup(browser) {
  const admin = await login(browser, 'admin', env.NEW_ADMIN)
  await button(admin, '新建账号').click()
  const dialog = admin.locator('dialog[open]')
  for (const [label, value] of [['角色', '坐席'], ['负责店铺', '岚屿户外']]) {
    await dialog.getByRole('combobox', { name: label }).press('Enter')
    await dialog.getByRole('option', { name: value }).click()
  }
  await dialog.getByLabel('账号', { exact: true }).fill('lanyu-one')
  await dialog.getByLabel('显示名称').fill('林舟')
  await dialog.getByLabel('初始口令').fill(env.NEW_SEAT)
  await post(admin, '/api/admin/accounts', () => button(dialog, '创建账号').click())
  await admin.locator('li').filter({ hasText: '林舟' }).filter({ hasText: '岚屿户外' }).first().waitFor()
  await shot(admin, '01-admin')
  const staff = await seat(browser)
  await button(staff, '本店商品').click()
  const row = staff.locator('.product').filter({ hasText: item })
  await row.locator('.product-row').click()
  assert.equal(await staff.locator('.product-row').count(), 1)
  await button(row, '上架商品').waitFor()
  const editor = row.locator('.media-editor')
  await editor.getByLabel('选择商品图').setInputFiles(path.join(fixtures, 'wuling.png'))
  await editor.getByAltText('商品图预览').waitFor()
  await button(editor, '保存商品图').click()
  await editor.getByText('已保存商品图').waitFor()
  await visibleImage(row, '')
  await staff.reload()
  await button(staff, '本店商品').click()
  await visibleImage(row, '')
  await row.locator('.product-row').click()
  await button(row, '上架商品').click()
  await row.getByText('已上架', { exact: true }).waitFor()
  await shot(staff, '02-product')
}

async function shopping(browser) {
  const page = await buyer(browser)
  await page.goto(base + '/customer/#mall')
  const tile = page.locator('.catalog article').filter({ hasText: item })
  await visibleImage(tile, image)
  for (const value of ['岚屿户外', '松针绿 · 500 mL', '129.90']) assert.ok((await tile.innerText()).includes(value))
  if (step === 'add') await shot(page, '03-mall')
  if (step !== 'pay') {
    await post(page, '/api/customer/cart', () => tile.locator('.add').click())
    await tile.locator('.add span').filter({ hasText: '1' }).waitFor()
    if (step === 'add') return
  }
  await page.goto(base + '/customer/#cart')
  const row = page.locator('article.row').filter({ hasText: item })
  await visibleImage(row, image)
  if (step === 'second') {
    await post(page, '/api/customer/cart', () => button(row, '增加 ' + item).click())
    await row.locator('.stepper span').filter({ hasText: '2' }).waitFor()
  }
  await row.getByRole('checkbox').check()
  await page.locator('.summary .pay').click()
  const dialog = page.locator('dialog[open]')
  await dialog.getByText(step === 'pay' ? /129.90/ : /259.80/).first().waitFor()
  await shot(page, step === 'pay' ? '04-order' : '07-order')
  const paid = await post(page, '/cart/checkout', () => button(dialog, '确认支付').click())
  const replay = await page.request.post(paid.url(), { headers, data: paid.request().postDataJSON() })
  assert.equal(replay.status(), 409)
}

async function openChat(browser) {
  const page = await buyer(browser)
  const card = page.locator('.order-card').filter({ hasText: order })
  await visibleImage(card, image)
  await card.locator('.contact.ask').click()
  await visibleImage(page.locator('.context-strip'), image)
  return page
}
async function ask(page, text) {
  await page.getByLabel('咨询内容').fill(text)
  const reply = await post(page, '/api/agent/chat', () => button(page, '发送消息').click())
  const events = (await reply.text()).split('\n').filter(l => l.startsWith('data:')).map(l => JSON.parse(l.slice(5)))
  assert.ok(events.some(e => e.type === 'done'))
  return events
}
async function chat(browser) {
  const page = await openChat(browser)
  await button(page, '查订单').click()
  const receipt = page.getByRole('article', { name: '订单查询结果' }).last()
  await receipt.filter({ hasText: order }).waitFor()
  assert.match(await receipt.innerText(), /129.90/)
  const events = await ask(page, '雾岭随行保温杯清洁保养应该用什么海绵？')
  const reply = events.find(e => e.type === 'assistant_message')
  const guide = fs.readFileSync(path.join(fixtures, 'guide.txt'), 'utf8')
  assert.ok(reply.citations?.length && reply.citations.every(c => c.quote && guide.includes(c.quote)
    && (c.version === version || c.version_id === version || c.doc_id === version)), JSON.stringify(reply))
  await page.reload()
  await visibleImage(page.locator('.context-strip'), image)
  await page.locator('.chat-source summary').first().click()
  await page.locator('.chat-source p').filter({ hasText: '米白色海绵' }).first().waitFor()
  await shot(page, '05-rag')
  const staff = await seat(browser)
  const other = await login(browser, 'qinghe-one', env.OTHER_SEAT)
  await button(other, '接待').waitFor()
  await button(staff, '接待').waitFor()
  const tickets = await staff.request.get(base + '/api/tickets')
  assert.ok(tickets.ok())
  assert.deepEqual(await tickets.json(), [])
  const start = await post(page, '/api/handoffs', () => button(page, '转人工').click())
  const room = await start.json()
  const queue = await other.request.get(base + '/api/handoffs/queue')
  assert.ok(queue.ok() && !(await queue.json()).some(r => r.id === room.id))
  assert.equal((await other.request.post(base + '/api/handoffs/' + room.id + '/claim', { headers })).status(), 403)
  await button(staff, '接待').click()
  await button(staff, '接入').click()
  await page.getByText('本店坐席接待中', { exact: true }).waitFor()
  await page.getByLabel('咨询内容').fill('请核对保温杯订单')
  await button(page, '发送消息').click()
  await staff.getByLabel('人工接待消息').getByText('请核对保温杯订单').last().waitFor()
  await staff.getByLabel('回复客户').fill('已核对松针绿保温杯一件。')
  await button(staff, '发送回复').click()
  await page.getByText('已核对松针绿保温杯一件。', { exact: true }).waitFor()
  await shot(staff, '06-handoff')
  await button(staff, '结束接待').click()
  await button(page, '转人工').waitFor()
}
async function refund(browser) {
  const page = await openChat(browser)
  const events = await ask(page, '我要申请退款')
  assert.ok(events.some(e => e.type === 'approval_required'))
  const card = page.locator('.approval-editor')
  // SSE 先展示金额，随后同步 Java 的预检状态。等待可确认状态再核对可编辑字段。
  await card.getByText('退款申请待确认', { exact: true }).waitFor()
  await card.getByLabel('退款原因').waitFor()
  await card.getByLabel('补充说明').waitFor()
  await card.getByText(/259.80/).first().waitFor()
  await card.locator('.approval-order').filter({ hasText: order }).waitFor()
  assert.equal(await card.locator('input').count(), 2)
  if (step === 'cancel') {
    await shot(page, '08-confirm')
    await button(card, '取消申请').click()
    await card.waitFor({ state: 'detached' })
  } else {
    await card.getByLabel('退款原因').fill('物流长时间停滞')
    await button(card, '确认并提交模拟申请').click()
    await page.getByText('待客服审核', { exact: true }).waitFor()
  }
}
async function approve(browser) {
  const staff = await seat(browser)
  await button(staff, '退款审核').click()
  await button(staff, '领取审核').click()
  await staff.getByLabel('顾客可见的审核意见').fill('已核实模拟物流停滞')
  await shot(staff, '09-review')
  const r = await post(staff, '/decisions', () => button(staff, '通过模拟申请').click())
  const replay = await staff.request.post(r.url(), { headers, data: r.request().postDataJSON() })
  assert.ok(replay.ok())
}
async function finalView(browser) {
  const page = await buyer(browser)
  const rows = page.locator('.order-card').filter({ hasText: item })
  await rows.nth(1).waitFor()
  assert.equal(await rows.count(), 2)
  for (const row of await rows.all()) await visibleImage(row, image)
  await rows.filter({ hasText: order }).getByText('¥259.80 已退回模拟余额').waitFor()
  await rows.filter({ hasText: '129.90' }).locator('.order-status').filter({ hasText: '已签收' }).waitFor()
  await shot(page, '10-orders')
  await rows.filter({ hasText: order }).locator('.contact.ask').click()
  await page.getByText('模拟退款申请审核通过', { exact: true }).waitFor()
  await shot(page, '11-refunded')
  await page.goto(base + '/customer/#me')
  await page.locator('.profile-link').filter({ hasText: '模拟余额' }).getByText('¥4870.10').waitFor()
  await shot(page, '12-balance')
}
async function main() {
  const browser = await chromium.launch({ executablePath: env.S6_CHROMIUM_EXECUTABLE, headless: true })
  try {
    await ({ setup, add: shopping, pay: shopping, second: shopping, chat, cancel: refund,
      confirm: refund, approve, final: finalView })[step](browser)
  } catch (error) {
    for (const [i, ctx] of browser.contexts().entries()) {
      const page = ctx.pages()[0]
      if (page) await shot(page, 'debug-' + step + '-' + i).catch(() => {})
    }
    throw error
  } finally {
    await browser.close()
  }
}
main().catch(e => { console.error(e); process.exitCode = 1 })
