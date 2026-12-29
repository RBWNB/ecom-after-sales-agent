import test from 'node:test'
import assert from 'node:assert/strict'
import { publicEvent, mergeEvents } from '../src/conversationTransport.js'
import { attachTraces } from '../src/customer/agentTrace.js'

const frames = (turn_id, ...events) => [{type:'agent_started'}, ...events].map((e,i) =>
  publicEvent({turn_id, sequence:i+1, event_id:turn_id+'-'+i, ...e}))
const call = {tool:'query_order', call_id:'a'.repeat(32)}
const start = {type:'tool_start', ...call}
const result = {type:'tool_result', ...call, ok:true, duration_ms:0}
const done = {type:'done', status:'IDLE'}

test('stream preview becomes one trace below the last reply, replay preserves zero duration', () => {
  const live = frames('a', start)
  const pending = []
  attachTraces(pending, live, 'a', '预览')
  assert.equal(pending[0].text, '预览')
  assert.equal(pending[0].trace.steps.at(-1).state, 'running')
  const history = frames('a',start,{type:'tool_retry', ...call},result,{type:'assistant_message'},done)
  const rows = [{who:'assistant',turnId:'a'},{who:'assistant',turnId:'a'}]
  attachTraces(rows, mergeEvents(live,history))
  assert.equal(rows.length,2)
  assert.equal(rows[0].trace,undefined)
  const steps = rows[1].trace.steps.filter(s=>s.tool)
  assert.equal(steps.length,1)
  assert.equal(steps[0].duration,0)
  assert.match(steps[0].detail,/重试/)
  assert.equal(rows[1].trace.summary,'已核对订单')
})

test('no invented calls from plans, blocked actions, unknown tools or unrelated messages', () => {
  const rows = [{who:'staff'},{who:'assistant',turnId:'manual'}]
  attachTraces(rows, frames('a',{type:'plan_validated',goal:'private',proposed_tools:['query_order']},
    {...result,dispatched:false,summary:'private'}, {...start,tool:'private'},done))
  assert.equal(rows.length,3)
  assert.equal(rows[2].trace.steps.some(s=>s.tool),false)
  assert(!JSON.stringify(rows).includes('private'))
  assert.equal(publicEvent({...result,duration_ms:-2,call_id:'private'}).call_id,undefined)
  assert.equal(publicEvent({...result,duration_ms:-2}).duration_ms,undefined)
})

test('approval and uncertain writes stay distinct, missing results never imply success', () => {
  const rows = []
  attachTraces(rows, [
    ...frames('a',{type:'approval_required'},{type:'done',status:'WAITING_APPROVAL'}),
    ...frames('b',{...start,tool:'submit_refund'},{type:'done',status:'UNKNOWN'}),
    ...frames('c',start,{type:'error'},{type:'done',status:'INTERRUPTED'}),
  ])
  assert.deepEqual(rows.map(r=>r.trace.summary),['已生成模拟草稿','操作结果待核实','处理已中断'])
  assert.equal(rows[1].trace.steps.at(-1).state,'unknown')
  assert.equal(rows[2].trace.steps.at(-1).state,'unknown')
})

test('legacy events pair within a turn only, and evidence errors stay visible', () => {
  const rows = []
  attachTraces(rows,[
    ...frames('a',{...start,call_id:null},{...result,call_id:null,duration_ms:null},done),
    ...frames('b',{type:'search_faq_started'},{type:'search_faq_result',status:'empty'},
      {type:'evidence_check_result',status:'verification_error'},done),
  ])
  assert.equal(rows[0].trace.steps.filter(s=>s.tool).length,1)
  assert.equal(rows[0].trace.steps.at(-1).duration,undefined)
  assert.equal(rows[1].trace.summary,'部分步骤未完成')
})

test('only the current approval prompts for action, cancellation has its own receipt', () => {
  const preview = frames('a',{type:'search_faq_result',status:'error'},{type:'approval_required'},{type:'done',status:'WAITING_APPROVAL'})
  const pending = []
  attachTraces(pending,preview)
  assert.equal(pending[0].trace.summary,'模拟退款待确认')
  const history = []
  attachTraces(history,[...preview,...frames('b',{type:'approval_decision',action:'cancel'},
    {type:'refund_cancelled'},done)])
  assert.deepEqual(history.map(r=>r.trace.summary),['已生成模拟草稿','模拟草稿已取消'])
})

test('counts cited documents once and never summarizes retrieval candidates as sources', () => {
  const rows = []
  attachTraces(rows, frames('a',{type:'search_faq_started'},
    {type:'search_faq_result',status:'retrieved',candidates:[{doc_id:'not-used'}]},
    {type:'assistant_message', citations:[{doc_id:'a'},{doc_id:'a'},{document_id:'b'},{}]}, done))
  assert.equal(rows[0].trace.summary,'已引用 2 条来源')
  assert(!JSON.stringify(rows).includes('not-used'))
})

test('ticket summaries distinguish reuse and follow-up from a new ticket and an uncertain write', () => {
  for (const [kind, expected] of [['created','人工工单已创建'],['reused','已复用原工单'],['follow_up','后续工单已创建']]) {
    const ticket = {...result, tool:'create_ticket', result:{ticket_id:'TK-2',result_kind:kind}}
    const rows = []
    attachTraces(rows, frames('a',ticket,done))
    assert.equal(rows[0].trace.summary,expected)
    assert(!JSON.stringify(rows).includes('TK-2'))
    const uncertain = []
    attachTraces(uncertain,frames('b',{...ticket,ok:false,result:{outcome_unknown:true}},done))
    assert.equal(uncertain[0].trace.status,'failed')
    assert.equal(uncertain[0].trace.summary,'操作结果待核实')
  }
})

test('same call with different delivery IDs counts once without combining different turns', () => {
  const first = frames('a',start,result)
  const merged = mergeEvents(first,[{...first[2],event_id:'redelivered'},...frames('b',start,result)])
  assert.equal(merged.filter(e=>e.type==='tool_result').length,2)
  const rows = []
  attachTraces(rows,merged)
  assert.deepEqual(rows.map(r=>r.trace.steps.filter(s=>s.tool).length),[1,1])
})

test('shop evidence can fail independently after a successful search on replay', () => {
  for (const [status, detail] of [['partial', '资料仅覆盖部分问题'], ['unsupported', '未找到充分依据'],
    ['verification_error', '本次未能完成核验'], ['budget_limited', '资料超出核验范围']]) {
    const rows = [{ who: 'assistant', turnId: 'a' }]
    attachTraces(rows, frames('a', {type: 'knowledge_search_result', status: 'sources_found'},
      {type: 'knowledge_evidence_result', status}, {type: 'assistant_message'}, done))
    const { steps } = rows[0].trace
    assert.equal(steps.find(s => s.label === '检索店铺资料').state, 'done')
    assert.equal(steps.find(s => s.label === '核对资料依据').detail, detail)
  }
})
