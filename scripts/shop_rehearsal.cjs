// 浏览器只读取订单和顾客输入。使用页面已有的 SSE 计时和浏览器收到的原始事件。
const assert = require('node:assert/strict')
const fs = require('node:fs')
const env = process.env
const { chromium } = require(env.S6_PLAYWRIGHT_MODULE)
const { DatabaseSync } = require('node:sqlite')
const ledger = new DatabaseSync('budget.sqlite', {readOnly:true})
const steps = JSON.parse(fs.readFileSync('steps.json'))
const button = (page, name) => page.getByRole('button', {name, exact:true})

async function login(browser) {
  const page = await browser.newPage()
  page.setDefaultTimeout(env.FLASH_PILOT ? 90000 : 15000)
  await page.goto(env.STORE_WEB)
  await page.locator('[name=username]').fill('buyer-lin')
  await page.locator('[name=password]').fill(env.STORE_PASSWORD)
  await button(page, '登录').click()
  await page.getByRole('heading', {name:'我的订单'}).waitFor()
  return page
}

async function lines(page, n) {
  const users = page.locator('.line.user')
  await users.first().waitFor()
  // 一页可能在顾客消息和答复之间截断。看分页标记，不能只数问题。
  const more = button(page, '继续载入记录')
  for (let i = 0; i < n && await more.isVisible(); i++) {
    const previous = await users.count()
    const loaded = page.waitForResponse(r=>r.url().includes('/api/agent/sessions/') && r.url().includes('after_sequence='))
    await more.click()
    const response = await loaded
    const snapshot = await response.json()
    if (!snapshot.has_more) await more.waitFor({state:'hidden'})
    else await users.nth(previous).waitFor()
  }
  assert.equal(await users.count(), n)
  await page.locator('.line.assistant').last().waitFor()
  return page.locator('.line.user, .line.assistant').evaluateAll(rows =>
    rows.map(el => ({role:el.classList.contains('user')?'user':'assistant',
      text:el.innerText.trim(), quotes:[...el.querySelectorAll('.chat-source p')].map(p=>p.textContent)})))
}

async function main() {
  if (env.FLASH_PILOT) assert.equal(steps.length, 3)
  const browser = await chromium.launch({executablePath:env.S6_CHROMIUM_EXECUTABLE, headless:true})
  let page, last, n
  const shops = new Map()
  try {
    for (const [i, step] of steps.entries()) {
      if (last !== step.order) {
        page = shops.get(step.shop)
        if (page) await page.goto(env.STORE_WEB + '/customer/#orders')
        else {
          page = await login(browser)
          shops.set(step.shop,page)
        }
        await page.locator('.order-card').filter({hasText:step.order}).locator('.contact.ask').click()
        n = 0
        last = step.order
      }
      await page.getByLabel('咨询内容').fill(step.text)
      const sent = page.waitForResponse(r=>new URL(r.url()).pathname === '/api/agent/chat')
      await button(page,'发送消息').click()
      const response = await sent
      assert.equal(response.status(),200)
      await response.finished()
      const events = (await response.text()).split('\n').filter(s=>s.startsWith('data:')).map(s=>JSON.parse(s.slice(5)))
      const turn = events[0].turn_id
      await page.waitForFunction(id=>performance.getEntriesByName('shop:done').at(-1)?.detail.turn_id===id,turn)
      const result = await page.evaluate(()=>({
        first:performance.getEntriesByName('shop:first-result').at(-1)?.duration,
        done:performance.getEntriesByName('shop:done').at(-1)?.duration
      }))
      result.events = events
      assert.ok(result?.done)
      fs.writeFileSync('sse-'+(i+1)+'.json', JSON.stringify(result), {flag:'wx'})
      assert.equal(result.events.at(-1).type, 'done')
      assert.equal(result.events.at(-1).interrupted, false)
      assert.equal(ledger.prepare('SELECT stop FROM batch').get().stop,null)
      assert.equal(ledger.prepare('SELECT count(*) AS n FROM dispatch WHERE settled=0').get().n,0)
      assert.equal(ledger.prepare("SELECT count(*) AS n FROM dispatch WHERE phase='plan' AND turn_id=?").get(turn).n,1)
      assert.ok(events.filter(e=>e.type==='tool_result').every(e=>e.ok &&
        ['query_order','query_order_items','query_product_info'].includes(e.tool)))
      const before = await lines(page, ++n)
      const start = performance.now()
      await page.reload()
      const after = await lines(page,n)
      const refresh = performance.now()-start
      fs.writeFileSync('turn-'+(i+1)+'.json',JSON.stringify({...result,before,after,refresh}),{flag:'wx'})
      console.log(i+1,Math.round(result.done),result.events.map(e=>e.type).join(','))
      assert.ok(!result.events.some(e=>['error','failed'].includes(e.type)))
    }
  } finally { ledger.close(); await browser.close() }
}
main().catch(e=>{console.error(e);process.exitCode=1})
