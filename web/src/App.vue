<script setup>
import { vGlide, vRefresh, vArrival } from './motion.js'
import TicketAssistant from './TicketAssistant.vue'
import ThemeToggle from './ThemeToggle.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Headset, Tickets, Wallet, ArrowLeft, Notebook, Goods } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { approvalPreviewStatus, businessReceipt, canConfirmApproval, eventTimeLabel, previewStatusTitle } from './conversationTransport.js'
import { SESSION_REFERENCE_KEY, useConversations } from './useConversations.js'
import KnowledgeLibrary from './KnowledgeLibrary.vue'
import FaqMaintenance from './FaqMaintenance.vue'
import CustomerRefundForms from './CustomerRefundForms.vue'
import ShopProductDesk from './ShopProductDesk.vue'
import AccountAvatar from './AccountAvatar.vue'
import AddressReview from './AddressReview.vue'
import RefundReviewDesk from './RefundReviewDesk.vue'
import { refundRequest } from './refundReviewTransport.js'
import { useLiveAssist } from './liveAssist.js'
import { useHandoff } from './useHandoff.js'
import ChatAttachment from './ChatAttachment.vue'
import { attachmentTime, useChatAttachments } from './chatAttachmentTransport.js'
import { portalFetch } from './portalTransport.js'

const props = defineProps({ profile: { type: Object, default: null } })
defineEmits(['logout'])
const conversations = useConversations({
  fetchImpl: portalFetch,
  storageKey: props.profile ? `${SESSION_REFERENCE_KEY}.${props.profile.id}` : SESSION_REFERENCE_KEY,
  onError: message => ElMessage.error(message),
})
const {
  threadId, session, sessions, sessionCursor, sessionsLoading, sessionsError, currentLoading,
  creating, streaming, busy, readOnly, remoteRunning, canChat, syncError, notice, messages,
  events: rawEvents, approval: approvalState, question, unresolvedOperation, hasMoreHistory,
} = conversations
const draft = ref('')
const transcript = ref(null)
const refundReason = ref('')
const refundNotes = ref('')
const activeView = ref(props.profile?.role === 'AGENT' ? 'tickets' : 'chat')
const historyOpen = ref(true)
const timelineOpen = ref(true)
const techOpen = ref(false)
const isStaff = props.profile?.role === 'AGENT'
const avatarId = ref(props.profile?.avatar_id)
const avatarDialog = ref(null)
const avatarOpen = ref(false)
function openAvatar() {
  avatarOpen.value = true
  avatarDialog.value.showModal()
}
const staffTab = ref(isStaff ? 'inbox' : 'ticket')
const sections = [{id:'inbox',label:'接待',icon:Headset},{id:'ticket',label:'工单',icon:Tickets},{id:'review',label:'退款审核',icon:Wallet}]
if (props.profile?.shop_mode && isStaff) sections.push({id:'address',label:'改址审核',icon:Tickets},{id:'knowledge',label:'本店语料',icon:Notebook},{id:'products',label:'本店商品',icon:Goods})
const mobileDetail = ref(false)
const changingRoom = ref(false)
const roomMessages = ref(null)
const replyField = ref(null)
function changeSection(id) {
  staffTab.value = id
  mobileDetail.value = false
  if (id === 'ticket') refreshTickets()
}
function openTicket(id) {
  if (!visibleTickets.value.some(t => t.ticket_id === id)) ticketFilter.value = '全部'
  selectedTicketId.value = id
  staffTab.value = 'ticket'
  mobileDetail.value = true
}
const clock = ref(Date.now())
const tickets = ref([])
const ticketsLoading = ref(false)
const ticketsError = ref('')
const selectedTicketId = ref('')
const savingTicket = ref(false)
const ticketFilter = ref('全部')
const visibleTickets = computed(() => tickets.value.filter(t => ticketFilter.value === '全部' || t.status === ticketFilter.value)
  .sort((a,b) => Number(a.status === '已处理') - Number(b.status === '已处理')))
const pendingDrafts = new Map()
const ticketConclusion = ref('')
const ticketInternalNote = ref('')
function filterTickets(status) {
  ticketFilter.value = status
  if (!visibleTickets.value.some(t => t.ticket_id === selectedTicketId.value)) {
    selectedTicketId.value = visibleTickets.value[0]?.ticket_id || ''
  }
}
const sendingRefundForm = ref(false)
const openRefundForms = ref([])
const receptionFacts = ref(null)
let formOperation
let withdrawal
let expirationTimer

const handoff = useHandoff(props.profile, threadId, message => ElMessage.error(message),
  () => conversations.refreshCurrent({ quiet: true }))
const { active: reception, live: inReception, connected: roomConnected, queue: queueRows,
  events: humanEvents, pending: sendingHuman, context: handoffContext } = handoff
const { card: assistCard, dismiss: dismissAssist } = useLiveAssist(handoff.assistSource, staffTab)
const staffPhotoPath = computed(() => isStaff && props.profile?.shop_mode && staffTab.value === 'inbox'
  && reception.value?.status === 'ACTIVE'
  ? '/api/handoffs/' + encodeURIComponent(reception.value.id) + '/attachments' : '')
const { items: receptionPhotos } = useChatAttachments(staffPhotoPath)
const receptionMessages = computed(() => {
  const humans = humanEvents.value.map(event => ({...event,key:'event-' + event.seq}))
  const photos = receptionPhotos.value.map(item => ({
    key: item.attachment_id, created_at:item.published_at, sender_role:'CUSTOMER', sender_name:'顾客',
    photoUrl:staffPhotoPath.value + '/' + encodeURIComponent(item.attachment_id),
  }))
  return [...humans,...photos].sort((a,b) => attachmentTime(a.created_at)-attachmentTime(b.created_at))
})

const waitingRooms = computed(() => {
  const rooms = new Map()
  for (const row of queueRows.value) {
    if (!rooms.has(row.id)) rooms.set(row.id, { ...row, goals: [] })
    rooms.get(row.id).goals.push(row.customer_goal)
  }
  return [...rooms.values()]
})
const pendingRooms = computed(() => waitingRooms.value.filter(room => room.status === 'WAITING'))
const pendingIds = computed(() => pendingRooms.value.map(room => room.id).join(','))
const roomTools = ref(null)
const operatorDraft = ref('')
watch(() => reception.value?.id, () => { operatorDraft.value = '' })
watch(() => receptionMessages.value.length, async () => {
  await nextTick()
  if (roomMessages.value) roomMessages.value.scrollTop = roomMessages.value.scrollHeight
})
const visibleMessages = computed(() => {
  const saved = new Set(messages.value.map(message => message.id))
  const local = humanEvents.value.filter(event => !saved.has('handoff:' + event.event_id)).map(event => ({
    id: 'handoff:' + event.event_id, role: { CUSTOMER: 'user', AGENT: 'operator', SYSTEM: 'system' }[event.sender_role],
    text: event.content, sender_name: event.sender_name,
  }))
  return [...messages.value, ...local]
})
const roleLabel = message => message.sender_name || ({ assistant: '售后 Agent', user: '你', operator: '人工坐席', system: '系统' }[message.role])
const canSend = computed(() => draft.value.trim().length > 0 && (inReception.value
  ? roomConnected.value && !sendingHuman.value : canChat.value))
async function receptionAction(id, action) {
  if (changingRoom.value) return
  changingRoom.value = true
  const ticket = handoffContext.value[0]?.ticket_id
  try {
    if (action === 'request') await handoff.request()
    else await handoff.action(id, action)
    if (isStaff) {
      await refreshTickets()
      if (action === 'end' && ticket) openTicket(ticket)
      if (action === 'claim') {
        mobileDetail.value = true
        await nextTick()
        replyField.value?.focus({preventScroll:true})
      }
    }
  } catch (error) { ElMessage.error(error.message) }
  finally { changingRoom.value = false }
}

async function sendRefundForm(source = null) {
  if (sendingRefundForm.value || reception.value?.status !== 'ACTIVE') return
  const id = reception.value.id
  if (source && (source !== assistCard.value || source.id !== id || !roomConnected.value)) return
  if (formOperation?.id !== id || formOperation.seq !== source?.seq)
    formOperation = { id, key: crypto.randomUUID(), seq:source?.seq }
  dismissAssist()
  sendingRefundForm.value = true
  try {
    await refundRequest('/api/staff/refund-forms/handoffs/' + id, {
      request_id: formOperation.key,
      source_seq: source?.seq,
      source_order: source?.order_id,
    })
    formOperation = null
    await refreshOpenRefundForms()
    ElMessage.success('已发送退款表单')
  } catch (error) { ElMessage.error(error.message) }
  finally { sendingRefundForm.value = false }
}

async function refreshOpenRefundForms() {
  const current = reception.value
  if (props.profile?.role !== 'AGENT' || current?.status !== 'ACTIVE') {
    openRefundForms.value = []
    return
  }
  try {
    const forms = await refundRequest('/api/staff/refund-forms/handoffs/' + current.id)
    if (reception.value?.id === current.id && reception.value.status === 'ACTIVE') openRefundForms.value = forms
  } catch {
    if (reception.value?.id === current.id) openRefundForms.value = []
  }
}

async function withdrawRefundForm(form) {
  if (sendingRefundForm.value || reception.value?.status !== 'ACTIVE') return
  dismissAssist()
  if (withdrawal?.id !== form.form_id) withdrawal = { id: form.form_id, key: crypto.randomUUID() }
  sendingRefundForm.value = true
  try {
    await refundRequest('/api/staff/refund-forms/handoffs/' + reception.value.id + '/' + form.form_id + '/withdraw',
      { version: form.version, request_id: withdrawal.key })
    withdrawal = null
    await refreshOpenRefundForms()
  } catch (error) {
    ElMessage.error(error.message)
    await refreshOpenRefundForms()
  } finally {
    sendingRefundForm.value = false
  }
}
watch(() => [reception.value?.id, reception.value?.status, humanEvents.value.at(-1)?.seq], refreshOpenRefundForms)
watch(() => reception.value?.id, () => { receptionFacts.value = null })

async function loadReceptionFacts() {
  const id = reception.value?.id
  try {
    const facts = await refundRequest('/api/staff/refund-forms/handoffs/' + id + '/facts')
    if (reception.value?.id === id && reception.value.status === 'ACTIVE') receptionFacts.value = facts
  } catch (error) { ElMessage.error(error.message) }
}
const approval = computed(() => approvalState.value?.refund_draft || null)
const previewStatus = computed(() => {
  const status = approvalPreviewStatus(approvalState.value, clock.value)
  return syncError.value && status === 'ELIGIBLE' ? 'UNKNOWN' : status
})
const canConfirm = computed(() => canConfirmApproval(approvalState.value, clock.value)
  && !busy.value && !readOnly.value && !syncError.value && Boolean(refundReason.value.trim()))
const approvalTitle = computed(() => previewStatusTitle(previewStatus.value))
const terminalPreview = computed(() => !['ELIGIBLE', 'UNKNOWN'].includes(previewStatus.value))
const approvalNotice = computed(() => {
  if (!approval.value) return ''
  return ({
    ELIGIBLE: `预检有效至 ${formatDate(approval.value.expires_at)}，提交时业务系统会再次校验。`,
    EXPIRED: '预检有效期已结束。请结束当前确认后重新发起预检。',
    INVALIDATED: '预检所依据的事实或规则已变化。请结束当前确认后重新发起预检。',
    CANCELLED: '业务系统已记录取消。可以结束当前确认。',
    CONSUMED: '这份预检已用于提交模拟申请。请核查原申请结果。',
    INELIGIBLE: '业务系统判定本次预检未通过。可以结束当前确认。',
    UNKNOWN: '暂时无法核实预检状态。可以重新读取会话状态或发起取消。',
  })[previewStatus.value]
})
const selectedTicket = computed(() => tickets.value.find(ticket => ticket.ticket_id === selectedTicketId.value) || null)
const ticketStatusClasses = { 待处理: 'pending', 处理中: 'progress', 已处理: 'done' }
const ticketSupplements = computed(() => Array.isArray(selectedTicket.value?.supplements) ? selectedTicket.value.supplements : [])
const openTicketCount = computed(() => tickets.value.filter(ticket => ticket.status !== '已处理').length)
const nextTicketStatus = computed(() => {
  if (selectedTicket.value?.status === '待处理') return '处理中'
  if (selectedTicket.value?.status === '处理中') return '已处理'
  return ''
})

const eventLabels = {
  agent_started: 'Agent 开始处理', route_plan: '识别处理路径',
  task_plan: '制定处理计划', plan_created: '制定处理计划', plan_proposed: '提出处理计划', plan_validated: '校验处理计划',
  plan_revised: '调整处理计划', plan_adjusted: '调整处理计划', plan_rejected: '计划未通过校验', planning_started: '制定处理计划', planning_completed: '计划已就绪',
  clarification_required: '等待补充信息', question_required: '等待补充信息',
  tool_retry: '重试只读查询', retry_scheduled: '重试只读查询',
  write_outcome_unknown: '业务结果待核查', operation_unknown: '业务结果待核查',
  memory_compacted: '整理对话上下文', memory_summary: '整理对话上下文', budget_exhausted: '本次处理已达上限', execution_limit: '本次处理已达上限',
  task_status: '更新任务状态', task_started: '开始处理任务', task_completed: '任务处理结束', task_interrupted: '任务处理中断', question_answered: '收到补充信息', user_message: '收到用户消息',
  business_check_planned: '计划业务核验', search_faq_started: '检索售后政策',
  knowledge_answer: '店铺资料答复', knowledge_search_started: '检索店铺资料', knowledge_search_result: '资料检索结果', knowledge_evidence_result: '核验资料来源',
  search_faq_result: 'FAQ 检索结果', evidence_check_result: '核验政策证据',
  business_check_completed: '业务核验完成', business_check_failed: '业务核验失败',
  business_check_tool_scheduled: '补齐必需业务工具', model_step: '模型适配层',
  tool_start: '调用业务工具', tool_result: '工具返回结果', rule_result: '业务规则校验',
  approval_required: '等待用户确认', approval_decision: '收到确认决定',
  refund_cancelled: '退款取消结果', assistant_message: '客服答复', done: '本轮执行结束', error: '执行异常',
}

function faqStatusLabel(status) {
  return ({ supported: '有来源支持', partial: '部分支持', unsupported: '来源未支持',
    verification_error: '核验暂不可用', not_checked: '未检索' })[status] || status || '未检索'
}

function formatDate(value) {
  const time = Date.parse(value)
  return Number.isFinite(time) ? new Date(time).toLocaleString() : '时间未知'
}

function sessionStatusLabel(value) {
  return ({ IDLE: '可继续', READY: '可继续', RUNNING: '处理中', EXECUTING: '处理中',
    WAITING_USER: '待补充信息', AWAITING_INPUT: '待补充信息', WAITING_INPUT: '待补充信息',
    AWAITING_CONFIRMATION: '待确认', WAITING_CONFIRMATION: '待确认', WAITING_APPROVAL: '待确认',
    WRITE_OUTCOME_UNKNOWN: '结果待核查', UNKNOWN: '结果待核查', INTERRUPTED: '处理中断',
    RECOVERY_REQUIRED: '需核查状态', DELETING: '正在清理', READ_ONLY: '仅查看', INCOMPATIBLE: '仅查看', QUARANTINED: '仅查看' })[String(value || '').toUpperCase()] || '待同步'
}

function toolLabel(name) {
  return ({ query_order: '查询订单', query_logistics: '查询物流', refund_preview: '预检退款资格',
    submit_refund: '提交模拟退款', cancel_refund: '取消退款预检',
    create_ticket: '创建人工工单', search_faq: '检索售后政策', check_evidence: '核验政策来源' })[name] || name || '处理步骤'
}

const events = computed(() => rawEvents.value.map(event => {
  const receipt = businessReceipt(event)
  const route = event.type === 'route_plan'
    ? `政策检索：${event.faq_query_required ? '需要' : '不需要'}；Java 核验：${event.business_check_required ? (event.required_business_tools || []).join(' → ') : '不需要'}` : ''
  const evidence = event.type === 'evidence_check_result'
    ? `证据等级：${faqStatusLabel(event.status)}${event.unsupported_aspects?.length ? `；未覆盖：${event.unsupported_aspects.join('、')}` : ''}` : ''
  return {
    ...event,
    title: receipt?.title || eventLabels[event.type] || '处理状态更新',
    detail: receipt?.detail || event.summary || route || evidence || event.prompt || event.question || event.plan?.goal || event.goal
      || (event.type === 'model_step' ? [event.provider, event.model, event.action].filter(Boolean).join(' · ') : '')
      || (event.type === 'done' ? (event.interrupted ? '工作流已暂停等待用户操作' : '本次执行已结束，正在同步服务端状态') : '')
      || event.message || '',
    candidates: event.candidates || [], evidence: event.evidence || [],
    time: eventTimeLabel(event.timestamp),
  }
}))

const PHASE_TITLES = ['理解问题', '查询订单与物流', '核对售后政策', '等待你的确认', '提交并回执']
/** 由可观察事件推导客户可读的阶段进度；原始事件保留在“技术事件”开关后。 */
const phaseProgress = computed(() => {
  const evs = rawEvents.value
  const has = pred => evs.some(pred)
  const toolIn = (event, names) => ['tool_start', 'tool_result'].includes(event.type) && names.includes(event.tool)
  const flags = [
    [has(e => ['agent_started', 'user_message', 'task_started', 'route_plan'].includes(e.type)),
      has(e => ['route_plan', 'task_plan', 'plan_created', 'plan_proposed', 'plan_validated', 'planning_completed'].includes(e.type))],
    [has(e => toolIn(e, ['query_order', 'query_logistics']) || ['business_check_planned', 'business_check_completed'].includes(e.type)),
      has(e => e.type === 'tool_result' && ['query_order', 'query_logistics'].includes(e.tool))],
    [has(e => ['search_faq_started', 'search_faq_result'].includes(e.type)),
      has(e => ['evidence_check_result', 'search_faq_result'].includes(e.type))],
    [has(e => ['approval_required', 'clarification_required', 'question_required'].includes(e.type)),
      has(e => ['approval_decision', 'question_answered'].includes(e.type))],
    [has(e => toolIn(e, ['submit_refund', 'create_ticket', 'cancel_refund']) || e.type === 'refund_cancelled'),
      has(e => ['done', 'task_completed'].includes(e.type))],
  ]
  let reached = -1
  flags.forEach(([started, done], index) => { if (started || done) reached = index })
  return PHASE_TITLES.map((title, index) => ({
    title,
    status: index > reached ? 'pending' : flags[index][1] ? 'done' : 'active',
  }))
})

watch(() => approvalState.value?.approval_id || (approval.value ? `${approval.value.order_id}:${approval.value.amount}` : ''), () => {
  refundReason.value = approval.value?.reason || ''
  refundNotes.value = approval.value?.notes || ''
})
watch(threadId, () => { draft.value = '' })
watch([() => messages.value.length, () => rawEvents.value.length], () => nextTick(() => {
  if (transcript.value) transcript.value.scrollTop = transcript.value.scrollHeight
}))

async function sendMessage(text = draft.value) {
  const content = String(text || '').trim()
  if (inReception.value) {
    if (handoff.send(content)) draft.value = ''
    return
  }
  if (!canChat.value || !content) return
  draft.value = ''
  await conversations.sendMessage(content)
  await handoff.sync().catch(error => ElMessage.error(error.message))
}

async function resume(action) {
  if (action === 'confirm' && !canConfirm.value) return
  await conversations.resume(action, refundReason.value, refundNotes.value)
}

async function newConversation() {
  activeView.value = 'chat'
  await conversations.createSession()
}

async function openConversation(id) {
  activeView.value = 'chat'
  if (id === threadId.value) return conversations.refreshCurrent()
  await conversations.selectSession(id)
}

function submitOnEnter(event) {
  if (!event.shiftKey && !event.isComposing) {
    event.preventDefault()
    sendMessage()
  }
}

onMounted(() => {
  if (activeView.value === 'tickets') {
    refreshTickets()
    return
  }
  conversations.initialize()
  expirationTimer = setInterval(() => { clock.value = Date.now() }, 1000)
})
onBeforeUnmount(() => {
  clearInterval(expirationTimer)
  conversations.dispose()
})

const demoScenario = '快递没收到，帮我退款并投诉'

async function openTickets() {
  activeView.value = 'tickets'
  await refreshTickets()
}

async function refreshTickets() {
  ticketsLoading.value = true
  ticketsError.value = ''
  try {
    const response = await portalFetch('/api/tickets')
    if (!response.ok) throw new Error(`工单读取失败 (${response.status})`)
    tickets.value = await response.json()
    filterTickets(ticketFilter.value)
  } catch (error) {
    ticketsError.value = error.message || '暂时无法读取工单'
  } finally {
    ticketsLoading.value = false
  }
}

async function advanceTicket() {
  if (savingTicket.value || !selectedTicket.value || !nextTicketStatus.value) return
  savingTicket.value = true
  try {
    const response = await portalFetch(`/api/tickets/${encodeURIComponent(selectedTicket.value.ticket_id)}/status`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: nextTicketStatus.value,
        conclusion: ticketConclusion.value, internal_note: ticketInternalNote.value }),
    })
    const result = await response.json()
    if (!response.ok) throw new Error(result.message || `状态更新失败 (${response.status})`)
    const index = tickets.value.findIndex((ticket) => ticket.ticket_id === result.ticket_id)
    if (index >= 0) tickets.value[index] = result
    if (selectedTicketId.value === result.ticket_id) ticketFilter.value = '全部'
    if (result.status === '已处理') pendingDrafts.delete(result.ticket_id)
  } catch (error) {
    ElMessage.error(error.message || '工单状态更新失败')
  } finally {
    savingTicket.value = false
  }
}
watch(selectedTicketId, (id, previous) => {
  if (tickets.value.some(t => t.ticket_id === previous && t.status === '处理中')) {
    pendingDrafts.set(previous, [ticketConclusion.value, ticketInternalNote.value])
  }
  const saved = pendingDrafts.get(id)
  ticketConclusion.value = saved?.[0] || ''
  ticketInternalNote.value = saved?.[1] || ''
})
</script>

<template>
  <main class="page-shell" :class="{'staff-shell':isStaff, 'staff-inbox':isStaff && staffTab === 'inbox'}">
    <header class="topbar">
      <div class="brand-lockup">
        <img class="brand-mark" src="/project-logo-256.png" alt="">
        <div>
          <div class="brand-title">{{ isStaff ? '有应 · 坐席工作台' : '售后智能客服' }}</div>
          <div v-if="!isStaff" class="brand-subtitle">LangGraph 多工具 Agent 可行性 Demo</div>
        </div>
      </div>
    <nav v-if="!profile" v-glide="activeView" class="surface-nav" aria-label="工作台">
      <button :class="{ active: activeView === 'chat' }" @click="activeView = 'chat'">客户聊天</button>
      <button :class="{ active: activeView === 'tickets' }" @click="openTickets">
        坐席工单<span v-if="openTicketCount" class="nav-count">{{ openTicketCount }}</span>
      </button>
      <button :class="{ active: activeView === 'faqs' }" @click="activeView = 'faqs'">FAQ 维护</button>
    </nav>
      <div class="topbar-meta">
        <ThemeToggle />
        <span v-if="isStaff" class="demo-scope">订单、物流与退款均为模拟</span>
        <el-tag v-else type="success" effect="light" round>模拟业务数据</el-tag>
        <span v-if="!profile || profile.order_id" class="order-chip">订单 {{ profile?.order_id || 'OD20261015001' }}</span>
        <template v-if="profile">
          <button v-if="isStaff && profile.media_enabled" class="quiet-button staff-avatar-button"
            type="button" aria-haspopup="dialog" aria-label="编辑我的头像" @click="openAvatar">
            <AccountAvatar :id="avatarId" />{{ profile.display_name }}
          </button>
          <span v-else>{{ profile.display_name }}</span>
          <button class="quiet-button" @click="$emit('logout')">退出登录</button>
        </template>
      </div>
    </header>
    <dialog v-if="isStaff && profile.media_enabled" ref="avatarDialog" aria-label="我的头像"
      class="staff-avatar-dialog" @close="avatarOpen = false">
      <header><h2>我的头像</h2><button type="button" class="quiet-button" @click="avatarDialog.close()">关闭</button></header>
      <AccountAvatar v-if="avatarOpen" :id="avatarId" editable @updated="avatarId = $event" />
    </dialog>

  <section v-if="activeView === 'chat'" class="workspace-grid">
      <aside class="history-panel panel" :class="{ collapsed: !historyOpen }">
        <div class="panel-heading history-heading">
          <button class="section-toggle" :aria-expanded="historyOpen" aria-controls="session-history" @click="historyOpen = !historyOpen">
            <h2>历史会话</h2><span>{{ historyOpen ? '收起' : '展开' }}</span>
          </button>
          <button class="primary-button new-session-button" :disabled="creating" @click="newConversation">{{ creating ? '创建中…' : '新会话' }}</button>
        </div>
        <div v-if="historyOpen" id="session-history" class="history-content">
          <div class="history-toolbar"><span>当前演示用户的会话</span><button class="quiet-button" :disabled="sessionsLoading" @click="conversations.refreshSessions()">刷新</button></div>
          <p v-if="sessionsError" class="history-state error-message" role="alert">{{ sessionsError }}</p>
          <p v-else-if="sessionsLoading && !sessions.length" class="history-state">正在读取会话…</p>
          <p v-else-if="!sessions.length" class="history-state">暂无历史会话。点击“新会话”开始咨询。</p>
          <nav class="session-list" aria-label="历史会话列表">
            <button v-for="item in sessions" :key="item.thread_id" :data-thread-id="item.thread_id" class="session-row" :class="{ selected: item.thread_id === threadId }" :aria-current="item.thread_id === threadId ? 'true' : undefined" @click="openConversation(item.thread_id)">
              <strong>{{ item.title || '售后咨询' }}</strong>
              <span>{{ sessionStatusLabel(item.status) }}</span>
              <time>{{ formatDate(item.last_activity_at || item.created_at) }}</time>
            </button>
          </nav>
          <button v-if="sessionCursor" class="history-more quiet-button" :disabled="sessionsLoading" @click="conversations.refreshSessions({ append: true })">{{ sessionsLoading ? '正在读取…' : '更多会话' }}</button>
          <p class="history-retention">闲置30天后自动清理；待确认或待核查的会话会保留。</p>
        </div>
      </aside>
      <section class="chat-panel panel">
        <div class="panel-heading chat-heading">
          <div>
            <h1>{{ session?.title || '售后服务' }}</h1>
            <p>{{ threadId ? '当前会话的消息、执行过程和待确认状态由服务端保存。' : '新建会话，或从历史列表选择一项咨询。' }}</p>
          </div>
          <div class="chat-heading-actions"><span class="online-indicator"><i></i>{{ inReception ? (reception.status === 'WAITING' ? '等待坐席' : '人工接待中') : streaming ? '处理中' : threadId ? sessionStatusLabel(session?.status) : '演示会话' }}</span><button v-if="threadId && !syncError" class="quiet-button" :disabled="currentLoading || streaming" @click="conversations.refreshCurrent()">同步状态</button></div>
        </div>

        <div ref="transcript" v-arrival="visibleMessages.length" class="transcript">
          <p v-if="notice" class="conversation-notice" role="status">{{ notice }}</p>
          <div v-if="syncError" class="conversation-notice error-notice sync-notice" role="alert">
            <span>{{ syncError }}</span>
            <button v-if="threadId" class="quiet-button" :disabled="currentLoading || streaming" @click="conversations.refreshCurrent()">同步状态</button>
          </div>
          <p v-if="readOnly" class="conversation-notice" role="status">此会话目前仅可查看历史。</p>
          <p v-if="unresolvedOperation" class="conversation-notice warning-notice" role="status">有一项业务请求的结果尚未确认，需要核查。系统会保留原操作信息，不会自动重复提交。</p>
          <p v-if="!inReception && question?.prompt" class="conversation-notice question-notice" role="status"><strong>请补充信息</strong>{{ question.prompt }}</p>
          <div v-if="!threadId && !currentLoading" class="conversation-empty"><h2>开始一次售后咨询</h2><p>可查询演示订单、物流，预检并确认模拟退款，或主动请求人工协助。</p><button class="primary-button" :disabled="creating" @click="newConversation">新建会话</button></div>
          <p v-if="currentLoading" class="history-state" role="status">正在读取会话状态…</p>
          <p v-else-if="threadId && !messages.length && !notice" class="conversation-welcome">你好，请描述你的售后问题。演示订单已绑定当前会话。</p>
          <div v-for="(message, index) in visibleMessages" :key="message.id || index" class="message-row" :class="message.role">
            <div class="avatar" :class="message.role">{{ { assistant: '智', user: '我', operator: '人', system: '·' }[message.role] }}</div>
            <div class="message-content">
              <div class="message-label">{{ roleLabel(message) }}</div>
              <div class="bubble">{{ message.text }}</div>
              <span v-if="message.faqStatus && message.faqStatus !== 'not_checked'" class="message-status" :class="message.faqStatus">政策来源：{{ faqStatusLabel(message.faqStatus) }}</span>
              <div v-if="message.citations?.length" class="citation-list">
                <div v-for="citation in message.citations" :key="`${citation.doc_id}-${citation.quote}`" class="citation-card">
                  <div class="citation-heading"><strong>{{ citation.title }}<em v-if="citation.synthetic" class="citation-demo">{{ citation.source_type === 'document' ? '演示资料' : '演示政策' }}</em></strong><span>{{ citation.source_type === 'document' ? `文档版本 ${citation.version_id?.slice(0, 8)}` : citation.version }}<template v-if="citation.content_version"> · 内容版本 {{ citation.content_version }}</template></span></div>
                  <blockquote>{{ citation.quote }}</blockquote>
                  <small>{{ citation.source }} · {{ citation.doc_id }}</small>
                </div>
              </div>
            </div>
          </div>
          <button v-if="hasMoreHistory" class="history-more quiet-button" :disabled="currentLoading || streaming" @click="conversations.refreshCurrent({ append: true })">{{ currentLoading ? '正在读取…' : '继续载入本会话历史' }}</button>

          <CustomerRefundForms v-if="profile?.role === 'CUSTOMER' && threadId" :thread="threadId"
            :latest-event="humanEvents.at(-1)?.seq" :pending="Boolean(approval)" :busy="busy || readOnly"
            @prepared="conversations.refreshCurrent({ quiet: true })"
            @review-changed="conversations.refreshCurrent({ quiet: true })" />

          <div v-if="streaming || remoteRunning" class="typing-indicator"><span></span><span></span><span></span><small>{{ streaming ? 'Agent 正在执行' : '服务端仍在处理中，正在同步状态' }}</small></div>
        </div>

        <div v-if="approval" class="action-zone">
          <div class="approval-card">
            <div class="approval-topline"><span class="approval-icon" aria-hidden="true">{{ previewStatus === 'ELIGIBLE' ? '✓' : '·' }}</span><div><strong>{{ approvalTitle }}</strong></div></div>
            <dl class="approval-facts">
              <div><dt>模拟退款金额 · 业务预检只读</dt><dd class="approval-amount">¥{{ Number(approval.amount).toFixed(2) }}</dd></div>
              <div><dt>订单号</dt><dd>{{ approval.order_id }}</dd></div>
              <div><dt>商品</dt><dd>{{ approval.item }}</dd></div>
            </dl>
            <p v-if="previewStatus === 'ELIGIBLE'" class="approval-consequence">确认时将复验退款资格，通过后提交客服审核，不发生真实转账。</p>
            <p class="approval-validity" :class="{ unavailable: !canConfirm }" role="status">{{ approvalNotice }}</p>
            <p v-if="approval.rule" class="approval-validity">{{ approval.rule }}</p>
            <p v-if="approvalState?.complaint_pending" class="approval-validity">投诉待办理。退款预检取得确定结果后继续处理你已授权的投诉。</p>
            <div class="form-grid">
              <label class="full-width">退款原因<el-input v-model="refundReason" :disabled="terminalPreview" maxlength="60" show-word-limit /></label>
              <label class="full-width">补充说明<el-input v-model="refundNotes" :disabled="terminalPreview" type="textarea" :rows="2" maxlength="200" show-word-limit /></label>
            </div>
            <div class="approval-actions">
              <el-button :disabled="busy || readOnly" @click="resume('cancel')">{{ terminalPreview ? '结束确认' : '取消申请' }}</el-button>
              <el-button type="primary" :disabled="!canConfirm" @click="resume('confirm')">确认并提交模拟申请</el-button>
            </div>
          </div>
        </div>

        <div class="composer-area">
          <div v-if="profile && threadId" class="handoff-controls">
            <template v-if="inReception">
              <strong>{{ reception.status === 'WAITING' ? '等待坐席接入' : '人工接待中' }}</strong>
              <span v-if="!roomConnected">连接中…</span><span v-if="sendingHuman">发送中…</span>
              <button v-if="reception.status === 'WAITING'" class="quiet-button" @click="receptionAction(reception.id, 'cancel')">取消等待</button>
            </template>
            <button v-else class="quiet-button" :disabled="busy || readOnly || !!unresolvedOperation" @click="receptionAction(null, 'request')">转人工</button>
          </div>
          <div v-if="!inReception" class="suggestion-row">
            <button class="suggestion-chip" :disabled="!canChat" @click="sendMessage(demoScenario)">{{ demoScenario }}</button>
            <span>示例订单已预置，不会触发真实退款</span>
          </div>
          <div class="composer">
            <el-input v-model="draft" :maxlength="inReception ? 2000 : undefined" :disabled="inReception ? !roomConnected : !canChat" type="textarea" :rows="2" resize="none" :placeholder="inReception ? '发送给人工坐席…' : question ? '补充所需信息…' : '描述你的售后问题…（Enter 发送，Shift + Enter 换行）'" @keydown.enter="submitOnEnter" />
            <el-button type="primary" :disabled="!canSend" :loading="busy" @click="sendMessage()">发送</el-button>
          </div>
        </div>
      </section>

      <aside class="timeline-panel panel" :class="{ collapsed: !timelineOpen }">
        <div class="panel-heading timeline-heading">
          <div><h2>Agent 执行过程</h2><p>可观察业务动作与规则结果</p></div>
          <div class="timeline-heading-actions">
            <label class="switch"><input v-model="techOpen" type="checkbox"><span class="track"></span><span>技术事件</span></label>
            <button class="quiet-button" :aria-expanded="timelineOpen" aria-controls="execution-timeline" @click="timelineOpen = !timelineOpen">{{ timelineOpen ? '收起' : '展开' }}</button>
          </div>
        </div>
        <div v-if="timelineOpen && !techOpen" class="phase-list">
          <div v-for="(phase, index) in phaseProgress" :key="phase.title" class="phase-item" :class="phase.status">
            <span class="phase-rail"><span class="phase-dot">{{ phase.status === 'done' ? '✓' : index + 1 }}</span><span v-if="index < phaseProgress.length - 1" class="phase-line"></span></span>
            <span class="phase-body"><span class="phase-title">{{ phase.title }}</span><span class="phase-desc">{{ phase.status === 'pending' ? '等待中' : phase.status === 'active' ? '进行中' : '已完成' }}</span></span>
          </div>
          <p v-if="!rawEvents.length" class="timeline-empty">发送消息后，这里会按阶段展示处理进度；打开「技术事件」可查看原始事件。</p>
        </div>
        <div v-else-if="timelineOpen" id="execution-timeline" class="timeline-scroll"
          role="region" aria-label="技术事件时间线" tabindex="0">
          <div v-for="(event, index) in events" :key="event.id || event.event_id || event.sequence || index" class="timeline-item" :class="event.type">
            <div class="timeline-rail"><span class="timeline-dot"></span><span v-if="index < events.length - 1" class="timeline-line"></span></div>
            <div class="timeline-body">
              <div class="timeline-title-row"><strong>{{ event.title }}</strong><time>{{ event.time }}</time></div>
              <p v-if="event.detail">{{ event.detail }}</p>
              <code class="timeline-event-code">{{ event.type }}</code>
              <div v-if="event.tool" class="tool-pill">{{ event.tool }}</div>
              <div v-if="event.provider" class="provider-pill">{{ event.provider }}<span v-if="event.model"> · {{ event.model }}</span></div>
              <ol v-if="event.plan?.steps?.length" class="plan-steps"><li v-for="(step, stepIndex) in event.plan.steps" :key="step.step_id || stepIndex">{{ toolLabel(step.tool || step.name) }}</li></ol>
              <span v-if="event.status && ['supported', 'partial', 'unsupported', 'verification_error'].includes(event.status)" class="evidence-status" :class="event.status">{{ faqStatusLabel(event.status) }}</span>
              <div v-if="event.candidates.length" class="event-candidates">
                <div v-for="candidate in event.candidates" :key="candidate.doc_id" class="candidate-row">
                  <span>{{ candidate.title }} · {{ candidate.version }}</span><small>{{ candidate.doc_id }} · 距离 {{ candidate.distance }}</small>
                </div>
              </div>
              <div v-if="event.evidence.length" class="event-evidence-list">
                <div v-for="evidence in event.evidence" :key="`${evidence.doc_id}-${evidence.quote}`" class="event-evidence">
                  <strong>{{ evidence.title }}</strong><blockquote>{{ evidence.quote }}</blockquote>
                </div>
              </div>
            </div>
          </div>
          <div v-if="!events.length" class="timeline-empty">执行工具、规则校验与确认状态会显示在这里。</div>
        </div>
        <div v-if="timelineOpen" class="timeline-footnote"><span class="footnote-shield">◈</span>只展示可验证的业务事件，不展示模型隐藏推理内容。</div>
      </aside>
    </section>

  <template v-else-if="activeView === 'tickets'">
  <nav v-if="isStaff" v-glide="staffTab" class="staff-sections" aria-label="坐席工作区"><button v-for="section in sections" :key="section.id" :aria-pressed="staffTab === section.id" @click="changeSection(section.id)"><component :is="section.icon"/>{{ section.label }}<span v-if="section.id === 'inbox' && pendingRooms.length" :key="pendingIds" class="waiting-badge" aria-hidden="true">{{ pendingRooms.length }}</span></button>
    <span role="status" class="sr-queue">{{ pendingRooms.length ? pendingRooms.length + ' 位客户等待接入' : '暂无待接入客户' }}</span></nav>
  <AddressReview v-if="staffTab === 'address'" />
  <ShopProductDesk v-else-if="staffTab === 'products'" :media-enabled="profile.media_enabled" />
  <KnowledgeLibrary staff :documents-enabled="profile.documents_enabled" v-else-if="staffTab === 'knowledge'" :shop="profile.shop_id" />
  <section v-else v-refresh="staffTab" class="tickets-layout" :class="{'work-orders': staffTab === 'ticket', 'mobile-detail': mobileDetail, 'review-only': staffTab === 'review'}">
    <aside v-if="staffTab !== 'review'" class="panel ticket-queue">
      <section v-if="isStaff && staffTab === 'inbox'" class="handoff-queue">
        <h2>接待队列</h2>
        <p v-if="waitingRooms.length">{{ pendingRooms.length }} 位客户等待接入</p>
        <p v-if="!waitingRooms.length">暂无等待接入的客户</p>
        <article v-for="item in waitingRooms" :key="item.id">
          <small>{{ item.status === 'WAITING' ? '待接入' : '我接待中' }} · {{ tickets.find(t => t.ticket_id === item.ticket_id)?.order_id || item.ticket_id }}</small>
          <strong>{{ item.goals.join(' · ') }}</strong>
          <time>{{ formatDate(item.created_at) }}</time>
          <p v-if="item.latest_note">{{ item.latest_note }}</p>
          <button class="quiet-button" :class="{'claim-now':item.status === 'WAITING'}" :disabled="changingRoom" @click="receptionAction(item.id, 'claim')">{{ item.status === 'ACTIVE' ? '打开聊天' : '接入' }}</button>
        </article>
      </section>
      <template v-if="staffTab === 'ticket'">
      <div class="panel-heading ticket-queue-heading">
        <div><h1>工单列表</h1><p>{{ openTicketCount }} 项待办 · 共 {{ tickets.length }} 项</p></div>
        <button class="quiet-button" :disabled="ticketsLoading" @click="refreshTickets">刷新</button>
      </div>
      <nav v-if="isStaff" aria-label="按工单状态筛选" class="ticket-tabs">
        <button v-for="status in ['全部','待处理','处理中','已处理']" :key="status" :aria-pressed="ticketFilter === status" @click="filterTickets(status)">{{ status }}</button>
      </nav>
      <div v-if="ticketsError" class="ticket-state-message error-message">{{ ticketsError }}</div>
      <div v-else-if="ticketsLoading && !tickets.length" class="ticket-state-message">正在读取工单…</div>
      <div v-else-if="!tickets.length" class="ticket-state-message">暂无工单。用户明确投诉或需要人工协助后，工单会出现在这里。</div>
      <p v-else-if="!visibleTickets.length" class="ticket-state-message">此状态下没有工单。</p>
      <button
        v-for="ticket in visibleTickets"
        :aria-current="selectedTicketId === ticket.ticket_id ? 'true' : undefined"
        :key="ticket.ticket_id"
        class="ticket-row"
        :class="{ selected: selectedTicketId === ticket.ticket_id }"
        @click="openTicket(ticket.ticket_id)"
      >
        <div class="ticket-row-top"><span class="ticket-type">{{ ticket.type }}</span><span class="ticket-priority" :class="ticket.priority === '高' ? 'priority-high' : ''">{{ ticket.priority }}优先级</span></div>
        <strong>{{ ticket.customer_goal }}</strong>
        <div class="ticket-row-bottom"><span class="ticket-status" :class="ticketStatusClasses[ticket.status]">{{ ticket.status }}</span><span>{{ ticket.ticket_id }}</span></div>
      </button>
      </template>
    </aside>

    <section class="panel ticket-detail">
      <button v-if="isStaff && mobileDetail" class="staff-back" @click="mobileDetail=false"><ArrowLeft/>返回{{ staffTab === 'ticket' ? '工单列表' : '接待队列' }}</button>
      <div v-if="staffTab === 'review'">
        <RefundReviewDesk v-if="profile?.role === 'AGENT'" />
      </div>
      <div v-show="staffTab !== 'review'" class="ticket-detail-body">
      <section v-if="staffTab === 'inbox' && reception && inReception" id="current-reception" class="operator-chat" v-refresh="reception.id">
        <header class="room-bar"><div><h2>与客户对话</h2><small>{{ roomConnected ? '已连接' : '连接中…' }}</small></div>
          <button class="quiet-button" @click="roomTools.showModal()">会话详情</button>
          <button class="end-room quiet-button" :disabled="changingRoom" @click="receptionAction(reception.id,'end')">结束接待</button></header>
        <dialog ref="roomTools" :key="reception.id" class="room-tools" aria-label="会话详情">
          <header><h2>会话详情</h2><button class="quiet-button" @click="roomTools.close()">关闭</button></header>
        <section class="tools-group"><h3>订单与售后</h3><div class="tools-actions">
          <button class="quiet-button" type="button" @click="loadReceptionFacts">核对订单与物流</button>
          <button class="quiet-button" :disabled="sendingRefundForm || reception.status !== 'ACTIVE'" @click="sendRefundForm()">发送退款表单</button></div>
        <p v-if="receptionFacts">{{ receptionFacts.order_id }} · {{ receptionFacts.item }} ·
          ¥{{ receptionFacts.paid_amount }} · {{ receptionFacts.decision_message }}</p>
        <button v-for="form in openRefundForms" :key="form.form_id" class="quiet-button" type="button"
          :disabled="sendingRefundForm" @click="withdrawRefundForm(form)">撤回退款表单 · {{ form.order_id }}</button>
        </section>
        <section class="tools-group"><h3>接待记录</h3>
          <article v-for="ticket in handoffContext" :key="ticket.ticket_id"><strong>{{ ticket.customer_goal }}</strong>
            <p>{{ ticket.facts }}</p><p>{{ ticket.completed_actions }}</p>
            <p v-for="(line, index) in ticket.conversation" :key="index">{{ line.role }} · {{ line.content }}</p></article>
        </section></dialog>
        <ul ref="roomMessages" v-arrival:room="receptionMessages.length" aria-label="人工接待消息" aria-live="polite"><li v-for="event in receptionMessages" :key="event.key" :class="event.sender_role">
          <strong>{{ event.sender_name }}</strong><ChatAttachment v-if="event.photoUrl" :src="event.photoUrl" /><template v-else> {{ event.content }}</template>
        </li></ul>
        <aside v-if="assistCard" class="live-assist" aria-label="坐席辅助" aria-live="polite">
          <div class="assist-label">
            <strong>{{ assistCard.mock ? '模拟 AI 建议' : 'AI 建议' }} · 仅你可见</strong>
            <button type="button" class="quiet-button" @click="dismissAssist">忽略</button>
          </div>
          <p>{{ assistCard.message }}</p>
          <div class="assist-actions">
            <small v-if="assistCard.order_id">订单 {{ assistCard.order_id }}</small>
            <button v-if="assistCard.action === 'SEND_REFUND_FORM'" class="primary-button" type="button"
              :disabled="sendingRefundForm || !roomConnected" @click="sendRefundForm(assistCard)">发送退款表单</button>
            <button v-if="['CHECK_ORDER','SEND_REFUND_FORM'].includes(assistCard.action)" class="quiet-button"
              type="button" @click="roomTools.showModal(); loadReceptionFacts()">核对订单与物流</button>
          </div>
        </aside>
        <form @submit.prevent="handoff.send(operatorDraft) && (operatorDraft = '')">
          <input ref="replyField" v-model="operatorDraft" aria-label="回复客户" maxlength="2000" placeholder="回复客户…" />
          <button class="primary-button" :disabled="!roomConnected || sendingHuman || !operatorDraft.trim()">发送回复</button>
        </form>
      </section>
      <div v-else-if="staffTab === 'inbox'" class="staff-welcome"><Headset/><h2>选择要接待的客户</h2><p>从队列接入后，即可查看咨询记录并回复。</p></div>
      <template v-if="staffTab === 'ticket' && selectedTicket">
        <header class="panel-heading ticket-detail-heading">
          <div>
            <div class="ticket-kicker">{{ selectedTicket.ticket_id }} · {{ selectedTicket.type }} · {{ selectedTicket.priority }}优先级</div>
            <h1>{{ selectedTicket.customer_goal }}</h1>
            <p>顾客 {{ selectedTicket.user_id }}<template v-if="selectedTicket.order_id">　订单 {{ selectedTicket.order_id }}</template>　创建于 {{ formatDate(selectedTicket.created_at) }}</p>
            <p v-if="selectedTicket.previous_ticket_id">关联前单 {{ selectedTicket.previous_ticket_id }}</p>
          </div>
          <span class="ticket-status" :class="ticketStatusClasses[selectedTicket.status]">{{ selectedTicket.status }}</span>
        </header>
        <div v-refresh="selectedTicketId" class="ticket-detail-content">
          <div class="handover">
            <h2>建单交接</h2>
            <dl>
              <dt>待核实</dt><dd>{{ selectedTicket.unresolved_issues || '未记录' }}</dd>
              <dt>建议下一步</dt><dd>{{ selectedTicket.next_action || '联系顾客核实诉求' }}</dd>
              <dt>业务事实</dt><dd>{{ selectedTicket.facts || '暂未查询' }}</dd>
              <dt>已完成</dt><dd>{{ selectedTicket.completed_actions || '已记录顾客诉求' }}</dd>
            </dl>
          </div>
          <section v-if="ticketSupplements.length" class="ticket-supplements" aria-labelledby="ticket-supplements-title">
            <h2 id="ticket-supplements-title">后续补充记录</h2>
            <article v-for="record in ticketSupplements" :key="record.supplement_id" class="summary-card">
              <div class="supplement-heading">
                <strong>{{ record.customer_goal || '补充处理记录' }}</strong>
                <time>{{ formatDate(record.created_at) }}</time>
              </div>
              <ul v-if="record.facts?.length" class="supplement-facts">
                <li v-for="(fact, index) in record.facts" :key="index">
                  {{ fact.summary }}
                  <small v-if="fact.source">{{ toolLabel(fact.source) }} · {{ formatDate(fact.obtained_at) }}</small>
                </li>
              </ul>
              <p v-if="record.completed_actions?.length">已完成 {{ record.completed_actions.join('、') }}</p>
              <p v-if="record.unresolved_issues?.length">待核查 {{ record.unresolved_issues.join('、') }}</p>
              <p v-if="record.next_action">建议下一步 {{ record.next_action }}</p>
            </article>
          </section>
          <div v-if="selectedTicket.resolution?.conclusion" class="summary-card">
            <strong>工单处理结论</strong><p>{{ selectedTicket.resolution.conclusion }}</p>
            <p v-if="selectedTicket.resolution.internal_note">内部备注 · {{ selectedTicket.resolution.internal_note }}</p>
          </div>
          <TicketAssistant v-if="isStaff && nextTicketStatus === '已处理'"
            :key="selectedTicketId + selectedTicket.updated_at + ticketSupplements.length"
            :ticket="selectedTicket" v-model:conclusion="ticketConclusion" v-model:note="ticketInternalNote" />
          <footer class="ticket-actions">
            <span>更新于 {{ formatDate(selectedTicket.updated_at) }}</span>
            <button v-if="nextTicketStatus" class="primary-button"
              :disabled="savingTicket || Boolean(profile && nextTicketStatus === '已处理' && !ticketConclusion.trim())"
              @click="advanceTicket">{{ nextTicketStatus === '处理中' ? '开始处理' : '标记已处理' }}</button>
          </footer>
        </div>
      </template>
      <div v-else-if="staffTab === 'ticket'" class="ticket-detail-empty">
        <div class="empty-mark">工</div>
        <h2>{{ ticketsError ? '工单暂不可用' : '选择一项工单' }}</h2>
        <p v-if="ticketsError">{{ ticketsError }}</p>
        <p>顾客明确要求投诉或人工协助后才会登记工单。</p>
        <button v-if="!profile && threadId && rawEvents.some(e => e.tool === 'create_ticket' && businessReceipt(e))" class="quiet-button" @click="openConversation(threadId)">查看有工单回执的会话</button>
        <button v-else-if="!profile" class="quiet-button" @click="activeView = 'chat'; historyOpen = true">查看历史会话</button>
        <a v-else-if="reception && inReception" href="#current-reception">查看当前工单接待会话</a>
        <button v-else class="quiet-button" :disabled="ticketsLoading" @click="refreshTickets">刷新工单队列</button>
      </div>
      </div>
    </section>
  </section>

  </template>
  <KeepAlive><FaqMaintenance v-if="activeView === 'faqs'" /></KeepAlive>

    <footer v-if="!isStaff" class="page-footer"><span>毕业设计最小验证原型</span><span>前端 → Java 业务 API → Python LangGraph → Java 业务工具</span></footer>
  </main>
</template>

<style scoped>
.handoff-controls,.operator-chat header,.operator-chat form {display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.handoff-controls {margin-bottom:8px}
.handoff-queue,.operator-chat {padding:16px 18px;border-bottom:1px solid var(--border)}
.handoff-queue h2 {margin:0 0 6px;font-size:15px}
.handoff-queue p {margin:0 0 8px;color:var(--text-2);font-size:var(--fs-xs)}
.handoff-queue article {padding:10px 0;display:flex;align-items:center;gap:10px;flex-wrap:wrap;border-top:1px solid var(--border);font-size:var(--fs-sm)}
.handoff-queue article strong {color:var(--text-1)}
.handoff-queue article time {color:var(--text-2);font-size:var(--fs-xs)}
.operator-chat header h2 {margin:0;font-size:15px}
.operator-chat > p {color:var(--text-2);font-size:var(--fs-sm);line-height:1.7}
.operator-chat ul {max-height:240px;overflow:auto;list-style:none;padding:0;margin:10px 0;display:flex;flex-direction:column;gap:8px}
.operator-chat li {padding:9px 12px;border:1px solid var(--border);border-radius:10px;background:var(--surface-2);overflow-wrap:anywhere;white-space:pre-wrap;font-size:var(--fs-sm);line-height:1.7}
.operator-chat li strong {display:block;margin-bottom:3px;color:var(--text-2);font-size:var(--fs-xs)}
.operator-chat input {flex:1;min-width:0;padding:9px 12px;border:1px solid var(--border-strong);border-radius:10px;font-size:var(--fs-sm)}
.operator-chat input:focus {border-color:var(--primary);box-shadow:0 0 0 3px rgba(59,110,246,.12)}
.operator-chat details {margin:10px 0;font-size:var(--fs-sm);color:var(--text-2)}
.operator-chat details article {padding:8px 0;border-top:1px solid var(--border)}
.message-row.system .bubble {background:var(--surface-2);color:var(--text-2)}
.message-row.operator .bubble {background:var(--success-soft);border-color:var(--success-border);color:var(--text-1)}

.staff-shell {max-width:1440px;background:var(--night-page, #f7f7f5);color:var(--night-text, #222621);--primary:var(--night-accent, #a43b30);--primary-soft:var(--night-tint, #f8eae5);--border:var(--night-edge, #e3e4df);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}
.staff-shell .primary-button{background:#a43b30;color:white}
.staff-sections{display:flex;flex-wrap:wrap;align-self:flex-start;gap:2px;background:var(--night-raised, #eaeae7);padding:4px;border-radius:12px}
.staff-sections button,.staff-back{display:inline-flex;align-items:center;gap:7px;padding:0 16px;min-height:42px;white-space:nowrap;background:transparent;border:0;border-radius:9px;color:inherit;cursor:pointer}
.staff-sections svg,.staff-back svg{width:17px}.staff-sections button[aria-pressed=true]{background:var(--night-panel, white);box-shadow:0 1px 4px #151c201a;font-weight:650}
.staff-shell .panel{border-radius:16px;background:var(--night-panel, white)}.staff-shell .tickets-layout{grid-template-columns:minmax(255px,1fr) minmax(0,2.3fr)}
.staff-shell .review-only{grid-template-columns:1fr}.staff-welcome{margin:auto;text-align:center;padding:48px 16px;color:var(--night-muted, #68706a)}.staff-welcome svg{width:36px;color:var(--night-accent, #a43b30)}.staff-welcome h2{font-size:20px;color:var(--night-text, #272c28)}
.staff-shell .handoff-queue{padding:20px}.staff-shell .handoff-queue article{display:grid;grid-template-columns:1fr auto}.handoff-queue article small,.handoff-queue article p{grid-column:1/-1}.handoff-queue article button{justify-self:start}
.staff-shell .operator-chat{display:flex;flex-direction:column;padding:20px;min-height:430px;gap:8px}.operator-chat ul{flex:1;min-height:110px;max-height:42vh}.operator-chat li{align-self:flex-start;max-width:86%}.operator-chat li.AGENT{align-self:flex-end;background:var(--night-tint, #f8eae5)}.operator-chat li.SYSTEM{align-self:center;color:var(--night-muted, #69706b);background:transparent;border:0}.operator-chat li.SYSTEM strong{display:none}
.staff-shell .operator-chat details{margin:0;padding:8px 0;border-bottom:1px solid var(--border)}.operator-chat summary{cursor:pointer}.operator-chat .end-room{align-self:flex-end}.staff-back{display:none}
@media(max-width:760px){.staff-shell .tickets-layout{display:block;min-height:0}.staff-shell .ticket-queue{min-height:0;max-height:none}.staff-shell .ticket-detail{min-height:0}.staff-shell .tickets-layout:not(.mobile-detail):not(.review-only) .ticket-detail,.staff-shell .mobile-detail .ticket-queue{display:none}.staff-back{display:inline-flex}.staff-shell .operator-chat{padding:12px}.staff-sections{align-self:stretch}.staff-sections button{flex:1;justify-content:center;padding:0 7px}}

.waiting-badge,.staff-shell .claim-now{color:white;background:#ad392f;border-color:#ad392f;animation:queue-pulse 1.6s ease-out 3}
.waiting-badge{min-width:21px;height:21px;padding:0 5px;border-radius:12px;display:inline-grid;place-items:center;font-size:12px;font-weight:700;font-variant-numeric:tabular-nums}
.staff-shell .claim-now:hover{background:#8e2d24;color:white}
@keyframes queue-pulse{0%,100%{box-shadow:0 0 0 0 transparent}40%{box-shadow:0 0 0 4px #b9433428,0 0 12px #b9433430}}
@media(prefers-reduced-motion:reduce){.waiting-badge,.staff-shell .claim-now{animation:none}}
.sr-queue{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.staff-inbox{height:100dvh;min-height:0}
.staff-inbox .topbar,.staff-inbox .staff-sections,.staff-inbox .staff-back{flex-shrink:0}
.staff-inbox .tickets-layout{min-height:0;grid-template-rows:minmax(0,1fr);overflow:hidden}
.staff-inbox .ticket-queue,.staff-inbox .ticket-detail{min-height:0;height:100%;max-height:none}
.staff-inbox .ticket-queue{overflow-y:auto}
.staff-inbox .ticket-detail-body{overflow:hidden}
.staff-inbox .operator-chat{flex:1;min-height:0;gap:0;padding:0;border:0;overflow:hidden}
.staff-inbox .room-bar{padding:12px 16px;border-bottom:1px solid var(--border);flex:0 0 auto}
.room-bar>div{margin-right:auto}.room-bar small{color:var(--night-muted, #52665a)}
.staff-inbox .end-room{align-self:center}
.staff-inbox .operator-chat ul{min-height:0;max-height:none;margin:0;padding:16px;overflow-y:auto;background:var(--night-page, #f8f8f6)}
.live-assist{flex:none;padding:10px 16px;background:var(--night-tint,#f8eae5);border-top:1px solid var(--border);font-size:var(--fs-sm)}
.assist-label,.assist-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.assist-label{justify-content:space-between}
.live-assist p{margin:4px 0;line-height:1.6}
.live-assist small{margin-right:auto;color:var(--text-2);overflow-wrap:anywhere}
.live-assist button{min-height:32px;padding:4px 10px}
.staff-inbox .operator-chat form{flex:0 0 auto;margin:0;padding:12px 16px max(12px,env(safe-area-inset-bottom));border-top:1px solid var(--border);background:var(--night-panel, white)}
.room-tools{width:min(450px,94vw);max-height:80dvh;overflow:auto;border:1px solid var(--border);border-radius:16px;padding:20px;color:inherit}
.room-tools::backdrop{background:#19201955}.room-tools header{justify-content:space-between}
.tools-group{border-top:1px solid var(--border);margin-top:16px;padding-top:12px}.tools-group h3{margin:0 0 10px;font-size:15px}
.tools-actions{display:flex;flex-wrap:wrap;gap:8px}.tools-group p{overflow-wrap:anywhere;line-height:1.55}
@media(max-width:760px){.staff-inbox .room-bar,.staff-inbox .operator-chat form{padding:8px 12px}.room-tools{margin:auto auto 0;width:100%;border-radius:16px 16px 0 0}}
.staff-avatar-button{display:inline-flex;align-items:center;gap:8px}
.staff-avatar-dialog{width:min(420px,calc(100% - 32px));box-sizing:border-box;border:1px solid var(--night-edge, #e3e4df);border-radius:16px;padding:18px;color:var(--night-text, #222621);background:var(--night-panel, white)}
.staff-avatar-dialog::backdrop{background:#22262170}
.staff-avatar-dialog header{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:16px}
.staff-avatar-dialog h2{margin:0;font-size:1.125rem}
</style>
