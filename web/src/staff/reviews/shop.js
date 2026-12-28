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
const labels = { WITHDRAW:'顾客撤销', EVIDENCE:'顾客追加凭证', CLAIM:'领取审核', RELEASE:'释放领取', SUBMIT:'已提交', SUPPLEMENT:'已补充', APPROVE:'通过', REJECT:'驳回', REQUEST_INFO:'退回补充' }
const status = { CANCELLED:'cancelled', APPROVED:'approved', REJECTED:'rejected', NEEDS_INFO:'info' }

const base = kind => kind==='address'?addresses:refunds
function normalize(kind,row) {
  const custom=!!row.custom
  const address=kind==='address'
  return {
    ...row, id:address?row.id:row.refund_id, kind, created:row.created_at, order:row.order_id,
    ...(row.item_name && {item:row.item_name}),
    ...(['earbuds','lamp','keyboard'].includes(row.photo_key) && {photo:row.photo_key}),
    state:row.bucket || status[row.status] || (row.assigned?'active':'waiting'),
    ...(address && {
      from:row.old_street || (custom?(row.checks?'原地址未留存':'原收货地址'):stopLabel(row.order_id,row.previous_stop)),
      to:row.new_street || (custom?'新收货地址':stopLabel(row.order_id,row.requested_stop)),
    }),
    history:row.history?.map(h=>({at:h.created_at,text:[labels[h.action],h.actor_id,'版本 '+h.revision].filter(Boolean).join(' · '),note:h.opinion})),
  }
}
export const summary = kind => refundRequest(base(kind)+'/summary')
export async function shopQueue(kind,before,filter) {
  const params=new URLSearchParams({status:filter})
  if(before) params.set('before',before)
  const rows=await refundRequest(base(kind)+'?'+params)
  return rows.map(row=>normalize(kind,row))
}
export async function detail(kind,id) {
  return normalize(kind,{...await refundRequest(base(kind)+'/'+id),assigned:true})
}
export const suggest = (row,refresh) => refundRequest(base(row.kind)+'/'+row.id+'/assistance?refresh='+refresh,{})

// 重试复用同一请求编号。审批依据使用坐席看到的版本与指纹，不自动重放变更。
export async function writeShop(row, action, note, retry) {
  if (row.demo) throw Error('演示数据不能写入店铺')
  const assign = ['claim','release'].includes(action)
  const path = base(row.kind)+'/'+row.id+'/'+(assign?action:'decisions')
  const payload = assign ? {version:row.version} : {version:row.version,action,opinion:note,fingerprint:row.checks.fingerprint}
  const signature = JSON.stringify([path,payload])
  if (!retry.has(signature)) retry.set(signature,crypto.randomUUID())
  await refundRequest(path,{...payload,request_id:retry.get(signature)})
  retry.delete(signature)
}
