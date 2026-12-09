<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { Box, Position, Van, Wallet } from '@element-plus/icons-vue'
import { useHandoff } from '../useHandoff.js'
import { stopLabel } from './demo-routes.js'
import CustomerRefundForms from '../CustomerRefundForms.vue'
import { approvalPreviewStatus, canConfirmApproval, previewStatusTitle } from '../conversationTransport.js'
import OrderReply from './OrderReply.vue'
import ShopFaqs from '../ShopFaqs.vue'
import LogisticsCard from './LogisticsCard.vue'
import { portalFetch, portalRequest } from '../portalTransport.js'
import { useConversations } from '../useConversations.js'
import ShopChatLayout from './ShopChatLayout.vue'

const props = defineProps({ order: Object, shopMode:Boolean, shop: Object, shopOrders: Array, thread: String })
const emit = defineEmits(['choose','refresh'])
const draft = ref(''), error = ref('')
const flow = useConversations({ storage: null, onError: msg => { error.value = msg }, fetchImpl(path, options = {}) {
  const headers = new Headers(options.headers)
  headers.set('X-After-Sales-Order', props.order.id)
  return portalFetch(path, { ...options, headers })
} })
const { messages, threadId, sessions, sessionCursor, hasMoreHistory, canChat, approval, question, busy, notice, syncError } = flow
const handoff = useHandoff(props.shopMode ? {role:'CUSTOMER'} : null, threadId, msg => {error.value = msg},
  () => flow.refreshCurrent({quiet:true}), props.order.id)
const { active: room, live: human, connected, events: humanEvents, pending } = handoff
const refundReason = ref(''), refundNotes = ref('')
const now = ref(Date.now())
let approvalClock
watch(() => approval.value?.approval_id, () => {
  refundReason.value = approval.value?.refund_draft.reason || ''
  refundNotes.value = approval.value?.refund_draft.notes || ''
  clearInterval(approvalClock)
  if (approval.value) {
    now.value = Date.now()
    approvalClock = setInterval(() => { now.value = Date.now() },1000)
  }
})
const requesting = ref(false)
async function reception() {
  requesting.value = true
  try {
    if (human.value) await handoff.action(room.value.id,'cancel')
    else await handoff.request()
  } catch (e) {error.value = e.message}
  finally {requesting.value = false}
}
const faqDialog = ref(null), faqOpen = ref(false)
const shipment = ref(null)
const readingShipment = ref(false)
const shipmentAfter = ref('')
const address = ref(null)
const addressPath = '/api/customer/orders/' + encodeURIComponent(props.order.id) + '/address'
let addressSequence = 0, addressAvailable = true
async function refreshAddress() {
  if (!addressAvailable || !props.shopMode || !props.order.shopRegistered) return
  const sequence = ++addressSequence
  try {
    const data = await portalRequest(addressPath)
    if (sequence === addressSequence) address.value = data
  } catch (e) {
    // 旧版预览服务仍提供聊天和物流，但没有改址接口。
    if (e.status === 404) { addressAvailable = false; return }
    throw e
  }
}
async function applyAddress(stop) {
  try {
    await portalRequest(addressPath,{method:'POST',body:{stop}})
    await refreshAddress()
  } catch (e) {
    error.value = e.status === 409 ? '订单或改址申请已变化，请核对最新状态。' : e.message
    await refreshAddress().catch(() => {})
  }
}
const lines = computed(() => {
  const rows = messages.value.map(m => ({ id: m.id, who: m.role === 'operator' ? 'staff' : m.role, text: m.text, citations: m.citations }))
  if (shipment.value) {
    const index = rows.findIndex(row => row.id === shipmentAfter.value)
    rows.splice(index + 1, 0, {who: 'assistant', shipment: shipment.value})
  }
  const saved = new Set(rows.map(row => row.id))
  for (const event of humanEvents.value) {
    if (!saved.has('handoff:' + event.event_id)) rows.push({
      who: {CUSTOMER:'user', AGENT:'staff', SYSTEM:'system'}[event.sender_role], text:event.content
    })
  }
  for (const entry of [...(address.value?.requests ?? [])].reverse()) {
    const place = stopLabel(props.order.id, entry.requested_stop)
    const text = entry.status === 'PENDING' ? '已申请改送至' + place + '，等待本店审核。'
      : entry.status === 'APPROVED' ? '改址已通过，收货点已更新为' + place + '。'
      : '改址未通过 · ' + entry.reason
    rows.push({id:'address-' + entry.id, who:'system',text})
  }
  return rows
})
let addressTimer, refreshTimer
function shipmentKey() {
  return 'shipment-view/' + props.order.id + '/' + threadId.value
}
async function showShipment(restore = false) {
  if (readingShipment.value) return
  readingShipment.value = true
  error.value = ''
  try {
    const orders = await portalRequest('/api/customer/orders')
    const row = orders.find(item => item.order_id === props.order.id)
    if (!row) throw new Error('未找到本人订单。')
    // 旧版演示服务只返回订单状态，仅对已知演示夹具补充显示状态。
    if (!('logistics_status' in row)) {
      if (row.order_status === 'DELIVERED') row.logistics_status = 'DELIVERED'
      else if (row.order_id === 'MC12010462' && row.order_status === 'WAITING_FOR_DELIVERY') row.logistics_status = 'IN_TRANSIT'
    }
    if (!restore) {
      shipmentAfter.value = messages.value.at(-1)?.id || ''
      if (threadId.value) sessionStorage.setItem(shipmentKey(), shipmentAfter.value)
    }
    shipment.value = row
  } catch (e) {
    error.value = e.message
  } finally {
    readingShipment.value = false
  }
}
async function open() {
  error.value = ''
  if (props.thread) await flow.selectSession(props.thread)
  else await flow.createSession()
  await flow.refreshSessions()
  if (threadId.value && sessionStorage.getItem(shipmentKey()) !== null) {
    shipmentAfter.value = sessionStorage.getItem(shipmentKey())
    await showShipment(true)
  }
  emit('refresh')
}
async function send(text) {
  error.value = ''
  if (human.value) {
    if (handoff.send(text)) draft.value = ''
    return
  }
  if (!question.value && /^(查物流|查询物流|查询物流状态)[？?。]?$/.test(text.trim())) {
    await showShipment()
    if (!error.value) draft.value = ''
    return
  }
  if (await flow.sendMessage(text) && draft.value === text) draft.value = ''
  emit('refresh')
}
onMounted(() => {
  open()
  const pollAddress = () => refreshAddress().catch(e => {error.value = e.message})
  pollAddress()
  addressTimer = setInterval(() => { if (!document.hidden) pollAddress() },5000)
  refreshTimer = setInterval(() => {
    if (shipment.value && !document.hidden) showShipment(true)
  }, 60000)
})
onBeforeUnmount(() => {
  clearInterval(approvalClock)
  clearInterval(addressTimer)
  clearInterval(refreshTimer)
  flow.dispose()
})
</script>
<template>
  <ShopChatLayout :order="order" :shop="shop" :shop-orders="shopOrders" :messages="lines" :status="human ? (room.status === 'WAITING' ? '等待本店坐席接入' : '本店坐席接待中') : '智能客服 · 订单查询'" greeting="你好，可以问我商品使用、保养或本单物流的问题。" @choose="emit('choose', $event)">
    <template #reply="{line}"><OrderReply :text="line.text" :order="order" /></template>
    <template #shipment="{ snapshot }"><LogisticsCard :snapshot="snapshot" :address="address" @apply="applyAddress" /></template>
    <template #history><div v-if="sessions.length > 1 || sessionCursor" class="history-choice"><label>本单历史 <select :value="threadId" @change="emit('choose', order, $event.target.value)"><option v-for="s in sessions" :key="s.thread_id" :value="s.thread_id">{{ s.title }} · {{ s.created_at?.slice(0,10) }}</option></select></label><button v-if="sessionCursor" @click="flow.refreshSessions({append:true})">更多会话</button></div></template>
    <template #earlier><button v-if="hasMoreHistory" class="secondary" @click="flow.refreshCurrent({append:true})">继续载入记录</button></template>
    <template #after-messages><CustomerRefundForms v-if="threadId" :key="threadId" :thread="threadId" :order="order.id"
      :pending="!!approval" :busy="busy" :latest-event="humanEvents.at(-1)?.seq"
      @prepared="flow.refreshCurrent()" @review-changed="flow.refreshCurrent({quiet:true})" /></template>
    <template #composer><div class="composer">
      <p v-if="error || notice || syncError" role="alert">{{ error || notice || syncError }} <button class="secondary" @click="open">重新读取</button></p>
      <form v-if="approval" class="refund-preview approval-editor" @submit.prevent="flow.resume('confirm',refundReason,refundNotes)">
        <header><Wallet aria-hidden="true"/><strong>{{ previewStatusTitle(approvalPreviewStatus(approval,now)) }}</strong></header>
        <div class="approval-order"><span>订单 {{ approval.refund_draft.order_id }}</span><b>¥{{ Number(approval.refund_draft.amount).toFixed(2) }}</b></div>
        <template v-if="canConfirmApproval(approval,now)">
          <label>退款原因<input v-model.trim="refundReason" maxlength="60" required></label>
          <label>补充说明<input v-model="refundNotes" maxlength="200"></label>
          <small>确认后提交客服审核，金额按订单实付计算。</small>
        </template>
        <div><button type="button" class="secondary" :disabled="busy" @click="flow.resume('cancel')">取消申请</button>
        <button v-if="canConfirmApproval(approval,now)" class="primary-button" :disabled="busy || !!syncError || !refundReason">确认并提交模拟申请</button></div>
      </form>
      <p v-if="question" role="status">请补充信息 · {{ question.prompt }}</p>
      <dialog ref="faqDialog" class="shop-faq-dialog" aria-label="本店常见问题" @close="faqOpen=false">
        <header><strong>本店常见问题</strong><button class="secondary" @click="faqDialog.close()">关闭</button></header>
        <ShopFaqs v-if="faqOpen" :order="order.id" /></dialog>
      <div class="quick-actions"><button v-if="shopMode && order.shopRegistered" @click="faqOpen=true; faqDialog.showModal()">本店常见问题</button><button v-if="shopMode && shopOrders[0]?.shopRegistered && room?.status !== 'ACTIVE'" :disabled="requesting || busy || !!approval || !!question || !threadId" @click="reception">{{ human ? '取消等待' : '转人工' }}</button><button v-if="!human" :disabled="!canChat || !!question" @click="send('查询订单状态')"><Box />查订单</button><button :disabled="readingShipment" @click="showShipment()"><Van />{{ readingShipment ? '正在查询…' : '查物流' }}</button></div>
      <form class="write" @submit.prevent="send(draft)"><input v-model="draft" aria-label="咨询内容" maxlength="2000" :placeholder="question ? '补充所需信息' : '输入想咨询的问题'"><button class="send" :disabled="(human ? !connected || !!pending : !canChat) || !draft.trim()" aria-label="发送消息"><Position /></button></form>
      <small v-if="busy" role="status">正在同步会话…</small>
    </div></template>
  </ShopChatLayout>
</template>

<style scoped>

.approval-editor{display:grid;gap:9px;max-height:44dvh;overflow:auto;padding:12px;background:#fbf8f5;border-color:#eadbd3}
.approval-editor header,.approval-order{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.approval-editor header svg{width:18px;height:18px;color:#a2362d}
.approval-order{justify-content:space-between;font-size:.84rem}.approval-order b{font-size:1.25rem;font-variant-numeric:tabular-nums}
.approval-editor label{display:grid;grid-template-columns:5em minmax(0,1fr);align-items:center;font-size:.84rem}
.approval-editor input{min-width:0;padding:8px;border:1px solid #b8c1b8;border-radius:8px;background:white;font:inherit}
.approval-editor button{margin:0 6px 4px 0;padding:7px 10px;min-height:38px}.approval-editor small{color:#59645d}

.shop-faq-dialog{width:min(520px,94vw);max-height:80dvh;overflow:auto;border:0;border-radius:16px;padding:16px}.shop-faq-dialog::backdrop{background:#16211955}.shop-faq-dialog header{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
</style>
