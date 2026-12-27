// 每个登录工作台独立持有这些样例。演示数据不调用 API，不写入浏览器存储。
const products = [
  { name:'小林', item:'林间 LED 阅读台灯', photo:'lamp', variant:'鼠尾草绿 · 可调光', amount:'219.00', order:'MC12010462' },
  { name:'小周', item:'云听 Air 无线降噪耳机', photo:'earbuds', variant:'云朵白 · 标准版', amount:'329.00', order:'QH12050318' },
  { name:'小余', item:'轻触机械键盘', photo:'keyboard', variant:'奶油白 · 茶轴', amount:'259.00', order:'QH12020826' },
]
export const actions = {
  claim:'领取审核', approve:'审核通过', reject:'已驳回', request_info:'已要求补证', supplement:'顾客已补证',
}
export function sample(kind, index, now = Date.now()) {
  const number = index % products.length
  const refund = kind === 'review'
  const second = number === 1
  const created = now - (index < 2 ? [18,7][index] : 0)*60000
  const row = {
    ...products[number], id:(refund?'TK':'GZ')+'-DEMO-'+String(index+1).padStart(3,'0'),
    demo:true, kind, created, state:'waiting', history:[{at:created, text:'顾客提交'+(refund?'退款':'改址')+'申请'}],
  }
  if (refund) Object.assign(row,{
    reason:second?'未收到包裹，申请退款':'物流停滞，申请全额退款',
    notes:second?'物流一直没有更新，麻烦帮我查一下。':'已联系快递，仍无法确认送达时间，希望退回原支付账户。',
    shipping:'运输中 · 停滞 '+(second?76:96)+' 小时',
    proof:!second,
  })
  else Object.assign(row,{
    from:second?'杭州市 · 西湖区 · 湖滨服务站':'南京市 · 鼓楼区 · 中山北路服务站',
    to:second?'杭州市 · 上城区 · 清波自提点':'南京市 · 鼓楼区 · 云南路自提点',
    shipping:second?'运输中 · 尚未派送':'待发货 · 尚未出库', transit:second,
  })
  row.history.push({at:created+1, text:'小应完成模拟预审'})
  return row
}

export function advice(row) {
  if (row.kind === 'review') return row.proof ? {
    tag:'凭证完整 · 建议同意', text:'实付与申请金额一致，物流停滞已满 72 小时。请核对物流凭证后再决定是否同意。',
  } : {tag:'缺少凭证 · 建议补证', warn:true, text:'停滞时长符合模拟规则，未附物流截图。建议请顾客补充最近一次联系快递的记录。'}
  return row.transit ? {tag:'已发货 · 需核对拦截', warn:true, text:'包裹已在运输途中，跨区改址可能延迟送达或产生转寄费。请先确认承运方可拦截，并与顾客确认费用。'}
    : {tag:'未发货 · 可改址', text:'新旧收货点在同一配送区，尚未出库，预计无需额外费用。请在发货前核对新收货点。'}
}

export function transition(row, action, note = '', at = Date.now()) {
  const next = {
    waiting:{claim:'active'}, active:{approve:'approved',reject:'rejected',request_info:'info'},
    info:{supplement:'active',reject:'rejected'},
  }[row.state]?.[action]
  if (!row.demo || !next || (row.kind !== 'review' && ['request_info','supplement'].includes(action))) throw Error('当前状态不能执行此操作')
  if (['reject','request_info'].includes(action) && !note.trim()) throw Error('请填写处理备注')
  return {...row, state:next, proof:row.proof || action==='supplement',
    history:[...row.history,{at,text:actions[action],note:note.trim()}]}
}
