export const active = row => ['PENDING','PROCESSING'].includes(row.status)
export const short = id => id && id.length>8 ? '…'+id.slice(-6) : id
export function instant(value) {
  if (!value) return NaN
  if (value.length===10) return Date.parse(value+'T00:00:00')
  return Date.parse(value.includes('T') ? value : value.replace(' ','T')+'Z')
}
export function date(value,time=false) {
  const ms=instant(value)
  if (!Number.isFinite(ms)) return '待更新'
  return new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'short',day:'numeric',
    ...(time?{hour:'2-digit',minute:'2-digit'}:{})}).format(ms)
}
export function coverage(order,now=Date.now()) {
  const start=instant(order.signed)
  const until=new Date(start)
  if (Number.isFinite(start)) {
    const day=until.getUTCDate()
    until.setUTCFullYear(until.getUTCFullYear()+1)
    if (day!==until.getUTCDate()) until.setUTCDate(0)
  }
  const end=Number.isFinite(start)?+until:instant(order.warranty_end)
  const days=Number.isFinite(end)?Math.max(0,Math.ceil((end-now)/86400000)):null
  return {days,end:Number.isFinite(end)?new Date(end).toISOString():null,
    percent:days===null?0:Math.max(0,Math.min(100,100*(end-now)/(end-start||365*86400000)))}
}
export function groupProducts(rows) {
  const groups=new Map()
  for (const item of rows) {
    const key=JSON.stringify([item.product.shop,item.product.name,item.product.variant])
    if (!groups.has(key)) groups.set(key,[])
    groups.get(key).push(item)
  }
  return [...groups.values()]
}
export function couponState(o) {
  if (o.used_coupon) return '已使用'
  if (o.state==='refunded') return '已退款'
  if (o.state==='review') return '退款审核中'
  if (o.state==='waiting') return '待签收'
  if (!o.coupon) return '待领取'
  return o.valid_coupon && instant(o.coupon_end)>Date.now()?'可使用':'已过期'
}
