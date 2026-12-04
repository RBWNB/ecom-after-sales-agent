// 用同一浏览器单调时钟记录真实 Vue 操作。每个机器段需等待运行器完成核验。
const { chromium } = require(process.env.S6_PLAYWRIGHT_MODULE)
const { measureUiRequest, prepareS6Timing } = require('./s6_eval_browser.cjs')
const fs = require('node:fs')
const assert = require('node:assert/strict')
const base = process.env.S6_WEB
const button = (page, name) => page.getByRole('button', { name, exact: true }).first()

async function scenario(browser, sample) {
  async function login(username) {
    const ctx = await browser.newContext({ baseURL: base })
    const response = await ctx.request.post('/api/auth/login', { headers: {'X-After-Sales-Request':'1'},
      data: { username, password: process.env.S6_PASSWORD } })
    assert.equal(response.status(), 204)
    const page = await ctx.newPage()
    await prepareS6Timing(page)
    await page.goto(base)
    return page
  }
  const page = await login('customer')
  const created = page.waitForResponse(r => r.url() === base+'/api/agent/sessions' && r.request().method()==='POST')
  await button(page,'新会话').click()
  const response = await created
  assert.equal(response.status(),200)
  const payload = await response.json()
  const threadId = (payload.session ?? payload).thread_id
  assert.ok(threadId)
  let seat
  for (const [i, turn] of sample.turns.entries()) {
    const key = sample.sample_id + '-' + (i+1)
    const result = await measureUiRequest(page,{kind:turn.kind,threadId,action:turn.action,expectedMessage:turn.message},async()=>{
      if (turn.kind === 'chat') {
        await page.locator('.composer textarea').fill(turn.message)
        await button(page,'发送').click()
      } else {
        await button(page,turn.action==='cancel'?'取消申请':'确认并提交模拟申请').click()
      }
    })
    fs.writeFileSync(key+'.json', JSON.stringify({threadId,...result}),{flag:'wx',mode:0o600})
    if (result.status !== 'done') throw new Error('segment_failed')
    if (sample.sample_id==='COMBO' && i===0) {
      assert.equal(result.terminal_status,'WAITING_APPROVAL')
      if (!fs.existsSync(key+'.allow')) await waitForPermit(key)
      const entered = page.waitForResponse(r=>r.url()===base+'/api/handoffs' && r.request().method()==='POST')
      await button(page,'转人工').click()
      assert.ok((await entered).ok())
      await page.getByText('等待坐席接入',{exact:true}).first().waitFor()
      seat = await login('operator')
      await button(seat,'接入').waitFor()
      fs.writeFileSync('COMBO-queue-visible','1',{flag:'wx'})
    }
    if (i+1 < sample.turns.length) await waitForPermit(key+'-next')
  }
  if (seat) {
    await button(seat,'接入').click()
    await page.locator('.composer textarea').fill('请核对本次接待记录。')
    await button(page,'发送').click()
    await seat.locator('.operator-chat').getByText(/请核对本次接待记录/).first().waitFor()
    await seat.getByLabel('回复客户').fill('已收到本次接待消息。')
    await button(seat,'发送回复').click()
    await page.getByText(/已收到本次接待消息/).first().waitFor()
    await button(seat,'结束接待').click()
    await button(page,'转人工').waitFor()
    fs.writeFileSync('COMBO-reception-ended','1',{flag:'wx'})
  }
}

async function waitForPermit(key) {
  for (let i=0;i<6000;i++) {
    if(fs.existsSync(key+'.allow')) return
    await new Promise(resolve=>setTimeout(resolve,100))
  }
  throw new Error('stage_gate_timeout')
}

async function main() {
  const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless:true,args:['--disable-background-networking','--disable-component-update','--disable-sync','--no-first-run']})
  try { await scenario(browser,JSON.parse(fs.readFileSync('small-manifest.json')).cases[process.argv[2]]) }
  finally { await browser.close() }
}
main().catch(e=>{ console.error(e.name);process.exitCode=1 })
