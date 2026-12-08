<script setup>
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { Box, Position, Van } from '@element-plus/icons-vue'
import { useHandoff } from '../useHandoff.js'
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
const docDialog = ref(null), docQuery = ref(''), docResult = ref(null), docError = ref(''), searching = ref(false)
async function searchDocuments() {
  if (searching.value || !docQuery.value.trim()) return
  searching.value = true; docError.value = ''; docResult.value = null
  try {
    docResult.value = await portalRequest('/api/customer/orders/'+encodeURIComponent(props.order.id)+'/documents/search',
      {method:'POST', body:{message:docQuery.value.trim()}})
  } catch (e) { docError.value = e.message }
  finally { searching.value = false }
}
const shipment = ref(null)
const readingShipment = ref(false)
const shipmentAfter = ref('')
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
  return rows
})
let refreshTimer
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
  if (/^(查物流|查询物流|查询物流状态)[？?。]?$/.test(text.trim())) {
    await showShipment()
    if (!error.value) draft.value = ''
    return
  }
  if (await flow.sendMessage(text)) draft.value = ''
  emit('refresh')
}
onMounted(() => {
  open()
  refreshTimer = setInterval(() => {
    if (shipment.value && !document.hidden) showShipment(true)
  }, 60000)
})
onBeforeUnmount(() => {
  clearInterval(refreshTimer)
  flow.dispose()
})
</script>
<template>
  <ShopChatLayout :order="order" :shop="shop" :shop-orders="shopOrders" :messages="lines" :status="human ? (room.status === 'WAITING' ? '等待本店坐席接入' : '本店坐席接待中') : '智能客服 · 订单查询'" greeting="你好，可以查询这笔订单或它的物流。" @choose="emit('choose', $event)">
    <template #reply="{line}"><OrderReply :text="line.text" :order="order" /></template>
    <template #shipment="{ snapshot }"><LogisticsCard :snapshot="snapshot" /></template>
    <template #history><div v-if="sessions.length > 1 || sessionCursor" class="history-choice"><label>本单历史 <select :value="threadId" @change="emit('choose', order, $event.target.value)"><option v-for="s in sessions" :key="s.thread_id" :value="s.thread_id">{{ s.title }} · {{ s.created_at?.slice(0,10) }}</option></select></label><button v-if="sessionCursor" @click="flow.refreshSessions({append:true})">更多会话</button></div></template>
    <template #earlier><button v-if="hasMoreHistory" class="secondary" @click="flow.refreshCurrent({append:true})">继续载入记录</button></template>
    <template #composer><div class="composer">
      <p v-if="error || notice || syncError" role="alert">{{ error || notice || syncError }} <button class="secondary" @click="open">重新读取</button></p>
      <p v-if="approval" class="refund-preview">本单有待确认的模拟退款 · {{ approval.refund_draft.order_id }} · ¥{{ approval.refund_draft.amount }}。当前入口仅供查看。</p>
      <p v-if="question">历史会话有待回答的问题，当前入口仅供查看。</p>
      <dialog ref="faqDialog" class="shop-faq-dialog" aria-label="本店常见问题" @close="faqOpen=false">
        <header><strong>本店常见问题</strong><button class="secondary" @click="faqDialog.close()">关闭</button></header>
        <ShopFaqs v-if="faqOpen" :order="order.id" /></dialog>
      <dialog ref="docDialog" class="shop-faq-dialog" aria-label="查询本店文档"><header><strong>查询本店文档</strong><button class="secondary" @click="docDialog.close()">关闭</button></header>
        <form class="write" @submit.prevent="searchDocuments"><input v-model="docQuery" aria-label="文档问题" placeholder="输入商品或政策问题" maxlength="2000"><button class="secondary" :disabled="searching || !docQuery.trim()">{{ searching ? '检索中…' : '查询' }}</button></form>
        <p v-if="docError" role="alert">{{ docError }}</p><p v-if="docResult && !docResult.sources.length">{{ docResult.question || '本店已发布文档中未找到相关来源。' }}</p>
        <article v-for="source in docResult?.sources" :key="source.chunk_id"><h3>{{ source.title }}</h3><p>{{ source.quote }}</p><small>{{ source.source }}</small></article></dialog>
      <div class="quick-actions"><button v-if="shopMode && order.shopRegistered" @click="docDialog.showModal()">查本店文档</button><button v-if="shopMode && order.shopRegistered" @click="faqOpen=true; faqDialog.showModal()">本店常见问题</button><button v-if="shopMode && shopOrders[0]?.shopRegistered && room?.status !== 'ACTIVE'" :disabled="requesting || busy || !!approval || !!question || !threadId" @click="reception">{{ human ? '取消等待' : '转人工' }}</button><button v-if="!human" :disabled="!canChat || !!question" @click="send('查询订单状态')"><Box />查订单</button><button :disabled="readingShipment" @click="showShipment()"><Van />{{ readingShipment ? '正在查询…' : '查物流' }}</button></div>
      <form class="write" @submit.prevent="send(draft)"><input v-model="draft" aria-label="咨询内容" maxlength="2000" placeholder="查询本单订单或物流"><button class="send" :disabled="(human ? !connected || !!pending : !canChat || !!question) || !draft.trim()" aria-label="发送消息"><Position /></button></form>
      <small v-if="busy" role="status">正在同步会话…</small>
    </div></template>
  </ShopChatLayout>
</template>

<style scoped>
.shop-faq-dialog{width:min(520px,94vw);max-height:80dvh;overflow:auto;border:0;border-radius:16px;padding:16px}.shop-faq-dialog::backdrop{background:#16211955}.shop-faq-dialog header{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
</style>
