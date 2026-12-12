// 构建后的离线动效回归。所有接口由本地测试数据替代，禁用外部连接。
const { chromium } = require(process.env.S6_PLAYWRIGHT_MODULE)
const assert = require('node:assert/strict')
const path = require('node:path')
const dist = path.resolve(__dirname, '../web/dist')
const orders = ['DELIVERED', 'WAITING_FOR_DELIVERY'].map((status, index) => ({
  order_id:['QH12020826','QH12050318'][index], item_name:['机械键盘','耳机'][index],
  amount:'99.00', paid_date:'2026-12-01', shop_name:'测试店铺', shop_id:'demo',
  photo_key:['keyboard','earbuds'][index], order_status:status,
}))
const session = {thread_id:'local-test',status:'IDLE',state_version:1}
const errors = []
async function screen(browser, role, mobile = false, reduced = false) {
  const page = await browser.newPage({
    viewport:mobile ? {width:390,height:844} : {width:1320,height:850},
    reducedMotion:reduced ? 'reduce' : 'no-preference',
  })
  // 记录真实 Web Animation 的启动，避免依赖 CI 截图时机。
  await page.addInitScript(() => {
    const animate = Element.prototype.animate
    window.productFlights = 0
    window.addFlights = 0
    Element.prototype.animate = function (...args) {
      const animation = animate.apply(this,args)
      if (this.matches('.context-strip img')) window.productFlights++
      if (this.matches('.cart-flight')) window.addFlights++
      return animation
    }
  })
  page.setDefaultTimeout(4000)
  page.on('pageerror', e => errors.push(e.message))
  const cart = {revision:1,balance:'1000.00',products:orders.map((o,i)=>({
    product_id:String(i),shop_id:o.shop_id,shop_name:o.shop_name,photo_key:o.photo_key,
    name:o.item_name,price:o.amount,listed:true,quantity:0,version:1,
  }))}
  await page.routeWebSocket('**/*', () => {})
  await page.route('**/*', route => {
    const req = route.request()
    const { hostname, pathname:p } = new URL(req.url())
    if (hostname !== 'motion.test') return route.abort()
    if (!p.startsWith('/api/')) {
      const file = path.join(dist,p.endsWith('/') ? p + 'index.html' : p)
      return file.startsWith(dist + path.sep) ? route.fulfill({path:file}) : route.abort()
    }
    if (role === 'login' && p === '/api/auth/me') return route.fulfill({status:401})
    if (p === '/api/customer/cart') {
      if (req.method() === 'POST') {
        const change = req.postDataJSON()
        if (change.product === '1') return route.fulfill({status:409,json:{}})
        cart.products[0].quantity = change.quantity
        cart.revision++
      }
      return route.fulfill({json:cart})
    }
    const fixtures = {
      '/api/auth/mode':{mode:'sa-token'},
      '/api/auth/me':{id:'test',role,display_name:'演示',shop_id:'demo',shop_mode:true,customer_orders_enabled:role==='CUSTOMER'},
      '/api/customer/orders':orders, '/api/customer/recent':[],
      '/api/agent/sessions':req.method()==='POST' ? session : {items:[session]},
      '/api/agent/sessions/local-test':{session,events:[],messages:[]},
      '/api/refund-forms':{forms:[],reviews:[]}, '/api/handoffs/current':{},
      '/api/admin/accounts':{items:[]}, '/api/handoffs/queue':[],
    }
    const data = fixtures[p] ?? (p.endsWith('/summary') ? {total:0} :
      p.startsWith('/api/admin/logs/') ? {items:[]} : p.endsWith('/address') ? {requests:[]} : [])
    return route.fulfill({json:data})
  })
  await page.goto('https://motion.test/' + (role === 'CUSTOMER' ? 'customer/#orders' : ''))
  return page
}
const button = (page, name) => page.getByRole('button',{name,exact:true})
async function checkGlide(page, selector, reduced = false) {
  const active = page.locator(selector)
  await active.waitFor()
  const name = await active.evaluate(el => getComputedStyle(el,'::before').animationName)
  assert.equal(name, reduced ? 'none' : 'yy-glide')
}
async function checkCustomer(browser, mobile, reduced) {
  const page = await screen(browser, 'CUSTOMER', mobile, reduced)
  await page.locator('.order-card').first().waitFor()
  await page.locator('.order-filters button').filter({hasText:'已签收'}).click()
  await page.locator('.order-card').last().waitFor()
  assert.equal(await page.locator('.order-card:visible').count(),1)
  await page.locator('.order-card .contact').first().click()
  const chat = page.locator('.conversation')
  await chat.waitFor()
  assert.equal(await page.evaluate(()=>window.productFlights), reduced ? 0 : 1)
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth))
  assert.equal(await chat.evaluate(el=>getComputedStyle(el).animationName), reduced ? 'none':'yy-arrive')
  if (mobile) {
    await button(page,'本店订单').click()
    await page.locator('.order-sheet[open]').waitFor()
    await page.keyboard.press('Escape')
    assert.equal(await page.locator('dialog[open]').count(),0)
    await page.getByRole('link',{name:'返回客服消息'}).click()
    await page.locator('.tabbar a[href="#me"]').click()
  } else {
    await page.locator('.rail a[href="#me"]').click()
    await checkGlide(page, '.rail a.active[href="#me"]', reduced)
  }
  await page.locator('.profile').waitFor()
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth))
  if (reduced) assert.equal(await page.evaluate(()=>document.getAnimations().filter(a=>a.animationName?.startsWith('yy-')).length),0)
  await page.close()
}
async function checkShopping(browser, mobile, reduced) {
  const page = await screen(browser,'CUSTOMER',mobile,reduced)
  const nav = mobile ? '.tabbar' : '.rail'
  await page.locator(nav + ' a[href="#mall"]').click()
  await button(page,'加入购物车 耳机').click()
  await page.getByText('购物车或商品已变化，请重新核对。').waitFor()
  assert.equal(await page.evaluate(()=>window.addFlights),0)
  await button(page,'加入购物车 机械键盘').click()
  await page.getByText('已加入购物车').waitFor()
  assert.equal(await page.evaluate(()=>window.addFlights),reduced ? 0 : 1)
  await page.locator(nav + ' a[href="#cart"]').click()
  await page.getByLabel('选择 机械键盘').check()
  await button(page,'增加 机械键盘').click()
  await page.locator('.summary strong').getByText('¥198.00').waitFor()
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth))
  await button(page,'减少 机械键盘').click()
  await page.locator('.summary strong').getByText('¥99.00').waitFor()
  await button(page,'删除 机械键盘').click()
  await button(page,'取消').click()
  await button(page,'删除 机械键盘').click()
  await button(page,'确认删除').click()
  await page.getByText('购物车还是空的').waitFor()
  await page.locator('.store').waitFor({state:'detached'})
  await page.close()
}
async function main() {
  const browser = await chromium.launch({channel:'chrome',headless:true})
  try {
    const login = await screen(browser,'login')
    await login.locator('.sign-in-sheet').waitFor()
    const toggle = login.locator('.theme-toggle')
    assert.equal(await toggle.evaluate(el => getComputedStyle(el).animationName),'none')
    await toggle.click()
    await login.locator('html.dark').waitFor()
    await login.close()
    await checkCustomer(browser,false,false)
    await checkCustomer(browser,true,false)
    await checkCustomer(browser,false,true)
    await checkShopping(browser,false,false)
    await checkShopping(browser,true,false)
    await checkShopping(browser,true,true)
    const admin = await screen(browser,'ADMIN')
    await button(admin,'新建账号').click()
    await admin.locator('.account-sheet[open]').waitFor()
    await admin.keyboard.press('Escape')
    await button(admin,'日志中心').click()
    await checkGlide(admin,'.topbar .surface-nav .active')
    await button(admin,'智能体运行日志').click()
    await button(admin,'模型调用明细').click()
    await checkGlide(admin,'.log-subtabs .active')
    await admin.emulateMedia({reducedMotion:'reduce'})
    await checkGlide(admin,'.log-subtabs .active',true)
    await admin.close()
    const staff = await screen(browser,'AGENT')
    for (const name of ['工单','改址审核','本店商品','接待']) {
      await button(staff,name).click()
      await checkGlide(staff,'.staff-sections [aria-pressed=true]')
    }
    await staff.close()
    assert.deepEqual(errors,[])
    console.log('Motion checks passed: login, theme, customer, shopping, mobile, reduced motion, admin and agent.')
  } finally { await browser.close() }
}
main().catch(error=>{console.error(error);process.exitCode=1})
