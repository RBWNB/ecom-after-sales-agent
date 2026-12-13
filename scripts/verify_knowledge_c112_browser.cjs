'use strict'
// C112 actual Chrome runner. Never opens provider credentials, never clicks refund confirmation.
const assert=require('node:assert/strict'),fs=require('node:fs/promises'),path=require('node:path')
const {chromium}=require('../web/runtime/browser/node_modules/playwright')
const {prepareS6Timing,measureUiRequest}=require('./s6_eval_browser.cjs')
const c115=process.argv.includes('--c115'),c114=c115||process.argv.includes('--c114'),continued=c114||process.argv.includes('--continue')
const root=path.resolve(__dirname,'..'),parent=path.join(root,'experiments/work/knowledge/k5-live-c112'),work=continued?path.join(root,'experiments/work/knowledge',c115?'k5-live-c115':c114?'k5-live-c114':'k5-live-c113'):parent,base='http://127.0.0.1:15182',agent='http://127.0.0.1:18097'
async function main(){
 const credentials=JSON.parse(await fs.readFile(path.join(root,'experiments/work/knowledge/k5/runtime.json'),'utf8'))
 const mapping=JSON.parse(await fs.readFile(path.join(parent,'sources.json'),'utf8')),freeze=JSON.parse(await fs.readFile(path.join(root,'scripts/fixtures/knowledge-k5/freeze.json'),'utf8'))
 const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--disable-gpu']})
 const result={authorization:c115?'C115':c114?'C114':continued?'C113':'C112',freeze:freeze.freeze_digest,cases:[],page_errors:[],browser_external_requests:0,confirmation_clicked:false}
 let page,active=null,control
 try{
  const context=await browser.newContext({viewport:{width:1360,height:1000}});page=await context.newPage();page.setDefaultTimeout(65000);await prepareS6Timing(page)
  page.on('pageerror',e=>result.page_errors.push(e.message));page.on('request',r=>{if(!['127.0.0.1','localhost'].includes(new URL(r.url()).hostname))result.browser_external_requests++})
  control=async(method,endpoint,body)=>{const r=await context.request.fetch(agent+'/internal/knowledge-live/'+endpoint,{method,headers:{'X-After-Sales-Internal':credentials.internal_token},data:body});assert.equal(r.status(),200);return r.json()}
  await page.goto(base);await page.getByLabel('账号',{exact:true}).fill(credentials.customer_username);await page.getByLabel('口令',{exact:true}).fill(credentials.customer_password);await page.getByRole('button',{name:'登录',exact:true}).click();await page.getByText('订单 OD20261015001',{exact:true}).waitFor()
  const schedule=c115?[7,10,9].map(i=>freeze.questions[i]):continued?freeze.questions.slice(c114?6:3):freeze.questions
  for(let i=0;i<schedule.length;i++){
   const spec=schedule[i];active=await control('POST','open',{index:i});assert.equal(active.case,spec.case)
   const [session]=await Promise.all([page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/agent/sessions'),page.getByRole('button',{name:'新会话',exact:true}).click()]);assert.equal(session.status(),200);const thread=(await session.json()).thread_id
   const before=await control('GET','evidence');const start=performance.now();await page.locator('textarea').fill(spec.query)
   const [response,timing]=await Promise.all([page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/agent/chat'),measureUiRequest(page,{kind:'chat',threadId:thread,expectedMessage:spec.query,timeoutMs:60000},()=>page.getByRole('button',{name:'发送',exact:true}).click())]);assert.equal(response.status(),200)
   const stream=await response.text(),events=stream.split(/\r?\n/).filter(x=>x.startsWith('data:')).map(x=>JSON.parse(x.slice(5)))
   const record={index:i,tier:spec.tier,case:spec.case,thread_id:thread,query:spec.query,elapsed_ms:timing.elapsed_us/1000,timing,ui_observed_total_ms:performance.now()-start,events}
   result.cases.push(record);await fs.mkdir(path.join(work,'browser'),{recursive:true});await fs.writeFile(path.join(work,'browser',`${i.toString().padStart(2,'0')}.json`),JSON.stringify(record,null,2))
   assert.equal(timing.status,'done');assert.equal(events.at(-1).type,'done');assert.ok(!events.some(e=>e.type==='error'||e.status==='verification_error'))
   assert.ok(!events.some(e=>['submit_refund','create_ticket'].includes(e.tool)))
   const answer=events.find(e=>e.type==='knowledge_answer')||[...events].reverse().find(e=>e.type==='assistant_message');assert.ok(answer)
   record.answer=answer
   try{
   if(spec.case==='Q01')assert.ok(events.some(e=>e.type==='evidence_check_result'&&e.status==='supported'))
   if(spec.tier==='C'){
    const expected={Q01:'寄回凭据',Q02:'72cm',Q03:'F04',Q04:'低温清洗',Q05:'禁止滚筒烘干',Q06:'低温清洗',Q07:'允许滚筒烘干',Q08:'禁止滚筒烘干',Q11:'低温清洗',Q12:'禁止滚筒烘干'}[spec.case]
    if(expected)assert.ok(answer.content.includes(expected),spec.case+' expected fact absent')
    if(['Q09','Q10'].includes(spec.case)){assert.equal(answer.status,spec.case==='Q09'?'missing_evidence':'out_of_scope');assert.equal(answer.citations.length,0)}
    if(spec.case==='Q03')assert.ok(answer.content.includes('混纺'))
    if(spec.case==='Q04'){
     assert.ok(answer.content.includes('禁止滚筒烘干'))
     assert.ok(answer.content.includes('适用于所有使用F03的商品'))
     assert.ok(answer.citations.length>=2 && answer.citations.every(c=>c.version_id===mapping.documents.D02.version_id))
    }
    if(spec.case==='Q08')assert.ok(answer.content.includes('允许滚筒烘干'))
    const versions={Q05:['D01','D02'],Q06:['D01','D02'],Q07:['D06','D04'],Q08:['D01','D02','D06','D04'],Q11:['D01','D02'],Q12:['D01','D02']}[spec.case]
    if(versions)assert.deepEqual(new Set(answer.citations.map(c=>c.version_id)),new Set(versions.map(k=>mapping.documents[k].version_id)))
    if(spec.case==='Q12'){assert.ok(events.some(e=>e.type==='approval_required'));await page.getByRole('button',{name:'确认并提交模拟申请',exact:true}).waitFor()}
   }else if(spec.case==='Q01')assert.ok(answer.content.includes('寄回凭据'))
   else assert.ok(!(answer.citations||[]).length)
   }catch(error){if(!c114||error.code!=='ERR_ASSERTION')throw error;record.semantic_failure={code:'SEMANTIC_EXPECTATION_MISMATCH',message:error.message}}
   const after=await control('GET','evidence');assert.equal(after.ledger.batch.state,'ACTIVE');assert.equal(after.logs.reconciled,true)
   const attempts=after.ledger.attempts.slice(before.ledger.attempts.length);const turn=events.at(-1).turn_id
   for(const row of attempts){assert.equal(row.turn_id,turn);assert.equal(row.state,'SETTLED');assert.ok(after.adapter_records.some(log=>log.call_id===row.call_id))}
   record.attempts=attempts;record.done=events.at(-1);record.log_reconciled=true
   await fs.writeFile(path.join(work,'browser',`${i.toString().padStart(2,'0')}.json`),JSON.stringify(record,null,2))
   if(c114?spec.case==='Q12':[0,4,7,11,12,15,17].includes(i))await page.screenshot({path:path.join(work,'browser',`${i.toString().padStart(2,'0')}.png`),fullPage:false})
   await control('POST','finish',{accepted:!record.semantic_failure});active=null
   await fs.writeFile(path.join(work,'browser-results.json'),JSON.stringify(result,null,2));console.log(JSON.stringify({tier:spec.tier,case:spec.case,gate:record.semantic_failure?'semantic_failed':'passed',http:attempts.length,elapsed_ms:record.elapsed_ms}))
  }
  assert.deepEqual(result.page_errors,[]);assert.equal(result.browser_external_requests,0)
  result.ledger=await control('POST','complete',{});result.complete=true
 }catch(error){if(control)await control('POST','halt',{}).catch(()=>{});result.failure={code:error.code||error.name,message:error.message,active};if(page)await page.screenshot({path:path.join(work,'browser-failed.png')}).catch(()=>{});throw error}
 finally{await fs.writeFile(path.join(work,'browser-results.json'),JSON.stringify(result,null,2));await browser.close()}
}
main().catch(e=>{console.error(e.name+': '+e.message);process.exitCode=1})
