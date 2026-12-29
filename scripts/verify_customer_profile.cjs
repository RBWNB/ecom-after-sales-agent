// 只使用浏览器内的合成顾客数据，禁止个人中心测试访问日常业务接口。
const assert = require('node:assert/strict')
const { chromium } = require(process.env.S6_PLAYWRIGHT_MODULE)
const base = process.env.STORE_WEB || 'http://127.0.0.1:5173'
const orders = Array.from({length:5},(_,i)=>({
  order_id:'test-'+i,shop_id:'muchuan',shop_name:'木川家居',item_name:'林间 LED 阅读台灯',
  variant:'鼠尾草绿 · 可调光',quantity:1,amount:'219.00',paid_date:'2026-12-12',
  order_status:i<2?'WAITING_FOR_DELIVERY':'DELIVERED',refund_pending:i===0,simulated:true,photo_key:'lamp',
}))
async function main() {
  const browser = await chromium.launch({executablePath:process.env.S6_CHROMIUM_EXECUTABLE})
  try {
    const page = await browser.newPage({reducedMotion:'reduce'})
    const errors=[]
    page.on('pageerror',error=>errors.push(error.message))
    page.setDefaultTimeout(4500)
    const replies={
      '/api/auth/me':{customer_orders_enabled:true,media_enabled:true,display_name:'小林'},
      '/api/customer/orders':orders,
      '/api/customer/assets':{orders:[],cases:[]},
      '/api/customer/inbox':{shops:[]},
      '/api/customer/cart':{balance:'3905.00',products:[]},
      '/api/customer/recent':[{order_id:'test-0',thread_id:'sample',title:'台灯调光'}],
    }
    await page.route('**/api/**',route=>{
      const path=new URL(route.request().url()).pathname
      if (!(path in replies)) {errors.push(path);return route.abort()}
      return route.fulfill({json:replies[path]})
    })
    for (const width of [1209,900,407,365,320]) {
      await page.setViewportSize({width,height:828})
      await page.goto(base+'/customer/#orders')
      await page.locator('.order-card').first().waitFor()
      await page.evaluate(()=>window.scrollTo(0,500))
      assert.ok(await page.evaluate(()=>scrollY>0))
      assert.equal((await page.locator('.masthead').boundingBox()).y,0)
      await page.getByRole('link',{name:'我的',exact:true}).click()
      await page.getByRole('heading',{name:'我的',exact:true}).waitFor()
      await page.waitForFunction(()=>scrollY===0)
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      if(width===1209) assert.ok(await page.locator('.service-grid').evaluate(el=>el.getBoundingClientRect().bottom<=innerHeight))
      const close=()=>page.getByRole('button',{name:'关闭',exact:true}).click()
      // 减少动态效果时应隐藏动效设置。正常模式的开关行为由 verify_motion.cjs 单独覆盖。
      const motion=page.locator('.menu .motion-setting')
      assert.equal(await motion.count(),1)
      assert.ok(await motion.isHidden())
      const entries=page.locator('.asset, .menu button:not([role="switch"]), .actions button:last-child')
      assert.ok(await entries.count()>0)
      for (const button of await entries.all()) {
        await button.click()
        await page.getByRole('dialog').waitFor()
        await close()
      }
      await page.getByRole('button',{name:/服务通知设置/}).click()
      const toggle=page.getByRole('dialog').getByRole('switch',{name:'个人中心进度提醒'})
      await toggle.click()
      assert.equal(await toggle.getAttribute('aria-checked'),'false')
      await toggle.click()
      await close()
      console.log('profile and sticky header passed',width)
    }
    await page.goto(base+'/prototype/customer/#me')
    await page.getByText('1 张可用',{exact:true}).waitFor()
    // 原型第一笔进行中的售后是耳机退款，优先于运输中的台灯。
    await page.locator('.assistant .item').filter({hasText:'云听 Air'}).waitFor()
    await page.getByRole('button',{name:'问问小应'}).click()
    await page.waitForURL('**/#chat/QH12050318')
    assert.deepEqual(errors,[])
  } finally { await browser.close() }
}
main().catch(error=>{console.error(error);process.exitCode=1})
