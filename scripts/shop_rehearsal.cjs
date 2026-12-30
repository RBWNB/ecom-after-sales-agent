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
  page.setDefaultTimeout(env.FLASH_PILOT || env.FLASH_LIVE ? 90000 : 15000)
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
  // SSE done 之后页面还会读取会话快照，待同步结束再判断分页和采集历史。
  await page.getByText('正在同步会话…', {exact:true}).waitFor({state:'hidden'})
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
  await page.locator('.line.assistant .trace .foot').filter({hasText:'记录待同步'}).waitFor({state:'detached'})
  return page.locator('.line.user, .line.assistant').evaluateAll(rows =>
    rows.map(el => ({role:el.classList.contains('user')?'user':'assistant',
      text:el.innerText.trim(), quotes:[...el.querySelectorAll('.chat-source p')].map(p=>p.textContent)})))
}

async function main() {
  const offset = env.FLASH_LIVE && env.FLASH_PARENT ? Number(env.FLASH_OFFSET) : 0
  if (env.FLASH_LIVE) {
    assert.equal(steps.length, 47)
    assert.ok(env.FLASH_PARENT ? [4,29].includes(offset) : offset === 0)
    assert.equal(ledger.prepare("SELECT count(*) AS n FROM dispatch WHERE phase='plan' AND settled=1").get().n, offset)
  }
  if (env.FLASH_PILOT) assert.equal(steps.length, 3)
  const browser = await chromium.launch({executablePath:env.S6_CHROMIUM_EXECUTABLE, headless:true})
  let page, last, n
  const shops = new Map()
  try {
    for (const [i, step] of steps.entries()) {
      if (i < offset) continue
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
      if (env.FLASH_LIVE) {
        const versions = JSON.parse(fs.readFileSync('versions.json'))
        const raw = JSON.parse(fs.readFileSync('source-texts.json'))[step.shop]
        const version = versions[step.shop === 'lanyu' ? '岚屿' : '青禾']
        const replies = events.filter(e => e.type === 'assistant_message')
        const cards = replies.flatMap(e => e.citations || [])
        const refs = events.find(e => e.type === 'knowledge_search_result')?.source_refs || []
        for (const c of [...cards,...refs]) {
          assert.equal(c.version_id, version)
          assert.ok(c.quote && raw.includes(c.quote) && c.chunk_id.startsWith(version + ':'))
        }
        for (const c of cards) assert.ok(refs.some(r => r.chunk_id === c.chunk_id && r.quote === c.quote))
        const evidence = events.find(e => e.type === 'knowledge_evidence_result')
        assert.ok(!['verification_error','unavailable','budget_limited'].includes(evidence?.status))
        const generated = ledger.prepare("SELECT count(*) AS n FROM dispatch WHERE phase='answer' AND turn_id=?").get(turn).n
        if ([2,5,32,35].includes(i+1)) assert.equal(generated,1)
        if (i === 0) assert.ok(!generated && evidence?.reason_code === 'direct_capacity' && cards.some(c=>c.quote.includes('容量为 500 mL')))
        if (i === 2) {
          // 材质可经唯一原文直接摘录，两条路径都必须有末次复核和当前引文。
          const direct = generated === 0 && evidence?.reason_code === 'direct_field' &&
            evidence.metrics?.generation_attempted === false
          assert.ok((direct || generated === 1) && evidence?.status === 'supported' &&
            Number.isFinite(evidence.metrics?.final_validation_ms) &&
            cards.some(c=>c.quote.includes('双层不锈钢杯身')))
        }
        if (evidence && !events.some(e=>e.type === 'tool_result')) {
          for (const line of replies.flatMap(e=>e.content.split('\n')).filter(Boolean)) {
            assert.ok(cards.some(c=>c.quote.replace(/。$/,'') === line.replace(/。$/,'')) ||
              /^根据本次查到的资料，我暂时无法确认.+。$/.test(line) ||
              (evidence.status === 'no_sources' && !cards.length && !refs.length &&
                line === '我在本次检索范围内暂时没查到能回答这个问题的资料。') ||
              line === '以下是本轮核验到的资料摘录，请查看来源卡。', 'UNVERIFIED_STATEMENT')
          }
        }
      }
      console.log(i+1,Math.round(result.done),result.events.map(e=>e.type).join(','))
      assert.ok(!result.events.some(e=>['error','failed'].includes(e.type)))
    }
  } finally { ledger.close(); await browser.close() }
}
main().catch(e=>{console.error(e);process.exitCode=1})
