import { portalRequest } from '../../portalTransport.js'
import { refundRequest } from '../../refundReviewTransport.js'
import { stopLabel } from '../../customer/demo-routes.js'

export const orderLabels = { WAITING_FOR_DELIVERY: '待收货', WAITING_FOR_SHIPMENT: '待发货', DELIVERED: '已签收', CANCELLED: '已取消' }
export const logisticsLabels = { STALLED: '物流停滞', IN_TRANSIT: '运输中', DELIVERED: '已签收', OUT_FOR_DELIVERY: '派送中' }
const decisionLabels = { ELIGIBLE: '符合模拟退款预检条件', ORDER_STATUS: '订单状态不符合条件',
  LOGISTICS_STATUS: '物流状态不符合条件', STALLED_TOO_SHORT: '物流停滞未满 72 小时', INVALIDATED: '预检已失效' }
const dateFormat = new Intl.DateTimeFormat('zh-CN',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Shanghai'})
export function dateLabel(value) {
  if (typeof value !== 'string' || !value) return '未记录'
  const date = new Date(value.replace(' ','T') + (/(Z|[+-]\d\d:\d\d)$/.test(value) ? '' : 'Z'))
  return Number.isNaN(date.getTime()) ? '未记录' : dateFormat.format(date)
}
export function snapshotRows(raw) {
  let data = raw
  if (typeof raw === 'string') {
    try { data = JSON.parse(raw) } catch { return [] }
  }
  if (!data || typeof data !== 'object') return []
  const amount = data.paid_amount == null ? NaN : Number(data.paid_amount)
  return [
    ['预检结果', decisionLabels[data.decision_code] || data.decision_code],
    ['订单状态', orderLabels[data.order_status] || data.order_status],
    ['物流状态', logisticsLabels[data.logistics_status] || data.logistics_status],
    ['订单实付', Number.isFinite(amount) ? '¥' + amount.toFixed(2) : null],
    ['末次物流', data.last_event_at && dateLabel(data.last_event_at)],
    ['核验时间', data.checked_at && dateLabel(data.checked_at)],
    ['规则版本', data.rule_version],
  ].filter(([, value]) => typeof value === 'string' && value.length)
}

const refunds = '/api/staff/refund-reviews'
const addresses = '/api/staff/address-requests'
const labels = { CLAIM:'领取审核', RELEASE:'释放领取', SUBMIT:'已提交', SUPPLEMENT:'已补充', APPROVE:'通过', REJECT:'驳回', REQUEST_INFO:'退回补充' }
const status = { APPROVED:'approved', REJECTED:'rejected', NEEDS_INFO:'info' }

function refund(row) {
  return {
    ...row, id:row.refund_id, kind:'review', created:row.created_at, order:row.order_id,
    state:status[row.status] || (row.assigned?'active':'waiting'),
    history:row.history?.map(h=>({at:h.created_at,text:[labels[h.action],h.actor_id,'版本 '+h.revision].filter(Boolean).join(' · '),note:h.opinion})),
  }
}

export async function shopQueue(kind, before) {
  if (kind === 'address') {
    const rows = await portalRequest(addresses)
    return rows.map(row=>({...row, kind, state:'waiting', order:row.order_id, item:row.item_name,
      from:row.old_street || stopLabel(row.order_id,row.previous_stop),
      to:row.new_street || stopLabel(row.order_id,row.requested_stop)}))
  }
  const rows = await refundRequest(refunds+(before?'?before='+encodeURIComponent(before):''))
  return rows.map(refund)
}

export async function detail(id) {
  return refund({...await refundRequest(refunds+'/'+id),assigned:true})
}
export const suggest = id => refundRequest(refunds+'/'+id+'/assistance',{})

// 重试复用同一请求编号。审批依据使用坐席看到的版本与指纹，不自动重放变更。
export async function writeShop(row, action, note, retry) {
  if (row.demo) throw Error('演示数据不能写入店铺')
  if (row.kind==='address') {
    return portalRequest(addresses+'/'+row.id,{method:'POST',body:{approve:action==='approve',reason:note}})
  }
  const claim = action==='claim'
  const path = refunds+'/'+row.id+(claim?'/claim':'/decisions')
  const payload = claim ? {version:row.version} : {version:row.version,action,opinion:note,fingerprint:row.checks.fingerprint}
  const signature = JSON.stringify([path,payload])
  if (!retry.has(signature)) retry.set(signature,crypto.randomUUID())
  await refundRequest(path,{...payload,request_id:retry.get(signature)})
  retry.delete(signature)
}
