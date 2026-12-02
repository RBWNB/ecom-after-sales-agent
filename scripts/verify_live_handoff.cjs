/** 两个真实页面和两个隔离身份验证排队、接入、消息幂等与重启恢复。 */
const assert = require('node:assert/strict')
const fs = require('node:fs')
const { randomUUID } = require('node:crypto')
const { chromium } = require(process.env.S6_PLAYWRIGHT_MODULE)
const base = process.env.HANDOFF_URL
const headers = { 'X-After-Sales-Request': '1' }

async function verify(browser) {
  async function login(name) {
    const ctx = await browser.newContext({ baseURL: base })
    const reply = await ctx.request.post('/api/auth/login', { headers, data: {username:name,password:process.env.HANDOFF_PASSWORD} })
    assert.equal(reply.status(),204)
    const page = await ctx.newPage()
    page.on('pageerror', error => console.error('page error',error.message))
    await page.goto(base)
    return page
  }
  const customer = await login('customer')
  const seat = await login('operator')
  const second = await login('second')
  const other = await login('other')
  const button = (page,name) => page.getByRole('button',{name,exact:true}).first()
  const post = (page,path,data={}) => page.request.post(path,{headers,data})
  const incoming = (page,text) => page.getByText(text,{exact:false}).first().waitFor({timeout:12000})
  if(process.argv[2] === 'chat') {
    await button(customer,'新会话').click()
    const input = customer.locator('.composer textarea')
    const say = async text => { await input.fill(text); await button(customer,'发送').click() }
    await say('想问点事情')
    await incoming(customer,'你希望查询订单')
    await say('转人工')
    await incoming(customer,'正在等待坐席接入')
    await say('快递五天没有更新')
    await incoming(seat,'快递五天没有更新')
    await customer.screenshot({path:'customer-waiting.png'})
    await button(seat,'接入').click()
    await incoming(customer,'坐席operator已接入')
    await seat.locator('.operator-chat details summary').click()
    await seat.locator('.operator-chat details').getByText('客户 · 转人工',{exact:true}).waitFor()
    await seat.getByLabel('回复客户').fill('我来帮你核实包裹')
    await button(seat,'发送回复').click()
    await incoming(customer,'我来帮你核实包裹')
    await customer.screenshot({path:'customer-active.png'})
    await seat.screenshot({path:'operator-active.png'})
    await say('快递没收到，帮我投诉')
    await incoming(customer,'投诉已登记')
    await customer.reload()
    await incoming(customer,'我来帮你核实包裹')
    const queue = await (await seat.request.get('/api/handoffs/queue')).json()
    const id = queue[0].id
    const entry = await (await seat.request.get('/api/handoffs/'+id+'/events')).json()
    const thread = entry.handoff.thread_id
    assert.equal((await post(second,'/api/handoffs/'+id+'/claim')).status(),409)
    for (const p of [other,second]) assert.equal((await p.request.get('/api/handoffs/'+id+'/events')).status(),403)
    assert.equal((await post(customer,'/api/agent/chat',{thread_id:thread,message:'你好'})).status(),409)
    await customer.evaluate(async ({id,client})=>{
      const exchange = abandon => new Promise((resolve,reject)=>{
        const ws = new WebSocket(location.origin.replace('http','ws')+'/api/handoffs/ws?id='+id)
        const timer=setTimeout(()=>{ws.close();reject(new Error('ack timeout'))},6000)
        ws.onopen=()=>ws.send(JSON.stringify({client_id:client,content:'重试同一条消息'}))
        ws.onmessage=event=>{
          const packet=JSON.parse(event.data)
          // 首次故意丢弃发送回执，看到持久事件后断开，再用原编号重发。
          const done=abandon ? packet.events?.some(row=>row.client_id===client) : packet.ack===client
          if(done){clearTimeout(timer);ws.close();resolve()}
        }
      })
      await exchange(true); await exchange(false)
    },{id,client:randomUUID()})
    fs.writeFileSync('handoff-case.json',JSON.stringify({id,thread}))
  } else {
    const {id,thread} = JSON.parse(fs.readFileSync('handoff-case.json'))
    await button(seat,'打开聊天').click()
    await incoming(seat,'重试同一条消息')
    await button(seat,'结束接待').click()
    await incoming(customer,'本次人工服务已结束')
    const events = await (await customer.request.get('/api/handoffs/'+id+'/events')).json()
    assert.equal(events.handoff.status,'ENDED')
    assert.equal((await seat.request.get('/api/handoffs/'+id+'/context')).status(),403)
    assert.deepEqual(events.events.map(e=>e.seq),events.events.map((_,i)=>i+1))
    const admin=await login('admin')
    const history=await (await admin.request.get('/api/admin/customers/demo-user/sessions/'+thread)).json()
    assert.ok(history.messages.some(m=>m.role==='operator' && m.text==='我来帮你核实包裹'))
    await button(customer,'新会话').click()
    const input=customer.locator('.composer textarea')
    await input.fill('我要投诉'); await button(customer,'发送').click()
    await incoming(customer,'投诉已登记')
    await button(customer,'取消等待').click()
    await incoming(customer,'已取消等待')
    const [created] = await Promise.all([
      customer.waitForResponse(res => res.request().method()==='POST' && new URL(res.url()).pathname==='/api/handoffs'),
      button(customer,'转人工').click(),
    ])
    assert.equal(created.status(),200)
    await button(seat,'接入').waitFor()
    const q=await (await seat.request.get('/api/handoffs/queue')).json()
    const path='/api/handoffs/'+q[0].id+'/claim'
    const results=await Promise.all([post(seat,path),post(second,path)])
    assert.deepEqual(results.map(r=>r.status()).sort(),[200,409])
    const winner=results[0].ok()?seat:second
    assert.equal((await post(winner,path.replace('/claim','/end'))).status(),200)
    await button(customer,'新会话').click()
    await button(customer,'快递没收到，帮我退款并投诉').click()
    const card=customer.locator('.approval-card')
    await card.waitFor()
    assert.equal((await (await seat.request.get('/api/handoffs/queue')).json()).length,0)
    const [extra] = await Promise.all([
      customer.waitForResponse(res => res.request().method()==='POST' && new URL(res.url()).pathname==='/api/handoffs'),
      button(customer,'转人工').click(),
    ])
    assert.equal(extra.status(),200)
    await card.waitFor()
    const [result]=await Promise.all([
      customer.waitForResponse(res=>res.request().method()==='POST' && res.url().endsWith('/api/agent/resume')),
      button(customer,'确认并提交模拟申请').click()
    ])
    assert.ok((await result.text()).includes('submit_refund'))
    const linked=await (await seat.request.get('/api/handoffs/queue')).json()
    assert.equal(new Set(linked.map(item=>item.id)).size,1)
    assert.equal(linked.length,2)
    assert.equal(await seat.locator('.handoff-queue article').count(),1)
    assert.equal((await post(seat,'/api/handoffs/'+linked[0].id+'/claim')).status(),200)
    const account=await (await seat.request.get('/api/auth/me')).json()
    await admin.request.patch('/api/admin/accounts/'+account.id,{headers,data:{enabled:false}})
    assert.equal((await seat.request.get('/api/handoffs/queue')).status(),401)
    const next=await (await second.request.get('/api/handoffs/queue')).json()
    assert.equal(next[0].status,'WAITING')
    await post(second,'/api/handoffs/'+next[0].id+'/claim')
    await post(second,'/api/handoffs/'+next[0].id+'/end')
  }
}
;(async()=>{
  const browser=await chromium.launch({executablePath:process.env.S6_CHROMIUM_EXECUTABLE,headless:true})
  try { await verify(browser) } finally {await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
