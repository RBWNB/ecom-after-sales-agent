<script setup>
import { motionEnabled, play } from '../motion.js'
import { computed, nextTick, ref, shallowRef } from 'vue'
import { ArrowDown, Van } from '@element-plus/icons-vue'
import { portalRequest } from '../portalTransport.js'
import LogisticsCard from './LogisticsCard.vue'
import { shippingPercent } from './shipping.js'

const props = defineProps({ order: { type: Object, required: true } })
const emit = defineEmits(['refresh'])
const status = computed(() => props.order.shipment.logistics_status)
const percent = computed(() => shippingPercent[status.value])
const actions = {
  ARRIVED: ['receive', '确认收货', '确认已收到这件商品？签收后将结束模拟配送。'],
  IN_TRANSIT: ['stall', '模拟停滞', '暂停自动配送，从现在起计时。停滞满 72 小时后可向店铺客服申请模拟退款。'],
  STALLED: ['resume', '恢复运输', '恢复后将重新派送，当前停滞计时会结束。'],
}
const action = computed(() => props.order.refundPending ? null : actions[status.value])
const dialog = ref(null), pending = shallowRef(null), expanded = ref(false), busy = ref(false), error = ref('')
// 只在用户展开时计算两次位置。地图使用真实尺寸，后续订单和页脚通过位移补位。
async function toggleJourney(event) {
  const card = event.currentTarget.closest('.order-card')
  const rows = []
  if (card && motionEnabled()) {
    rows.push(card.querySelector('footer'))
    for (let row=card.nextElementSibling; row && rows.length<8; row=row.nextElementSibling) rows.push(row)
  }
  const positions = rows.map(row=>row.getBoundingClientRect().top)
  expanded.value = !expanded.value
  await nextTick()
  const offsets = rows.map((row,i)=>positions[i]-row.getBoundingClientRect().top)
  rows.forEach((row,i)=>play(row,[
    {transform:'translateY('+offsets[i]+'px)'},{transform:'none'}
  ],280))
}
function promptAction() {
  pending.value = action.value
  dialog.value.showModal()
}
async function submit() {
  if (busy.value) return
  dialog.value.close()
  error.value = ''
  busy.value = true
  try {
    await portalRequest('/api/customer/orders/' + encodeURIComponent(props.order.id) + '/shipping/' + pending.value[0],
      { method: 'POST' })
  } catch (e) {
    error.value = e.status === 409 ? '订单状态已变化，请核对最新进度。' : '操作结果待确认，请刷新核对。'
  } finally {
    busy.value = false
    emit('refresh')
  }
}
</script>

<template>
  <section class="journey" aria-label="模拟配送进度">
    <strong v-if="order.returned">¥{{ order.price }} 已退回模拟余额</strong>
    <template v-else>
      <div class="line-info">
        <button class="track" :aria-expanded="expanded" @click="toggleJourney">
          <Van /><span>{{ order.refundPending ? '退款审核中 · 配送已暂停' : order.shipment.last_event_summary }}</span>
          <ArrowDown :class="{ turned: expanded }" />
        </button>
        <button v-if="action" :disabled="busy" :class="status === 'ARRIVED' ? 'confirm' : 'secondary'" @click="promptAction">{{ action[1] }}</button>
      </div>
      <progress v-if="percent != null" :value="percent" max="100" aria-label="模拟行程"></progress>
      <Transition name="journey-detail">
        <LogisticsCard v-if="expanded" :snapshot="order.shipment" />
      </Transition>
    </template>
    <p v-if="error" role="alert">{{ error }}</p>
    <dialog ref="dialog" :aria-label="pending?.[1]">
      <h3>{{ pending?.[1] }}</h3>
      <p>{{ order.name }} × {{ order.quantity }}</p>
      <p>{{ pending?.[2] }}</p>
      <div class="actions">
        <button autofocus class="secondary" @click="dialog.close()">取消</button>
        <button class="confirm" :disabled="busy || pending !== action" @click="submit">{{ pending?.[1] }}</button>
      </div>
    </dialog>
  </section>
</template>

<style scoped>
.journey { position:relative; margin: 6px clamp(12px, 3vw, 20px) 12px; font-size: .875rem; }
.line-info, .track, .actions { display: flex; align-items: center; gap: 10px; }
.line-info { justify-content: space-between; }
.track { min-height: 44px; text-align: left; color: var(--muted); flex: 1; }
.track svg { width: 17px; flex: none; }
.track svg:last-child { width: 12px; }
.turned { transform: rotate(180deg); }
progress { display: block; width: 100%; height: 5px; accent-color: var(--night-green,#54846f); margin: 5px 0; }
.journey :deep(.shipment) { width: min(100%, 410px); margin: 12px auto; }
.confirm, .secondary { flex: none; min-height: 44px; border-radius: 11px; padding: 0 13px; }
.confirm { background: var(--accent); color: var(--night-action, white); font-weight: 600; }
dialog { width: min(390px, 92vw); padding: 22px; margin: auto; border: 1px solid var(--line); border-radius: 18px; background: var(--paper); color: var(--ink); }
dialog::backdrop { background: #13151570; }
dialog p { margin: 12px 0; line-height: 1.6; }
.actions { margin-top: 20px; justify-content: flex-end; }
@media(prefers-reduced-motion:no-preference) {
  .journey-detail-enter-active,.journey-detail-leave-active {
    transform-origin:top;transition:transform 280ms var(--yy-ease),opacity 180ms var(--yy-ease);
  }
  .journey-detail-leave-active {position:absolute;left:0;right:0;pointer-events:none}
  .journey-detail-enter-from,.journey-detail-leave-to {transform:scaleY(.72);opacity:0}
}
</style>
