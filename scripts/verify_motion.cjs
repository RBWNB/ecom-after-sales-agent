// 构建后的离线动效回归。所有接口由本地测试数据替代，禁用外部连接。
const { chromium } = require(process.env.S6_PLAYWRIGHT_MODULE)
const assert = require('node:assert/strict')
const path = require('node:path')
const dist = path.resolve(__dirname, '../web/dist')
const orders = ['DELIVERED', 'WAITING_FOR_DELIVERY'].map((status, index) => ({
  order_id:['QH12020826','QH12050318'][index], item_name:['机械键盘','耳机'][index],
  amount:'99.00', paid_date:'2026-12-01', shop_name:'测试店铺', shop_id:'demo',
  photo_key:['keyboard','earbuds'][index], order_status:status,
  simulated:true, logistics_status:index ? 'IN_TRANSIT' : 'DELIVERED',
  last_event_summary:index ? '包裹在途中' : '顾客已确认收货',
}))
const session = {thread_id:'local-test',status:'IDLE',state_version:1}
const errors = []
async function screen(browser, role, mobile = false, reduced = false) {
  const page = await browser.newPage({
    viewport:mobile ? {width:390,height:844} : {width:1320,height:850},
    hasTouch:mobile,
    reducedMotion:reduced ? 'reduce' : 'no-preference',
  })
  // 记录真实 Web Animation 的启动，避免依赖 CI 截图时机。
  await page.addInitScript(() => {
    // 只记录运行中音频上下文的采样长度，仍走浏览器原生播放。
    const start = AudioBufferSourceNode.prototype.start
    window.soundStarts = []
    AudioBufferSourceNode.prototype.start = function (...args) {
      start.apply(this,args)
      if (this.context.state === 'running') window.soundStarts.push(Math.round(this.buffer.duration*1000))
    }
    const animate = Element.prototype.animate
    window.productFlights = 0
    window.addFlights = 0
    window.avatarFlights = 0
    Element.prototype.animate = function (...args) {
      const animation = animate.apply(this,args)
      if (this.matches('.context-strip img')) window.productFlights++
      if (this.matches('.chat-header .seal')) window.avatarFlights++
      if (this.matches('.cart-flight')) window.addFlights++
      return animation
    }
  })
  page.setDefaultTimeout(4000)
  page.on('pageerror', e => errors.push(e.message))
  let unread = true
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
    if (p === '/api/customer/cart/checkout') {
      assert.deepEqual(req.postDataJSON(),{revision:cart.revision,versions:{'0':1}})
      cart.products[0].quantity=0
      cart.balance='901.00'
      cart.revision++
      return route.fulfill({json:cart})
    }
    if (p === '/api/customer/cart') {
      if (req.method() === 'POST') {
        const change = req.postDataJSON()
        if (change.product === '1') return route.fulfill({status:409,json:{}})
        cart.products[0].quantity = change.quantity
        cart.revision++
      }
      return route.fulfill({json:cart})
    }
    if (p.endsWith('/draft') && req.method()==='POST') return route.fulfill({json:{
      provider:'mock',conclusion:'您好，方便确认一下收货情况吗？',note:'核实签收记录'
    }})
    if (p==='/api/customer/inbox/read') unread=false
    const fixtures = {
      '/api/customer/inbox':{has_unread:unread,items:[{
        shop_id:'demo',order_id:orders[0].order_id,thread_id:'local-test',unread,
        last_message:'物流咨询',last_message_at:'2026-12-26T12:00:00Z',
        read_snapshot:unread?[{source_type:'AI',source_id:'local-test',thread_id:'local-test',sequence:1}]:[],
      }]},
      '/api/customer/inbox/read':{has_unread:false,items:[]},
      '/api/tickets':orders.map((order,i)=>({
        ticket_id:'TK20261211-ABE0BF4AD7FF21F'+i,type:'人工协助',priority:'普通',status:'处理中',
        user_id:'store-customer-a',order_id:order.order_id,customer_goal:i ? '转人工' : '包裹显示已签收，还没收到',
        facts:'物流显示已签收',completed_actions:'已查询订单和物流',unresolved_issues:'顾客未收到包裹',
        next_action:'联系顾客核实签收情况',updated_at:'2026-12-12T12:10:00Z',created_at:'2026-12-12T12:00:00Z',
      })),
      '/api/auth/mode':{mode:'sa-token',captcha_enabled:role==='login'},
      '/api/staff/products':orders.map((o,i)=>({name:o.item_name,product_id:'test-'+i,
        photo_key:o.photo_key,price:o.amount,listed:i===0,version:1,variant:'标准版',description:'演示商品'})),
      '/api/auth/me':{id:'test',role,media_enabled:role==='AGENT',display_name:'青禾坐席一',documents_enabled:false,shop_id:'demo',shop_mode:true,customer_orders_enabled:role==='CUSTOMER'},
      '/api/customer/assets':{orders:[],cases:[],addresses:[]},
      '/api/customer/orders':orders, '/api/customer/recent':[
        {order_id:orders[0].order_id,thread_id:'local-test',title:'物流咨询'},
      ],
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
async function checkLogTab(page, selector) {
  await checkGlide(page, selector)
  const styles = await page.locator(selector).evaluate(el => ({
    group: getComputedStyle(el.parentElement).isolation,
    button: getComputedStyle(el).isolation,
    shadow: getComputedStyle(el).boxShadow,
    tint: getComputedStyle(el, '::before').backgroundColor,
  }))
  assert.deepEqual(styles, {group:'isolate', button:'auto', shadow:'none', tint:'rgb(252, 236, 231)'})
}
async function checkCustomer(browser, mobile, reduced) {
  const page = await screen(browser, 'CUSTOMER', mobile, reduced)
  const dot = page.locator((mobile?'.tabbar':'.rail nav')+' .unread-dot')
  await dot.waitFor()
  assert.equal(await dot.evaluate(el=>getComputedStyle(el).animationName==='none'),reduced)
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
  await page.locator('.personal').waitFor()
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth))
  if (reduced) assert.equal(await page.evaluate(()=>document.getAnimations().filter(a=>a.animationName?.startsWith('yy-')).length),0)
  await page.close()
}
async function checkEcho(browser) {
  const page = await screen(browser,'CUSTOMER',true)
  const tab = name=>page.locator('.tabbar a[href="#'+name+'"]')
  await page.locator('.track').first().click()
  await page.locator('.journey .shipment').waitFor()
  await page.locator('.track').first().click()
  await page.locator('.journey .shipment').waitFor({state:'detached'})
  await tab('messages').click()
  await page.locator('.contact-row .unread-dot').waitFor()
  await page.locator('.contact-row').click()
  await page.locator('.conversation').waitFor()
  assert.equal(await page.evaluate(()=>window.avatarFlights),1)
  await page.getByRole('link',{name:'返回客服消息'}).click()
  await tab('me').click()
  await page.locator('.personal').waitFor()
  assert.equal(await page.locator('.personal .clay strong').textContent(),'¥1000.00')
  assert.equal(await page.locator('.echo-pill').evaluate(el=>el.style.transform),'translateX(400%)')
  await page.locator('.masthead .theme-toggle').click()
  await page.locator('html.dark:not(.theme-switching)').waitFor()
  assert.equal(await page.locator('.personal .mascot').evaluate(el=>getComputedStyle(el,'::before').content),'""')
  assert.equal(await page.locator('.masthead .echo-toggle').count(),0)
  const motion = page.getByRole('switch',{name:'界面动效'})
  assert.equal(await motion.getAttribute('aria-checked'),'true')
  await motion.click()
  await tab('orders').click()
  await page.locator('.order-list').waitFor()
  assert.equal(await page.locator('.echo-particle').count(),0)
  assert.equal(await page.locator('.order-card').first().evaluate(el=>getComputedStyle(el).animationName),'none')
  await tab('me').click()
  assert.equal(await motion.getAttribute('aria-checked'),'false')
  await motion.click()
  assert.equal(await page.locator('html[data-quiet]').count(),0)
  await button(page,'问问小应').click()
  await page.locator('.context-strip').waitFor()
  assert.equal(await page.locator('.context-strip strong').textContent(),'耳机')
  await page.close()
}
async function checkShopping(browser, mobile, reduced) {
  const page = await screen(browser,'CUSTOMER',mobile,reduced)
  const nav = mobile ? '.tabbar' : '.rail'
  await page.locator(nav + ' a[href="#mall"]').click()
  if (mobile && !reduced) {
    const touch = await page.context().newCDPSession(page)
    await page.locator('.catalog').waitFor()
    const refresh = page.waitForRequest(req => req.url().endsWith('/api/customer/cart') && req.method()==='GET')
    for (const y of [210,255,310,365,410,0]) {
      await touch.send('Input.dispatchTouchEvent',{
        type:y===210?'touchStart':y?'touchMove':'touchEnd', touchPoints:y?[{x:130,y}]:[],
      })
    }
    await refresh
    await touch.detach()
  }
  await button(page,'加入购物车 耳机').click()
  await page.getByText('购物车或商品已变化，请重新核对。').waitFor()
  assert.equal(await page.evaluate(()=>window.addFlights),0)
  await button(page,'加入购物车 机械键盘').click()
  await page.getByText('已加入购物车').waitFor()
  assert.deepEqual(await page.evaluate(()=>window.soundStarts.slice(-2)),[309,750])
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
async function checkCheckout(browser) {
  const page=await screen(browser,'CUSTOMER')
  await page.locator('.rail a[href="#mall"]').click()
  await button(page,'加入购物车 机械键盘').click()
  await page.getByText('已加入购物车').waitFor()
  await page.locator('.rail a[href="#cart"]').click()
  await page.getByLabel('选择 机械键盘').check()
  const pay=page.locator('.summary .pay')
  await pay.click()
  const dialog=page.getByRole('dialog',{name:'确认支付'})
  await dialog.getByText('支付后余额 ¥901.00').waitFor()
  assert.equal(await button(dialog,'取消').evaluate(el=>getComputedStyle(el).outlineStyle),'none')
  await button(dialog,'取消').click()
  await page.route('**/api/customer/cart/checkout',route=>route.fulfill({status:409,json:{}}),{times:1})
  await pay.click()
  await button(dialog,'确认支付').click()
  await page.getByText('购物车或商品已变化，请重新核对。').waitFor()
  await page.getByRole('dialog').waitFor({state:'hidden'})
  assert.ok(page.url().endsWith('#cart'))
  await pay.click()
  await button(dialog,'确认支付').click()
  await page.getByText('模拟支付成功',{exact:true}).waitFor()
  await page.getByText(/已生成 1 笔订单，售后保障已建立/).waitFor()
  await page.close()
}

async function checkCheckoutSample(browser) {
  const page=await screen(browser,'CUSTOMER')
  await page.goto('https://motion.test/prototype/checkout/index.html')
  const dialog=page.getByRole('dialog')
  const capture=async name=>{
    if (process.env.CHECKOUT_PREVIEW) await page.screenshot({path:process.env.CHECKOUT_PREVIEW+name+'.png',animations:'disabled'})
  }
  await dialog.getByText('支付后余额 ¥4870.10').waitFor()
  await dialog.locator('img').evaluate(el=>el.decode())
  for (const [width,height] of [[1024,800],[390,844],[320,568]]) {
    await page.setViewportSize({width,height})
    assert.ok(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth && el.getBoundingClientRect().bottom<=innerHeight))
    assert.ok(await dialog.locator('.total').evaluate(el=>el.getBoundingClientRect().bottom<=innerHeight))
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))
    await capture(width)
  }
  await button(dialog,'取消').click()
  await button(page,'余额不足').click()
  assert.ok(await button(dialog,'确认支付').isDisabled())
  await page.keyboard.press('Escape')
  await page.setViewportSize({width:390,height:844})
  await page.locator('.theme-toggle').click()
  await page.locator('html.dark:not(.theme-switching)').waitFor()
  await button(page,'多件商品').click()
  await dialog.getByText('支付后余额 ¥4432.10').waitFor()
  await capture('multiple')
  await button(dialog,'确认支付').click()
  await dialog.getByText('小应正在确认…').waitFor()
  await page.keyboard.press('Escape')
  assert.ok(await dialog.isVisible())
  await dialog.getByText('模拟支付成功',{exact:true}).waitFor()
  await capture('success')
  await dialog.waitFor({state:'hidden'})
  await page.close()
}

async function checkLogin(browser, mobile, reduced) {
  const page = await screen(browser, 'login', mobile, reduced)
  const ticket = '123e4567-e89b-12d3-a456-426614174000'
  const submissions = []
  // 仅在离线页面模拟官方组件回调和登录响应，真实拖动由本机联调检查。
  await page.evaluate(() => {
    /** 离线测试替身，只暴露登录页使用的组件生命周期。 */
    window.TAC = class {
      constructor(options, style) { this.options = { ...options, style } }
      init() { window.check = this.options }
      destroyWindow() { window.check = null }
    }
  })
  await page.route('**/api/auth/login', route => {
    submissions.push(route.request().postDataJSON())
    return route.fulfill({ status: submissions.length === 1 ? 401 : 204 })
  })
  await page.route('**/api/auth/me', route => route.fulfill({json:{role:'CUSTOMER'}}))
  if (mobile) await page.setViewportSize({width:320,height:568})
  await page.getByRole('heading', { name:'欢迎回来，有求必应' }).waitFor()
  const password = page.locator('#login-password')
  for (const field of ['#login-account','#login-password']) {
    assert.equal(await page.locator(field).evaluate(el => getComputedStyle(el).textAlign),'left')
  }
  const submit = page.locator('.sign-in-action')
  await page.locator('.login-friend').click()
  await page.locator('.login-friend .greeting').waitFor()
  await page.locator('#login-account').fill('preview')
  await password.fill('test-only')
  await page.locator('.password-toggle').click()
  assert.equal(await password.getAttribute('type'),'text')
  await submit.click()
  await page.locator('.sign-in-sheet .login-captcha-host').waitFor()
  assert.equal(await password.getAttribute('type'),'password')
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  assert.equal(await page.evaluate(() => window.check.style.i18n.slider_title), '拖动小应完成安全验证')
  await page.evaluate(() => window.check.validFail({},null,{ reloadCaptcha() { window.reloaded = true } }))
  assert.ok(await page.evaluate(() => window.reloaded))
  await page.keyboard.press('Escape')
  await password.waitFor()
  assert.equal(await password.inputValue(),'test-only')
  assert.equal(submissions.length,0)
  await submit.click()
  await page.locator('.login-captcha-host').waitFor()
  await page.evaluate(() => window.check.validSuccess({data:{token:'invalid'}}))
  await page.getByRole('alert').waitFor()
  assert.equal(submissions.length,0)
  for (let i=0;i<2;i++) {
    await password.fill('test-only')
    await submit.click()
    await page.locator('.login-captcha-host').waitFor()
    await page.evaluate(token => window.check.validSuccess({data:{token}}),ticket)
    if (!i) {
      await page.getByRole('alert').waitFor()
      assert.equal(await password.inputValue(),'')
    }
  }
  if (!reduced) await page.locator('.login-flash').waitFor()
  await page.getByText('暂无可查询的订单').waitFor()
  const played = await page.evaluate(()=>window.soundStarts)
  for (const ms of [510,122,309,378,600]) assert.ok(played.includes(ms),JSON.stringify(played))
  assert.deepEqual(submissions.map(row => row.captcha_ticket),[ticket,ticket])
  await page.close()
}

async function checkProductActions(staff) {
  await button(staff,'本店商品').click()
  await staff.locator('.product-row').first().click()
  for (const width of [786,390,320]) {
    await staff.setViewportSize({width,height:828})
    const choose=button(staff,'选择商品图')
    const unlist=button(staff,'下架商品')
    await unlist.waitFor()
    const left=await choose.boundingBox(),right=await unlist.boundingBox()
    assert.ok(Math.abs(left.y-right.y)<1 && left.x+left.width<right.x && right.x+right.width<=width)
    if (process.env.PRODUCT_PREVIEW) await staff.screenshot({path:process.env.PRODUCT_PREVIEW+width+'.png',animations:'disabled',fullPage:true})
  }
  await staff.locator('.media-editor input').setInputFiles(path.resolve(__dirname,'../web/prototype/customer/photos/earbuds.jpg'))
  await staff.getByAltText('商品图预览').waitFor()
  assert.ok(!await button(staff,'下架商品').isVisible())
  await button(staff.locator('.media-editor'),'取消').click()
  await button(staff,'下架商品').waitFor()
  await staff.locator('.theme-toggle').click()
  await staff.locator('html.dark:not(.theme-switching)').waitFor()
  await staff.locator('.product-row').last().click()
  await button(staff,'上架商品').waitFor()
  await staff.locator('.product-details-enter-active,.product-details-leave-active').first().waitFor({state:'detached'})
  if (process.env.PRODUCT_PREVIEW) await staff.screenshot({path:process.env.PRODUCT_PREVIEW+'dark.png',animations:'disabled',fullPage:true})
}

async function checkReviews(browser, mobile) {
  const page=await screen(browser,'AGENT',mobile)
  const writes=[]
  page.on('request', request=>{
    if(request.method()==='POST' && /staff\/(refund-reviews|address-requests)/.test(request.url())) writes.push(request.url())
  })
  const click=name=>page.getByRole('button',{name,exact:true}).click()
  await click('退款审核')
  await click('演示样例')
  await page.locator('.rv-row').nth(1).click()
  await click('领取审核')
  assert.equal(await page.getByRole('button',{name:'要求补证'}).isDisabled(),true)
  await page.getByLabel('处理备注').fill('请补充签收凭证')
  await click('要求补证')
  await click('模拟顾客补证')
  await page.locator('.rv-proof').click()
  await click('关闭凭证')
  await click('同意退款')
  await page.locator('.rv-history').getByText('请补充签收凭证').waitFor()
  await click('改址审核')
  await click('演示样例')
  await page.locator('.rv-row').first().click()
  await click('领取审核')
  await page.getByLabel('处理备注').fill('已进入派送')
  await click('驳回')
  await page.locator('.rv-history').getByText('已进入派送').waitFor()
  await click('预览空态')
  await page.getByText('当前没有待审核的改址申请').waitFor()
  await click('查看历史记录')
  await page.locator('.rv-row').first().waitFor()
  await click('预览空态')
  await click('模拟一条申请')
  await page.locator('.rv-row').first().click()
  await click('领取审核')
  await click('同意改址')
  await click('退款审核')
  await click('演示样例')
  await click('历史 1')
  assert.equal(await page.locator('.rv-row').count(),1)
  assert.equal(await page.locator('.seat-tabs [aria-pressed=true]').count(),1)
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  assert.deepEqual(writes,[])
  await page.close()
}

async function checkShopReviews(browser) {
  // 本地测试替身，校验登录坐席请求的版本、指纹与意见；不向日常库提交。
  const page=await screen(browser,'AGENT')
  const posts=[]
  let status='PENDING_REVIEW',version=1
  const base={refund_id:'demo-check',source:'STAFF'}
  await page.route('**/api/staff/refund-reviews**',route=>{
    const path=new URL(route.request().url()).pathname
    if(path.endsWith('assistance'))return route.fulfill({json:{provider:'mock',version,fingerprint:'test-version',summary:'核验完成',reply:'建议回复'}})
    if(route.request().method()==='POST'){
      posts.push(route.request().postDataJSON())
      if(path.endsWith('decisions'))status='APPROVED'
      version++
      return route.fulfill({json:{}})
    }
    if(path.endsWith('refund-reviews'))return route.fulfill({json:[{...base,status,version,assigned:false}]})
    return route.fulfill({json:{...base,status,version,amount:219,order_id:'MC12010462',reason:'未收到货',
      checks:{eligible:true,fingerprint:'test-version'},submissions:[{revision:1,amount:219,confirmation_snapshot:{logistics_status:'STALLED'}}]}})
  })
  let addressVersion=1
  await page.route('**/api/staff/address-requests**',route=>{
    const path=new URL(route.request().url()).pathname
    if(path.endsWith('assistance'))return route.fulfill({json:{provider:'mock',version:addressVersion,fingerprint:'address',summary:'已核对'}})
    if(route.request().method()==='POST'){
      posts.push(route.request().postDataJSON())
      addressVersion++
      return route.fulfill({json:{}})
    }
    const row={id:17,item_name:'阅读台灯',order_id:'MC12010462',previous_stop:100,requested_stop:82,
      version:addressVersion,status:addressVersion===3?'APPROVED':'PENDING',assigned:addressVersion>1}
    if(path.endsWith('/17'))return route.fulfill({json:{...row,checks:{eligible:true,fingerprint:'address'},history:[{action:'APPROVE'}]}})
    return route.fulfill({json:[row]})
  })
  const click=name=>page.getByRole('button',{name,exact:true}).click()
  await click('退款审核')
  await click('领取审核')
  await page.getByText('提交时的依据与资料版本').click()
  await page.locator('.submission-record').getByText('物流停滞').waitFor()
  await click('填入回复')
  assert.equal(await page.getByLabel('顾客可见的审核意见').inputValue(),'建议回复')
  await page.getByLabel('顾客可见的审核意见').fill('已核对')
  await click('刷新预审')
  assert.equal(await page.getByLabel('顾客可见的审核意见').inputValue(),'已核对')
  await click('通过模拟申请')
  await page.locator('.refund-review-detail h3').filter({hasText:'模拟退款申请审核通过'}).waitFor()
  assert.equal(posts[0].version,1)
  assert.ok(posts[0].request_id && posts[1].request_id!==posts[0].request_id)
  assert.equal(posts[1].version,2)
  assert.equal(posts[1].fingerprint,'test-version')
  assert.equal(posts[1].opinion,'已核对')
  await click('改址审核')
  await click('领取审核')
  await click('同意改址')
  await page.locator('.rv-history').getByText('通过').waitFor()
  assert.equal(posts[2].version,1)
  assert.equal(posts[3].action,'approve')
  assert.equal(posts[3].fingerprint,'address')
  await page.close()
}

async function checkSound(browser,mobile) {
  const page = await screen(browser,'CUSTOMER',mobile,mobile)
  const nav = mobile ? '.tabbar' : '.rail'
  const tab = name => page.locator(nav+' a[href="#'+name+'"]')
  const sounds = () => page.evaluate(()=>window.soundStarts)
  const open = () => page.locator('.menu button').filter({hasText:'声音设置'}).click()
  const settings = page.locator('.sound-settings')
  const toggle = name => settings.getByRole('switch',{name:new RegExp(name)})
  if (mobile) await page.setViewportSize({width:320,height:568})
  await tab('me').waitFor()
  if (mobile) {
    const bounds = await page.locator('.tabbar a').evaluateAll(links=>links.map(a=>a.getBoundingClientRect().toJSON()))
    assert.equal(bounds.length,5)
    assert.ok(bounds.every(r=>r.left>=0 && r.right<=320 && r.width>=44 && r.height>=44))
  }
  assert.deepEqual(await sounds(),[])
  if (mobile) await tab('me').tap()
  else await tab('me').click()
  await page.waitForFunction(()=>window.soundStarts.includes(105))
  await open()
  assert.ok(await settings.evaluate(el=>el.scrollWidth<=el.clientWidth && el.closest('dialog').getBoundingClientRect().right<=innerWidth))
  const range = page.locator('#sound-volume')
  assert.equal(await range.inputValue(),'30')
  await range.press('ArrowRight')
  assert.equal(await range.inputValue(),'31')
  await settings.locator('.listen').click()
  await page.waitForFunction(()=>window.soundStarts.includes(510))
  await toggle('操作反馈').click()
  await page.keyboard.press('Escape')
  const before = await sounds()
  await tab('mall').click()
  await page.locator('.catalog').waitFor()
  assert.deepEqual(await sounds(),before)
  await tab('me').click()
  await open()
  await toggle('操作反馈').click()
  await page.keyboard.press('Escape')
  await tab('orders').click()
  await page.locator('.order-card .contact').first().click()
  const editor = page.getByLabel('咨询内容')
  await page.route('**/api/agent/chat',async route=>{
    await new Promise(resolve=>setTimeout(resolve,560))
    const events = [
      {type:'assistant_preview',content:'您好'},
      {type:'assistant_message',sequence:2,thread_id:'local-test',content:'您好！'},
      {type:'done'},
    ]
    await route.fulfill({contentType:'text/event-stream',body:events.map(e=>'data: '+JSON.stringify(e)+'\n\n').join('')})
  })
  if (mobile) {
    await editor.focus()
    // 模拟 iOS 布局视口不缩小、键盘占据可视区域的情况。
    const visible = await page.evaluate(()=>{
      const viewport=window.visualViewport
      Object.defineProperty(viewport,'height',{value:330,configurable:true})
      viewport.dispatchEvent(new Event('resize'))
      const r=document.querySelector('.chat-entry textarea').getBoundingClientRect()
      delete viewport.height
      viewport.dispatchEvent(new Event('resize'))
      return r.top>=0 && r.bottom<=330
    })
    assert.ok(visible,'keyboard covers composer')
  }
  await editor.fill('测试消息')
  await editor.press('Enter')
  await page.waitForFunction(()=>window.soundStarts.includes(208),null,{timeout:4000})
  assert.deepEqual((await sounds()).slice(-3),[172,380,208])
  if (mobile) await page.locator('.chat-header .back').click()
  await tab('me').click()
  await open()
  await toggle('消息收发').click()
  await toggle('小应互动').click()
  await toggle('界面音效').click()
  assert.ok(await range.isDisabled())
  await page.reload()
  await open()
  assert.equal(await range.inputValue(),'31')
  for (const name of ['界面音效','消息收发','小应互动']) {
    assert.equal(await toggle(name).getAttribute('aria-checked'),'false')
  }
  assert.deepEqual(await sounds(),[])
  await page.route('**/api/auth/me', route=>route.fulfill({status:401}))
  await page.goto('https://motion.test/')
  await page.locator('.login-friend').click()
  assert.deepEqual(await sounds(),[])
  await page.addInitScript(()=>{
    localStorage.clear()
    window.AudioContext = window.webkitAudioContext = undefined
  })
  await page.reload()
  await page.locator('.password-toggle').click()
  assert.equal(await page.locator('#login-password').getAttribute('type'),'text')
  await page.close()
}
async function main() {
  const browser = await chromium.launch({channel:'chrome',headless:true})
  try {
    if (process.argv.includes('--sound')) {
      for (const mobile of [false,true]) {
        await checkSound(browser,mobile)
        await checkShopping(browser,mobile,mobile)
        await checkLogin(browser,mobile,mobile)
      }
      assert.deepEqual(errors,[])
      console.log('Sound checks passed')
      return
    }
    if (process.argv.includes('--checkout')) {
      await checkCheckoutSample(browser)
      await checkCheckout(browser)
      assert.deepEqual(errors,[])
      console.log('Checkout passed')
      return
    }
    if (process.argv.includes('--products')) {
      await checkProductActions(await screen(browser,'AGENT'))
      assert.deepEqual(errors,[])
      console.log('Product actions passed')
      return
    }
    await checkReviews(browser,false)
    await checkReviews(browser,true)
    await checkShopReviews(browser)
    if(process.env.REVIEWS_ONLY) {
      assert.deepEqual(errors,[])
      console.log('Review checks passed')
      return
    }
    const login = await screen(browser,'login')
    await login.locator('.sign-in-sheet').waitFor()
    const toggle = login.locator('.theme-toggle')
    assert.equal(await toggle.evaluate(el => getComputedStyle(el).animationName),'none')
    await toggle.click()
    await login.locator('html.dark').waitFor()
    await login.locator('.login-friend .portrait').waitFor()
    assert.equal(await login.locator('.login-friend svg').isVisible(),false)
    await login.close()
    await checkLogin(browser, false, false)
    await checkLogin(browser, true, true)
    await checkCustomer(browser,false,false)
    await checkCustomer(browser,true,false)
    await checkCustomer(browser,false,true)
    await checkEcho(browser)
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
    await checkLogTab(admin,'.log-tabs .active')
    await button(admin,'模型调用明细').click()
    await checkLogTab(admin,'.log-subtabs .active')
    for (const label of ['开始日期','结束日期']) {
      const input = admin.getByLabel(label, { exact:true })
      assert.equal(await input.evaluate(el => el.type), 'text')
      await input.click()
      const calendar = admin.locator('.portal-calendar:visible')
      await calendar.locator('td.available').filter({hasText:/^5$/}).click()
      await calendar.waitFor({state:'hidden'})
      assert.ok((await input.inputValue()).endsWith('/05'))
    }
    await button(admin,'今天').click()
    assert.equal(await admin.getByLabel('开始日期').inputValue(),await admin.getByLabel('结束日期').inputValue())
    await admin.emulateMedia({reducedMotion:'reduce'})
    await checkGlide(admin,'.log-subtabs .active',true)
    await admin.close()
    const staff = await screen(browser,'AGENT')
    for (const name of ['工单','改址审核','本店商品','接待']) {
      await button(staff,name).click()
      await checkGlide(staff,'.staff-sections [aria-pressed=true]')
    }
    await checkProductActions(staff)
    await staff.close()
    for (const mobile of [false,true]) {
      const desk = await screen(browser,'AGENT',mobile)
      if (!mobile) await desk.setViewportSize({width:1150,height:828})
      await button(desk,'工单').click()
      await desk.locator('.ticket-row').first().click()
      await desk.getByLabel('工单处理结论').fill('原文')
      await button(desk,'AI 辅写').click()
      await button(desk,'结论已有内容').waitFor()
      assert.ok(await button(desk,'结论已有内容').isDisabled())
      await button(desk,'填入备注').click()
      assert.equal(await desk.getByLabel('内部备注（选填）').inputValue(),'核实签收记录')
      assert.ok(await desk.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      if (process.env.SEAT_PREVIEW) await desk.screenshot({path:process.env.SEAT_PREVIEW + (mobile ? '-390.png' : '-1150.png'),animations:'disabled',fullPage:true,timeout:10000})
      await desk.locator('.theme-toggle').click()
      await desk.locator('html.dark:not(.theme-switching)').waitFor()
      assert.ok(await desk.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      if (process.env.SEAT_PREVIEW && !mobile) await desk.screenshot({path:process.env.SEAT_PREVIEW + '-dark.png',animations:'disabled',fullPage:true,timeout:10000})
      if (mobile) await button(desk,'返回工单列表').click()
      await desk.locator('.ticket-row').last().click()
      assert.equal(await desk.getByLabel('工单处理结论').inputValue(),'')
      if (mobile) await button(desk,'返回工单列表').click()
      await desk.locator('.ticket-row').first().click()
      assert.equal(await desk.getByLabel('工单处理结论').inputValue(),'原文')
      await button(desk,'本店语料').click()
      await button(desk,'文档资料').click()
      await desk.getByText('当前环境未开启文档管理').waitFor()
      await desk.close()
    }
    assert.deepEqual(errors,[])
    console.log('Motion checks passed: login, theme, customer, shopping, mobile, reduced motion, admin and agent.')
  } finally { await browser.close() }
}
main().catch(error=>{console.error(error);process.exitCode=1})
