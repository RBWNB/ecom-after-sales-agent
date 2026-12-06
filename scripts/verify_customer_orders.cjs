// 使用两个独立浏览器上下文，验证重新登录后的消息来自服务端。
const assert = require('node:assert/strict')
const { chromium } = require(process.env.S6_PLAYWRIGHT_MODULE)
const base = process.env.STORE_WEB
async function signIn(page) {
  await page.goto(base)
  await page.locator('[name=username]').fill('buyer-lin')
  await page.locator('[name=password]').fill(process.env.STORE_PASSWORD)
  await page.getByRole('button', {name:'登录', exact:true}).click()
  await page.getByRole('heading', {name:'我的订单'}).waitFor()
}
async function ask(page, label, expectedText) {
  const action = page.getByRole('button', {name:label, exact:true})
  await page.waitForFunction(name => [...document.querySelectorAll('.quick-actions button')].some(
    button => button.textContent.trim() === name && !button.disabled), label)
  const replies = page.locator('.line.assistant')
  const count = await replies.count()
  await action.click()
  const reply = replies.nth(count)
  await reply.waitFor()
  if (expectedText) assert.match(await reply.innerText(), expectedText)
  await page.waitForFunction(() => !document.querySelector('.composer [role=status]'))
}
async function main() {
  const browser = await chromium.launch({executablePath:process.env.S6_CHROMIUM_EXECUTABLE})
  try {
    const ctx = await browser.newContext({viewport:{width:1440,height:900}})
    const page = await ctx.newPage()
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    await signIn(page)
    assert.equal(await page.locator('.order-card').count(),3)
    await page.locator('.order-card').filter({hasText:'耳机'}).getByRole('button').click()
    await ask(page,'查订单',/329/)
    await page.locator('.order-inspector').getByRole('button',{name:/键盘/}).click()
    await page.locator('.context-strip strong').filter({hasText:'键盘'}).waitFor()
    await ask(page,'查订单',/459/)
    assert.equal(await page.locator('.line.assistant').filter({hasText:'329'}).count(),0)
    await page.reload()
    await page.locator('.line.assistant').filter({hasText:'459'}).last().waitFor()
    await ctx.close()
    const mobile = await browser.newContext({viewport:{width:390,height:844},hasTouch:true})
    const phone = await mobile.newPage()
    phone.on('pageerror', e => errors.push(e.message))
    await signIn(phone)
    await phone.locator('.order-card').filter({hasText:'台灯'}).getByRole('button').click()
    const card = phone.locator('.refund-preview')
    await card.filter({hasText:'MC12010462 · ¥219.00'}).waitFor()
    assert.equal(await card.getByRole('button').count(),0)
    await phone.reload()
    await card.filter({hasText:'MC12010462 · ¥219.00'}).waitFor()
    await phone.getByRole('link',{name:'返回客服消息'}).click()
    await phone.locator('.contact-row').filter({hasText:'青禾数码'}).click()
    await phone.locator('.line.assistant').filter({hasText:'459'}).last().waitFor()
    assert.equal(await card.count(),0)
    await phone.getByRole('button',{name:'本店订单'}).click()
    await phone.getByRole('dialog').getByRole('button',{name:/耳机/}).click()
    await phone.locator('.line.assistant').filter({hasText:'329'}).last().waitFor()
    await ask(phone,'查物流',/物流|签收|DELIVERED/)
    assert.deepEqual(errors,[])
    await mobile.close()
  } finally { await browser.close() }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
