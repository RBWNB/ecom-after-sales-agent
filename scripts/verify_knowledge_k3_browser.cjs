// Actual customer Chrome K3 flow: source cards and clarification, never a semantic answer benchmark.
const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const path = require('node:path')
const { chromium } = require('../web/runtime/browser/node_modules/playwright')
const root = path.resolve(__dirname, '..'), work = path.join(root, 'experiments/work/knowledge/k3')
const base = 'http://127.0.0.1:15179', phase = process.argv[2] || 'query'

async function eventually(predicate) {
  const deadline=Date.now()+60000
  while(Date.now()<deadline) { if(await predicate()) return; await new Promise(r=>setTimeout(r,300)) }
  throw Error('Expected K3 state not observed')
}
async function main() {
  const credentials=JSON.parse(await fs.readFile(path.join(work,'runtime.json'),'utf8'))
  const fixtures=JSON.parse(await fs.readFile(path.join(work,'fixtures.json'),'utf8'))
  const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu']})
  const result={phase,errors:[],external_requests:0,turns:[]}
  try {
    const context=await browser.newContext({viewport:{width:1360,height:1000}}),page=await context.newPage()
    page.setDefaultTimeout(40000)
    page.on('pageerror',e=>result.errors.push(e.message))
    page.on('request',r=>{if(!['127.0.0.1','localhost'].includes(new URL(r.url()).hostname)) result.external_requests++})
    const login=async()=>{
      const authenticated=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/me')
      await page.goto(base)
      const response=await authenticated
      if(response.status()===401) {
        await page.getByLabel('账号',{exact:true}).fill('knowledge-k3-client')
        await page.getByLabel('口令',{exact:true}).fill('KnowledgeK3Customer123!')
        await page.getByRole('button',{name:'登录',exact:true}).click()
      } else assert.equal(response.status(),200)
      await page.getByText('订单 OD20261015001',{exact:true}).waitFor()
    }
    const ask=async message=>{
      const begin=performance.now()
      await page.locator('textarea').fill(message)
      const [response]=await Promise.all([
        page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/agent/chat'),
        page.getByRole('button',{name:'发送',exact:true}).click(),
      ])
      assert.equal(response.status(),200)
      const events=(await response.text()).split(/\r?\n/).filter(s=>s.startsWith('data:')).map(s=>JSON.parse(s.slice(5)))
      assert.equal(events.at(-1).type,'done');assert.ok(!events.some(e=>e.type==='error'))
      const search=events.find(e=>e.type==='knowledge_search_result')
      assert.ok(search);assert.equal(search.schema,1)
      const answer=events.find(e=>e.type==='assistant_message'&&e.citations?.some(c=>c.source_type))||events.find(e=>e.type==='assistant_message')
      const citations=answer?.citations||[]
      for(const card of citations) {
        assert.ok(card.source_type&&card.document_id&&card.version_id&&card.chunk_id&&card.hash)
        assert.ok(card.quote.length<=240*2)
        for(const key of ['text','source_text','file_key','lease_token','snapshot']) assert.equal(key in card,false)
      }
      await eventually(async()=>await page.locator('textarea').isEnabled() && await page.locator('.typing-indicator').count()===0)
      const turn={message,status:search.status,citations,events:events.map(e=>({type:e.type,tool:e.tool,status:e.status,schema:e.schema})),done_ms:performance.now()-begin}
      result.turns.push(turn)
      return turn
    }
    const stats=async()=>{
      const r=await page.request.get('http://127.0.0.1:18090/internal/knowledge/cache-stats',{headers:{'X-After-Sales-Internal':credentials.internal_token}})
      assert.equal(r.status(),200);return r.json()
    }
    await login()
    if(phase==='query') {
      const [created]=await Promise.all([page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/agent/sessions'),page.getByRole('button',{name:'新会话',exact:true}).click()])
      const session=await created.json()
      const title='A17是什么布料，长度72cm，棉含量80%？'
      const first=await ask(title)
      assert.ok(first.citations.some(c=>c.document_id===fixtures.documents[0].document_id&&c.synthetic===false))
      assert.ok(!first.citations.some(c=>fixtures.documents.slice(1).some(d=>d.document_id===c.document_id)))
      await page.locator('.citation-card').filter({hasText:'A17 材料与洗护'}).last().waitFor()
      await page.screenshot({path:path.join(work,'sources-desktop.png'),fullPage:true})
      result.cold_stats=await stats()
      const warm=await ask('保温杯漏水弄脏A17，怎么洗？')
      assert.ok(warm.citations.some(c=>c.document_id===fixtures.documents[0].document_id))
      result.warm_stats=await stats();assert.ok(result.warm_stats.hits>result.cold_stats.hits)
      const mixed=await ask('请说明A17材料，同时帮我查订单状态')
      assert.ok(mixed.events.some(e=>e.type==='tool_result'&&e.tool==='query_order'))
      assert.ok(!mixed.events.some(e=>['submit_refund','create_ticket'].includes(e.tool)))
      const faq=await ask('店铺运费政策是什么？')
      assert.ok(faq.citations.some(c=>c.source_type==='faq'&&c.index_fingerprint.includes('|faq-v1|')))
      const ambiguous=await ask('春款用什么材料？')
      assert.equal(ambiguous.status,'clarification');assert.deepEqual(ambiguous.citations,[])
      await fs.writeFile(path.join(work,'browser-state.json'),JSON.stringify({thread_id:session.thread_id,title}))
      await page.screenshot({path:path.join(work,'clarification-desktop.png'),fullPage:true})
      result.pending_question_saved=true
    } else if(phase==='rearm') {
      const state=JSON.parse(await fs.readFile(path.join(work,'browser-state.json'),'utf8'))
      if(await page.getByRole('button',{name:/历史会话/}).getAttribute('aria-expanded')==='false') await page.getByRole('button',{name:/历史会话/}).click()
      await page.locator(`.session-row[data-thread-id="${state.thread_id}"]`).click()
      const turn=await ask('春款用什么材料？')
      assert.equal(turn.status,'clarification')
      result.pending_question_saved=true
    } else if(phase==='restore') {
      const state=JSON.parse(await fs.readFile(path.join(work,'browser-state.json'),'utf8'))
      await page.getByText('订单 OD20261015001',{exact:true}).waitFor()
      if(await page.getByRole('button',{name:/历史会话/}).getAttribute('aria-expanded')==='false') await page.getByRole('button',{name:/历史会话/}).click()
      await page.locator(`.session-row[data-thread-id="${state.thread_id}"]`).click()
      await page.locator('textarea[placeholder="补充所需信息…"]').waitFor()
      result.clarification_survives_restart=true
      const resolved=await ask('A17')
      assert.ok(resolved.citations.some(c=>c.document_id===fixtures.documents[0].document_id))
      result.restart_stats=await stats()
      const mobile=await browser.newContext({viewport:{width:390,height:844},storageState:await context.storageState()})
      const small=await mobile.newPage();await small.goto(base)
      await small.getByText('订单 OD20261015001',{exact:true}).waitFor({state:'attached'})
      if(await small.getByRole('button',{name:/历史会话/}).getAttribute('aria-expanded')==='false') await small.getByRole('button',{name:/历史会话/}).click()
      await small.locator(`.session-row[data-thread-id="${state.thread_id}"]`).click()
      await small.locator('.citation-card').filter({hasText:'A17 材料与洗护'}).last().waitFor()
      assert.equal(await small.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
      await small.screenshot({path:path.join(work,'sources-mobile.png'),fullPage:true});await mobile.close()
      const admin=await browser.newContext()
      const login=await admin.request.post(base+'/api/auth/login',{data:{username:'admin',password:credentials.admin_password},headers:{'X-After-Sales-Request':'1'}})
      assert.equal(login.status(),204)
      for(const item of fixtures.documents) {
        const removed=await admin.request.delete(base+'/api/admin/knowledge/documents/'+item.document_id,{headers:{'X-After-Sales-Request':'1'}})
        assert.equal(removed.status(),204)
        await eventually(async()=>{const r=await admin.request.get(base+'/api/admin/knowledge/versions/'+item.version_id);return(await r.json()).cleanup_state==='READY'})
      }
      const removed=await admin.request.delete(base+'/api/faqs/'+fixtures.faq.faq_id,{headers:{'X-After-Sales-Request':'1'}})
      assert.ok(removed.ok())
      await admin.close()
      await page.reload()
      await page.getByText('订单 OD20261015001',{exact:true}).waitFor()
      if(await page.getByRole('button',{name:/历史会话/}).getAttribute('aria-expanded')==='false') await page.getByRole('button',{name:/历史会话/}).click()
      await page.locator(`.session-row[data-thread-id="${state.thread_id}"]`).click()
      const after=await ask('A17是什么材料？')
      assert.deepEqual(after.citations,[])
      assert.ok(['clarification','no_sources'].includes(after.status))
      result.deleted_and_refreshed_no_new_sources=true
      await page.screenshot({path:path.join(work,'deleted-refresh.png'),fullPage:true})
    } else throw Error('Unknown phase')
    assert.deepEqual(result.errors,[]);assert.equal(result.external_requests,0)
    await fs.writeFile(path.join(work,`browser-${phase}.json`),JSON.stringify(result,null,2))
    console.log(JSON.stringify({phase,turns:result.turns.length,errors:result.errors,external_requests:result.external_requests}))
  } catch(error) {
    await fs.writeFile(path.join(work,`browser-${phase}-failed.json`),JSON.stringify({...result,error:error.message},null,2))
    throw error
  } finally {await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
