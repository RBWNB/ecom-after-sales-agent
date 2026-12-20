export function waitLabel(start, now) {
  const minutes = Math.floor((now - Date.parse(start)) / 60000)
  if (!Number.isFinite(minutes) || minutes < 0) return '待接入'
  if (!minutes) return '刚刚排队'
  return '已等 ' + (minutes < 60 ? minutes + ' 分钟' : minutes < 1440 ? Math.floor(minutes/60) + ' 小时' : Math.floor(minutes/1440) + ' 天')
}

export function brief(room) {
  if (room.latest_note) return '客户补充 · ' + room.latest_note
  const goals = room.goals.filter(goal => goal && goal !== '转人工')
  return goals.join(' · ') || '客户主动申请人工服务，接入后请先确认具体诉求。'
}

const tools = {
  query_order:'核对订单', query_logistics:'查询物流', refund_preview:'预检模拟退款',
  submit_refund:'提交模拟申请', cancel_refund:'取消模拟草稿', ticket_context:'核对已有工单',
  create_ticket:'办理客服工单', knowledge_search:'检索店铺资料',
}
export function traceFor(steps) {
  const rows = steps.filter(s => Object.hasOwn(tools,s.tool)).map(s => ({
    label:tools[s.tool], tool:s.tool, duration:s.duration_ms,
    state:s.ok === true ? 'done' : s.ok === false ? 'failed' : 'unknown',
    detail:s.status === 'supported' ? '资料可支持答复' : '',
  }))
  return rows.length ? { status:'done', summary:'小应的处理轨迹', steps:rows } : null
}
export const orderLabels = { WAITING_FOR_SHIPMENT:'待发货', REFUNDED:'已退款', DELIVERED:'已签收', WAITING_FOR_DELIVERY:'待收货', CANCELLED:'已取消' }
export const logisticsLabels = { STALLED:'物流停滞', IN_TRANSIT:'运输中', DELIVERED:'已签收', OUT_FOR_DELIVERY:'派送中' }
