<script setup>
import { playSound } from '../sound/feedback.js'
import PortalSelect from '../PortalSelect.vue'
import { useAgentTrace } from './useAgentTrace.js'
import { suggestedDraft } from './serviceGuide.js'
import ChatComposer from './ChatComposer.vue'
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { Box, Van, Wallet } from '@element-plus/icons-vue'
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
const emit = defineEmits(['choose','refresh','loaded','displayed','reply'])
const draft = defineModel('draft', { type:String, required:true })
const composerInput = ref(null)
const error = ref('')
async function suggest(text) {
  if (human.value || !canChat.value || question.value) return
  const value = suggestedDraft(props.order, draft.value, text)
  if (value.length > 2000) {
    error.value = '添加建议后将超出 2000 字，请先精简草稿。'
    return
  }
  draft.value = value
  await nextTick()
  composerInput.value?.focus()
}
const flow = useConversations({ storage: null, onLiveEvent(event) {
  if (event.type === 'assistant_message') emit('reply',threadId.value,event.sequence)
  if (event.type === 'error') playSound('retry')
  // 历史回放不再次调用记录卡片的接口。仅使用本会话成功的物流回执。
  if (event.type === 'tool_result' && event.tool === 'query_logistics' && event.ok === true) {
    void showShipment(false)
  }
}, onError: msg => { error.value = msg }, fetchImpl(path, options = {}) {
  const headers = new Headers(options.headers)
  headers.set('X-After-Sales-Order', props.order.id)
  return portalFetch(path, { ...options, headers })
} })
const { progress, preview, threadId, sessions, sessionCursor, hasMoreHistory, canChat, approval, question, busy, notice, syncError } = flow
const starting = ref(false)
const canStart = computed(() => props.shopMode && props.order.shopRegistered && canChat.value &&
  !human.value && !pending.value && !question.value && !photoDraft.value && !sendingPhoto.value &&
  !requesting.value && !starting.value && !welcome.value.loading && flow.session.value?.status === 'IDLE')
async function startConversation() {
  if (!canStart.value) return
  starting.value = true
  error.value = ''
  try {
    const created = await portalRequest('/api/agent/sessions?fresh=true', {
      method:'POST', headers:{'X-After-Sales-Order':props.order.id}, body:{},
    })
    if (!created?.thread_id) throw new Error('未能打开新对话，请刷新本单历史。')
    if (!disposed) emit('choose', props.order, created.thread_id)
  } catch (failure) {
    error.value = failure.message
  } finally {
    starting.value = false
  }
}
const historyOptions = computed(() => sessions.value.map(session => ({
  value: session.thread_id,
  label: (session.title || '新对话') + ' · ' + (session.created_at?.slice(0,10) || '日期未知'),
})))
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
// 仅由本次点击查物流或实时工具回执推进，地址轮询和历史回放都不推进。
const shipmentRevision = ref(0)
const followRequest = ref(0)
const address = ref(null)
const addressWarning = ref('')
let addressFailures = 0
let disposed = false
const orderPath = '/api/customer/orders/' + encodeURIComponent(props.order.id)
const attachmentPath = computed(() => props.shopMode && props.order.shopRegistered && threadId.value
  ? orderPath + '/chat/' + encodeURIComponent(threadId.value) + '/attachments' : '')
const {items:photos,available:photosEnabled,refresh:refreshPhotos} = useChatAttachments(attachmentPath)
const photoDraft = ref(null), sendingPhoto = ref(false), photoError = ref('')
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
    if (!disposed) playSound('send')
    discardPhoto()
    await refreshPhotos()
    followRequest.value++
    await flow.refreshCurrent({quiet:true})
    emit('refresh')
  } catch (failure) {
    if (!disposed) playSound('retry')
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
    await portalRequest(orderPath + '/address',{method:'POST',body:{...(typeof stop==='object'?stop:{stop}),threadId:threadId.value}})
    if (!disposed) playSound('success')
    await refreshAddress()
  } catch (e) {
    if (!disposed) playSound('retry')
    error.value = e.status === 409 ? '订单或改址申请已变化，请核对最新状态。' : e.message
    await refreshAddress()
  }
}
const tracedMessages = useAgentTrace(flow, () => props.order.id)
const lines = computed(() => {
  const rows = tracedMessages.value.slice()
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
  const shipment = { id:'shipment-' + shipmentRevision.value, who:'assistant', restored:shipmentRevision.value === 0 }
  if (delivery?.shipment) events.push({...shipment, shipment:delivery.shipment, timestamp:delivery.shipment_at})
  // 旧会话可能已有物流工具回执而没有地图展示记录。使用本人订单列表的当前快照，回放不写库。
  if (!delivery?.shipment && !legacyShipment.value && props.order.shipment && !readingShipment.value) {
    const lookup = flow.events.value.findLast(e => e.type === 'tool_result' && e.ok && e.tool === 'query_logistics')
    if (lookup) events.push({...shipment, shipment:props.order.shipment, timestamp:lookup.timestamp})
  }
  for (const entry of delivery?.requests ?? []) {
    const place = entry.custom?'新收货地址':stopLabel(props.order.id,entry.requested_stop)
    events.push({id:'address-applied-' + entry.id,who:'system',timestamp:entry.created_at,
      text:'已申请改送至' + place + '，等待本店审核。'})
    if (entry.reviewed_at) events.push({id:'address-reviewed-' + entry.id,who:'system',timestamp:entry.reviewed_at,
      text:entry.status === 'APPROVED' ? '改址已通过，收货点已更新为' + place + '。' + (entry.reason || '') : '改址未通过 · ' + entry.reason})
  }
  // 保持已有消息的服务端顺序，只按时间插入物流事件和通知。
  for (const event of events.sort((a,b) => attachmentTime(b.timestamp)-attachmentTime(a.timestamp))) {
    const index = rows.findIndex(row => attachmentTime(row.timestamp) > attachmentTime(event.timestamp))
    rows.splice(index === -1 ? rows.length : index,0,event)
  }
  if (legacyShipment.value) rows.push({...shipment, shipment:legacyShipment.value})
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
    followRequest.value++
    orderSnapshot.value = { id: 'order-detail', who: 'assistant', snapshot, timestamp: new Date().toISOString() }
  } catch (e) {
    error.value = e.message
  } finally {
    readingOrder.value = false
  }
}

async function showShipment(manual = true) {
  if (readingShipment.value || !threadId.value) return
  readingShipment.value = true
  error.value = ''
  try {
    if (props.shopMode && props.order.shopRegistered) {
      ++addressSequence
      address.value = await portalRequest(orderPath + '/shipment-card' + orderThread(),{method:'POST'})
      if (address.value?.shipment) shipmentRevision.value++
      ++addressSequence
      addressWarning.value = ''
      addressFailures = 0
    } else {
      // 未绑定店铺的历史订单沿用只读物流展示。
      const orders = await portalRequest('/api/customer/orders')
      legacyShipment.value = orders.find(item => item.order_id === props.order.id) || null
      if (legacyShipment.value) shipmentRevision.value++
    }
    if (manual) followRequest.value++
  } catch (e) {
    error.value = '物流地图加载失败，请点击「查物流」重试。'
  } finally {
    readingShipment.value = false
  }
}
// 只记录首次快照中的消息边界。欢迎卡属于本次页面展示，不写入会话历史。
// 首帧使用本单信息挂载欢迎卡。历史记录与定位边界同时提交，避免先绘制旧消息。
const welcome = ref({ loading:true, entering:true })
const enteredAt = Date.now()
// 物流卡会被后续查询替换，不能用它定位欢迎卡。改址和照片仍按发布时刻回放。
const lastRecord = rows => rows.findLast(row => !row.shipment)
watch(lines, (rows, previous) => {
  if (welcome.value.loading || !welcome.value.entering || lastRecord(previous)?.id !== welcome.value.after) return
  const last = lastRecord(rows)
  if (!last || last.id === welcome.value.after) return
  const time = attachmentTime(last.timestamp)
  if ((last.photoUrl || String(last.id).startsWith('address-')) && time && time < enteredAt) {
    welcome.value.after = last.id
  }
})
async function open() {
  error.value = ''
  if (threadId.value) await flow.refreshCurrent({replace:true})
  else if (props.thread) await flow.selectSession(props.thread)
  else await flow.createSession()
  if (welcome.value.loading && !disposed && threadId.value && !syncError.value) {
    const entering = !human.value && !approval.value && !question.value && !flow.readOnly.value
    welcome.value = { loading:false, entering, after: entering ? lastRecord(lines.value)?.id : undefined }
  }
  await nextTick()
  if (!disposed && !welcome.value.loading && threadId.value && !syncError.value) emit('loaded',props.order.shop)
  await flow.refreshSessions()
  await refreshAddress()
  emit('refresh')
}
async function send(text) {
  if (sendingPhoto.value) return
  error.value = ''
  if (human.value) {
    if (handoff.send(text)) {
      draft.value = ''
      playSound('send')
    } else playSound('retry')
    return
  }
  if (!canChat.value || !text.trim()) return
  const thread = threadId.value
  draft.value = ''
  followRequest.value++
  playSound('send')
  const thinking = setTimeout(() => {
    if (!disposed && thread === threadId.value && flow.streaming.value && progress.value && !preview.value) playSound('think')
  }, 411)
  const sent = await flow.sendMessage(text).finally(() => clearTimeout(thinking))
  if (!sent && !disposed && thread === threadId.value && !draft.value) {
    playSound('retry')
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
  <ShopChatLayout @displayed="ids => !disposed && !syncError && emit('displayed',threadId,ids)" :follow-request="followRequest" :welcome="welcome" :returning="!!welcome?.after && !human" :progress="progress" :preview="preview" :order="order" :shop="shop" :shop-orders="shopOrders" :messages="welcome.loading ? [] : lines" :status="human ? (room.status === 'WAITING' ? '等待本店坐席接入' : '本店坐席接待中') : '小应 · 智能客服'" @choose="emit('choose', $event)">
    <template #contextActions>
      <div class="order-tools">
        <button v-if="!human" type="button" aria-label="查订单" title="查订单"
          :disabled="welcome.loading || readingOrder || !threadId" @click="showOrder">
          <Box aria-hidden="true" /><span>查订单</span>
        </button>
        <button type="button" aria-label="查物流" title="查物流"
          :disabled="welcome.loading || readingShipment || !threadId" @click="showShipment()">
          <Van aria-hidden="true" /><span>查物流</span>
        </button>
      </div>
    </template>
    <template #welcome>
      <ShopWelcome :loading="welcome.loading && busy" :entering="welcome.entering" :order="order" :available="!welcome.loading && canChat && !question && !human"
        :connected="!welcome.loading && !!threadId && !syncError && !flow.readOnly.value" :human="human" :transfer="canTransfer" :transfer-disabled="welcome.loading || transferDisabled"
        @suggest="suggest" @transfer="reception">
        <button v-if="shopMode && order.shopRegistered" class="browse-faq" type="button"
          @click="faqOpen=true; faqDialog.showModal()">本店常见问题</button>
      </ShopWelcome>
    </template>
    <template #reply="{line}"><OrderReply :text="line.text" :snapshot="line.snapshot" :order="order" /></template>
    <template #shipment="{ snapshot }"><LogisticsCard :snapshot="snapshot" :address="address" @apply="applyAddress" /></template>
    <template #history>
      <div v-if="sessions.length > 1 || sessionCursor || (shopMode && order.shopRegistered && threadId)" class="history-choice">
        <template v-if="sessions.length > 1 || sessionCursor">
          本单历史
          <PortalSelect label="本单历史" :model-value="threadId" :options="historyOptions"
            @update:model-value="emit('choose', order, $event)"/>
          <button v-if="sessionCursor" @click="flow.refreshSessions({append:true})">更多会话</button>
        </template>
        <button v-if="shopMode && order.shopRegistered" class="secondary new-chat" type="button"
          :disabled="!canStart" @click="startConversation">{{ starting ? '正在打开…' : '新对话' }}</button>
      </div>
    </template>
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
      <button v-if="human && canTransfer" type="button" class="cancel-wait"
        :disabled="transferDisabled" @click="reception">取消等待</button>
      <ChatComposer ref="composerInput" v-model="draft"
        :placeholder="question ? '补充所需信息' : human ? '给店铺坐席留言' : '问问小应...'"
        :disabled="(human ? !connected || !!pending : !canChat) || sendingPhoto"
        :photos-enabled="photosEnabled" :photo="photoDraft" :photo-error="photoError"
        :photo-disabled="sendingPhoto || busy" :uploading="sendingPhoto"
        @choose-photo="choosePhoto" @discard-photo="discardPhoto" @send-photo="sendPhoto" @send="send" />
      <small v-if="busy && !welcome.loading && !progress && !preview" role="status">正在同步会话…</small>
    </div></template>
  </ShopChatLayout>
</template>

<style scoped>
.history-choice { display:flex; align-items:center; flex-wrap:wrap; gap:6px; padding:4px 12px; font-size:.85rem }
.history-choice :deep(.portal-select) { min-width:0; max-width:48%; }
.new-chat { margin-inline-start:auto; min-height:34px; padding:4px 10px; }
.composer { padding-block:13px max(14px, env(safe-area-inset-bottom)); }
.composer > p { margin-bottom:10px; }
.context-strip .order-tools { display:flex; flex:none; flex-wrap:nowrap; gap:4px; }
.order-tools button, .browse-faq, .cancel-wait {
  display:inline-flex; align-items:center; gap:5px; color:var(--night-green,#476353);
  font-size:13px; padding:0 6px; min-height:34px; border-radius:10px;
}
.order-tools button:disabled, .cancel-wait:disabled { opacity:.5; }
.order-tools svg { width:17px; height:17px; }
.browse-faq { padding-left:0; text-decoration:underline; text-underline-offset:4px; }
.cancel-wait { margin-bottom:8px; }
@media(hover:hover) { .order-tools button:enabled:hover, .cancel-wait:enabled:hover { background:var(--night-sage,#ebefe9); } }
@media(max-width:980px) {
  .order-tools button { width:34px; justify-content:center; }
  .order-tools span { display:none; }
}
@media(max-width:700px) { .composer { padding-block:10px max(10px, env(safe-area-inset-bottom)); } }

.approval-editor{display:grid;gap:9px;max-height:44dvh;overflow:auto;padding:12px;background:var(--night-panel, #fbf8f5);border-color:var(--night-tint, #eadbd3)}
.approval-editor header,.approval-order{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.approval-editor header svg{width:18px;height:18px;color:var(--night-accent, #a2362d)}
.approval-order{justify-content:space-between;font-size:.84rem}.approval-order b{font-size:1.25rem;font-variant-numeric:tabular-nums}
.approval-editor label{display:grid;grid-template-columns:5em minmax(0,1fr);align-items:center;font-size:.84rem}
.approval-editor input{min-width:0;padding:8px;border:1px solid var(--night-control, #b8c1b8);border-radius:8px;background:var(--night-panel, white);font:inherit}
.approval-editor button{margin:0 6px 4px 0;padding:7px 10px;min-height:38px}.approval-editor small{color:var(--night-muted, #59645d)}

.shop-faq-dialog{width:min(520px,94vw);max-height:80dvh;overflow:auto;border:0;border-radius:16px;padding:16px}.shop-faq-dialog::backdrop{background:#16211955}.shop-faq-dialog header{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
</style>
