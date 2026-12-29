import { businessReceipt } from '../conversationTransport.js'

// 轨迹只使用已发生的公开事件。模型计划中的工具、自由文本和参数不进入卡片。
const labels = new Map(Object.entries({
  query_order_followup:'核对本单历史售后事项',
  query_ticket_status:'查询工单或投诉进度',
  query_address_change_status:'查询改址审核进度',
  query_logistics_history:'查询物流轨迹',
  query_order_items:'查询下单商品明细',
  query_product_info:'查询本单商品当前在售资料',
  query_handoff_status:'查询人工排队状态',
  check_address_change_eligibility:'查询能否改址',
  query_after_sales_history:'查询综合售后历史',
  query_refund_status:'查询退款审核进度',
  query_order:'核对订单', query_logistics:'查询物流', refund_preview:'预检模拟退款',
  submit_refund:'提交模拟申请', cancel_refund:'取消模拟草稿',
  ticket_context:'核对已有工单', create_ticket:'办理客服工单',
}))

const evidenceLabels = new Map([
  ['supported','资料可支持答复'], ['partial','资料仅覆盖部分问题'], ['unsupported','未找到充分依据'],
  ['budget_limited','资料超出核验范围'], ['clarification','需要确认查询对象'],
  ['verified_sources','已核验资料来源'], ['no_sources','没有可展示的资料来源'],
  ['verification_error','本次未能完成核验'], ['unavailable','暂时无法核验资料'],
])

function projectTurn(events, active, historical) {
  const steps = []
  const calls = new Map()
  const sources = new Set()
  const add = (label, state = 'done', detail = '') => {
    const step = { label, state, detail }
    steps.push(step)
    return step
  }
  let search, waiting, end, failed, unknown, replied, receipt
  for (const e of events) {
    switch (e.type) {
      case 'agent_started': add('接收请求'); break
      case 'route_plan':
      case 'plan_validated':
        if (!steps.some(s => s.label === '识别问题')) add('识别问题')
        break
      case 'knowledge_search_started':
      case 'search_faq_started': search = add('检索店铺资料', 'running'); break
      case 'knowledge_search_result':
      case 'search_faq_result':
        search ??= add('检索店铺资料')
        search.state = ['error','failed','verification_error','unavailable'].includes(e.status) ? 'failed' : 'done'
        search = null
        break
      case 'knowledge_evidence_result':
      case 'evidence_check_result':
        add('核对资料依据', ['verification_error','unavailable','budget_limited'].includes(e.status) ? 'failed' : 'done',
          evidenceLabels.get(e.status))
        break
      case 'tool_start':
      case 'tool_retry':
      case 'tool_result': {
        if (!labels.has(e.tool)) break
        if (e.type === 'tool_result' && e.result?.outcome_unknown) unknown = true
        if (e.dispatched === false) {
          add('检查操作条件', e.ok ? 'done' : 'failed', '本次未发起新调用')
          break
        }
        const key = e.call_id || e.tool
        let step = calls.get(key)
        if (e.call_id && step && step.state !== 'running') break
        if (!step || step.state !== 'running') {
          step = add(labels.get(e.tool), 'running')
          step.tool = e.tool
          calls.set(key, step)
        }
        if (e.type === 'tool_retry') {
          step.detail = '首次查询未成功，已发起只读重试'
          step.retried = true
        }
        if (e.type === 'tool_result') {
          step.state = e.ok === true ? 'done' : e.ok === false ? 'failed' : 'unknown'
          step.duration = e.duration_ms
          if (e.result?.outcome_unknown) step.state = 'unknown'
          if (step.retried) step.detail = step.state === 'done' ? '首次查询未成功，重试后已获取结果' : '已重试，仍未获取结果'
          const outcome = e.ok === true && businessReceipt(e)
          if (outcome && e.tool !== 'cancel_refund') {
            receipt = outcome.title
            step.detail = receipt
          } else if (e.tool === 'submit_refund' && e.ok && e.result?.refund_id) receipt = '已收到模拟申请回执'
        }
        break
      }
      case 'rule_result':
        if (calls.size && steps.findLast(s => s.tool === 'refund_preview')?.state === 'done') {
          add('核对退款条件', 'done', e.eligible === true ? '预检通过' : e.eligible === false ? '未通过预检' : '')
        }
        break
      case 'approval_decision':
        if (e.action === 'cancel') add('收到取消决定')
        if (e.action === 'confirm') add('收到确认决定')
        break
      case 'refund_cancelled': receipt = '模拟草稿已取消'; break
      case 'approval_required': waiting = '模拟退款待确认'; break
      case 'clarification_required': waiting = '等待补充信息'; break
      case 'assistant_message':
        replied = true
        // 只统计最终答复引用的文档。重复片段和检索候选不增加来源数量。
        for (const citation of e.citations || []) {
          const id = citation.document_id || citation.doc_id
          if (typeof id === 'string' && id) sources.add(JSON.stringify([citation.source_type, id]))
        }
        break
      case 'write_outcome_unknown': unknown = true; break
      case 'error': failed = true; break
      case 'done': end = e.status || 'IDLE'; break
    }
  }
  if (end === 'WAITING_APPROVAL') waiting = '模拟退款待确认'
  if (end === 'WAITING_USER') waiting = '等待补充信息'
  const running = active && !end && !failed && !waiting && !unknown
  const tools = steps.filter(s => s.tool)
  if (unknown || end === 'UNKNOWN') {
    for (const s of tools) if (s.state !== 'done') s.state = 'unknown'
  }
  if (!running) for (const s of steps) if (s.state === 'running') s.state = 'unknown'
  if (replied) add('生成回复', 'done', sources.size ? '引用 ' + sources.size + ' 条来源' : '')
  if (waiting && historical) {
    receipt = waiting === '模拟退款待确认' ? '已生成模拟草稿' : '已请求补充信息'
    add(receipt)
    waiting = null
  } else if (waiting) add(waiting, 'waiting')
  const issue = steps.some(s => s.state === 'failed' || s.state === 'unknown')
  let summary = '已回复'
  if (unknown || end === 'UNKNOWN') summary = '操作结果待核实'
  else if (failed || end === 'INTERRUPTED') summary = '处理已中断'
  else if (waiting) summary = waiting
  else if (receipt) summary = receipt
  else if (!end) summary = '记录待同步'
  else if (issue) summary = '部分步骤未完成'
  else if (tools.length && tools.every(s => ['query_order','query_logistics'].includes(s.tool))) {
    const order = tools.some(s => s.tool === 'query_order')
    const logistics = tools.some(s => s.tool === 'query_logistics')
    summary = order && logistics ? '已核对订单和物流' : logistics ? '已查询物流' : '已核对订单'
  } else if (sources.size) summary = '已引用 ' + sources.size + ' 条来源'
  else if (steps.some(s => s.label === '检索店铺资料')) summary = '已检索店铺资料'
  else if (!replied) summary = '处理已结束'
  const warning = Boolean(failed || unknown || end === 'UNKNOWN' || end === 'INTERRUPTED' || (end && issue && !receipt))
  const status = running ? 'running' : waiting ? 'waiting' : warning ? 'failed' : end ? 'done' : 'incomplete'
  return { steps, summary, status }
}

// 同一轮只挂在最后一条回复下。等待审批、断流或尚未输出正文时使用同一个渲染键。
export function attachTraces(rows, events, activeId, preview) {
  const turns = new Map()
  const replies = new Map()
  for (const row of rows) if (row.who === 'assistant' && row.turnId) replies.set(row.turnId, row)
  for (const e of events) {
    if (!e.turn_id) continue
    if (!turns.has(e.turn_id)) turns.set(e.turn_id, [])
    turns.get(e.turn_id).push(e)
  }
  // 同一会话串行执行。确认或取消另起一轮，旧轮只描述当时的动作。
  const latestId = events.findLast(e => e.type === 'agent_started')?.turn_id
  for (const [id, frames] of turns) {
    if (!frames.some(e => e.type === 'agent_started')) continue
    const trace = projectTurn(frames, activeId === id, id !== latestId)
    const reply = replies.get(id)
    if (activeId === id && preview) trace.text = preview
    if (reply) reply.trace = trace
    else {
      const last = frames.at(-1)
      const row = { who:'assistant', id:'trace-' + id, turnId:id, trace, traceOnly:true,
        timestamp:last.timestamp, text:activeId === id ? preview : '' }
      const index = rows.findIndex(r => r.sequence > last.sequence)
      rows.splice(index < 0 ? rows.length : index, 0, row)
    }
  }
}
