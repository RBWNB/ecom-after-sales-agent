<script setup>
import { suggestedDraft } from './serviceGuide.js'
import { play } from '../motion.js'
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { Box, Close, Picture, Position, Van, Wallet } from '@element-plus/icons-vue'
import { useHandoff } from '../useHandoff.js'
import { stopLabel } from './demo-routes.js'
import CustomerRefundForms from '../CustomerRefundForms.vue'
import { approvalPreviewStatus, canConfirmApproval, previewStatusTitle } from '../conversationTransport.js'
import ShopWelcome from './ShopWelcome.vue'
import OrderReply from './OrderReply.vue'
import ShopFaqs from '../ShopFaqs.vue'
import LogisticsCard from './LogisticsCard.vue'
import { portalFetch, portalRequest } from '../portalTransport.js'
import { useConversations } from '../useConversations.js'
import ShopChatLayout from './ShopChatLayout.vue'
import { attachmentTime, uploadChatAttachment, useChatAttachments } from '../chatAttachmentTransport.js'

const props = defineProps({ order: Object, shopMode:Boolean, shop: Object, shopOrders: Array, thread: String })
const emit = defineEmits(['choose','refresh'])
const draft = defineModel('draft', { type:String, required:true })
const composerInput = ref(null)
const error = ref('')
async function suggest(text) {
  if (human.value || !canChat.value || question.value) return
  closeWelcome()
  const value = suggestedDraft(props.order, draft.value, text)
  if (value.length > 2000) {
    error.value = '添加建议后将超出 2000 字，请先精简草稿。'
    return
  }
  draft.value = value
  await nextTick()
  composerInput.value?.focus({ preventScroll:true })
  play(composerInput.value, [{ opacity:.5, translate:'0 4px' }, { opacity:1, translate:'0 0' }], 220)
}
const flow = useConversations({ storage: null, onLiveEvent(event) {
  // 历史回放不再次调用记录卡片的接口。仅使用本会话成功的物流回执。
  if (event.type === 'tool_result' && event.tool === 'query_logistics' && event.ok === true) {
    void showShipment()
  }
}, onError: msg => { error.value = msg }, fetchImpl(path, options = {}) {
  const headers = new Headers(options.headers)
  headers.set('X-After-Sales-Order', props.order.id)
  return portalFetch(path, { ...options, headers })
} })
const { messages, progress, preview, threadId, sessions, sessionCursor, hasMoreHistory, canChat, approval, question, busy, notice, syncError } = flow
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
const canTransfer = computed(() => props.shopMode && props.order.shopRegistered && room.value?.status !== 'ACTIVE')
const transferDisabled = computed(() => requesting.value || busy.value || !!approval.value || !!question.value || !threadId.value)
async function reception() {
  closeWelcome()
  requesting.value = true
  try {
    if (human.value) await handoff.action(room.value.id,'cancel')
    else await handoff.request()
  } catch (e) {error.value = e.message}
  finally {requesting.value = false}
}
const faqDialog = ref(null), faqOpen = ref(false)
const orderSnapshot = ref(null)
const readingOrder = ref(false)
const legacyShipment = ref(null)
const readingShipment = ref(false)
const address = ref(null)
const addressWarning = ref('')
let addressFailures = 0
let disposed = false
const orderPath = '/api/customer/orders/' + encodeURIComponent(props.order.id)
const attachmentPath = computed(() => props.shopMode && props.order.shopRegistered && threadId.value
  ? orderPath + '/chat/' + encodeURIComponent(threadId.value) + '/attachments' : '')
const {items:photos,available:photosEnabled,refresh:refreshPhotos} = useChatAttachments(attachmentPath)
const photoInput = ref(null), photoDraft = ref(null), sendingPhoto = ref(false), photoError = ref('')
function discardPhoto() {
  if (photoDraft.value) URL.revokeObjectURL(photoDraft.value.url)
  photoDraft.value = null
  photoError.value = ''
}
function choosePhoto(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  discardPhoto()
  if (file.size > 5 * 1024 * 1024) {
    photoError.value = '图片超过 5 MB，请选择较小的图片。'
    return
  }
  photoDraft.value = {file,url:URL.createObjectURL(file),request:crypto.randomUUID()}
}
async function sendPhoto() {
  if (!photoDraft.value || sendingPhoto.value || busy.value) return
  sendingPhoto.value = true
  photoError.value = ''
  try {
    await uploadChatAttachment(attachmentPath.value,photoDraft.value.file,photoDraft.value.request)
    discardPhoto()
    await refreshPhotos()
    await flow.refreshCurrent({quiet:true})
    emit('refresh')
  } catch (failure) {
    photoError.value = failure.message
  } finally { sendingPhoto.value = false }
}
const orderThread = () => '?thread_id=' + encodeURIComponent(threadId.value)
let addressSequence = 0

async function refreshAddress() {
  if (!props.shopMode || !props.order.shopRegistered || !threadId.value) return
  const sequence = ++addressSequence
  try {
    const data = await portalRequest(orderPath + '/address' + orderThread())
    if (sequence !== addressSequence) return
    address.value = data
    addressFailures = 0
    addressWarning.value = ''
  } catch (e) {
    if (sequence !== addressSequence || disposed) return
    if (++addressFailures >= 2) addressWarning.value = '物流信息暂时无法同步，正在重试'
    if (e.status === 401 || e.status === 403) error.value = e.message
  }
}
async function applyAddress(stop) {
  try {
    await portalRequest(orderPath + '/address',{method:'POST',body:{stop,threadId:threadId.value}})
    await refreshAddress()
  } catch (e) {
    error.value = e.status === 409 ? '订单或改址申请已变化，请核对最新状态。' : e.message
    await refreshAddress()
  }
}
const lines = computed(() => {
  const receipts = new Map(flow.events.value.filter(e => e.type === 'assistant_message' && e.turn_id && e.order_receipt?.order_id === props.order.id)
    .map(e => [e.turn_id, e.order_receipt]))
  const rows = messages.value.map(m => ({ id:m.id, who:m.role === 'operator' ? 'staff' : m.role,
    snapshot:m.role === "assistant" ? receipts.get(m.turn_id) : undefined,
    text:m.text, citations:m.citations, timestamp:m.timestamp }))
  const saved = new Set(rows.map(row => row.id))
  for (const event of humanEvents.value) {
    const id = 'handoff:' + event.event_id
    if (!saved.has(id)) rows.push({
      id, who:{CUSTOMER:'user', AGENT:'staff', SYSTEM:'system'}[event.sender_role],
      text:event.content, timestamp:event.created_at,
    })
  }

  const delivery = address.value
  const events = photos.value.map(photo => ({
    id:photo.attachment_id,who:'user',timestamp:photo.published_at,
    photoUrl:attachmentPath.value + '/' + encodeURIComponent(photo.attachment_id),
  }))
  if (orderSnapshot.value) events.push(orderSnapshot.value)
  if (delivery?.shipment) events.push({id:'shipment',who:'assistant',shipment:delivery.shipment,timestamp:delivery.shipment_at})
  // 旧会话可能已有物流工具回执而没有地图展示记录。使用本人订单列表的当前快照，回放不写库。
  if (!delivery?.shipment && !legacyShipment.value && props.order.shipment && !readingShipment.value) {
    const lookup = flow.events.value.findLast(e => e.type === 'tool_result' && e.ok && e.tool === 'query_logistics')
    if (lookup) events.push({id:'shipment',who:'assistant',shipment:props.order.shipment,timestamp:lookup.timestamp})
  }
  for (const entry of delivery?.requests ?? []) {
    const place = stopLabel(props.order.id,entry.requested_stop)
    events.push({id:'address-applied-' + entry.id,who:'system',timestamp:entry.created_at,
      text:'已申请改送至' + place + '，等待本店审核。'})
    if (entry.reviewed_at) events.push({id:'address-reviewed-' + entry.id,who:'system',timestamp:entry.reviewed_at,
      text:entry.status === 'APPROVED' ? '改址已通过，收货点已更新为' + place + '。' : '改址未通过 · ' + entry.reason})
  }
  // 保持已有消息的服务端顺序，只按时间插入物流事件和通知。
  for (const event of events.sort((a,b) => attachmentTime(b.timestamp)-attachmentTime(a.timestamp))) {
    const index = rows.findIndex(row => attachmentTime(row.timestamp) > attachmentTime(event.timestamp))
    rows.splice(index === -1 ? rows.length : index,0,event)
  }
  if (legacyShipment.value) rows.push({id:'legacy-shipment',who:'assistant',shipment:legacyShipment.value})
  return rows
})
let addressTimer
async function showOrder() {
  if (readingOrder.value || !threadId.value) return
  error.value = ''
  readingOrder.value = true
  const thread = threadId.value
  try {
    const orders = await portalRequest('/api/customer/orders')
    if (thread !== threadId.value) return
    const snapshot = orders.find(item => item.order_id === props.order.id)
    if (!snapshot) throw new Error('未找到这笔订单，请刷新订单列表。')
    orderSnapshot.value = { id: 'order-detail', who: 'assistant', snapshot, timestamp: new Date().toISOString() }
  } catch (e) {
    error.value = e.message
  } finally {
    readingOrder.value = false
  }
}

async function showShipment() {
  if (readingShipment.value || !threadId.value) return
  readingShipment.value = true
  error.value = ''
  try {
    if (props.shopMode && props.order.shopRegistered) {
      ++addressSequence
      address.value = await portalRequest(orderPath + '/shipment-card' + orderThread(),{method:'POST'})
      ++addressSequence
      addressWarning.value = ''
      addressFailures = 0
    } else {
      // 未绑定店铺的历史订单沿用只读物流展示。
      const orders = await portalRequest('/api/customer/orders')
      legacyShipment.value = orders.find(item => item.order_id === props.order.id) || null
    }
  } catch (e) {
    error.value = '物流地图加载失败，请点击「查物流」重试。'
  } finally {
    readingShipment.value = false
  }
}
// 每次进入咨询只展示一次。面板收起后将同一份指南移回记录顶部，保留已展开的 FAQ。
const welcomeDialog = ref(null)
const welcomeTarget = ref(null)
const welcomeOpen = ref(false)
const returning = ref(false)
let welcomed = false
function closeWelcome() {
  welcomeDialog.value?.close()
}
watch([human, approval, question], ([staff, pendingApproval, clarification]) => {
  if (staff || pendingApproval || clarification) closeWelcome()
})
async function open() {
  error.value = ''
  if (threadId.value) await flow.refreshCurrent({replace:true})
  else if (props.thread) await flow.selectSession(props.thread)
  else await flow.createSession()
  if (!welcomed && !disposed && threadId.value && !syncError.value) {
    welcomed = true
    returning.value = lines.value.length > 0
    if (!human.value && !approval.value && !question.value && !flow.readOnly.value) {
      welcomeOpen.value = true
      await nextTick()
      if (!disposed && welcomeOpen.value) welcomeDialog.value.showModal()
    }
  }
  await flow.refreshSessions()
  await refreshAddress()
  emit('refresh')
}
async function send(text) {
  if (sendingPhoto.value) return
  error.value = ''
  if (human.value) {
    if (handoff.send(text)) draft.value = ''
    return
  }
  if (!canChat.value || !text.trim()) return
  const thread = threadId.value
  draft.value = ''
  const sent = await flow.sendMessage(text)
  if (!sent && !disposed && thread === threadId.value && !draft.value) {
    draft.value = text
    error.value = '发送结果待核对，已保留草稿。请先查看会话记录，避免重复发送。'
  }
  emit('refresh')
}
onMounted(() => {
  open()
  addressTimer = setInterval(() => {
    if (!document.hidden && !readingShipment.value && !busy.value) void refreshAddress()
  }, 5000)
})
onBeforeUnmount(() => {
  disposed = true
  discardPhoto()
  clearInterval(approvalClock)
  clearInterval(addressTimer)
  ++addressSequence
  flow.dispose()
})
</script>
<template>
  <ShopChatLayout :returning="returning && !human" :progress="progress" :preview="preview" :order="order" :shop="shop" :shop-orders="shopOrders" :messages="lines" :status="human ? (room.status === 'WAITING' ? '等待本店坐席接入' : '本店坐席接待中') : '小应 · 智能客服'" @choose="emit('choose', $event)">
    <template #welcome="{ scrollToLatest }">
      <dialog ref="welcomeDialog" class="welcome-dialog" aria-labelledby="welcome-title"
        @click.self="closeWelcome" @close="welcomeOpen = false; if (lines.length) scrollToLatest()">
        <header>
          <strong id="welcome-title">小应 · {{ shop.name }}</strong>
          <button type="button" aria-label="关闭欢迎面板" autofocus @click="closeWelcome"><Close /></button>
        </header>
        <div ref="welcomeTarget" class="welcome-content"></div>
      </dialog>
      <Teleport v-if="welcomeTarget" :to="welcomeTarget" :disabled="!welcomeOpen">
        <ShopWelcome :entering="welcomeOpen" :order="order" :available="canChat && !question && !human"
          :connected="!!threadId && !syncError && !flow.readOnly.value" :human="human" :transfer="canTransfer" :transfer-disabled="transferDisabled"
          @suggest="suggest" @transfer="reception" />
      </Teleport>
    </template>
    <template #reply="{line}"><OrderReply :text="line.text" :snapshot="line.snapshot" :order="order" /></template>
    <template #shipment="{ snapshot }"><LogisticsCard :snapshot="snapshot" :address="address" @apply="applyAddress" /></template>
    <template #history><div v-if="sessions.length > 1 || sessionCursor" class="history-choice"><label>本单历史 <select :value="threadId" @change="emit('choose', order, $event.target.value)"><option v-for="s in sessions" :key="s.thread_id" :value="s.thread_id">{{ s.title }} · {{ s.created_at?.slice(0,10) }}</option></select></label><button v-if="sessionCursor" @click="flow.refreshSessions({append:true})">更多会话</button></div></template>
    <template #earlier><button v-if="hasMoreHistory" class="secondary" @click="flow.refreshCurrent({append:true})">继续载入记录</button></template>
    <template #after-messages><CustomerRefundForms v-if="threadId" :key="threadId" :thread="threadId" :order="order.id"
      :pending="!!approval" :busy="busy" :latest-event="humanEvents.at(-1)?.seq"
      @prepared="flow.refreshCurrent()" @review-changed="flow.refreshCurrent({quiet:true})" /></template>
    <template #composer><div class="composer">
      <small v-if="addressWarning" role="status">{{ addressWarning }}</small>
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
      <div class="quick-actions"><button v-if="shopMode && order.shopRegistered" @click="faqOpen=true; faqDialog.showModal()">本店常见问题</button><button v-if="canTransfer && (human || lines.length)" :disabled="transferDisabled" @click="reception">{{ human ? '取消等待' : '转人工' }}</button><button v-if="!human" :disabled="readingOrder || !threadId" @click="showOrder"><Box />{{ readingOrder ? '正在查询…' : '查订单' }}</button><button :disabled="readingShipment || !threadId" @click="showShipment()"><Van />{{ readingShipment ? '正在查询…' : '查物流' }}</button></div>
      <div v-if="photoDraft" class="photo-draft">
        <img :src="photoDraft.url" alt="待发送照片预览">
        <div><strong>发送给客服</strong><small>转人工后，本店接待坐席可查看。</small></div>
        <button type="button" class="secondary" :disabled="sendingPhoto" @click="discardPhoto">取消</button>
        <button type="button" class="primary-button" :disabled="sendingPhoto || busy" @click="sendPhoto">
          {{ sendingPhoto ? '正在发送…' : photoError ? '重试发送' : '发送照片' }}
        </button>
      </div>
      <p v-if="photoError" class="photo-error" role="alert">{{ photoError }}</p>
      <form class="write" @submit.prevent="send(draft)">
        <input v-if="photosEnabled" ref="photoInput" type="file" accept="image/jpeg,image/png,image/webp" hidden @change="choosePhoto">
        <button v-if="photosEnabled" class="pick-photo" type="button" aria-label="选择照片"
          :disabled="sendingPhoto || busy" @click="photoInput.click()"><Picture /></button>
        <input ref="composerInput" v-model="draft" aria-label="咨询内容" maxlength="2000" :placeholder="question ? '补充所需信息' : human ? '给店铺坐席留言' : '问问小应…'"><button class="send" :disabled="(human ? !connected || !!pending : !canChat) || sendingPhoto || !draft.trim()" aria-label="发送消息"><Position /></button></form>
      <small v-if="busy && !progress && !preview" role="status">正在同步会话…</small>
    </div></template>
  </ShopChatLayout>
</template>

<style scoped>
.welcome-dialog {
  width:min(710px, 94vw);
  max-width:none;
  max-height:90dvh;
  padding:0;
  border:0;
  border-radius:22px;
  color:var(--ink);
  background:var(--paper);
  box-shadow:0 24px 80px #13171138;
  overscroll-behavior:contain;
}
.welcome-dialog::backdrop { background:rgb(21 25 23 / 38%); }
.welcome-dialog header {
  position:sticky;
  top:0;
  z-index:1;
  background:var(--paper);
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:8px;
  padding:6px 12px 6px 22px;
  overflow-wrap:anywhere;
}
.welcome-dialog header button {
  display:grid;
  place-items:center;
  width:44px;
  height:44px;
  flex:none;
  border-radius:50%;
  color:var(--muted);
}
.welcome-dialog header button:hover { background:var(--canvas); }
.welcome-content { padding:0 clamp(12px,3vw,22px) 20px; }
@media(prefers-reduced-motion:no-preference) {
  #app dialog.welcome-dialog[open] { animation:welcome-pop .4s cubic-bezier(.2,.82,.24,1); }
  @keyframes welcome-pop {
    from { opacity:0; translate:0 26px; scale:.94; }
    70% { opacity:1; translate:0 -2px; scale:1.008; }
    to { translate:0 0; scale:1; }
  }
}

.quick-actions button { border-radius:22px; color:var(--muted); background:var(--canvas); }
.write input { color:var(--ink); background:transparent; }
.write { border-radius:16px; }
.write:focus-within { box-shadow:0 0 0 3px var(--rose); }
@media(max-width:480px) { .quick-actions button { font-size:12px; padding-inline:7px; } }

.photo-draft{display:flex;align-items:center;flex-wrap:wrap;gap:8px;padding:9px;background:var(--night-raised, #f7f8f5);border:1px solid var(--night-edge, #dde3da);border-radius:12px;margin-bottom:7px}
.photo-draft img{width:49px;height:49px;object-fit:cover;border-radius:8px}
.photo-draft>div{flex:1 1 115px;font-size:.86rem}.photo-draft small{display:block;color:var(--night-muted, #45564a)}
.photo-draft button{min-height:36px;padding:5px 9px}.photo-draft .primary-button{background:#a7352e;color:white;border-radius:8px}.photo-error{font-size:.86rem;color:var(--night-accent, #8f372e)}
.write input[hidden]{display:none}.write .pick-photo{flex:0 0 38px;width:38px;height:38px;display:grid;place-items:center;background:var(--night-raised, #f0f3ee);border:0;border-radius:8px;color:var(--night-text, #37483e);cursor:pointer}
.pick-photo svg{width:20px;height:20px}.pick-photo:disabled{opacity:.45;cursor:default}


.approval-editor{display:grid;gap:9px;max-height:44dvh;overflow:auto;padding:12px;background:var(--night-panel, #fbf8f5);border-color:var(--night-tint, #eadbd3)}
.approval-editor header,.approval-order{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.approval-editor header svg{width:18px;height:18px;color:var(--night-accent, #a2362d)}
.approval-order{justify-content:space-between;font-size:.84rem}.approval-order b{font-size:1.25rem;font-variant-numeric:tabular-nums}
.approval-editor label{display:grid;grid-template-columns:5em minmax(0,1fr);align-items:center;font-size:.84rem}
.approval-editor input{min-width:0;padding:8px;border:1px solid var(--night-control, #b8c1b8);border-radius:8px;background:var(--night-panel, white);font:inherit}
.approval-editor button{margin:0 6px 4px 0;padding:7px 10px;min-height:38px}.approval-editor small{color:var(--night-muted, #59645d)}

.shop-faq-dialog{width:min(520px,94vw);max-height:80dvh;overflow:auto;border:0;border-radius:16px;padding:16px}.shop-faq-dialog::backdrop{background:#16211955}.shop-faq-dialog header{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
</style>
