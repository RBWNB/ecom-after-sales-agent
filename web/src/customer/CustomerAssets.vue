<script setup>
import { computed, ref } from 'vue'
import PortalSelect from '../PortalSelect.vue'
import { demoRoutes, stopLabel } from './demo-routes.js'

const props=defineProps({sheet:Object,panel:String,assets:Object,busy:Boolean,error:String})
defineEmits(['refresh'])
const invoices=ref(props.panel==='发票与保修卡')
const progress=computed(()=>props.panel==='售后进度与工单')
const address=computed(()=>props.panel==='收货与取件地址')
const coupon=computed(()=>props.panel==='优惠券')
const rows=computed(()=>{
  if (!progress.value) return props.assets?.orders
  const rank=item=>['PENDING','PROCESSING'].includes(item.status)?0:1
  return [...props.assets.cases].sort((a,b)=>rank(a)-rank(b))
})
const names=computed(()=>new Map(props.assets?.orders.map(o=>[o.order_id,o.item_name])))
const status={PENDING:'待处理',PROCESSING:'处理中',RESOLVED:'已解决',APPROVED:'已通过',REJECTED:'已驳回'}
const reasons={waiting:'待签收',review:'退款审核中',refunded:'已退款'}
const routes=Object.keys(demoRoutes)
const point=ref('')
const choices=computed(()=>routes.flatMap(route=>[100,91,82]
  .filter(stop=>!props.assets?.addresses?.some(a=>a.route_key===route && a.delivery_stop===stop))
  .map(stop=>({value:route+'/'+stop,label:stopLabel(route,stop)}))))
function destination(o,stop) {
  const key=o.simulated?routes[parseInt(o.order_id.slice(-1),16)%routes.length]:o.order_id
  return stopLabel(o.route_key || key,stop)
}
</script>

<template>
  <div class="ledger" :aria-busy="busy">
    <p v-if="error" role="alert">{{ error }} <button @click="$emit('refresh')">重新查询</button></p>
    <p v-else-if="!assets">正在读取…</p>
    <template v-else>
      <div v-if="!progress && !address && !coupon" class="tabs">
        <button :aria-pressed="invoices" @click="invoices=true">电子发票</button>
        <button :aria-pressed="!invoices" @click="invoices=false">保修卡</button>
      </div>
      <p v-if="progress">按工单和模拟退款申请分别计数，已结束的记录不计入进行中。</p>
      <section v-else-if="address">
        <strong>已保存的模拟收货点</strong>
        <div class="points"><span v-for="a in assets.addresses" :key="a.id">{{ stopLabel(a.route_key,a.delivery_stop) }}</span></div>
        <div v-if="choices.length" class="add-point">
          <PortalSelect label="新增收货点" placeholder="选择模拟收货点" :append-to="sheet" :model-value="point || undefined"
            @update:model-value="point=$event" :disabled="busy" :options="choices"/>
          <button :disabled="!point || busy" @click="$emit('refresh',null,null,point);point=''">保存地址</button>
        </div>
        <p>保存后可在结算时选择。已有订单的改址需在物流卡中申请。</p>
      </section>
      <p v-else-if="coupon">每笔签收订单可领一张模拟优惠券，领取后 30 天有效。满 ¥100 减 ¥10，每次结算限用一张。</p>
      <p v-else-if="invoices">签收后可按实付金额开具个人模拟发票，不具备报销效力。</p>
      <p v-else>演示保修期为签收起一年。换货条件以店铺核实为准。</p>
      <p v-if="!rows.length">{{ progress?'暂无售后记录':'暂无关联订单' }}</p>
      <article v-for="o in rows" :key="o.id || o.order_id">
        <strong>{{ names.get(o.order_id) || '店铺售后' }}</strong>
        <small v-if="o.order_id">订单 {{ o.order_id }}</small>
        <template v-if="progress">
          <b :class="{waiting:['PENDING','PROCESSING'].includes(o.status)}">{{ o.kind }} · {{ status[o.status] || '待核对' }}</b>
          <small>{{ o.id }} · {{ o.updated }} UTC</small>
        </template>
        <template v-else-if="address">
          <b>{{ destination(o,o.delivery_stop) }}</b>
          <small v-if="o.address_status">改至 {{ destination(o,o.requested_stop) }} · {{ status[o.address_status] }}</small>
        </template>
        <template v-else-if="!coupon && !invoices">
          <b class="waiting" v-if="o.state==='waiting'||o.state==='refunded'">{{ reasons[o.state] }}</b>
          <b v-else>{{ !o.warranty_end?'签收时间待核对':o.covered?'保修中':'保修已到期' }}</b>
          <small v-if="o.warranty_end && !['waiting','refunded'].includes(o.state)">到期日 {{ o.warranty_end }} UTC</small>
        </template>
        <template v-else>
          <b class="waiting" v-if="o.state!=='ready'">{{ reasons[o.state] }}</b>
          <template v-if="coupon && o.coupon">
            <strong>满 ¥100 减 ¥10 · {{ o.used_coupon?'已使用':o.state!=='ready'?'不可用':o.valid_coupon?'可用':'已过期' }}</strong>
            <small>有效至 {{ o.coupon_end }} UTC · 券号 {{ o.coupon }}</small>
          </template>
          <template v-else-if="!coupon && o.invoice">
            <strong>个人 · ¥{{ o.amount }}</strong>
            <small>{{ o.invoice_date }} UTC · 模拟票号 {{ o.invoice }}</small>
          </template>
          <button v-else-if="o.state==='ready'" :disabled="busy" @click="$emit('refresh',o.order_id,coupon?'coupon':'invoice')">{{ coupon?'领取优惠券':'开具模拟发票 ¥'+o.amount }}</button>
        </template>
      </article>
    </template>
  </div>
</template>

<style scoped>
.points,.add-point {display:flex;align-items:center;gap:8px;margin:10px 0}
.points {flex-wrap:wrap}
.points span {padding:5px 9px;border-radius:9px;background:var(--light);color:var(--leaf);font-size:13px}
.add-point button {flex:none}
.add-point button:disabled {opacity:.5}
.ledger {font-size:14px;line-height:1.55;overflow-wrap:anywhere}
p,small {color:var(--muted)}
article {margin-top:12px;background:var(--light);border:1px solid var(--edge);border-radius:16px;padding:14px;display:grid;gap:5px}
b {color:var(--leaf)}
.waiting {color:var(--gold)}
button {color:var(--accent);background:var(--rose);font-weight:600;min-height:40px;border-radius:12px;padding:6px 12px}
article button {justify-self:start;margin-top:6px}
button:focus-visible {outline:none;box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 22%,transparent)}
.tabs {display:flex;gap:6px;margin-bottom:12px}
.tabs button[aria-pressed=false] {color:var(--muted);background:transparent}
</style>
