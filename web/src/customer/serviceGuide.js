// 仅使用订单快照组织展示与可编辑问句，不推断保修、退款资格或商品功能。
export function serviceSteps(order) {
  const status = order.shipment?.logistics_status
  const shipping = {
    NOT_SHIPPED: '待发货', IN_TRANSIT: '运输中', OUT_FOR_DELIVERY: '派送中',
    ARRIVED: '待签收', STALLED: '运输停滞', CANCELLED: '配送终止', DELIVERED: '已签收',
  }
  if (order.returned || order.status === '已退款') return ['已下单', '已退款']
  if (order.status === '已取消') return ['已下单', '已取消']
  const current = order.status === '已签收' ? order.status : shipping[status] || order.status
  const steps = ['已下单']
  if (['运输中','派送中','待签收','运输停滞','已签收'].includes(current)) steps.push('已发货')
  if (current && !steps.includes(current)) steps.push(current)
  if (order.refundPending) steps.push('退款审核中')
  return steps
}

export function serviceGuide(order) {
  const state = serviceSteps(order).at(-1)
  const [issue, usage, extra, issueHint, usageHint] = /台灯/.test(order.name)
    ? ['台灯不亮，该怎么排查？', '这款台灯怎么调节亮度？', '阅读时怎么选色温？', '台灯不亮或调光失灵', '亮度与色温调节']
    : /耳机/.test(order.name)
      ? ['耳机只有一边有声音怎么办？', '耳机怎么连接新手机？', '耳机充不进电怎么办？', '单侧无声或充电异常', '配对与连接']
      : /键盘/.test(order.name)
        ? ['键盘按键没反应怎么办？', '这款键盘怎么连接电脑？', '怎么清洁键盘？', '按键失灵', '连接与清洁']
        : ['商品无法正常使用，怎么排查？', '这件商品有使用说明吗？', '签收时要检查什么？', '排查常见故障', '了解使用方法']
  const shipping = state === '待发货' ? '这笔订单什么时候发货？' : '我的包裹到哪了？'
  const first = ['已退款','已取消','退款审核中'].includes(state) ? '帮我查一下这笔订单的状态'
    : state === '已签收' ? usage : shipping
  return { issue, usage, issueHint, usageHint, shipping, prompts: [first, issue, first === usage ? extra : usage] }
}

// 选择建议只替换完整的预设问题，不覆盖用户已经编辑过的文字。
export function suggestedDraft(order, draft, text) {
  const guide = serviceGuide(order)
  const existing = draft.trim()
  if (!existing || [...guide.prompts, guide.shipping].includes(existing)) return text
  return existing.endsWith(text) ? draft : draft.trimEnd() + ' ' + text
}

// 同一会话只有一张物流卡。异步恢复的旧卡留在欢迎卡之前，主动查询的结果排在之后。
// 不用服务器时间与浏览器时间比较，避免时钟偏差或展示时间缺失导致历史卡看似新回复。
export function withWelcome(messages, welcome, guide) {
  const rows = messages.slice()
  const after = welcome?.after
  const position = after == null ? 0 : rows.findIndex(row => row.id === after) + 1
  rows.splice(position, 0, guide)
  if (!welcome?.entering) return rows
  const index = rows.findIndex(row => row.shipment)
  if (index < 0) return rows
  const card = rows[index]
  if (card.restored && index > position) {
    rows.splice(index, 1)
    rows.splice(position, 0, card)
  } else if (!card.restored && index < position) {
    rows.splice(index, 1)
    rows.splice(position, 0, card)
  }
  return rows
}
