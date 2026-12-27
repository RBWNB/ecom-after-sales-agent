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
  const seat = await login(process.argv[2] === 'refund-review' ? 'reviewer' : 'operator')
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
    const row = (await (await seat.request.get('/api/handoffs/queue')).json())[0]
    assert.ok(row.customer_name && row.item_name && row.order_id)
    await incoming(seat.locator('.handoff-queue'),row.customer_name)
    await button(seat,'查看摘要').click()
    await incoming(seat.locator('.handoff-queue'),row.ticket_id)
    await customer.screenshot({path:'customer-waiting.png'})
    await button(seat,'接入').click()
    await incoming(customer,'坐席operator已接入')
    await button(seat,'会话详情').click()
    await seat.getByRole('dialog',{name:'会话详情'}).getByText('客户 · 转人工',{exact:true}).waitFor()
    await button(seat,'关闭').click()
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
  } else if (process.argv[2] === 'refund-review') {
    const queuePath = '/api/staff/refund-reviews'
    const queue = async page => (await page.request.get(queuePath)).json()
    const operation = (version, values = {}) => ({ version, request_id: randomUUID(), ...values })
    const ai = (await queue(seat)).find(row => row.source === 'AI')
    assert.ok(ai)
    assert.equal((await customer.request.get(queuePath)).status(), 403)
    assert.equal((await second.request.get(queuePath+'/'+ai.refund_id)).status(), 404)
    const claims = await Promise.all([seat, second].map(page =>
      post(page, queuePath+'/'+ai.refund_id+'/claim', operation(ai.version))))
    assert.deepEqual(claims.map(response => response.status()).sort(), [200, 409])
    const reviewer = claims[0].ok() ? seat : second
    const aiPath = queuePath+'/'+ai.refund_id
    const aiDetail = await (await reviewer.request.get(aiPath)).json()
    assert.equal(aiDetail.checks.eligible, true)
    assert.equal(aiDetail.tickets.length, 1)
    const blocked = await reviewer.request.patch('/api/tickets/'+aiDetail.tickets[0]+'/status', {
      headers, data: {status:'已处理', conclusion:'尝试提前办结'},
    })
    assert.equal(blocked.status(), 409)
    const mock = await post(reviewer, aiPath+'/assistance')
    assert.equal(mock.status(), 200)
    assert.equal((await mock.json()).provider, 'mock')
    const reject = operation(aiDetail.version, {action:'reject', opinion:'请按物流核查结果重新申请。'})
    for (let retry = 0; retry < 2; retry++) assert.equal((await post(reviewer, aiPath+'/decisions', reject)).status(), 200)
    assert.equal((await reviewer.request.patch('/api/tickets/'+aiDetail.tickets[0]+'/status', {
      headers, data: {status:'已处理', conclusion:'已告知驳回结果', internal_note:'仅坐席可见'},
    })).status(), 200)

    await button(other,'新会话').click()
    const [created] = await Promise.all([
      other.waitForResponse(res => res.request().method()==='POST' && new URL(res.url()).pathname==='/api/handoffs'),
      button(other,'转人工').click(),
    ])
    const room = await created.json()
    await button(seat,'接入').click()
    await button(seat,'会话详情').click()
    await button(seat,'核对订单与物流').click()
    await incoming(seat,'符合模拟退款预检条件')
    await button(seat,'关闭').click()
    const say = async text => {
      await other.locator('.composer textarea').fill(text)
      await button(other,'发送').click()
      await seat.getByLabel('人工接待消息').getByText(text,{exact:false}).last().waitFor({timeout:8000})
    }
    const card = seat.getByLabel('坐席辅助')
    const forms = '/api/staff/refund-forms/handoffs/'+room.id
    const suggestions = '/api/handoffs/'+room.id+'/suggestions'
    await seat.getByLabel('回复客户').fill('保留坐席草稿')
    await say('退款怎么操作')
    await card.getByText(/请先确认/).waitFor({timeout:8000})
    assert.equal(await card.getByRole('button',{name:'发送退款表单'}).count(),0)
    await button(card,'忽略').click()
    await say('我要退款')
    await card.getByText(/模拟 AI 建议/).waitFor({timeout:8000})
    assert.equal(await seat.getByLabel('回复客户').inputValue(),'保留坐席草稿')
    assert.equal(await other.getByLabel('坐席辅助').count(),0)
    assert.deepEqual(await (await seat.request.get(forms)).json(),[])
    const page = await (await seat.request.get('/api/handoffs/'+room.id+'/events')).json()
    const seq = page.handoff.last_seq
    assert.ok(!JSON.stringify(page).includes('顾客希望退款'))
    for (const actor of [second,other]) assert.equal((await post(actor,suggestions,{seq})).status(),403)
    const cached = await (await post(seat,suggestions,{seq,refresh:true})).json()
    assert.equal(cached.suggestion.action,'SEND_REFUND_FORM')
    await say('算了，不退了')
    await card.waitFor({state:'hidden'})
    assert.equal((await post(seat,forms,{request_id:randomUUID(),source_seq:seq,
      source_order:cached.suggestion.order_id})).status(),409)
    assert.deepEqual(await (await seat.request.get(forms)).json(),[])
    const mirror = await seat.context().newPage()
    await mirror.goto(base)
    await button(mirror,'打开聊天').click()
    // 队列摘要也会显示最新消息，等聊天通道完成补读后再发送下一条。
    await incoming(mirror.getByLabel('人工接待消息'),'算了，不退了')
    await say('算了，我要退款')
    const secondCard = mirror.getByLabel('坐席辅助')
    await button(secondCard,'发送退款表单').waitFor({timeout:8000})
    const [sent] = await Promise.all([
      seat.waitForResponse(res => res.request().method()==='POST' && new URL(res.url()).pathname===forms),
      button(card,'发送退款表单').click(),
    ])
    assert.equal(sent.status(),200)
    const command = sent.request().postDataJSON()
    assert.ok(command.source_seq > seq)
    await secondCard.waitFor({state:'hidden',timeout:6000})
    assert.equal((await post(mirror,forms,{...command,request_id:randomUUID()})).status(),409)
    await mirror.close()
    assert.deepEqual(await (await post(seat,forms,command)).json(),await sent.json())
    assert.equal((await (await seat.request.get(forms)).json()).length,1)
    await say('帮我退款')
    await card.getByText(/继续填写/).waitFor()
    await button(other,'填写退款表单').click()
    await other.getByLabel('表单退款原因').fill('包裹停滞')
    await other.getByLabel('表单补充说明').fill('需要核实送达时间')
    await button(other,'核验并查看确认卡').click()
    await other.locator('.approval-card').waitFor()
    assert.equal((await queue(seat)).some(row => row.source === 'STAFF'), false)
    await other.reload()
    await button(other,'确认并提交模拟申请').click()
    await incoming(other,'待客服审核')
    await say('我的退款到哪了')
    await card.getByText(/已有在办/).waitFor()
    const staff = (await queue(seat)).find(row => row.source === 'STAFF')
    assert.ok(staff)
    assert.equal((await post(seat, queuePath+'/'+staff.refund_id+'/claim', operation(staff.version))).status(), 200)
    await button(seat,'结束接待').click()
    const staffPath = queuePath+'/'+staff.refund_id
    const staffDetail = await (await seat.request.get(staffPath)).json()
    assert.equal(staffDetail.checks.eligible, true)
    assert.equal((await post(seat,staffPath+'/decisions',
      operation(staffDetail.version,{action:'request_info',opinion:'请补充最后一次联系物流的时间。'}))).status(),200)
    await button(other,'补充退款资料').click()
    await other.getByLabel('表单补充说明').fill('昨天联系物流')
    await button(other,'核验并查看确认卡').click()
    const [supplement] = await Promise.all([
      other.waitForResponse(res => res.request().method() === 'POST' && res.url().endsWith('/api/agent/resume')),
      button(other,'确认并提交模拟申请').click(),
    ])
    assert.ok((await supplement.text()).includes('supplemented'))
    const revised = await (await seat.request.get(staffPath)).json()
    assert.equal(revised.revision,2)
    assert.equal(revised.submissions.length,2)
    assert.equal((await post(seat,staffPath+'/decisions',operation(staffDetail.version,{
      action:'approve',opinion:'旧版本',fingerprint:staffDetail.checks.fingerprint,
    }))).status(),409)
    assert.equal((await post(seat,staffPath+'/decisions',operation(revised.version,{
      action:'approve',opinion:'已核对订单、确认与物流',fingerprint:revised.checks.fingerprint,
    }))).status(),200)
    const approvedCard = other.locator('.customer-refunds .summary-card').filter({hasText:'模拟退款申请审核通过'})
    await approvedCard.waitFor()
    assert.equal(await other.getByLabel('表单补充说明').count(), 0)
    await approvedCard.screenshot({path:'refund-customer-approved.png'})
    await seat.reload()
    await button(seat,'退款审核').click()
    await seat.getByRole('button',{name:/^已处理/}).click()
    await incoming(seat,'已通过')
    await seat.screenshot({path:'refund-staff-queue.png'})
    const chat = await post(other,'/api/agent/chat',{thread_id:room.thread_id,message:'帮我退款'})
    const repeat = await chat.text()
    assert.equal(chat.status(), 200)
    assert.ok(repeat.includes('ALREADY_HAS_PENDING') && repeat.includes(staff.refund_id))
    assert.ok(!repeat.includes('approval_required'))
    const admin = await login('admin')
    const otherProfile = await (await other.request.get('/api/auth/me')).json()
    assert.equal((await admin.request.get(queuePath)).status(),403)
    const audit = await admin.request.get('/api/admin/customers/'+otherProfile.customer_id+'/sessions/'+room.thread_id)
    assert.equal(audit.status(),200)
    const publicHistory = JSON.stringify(await audit.json())
    assert.ok(publicHistory.includes('模拟退款申请审核通过'))
    assert.ok(!publicHistory.includes('仅坐席可见') && !publicHistory.includes('preview_token'))
    assert.ok(otherProfile.order_id)
    const legacy = await login('legacy')
    await button(legacy,'新会话').click()
    await incoming(legacy,'请重新确认这笔历史模拟退款申请')
    await button(legacy,'补充退款资料').click()
    await button(legacy,'核验并查看确认卡').click()
    const [legacyConfirmation] = await Promise.all([
      legacy.waitForResponse(res => res.request().method() === 'POST' && res.url().endsWith('/api/agent/resume')),
      button(legacy,'确认并提交模拟申请').click(),
    ])
    assert.ok((await legacyConfirmation.text()).includes('supplemented'))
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
    await button(seat,'接待').click()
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
    await button(seat,'接入').waitFor()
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
