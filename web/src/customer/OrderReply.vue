<script setup>
import {computed} from 'vue'
import RefundCard from './RefundCard.vue'
import ManagedImage from '../ManagedImage.vue'
const props = defineProps({text:String, order:Object, snapshot:Object})
const labels = {WAITING_FOR_SHIPMENT:'待发货',REFUNDED:'已退款',DELIVERED:'已签收',WAITING_FOR_DELIVERY:'待收货',CANCELLED:'已取消'}
// 使用本轮回执的金额、状态与付款时间，以保留历史快照。
const receipt = computed(() => {
  if (props.snapshot) {
    const row = props.snapshot
    return { status: labels[row.order_status] || row.order_status, item: row.item_name,
      amount: row.amount, paid: row.paid_at ? new Date(row.paid_at).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",hour12:false}) : row.paid_date }
  }
  const match = /^订单 (\S+?)：([A-Z_]+)。商品：(.+?)。实付金额 ¥([\d.]+)，付款时间：([^。]+)。?$/.exec(props.text)
  if (!match || match[1] !== props.order.id || !labels[match[2]]) return null
  const paid = new Date(match[5])
  return {status:labels[match[2]],item:match[3],amount:match[4],paid:Number.isNaN(+paid) ? match[5] :
    paid.toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})}
})
// 已保存的会话使用业务系统生成的回执文案，严格匹配后展示历史快照。
const refund = computed(() => {
  const value = /^模拟退款申请 ((?:RF\d{8}-[A-F0-9]{16})|[a-f0-9-]{36}|RF-[A-F0-9]{8}) (已创建|已存在|已补充资料)，金额 ¥(\d+\.\d{2})，状态 ([^。]+)。$/.exec(props.text)
  return value ? {id:value[1],title:'模拟退款申请' + value[2],amount:value[3],status:value[4]} : null
})
</script>
<template>
  <RefundCard v-if="refund" v-bind="refund" />
  <p v-if="snapshot && text">{{ text }}</p>
  <article v-if="receipt" class="receipt" aria-label="订单查询结果">
    <header><strong>订单详情</strong><span>{{ receipt.status }}</span></header>
    <div class="product"><ManagedImage :src="order.photo" :fallback="order.photoFallback" /><section><b>{{ receipt.item }}</b><small>{{ order.variant }}</small></section></div>
    <dl><dt>实付金额</dt><dd><strong>¥{{ receipt.amount }}</strong></dd><dt>订单号</dt><dd>{{ order.id }}</dd><dt>{{ snapshot && !snapshot.paid_at ? "付款日期" : "付款时间" }}</dt><dd>{{ receipt.paid }}</dd></dl>
  </article><p v-else-if="!refund">{{ text }}</p>
</template>
<style scoped>
.receipt{width:min(335px,72vw);padding:14px;background:var(--night-panel, white);border:1px solid var(--line);border-radius:3px 14px 14px;margin-top:4px}
.receipt header,.product{display:flex;align-items:center;gap:12px}.receipt header{justify-content:space-between}.receipt header span{color:var(--night-green, #38624d);font-size:.8rem}.product{margin:14px 0}.product img{width:52px;height:52px;border-radius:8px}.product small{display:block;color:var(--muted)}
.receipt dl{display:grid;grid-template-columns:auto 1fr;gap:6px;border-top:1px solid var(--line);padding-top:10px;margin:0;font-size:.83rem}.receipt dt{color:var(--muted)}.receipt dd{text-align:right;margin:0;font-variant-numeric:tabular-nums}
</style>
