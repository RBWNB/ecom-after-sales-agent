<script setup>
import { computed, nextTick, ref } from 'vue'
import { ElMessage } from 'element-plus'

const threadId = ref('')
const draft = ref('')
const busy = ref(false)
const messages = ref([
  {
    role: 'assistant',
    text: '你好，我是售后智能客服。你可以描述订单、物流、退款或投诉问题。演示订单已绑定到当前会话。',
    citations: [],
  },
])
const events = ref([
  { type: 'system', title: '会话已就绪', detail: 'Java 注入演示用户与订单上下文', time: new Date().toLocaleTimeString() },
])
const approval = ref(null)
const transcript = ref(null)
const refundReason = ref('')
const refundNotes = ref('')
const activeView = ref('chat')
const tickets = ref([])
const ticketsLoading = ref(false)
const ticketsError = ref('')
const selectedTicketId = ref('')

const canSend = computed(() => draft.value.trim().length > 0 && !busy.value && !approval.value)
const selectedTicket = computed(() => tickets.value.find((ticket) => ticket.ticket_id === selectedTicketId.value) || null)
const openTicketCount = computed(() => tickets.value.filter((ticket) => ticket.status !== '已处理').length)
const nextTicketStatus = computed(() => {
  if (selectedTicket.value?.status === '待处理') return '处理中'
  if (selectedTicket.value?.status === '处理中') return '已处理'
  return ''
})

const eventLabels = {
  agent_started: 'Agent 开始处理',
  route_plan: '识别处理路径',
  business_check_planned: '计划业务核验',
  search_faq_started: '检索售后政策',
  search_faq_result: 'FAQ 检索结果',
  evidence_check_result: '核验政策证据',
  business_check_completed: '业务核验完成',
  business_check_failed: '业务核验失败',
  business_check_tool_scheduled: '补齐必需业务工具',
  model_step: '模型适配层',
  tool_start: '调用业务工具',
  tool_result: '工具返回结果',
  rule_result: '业务规则校验',
  approval_required: '等待用户确认',
  approval_decision: '收到确认决定',
  refund_cancelled: '已取消退款',
  assistant_message: '客服答复',
  done: '本轮执行结束',
  error: '执行异常',
}

function addEvent(event) {
  if (event.type === 'agent_started' && event.thread_id) threadId.value = event.thread_id
  if (event.type === 'approval_required') {
    approval.value = event.refund_draft
    refundReason.value = event.refund_draft?.reason ?? ''
    refundNotes.value = event.refund_draft?.notes ?? ''
  }
  if (event.type === 'assistant_message' && event.content) {
    messages.value.push({
      role: 'assistant',
      text: event.content,
      faqStatus: event.faq_status,
      citations: event.citations || [],
    })
  }
  if (event.type === 'error') ElMessage.error(event.message || 'Agent 执行失败')

  const routeSummary = event.type === 'route_plan'
    ? `政策检索：${event.faq_query_required ? '需要' : '不需要'}；Java 核验：${event.business_check_required ? (event.required_business_tools || []).join(' → ') : '不需要'}`
    : ''
  const statusSummary = event.type === 'evidence_check_result'
    ? `证据等级：${faqStatusLabel(event.status)}${event.unsupported_aspects?.length ? `；未覆盖：${event.unsupported_aspects.join('、')}` : ''}`
    : ''
  const detail = event.summary
    || routeSummary
    || statusSummary
    || (event.type === 'model_step' ? `${event.provider} · ${event.model} · ${event.action}` : '')
    || (event.type === 'rule_result' ? event.summary : '')
    || (event.type === 'approval_decision' ? event.summary : '')
    || (event.type === 'done' ? (event.interrupted ? '工作流已暂停等待人工确认' : '图状态已保存') : '')
    || (event.type === 'error' ? event.message : '')
    || ''
  events.value.push({
    type: event.type,
    title: eventLabels[event.type] || event.type,
    detail,
    tool: event.tool,
    status: event.status,
    candidates: event.candidates || [],
    evidence: event.evidence || [],
    unsupportedAspects: event.unsupported_aspects || [],
    provider: event.provider,
    model: event.model,
    time: new Date(event.timestamp || Date.now()).toLocaleTimeString(),
  })
  nextTick(() => {
    if (transcript.value) transcript.value.scrollTop = transcript.value.scrollHeight
  })
}

function faqStatusLabel(status) {
  return ({
    supported: '有来源支持',
    partial: '部分支持',
    unsupported: '来源未支持',
    verification_error: '核验暂不可用',
    not_checked: '未检索',
  })[status] || status || '未检索'
}

async function consumeEvents(response) {
  if (!response.ok || !response.body) {
    const detail = await response.text()
    throw new Error(detail || `请求失败 (${response.status})`)
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const frames = buffer.split('\n\n')
    buffer = frames.pop() || ''
    for (const frame of frames) {
      const data = frame.split('\n').filter((line) => line.startsWith('data:')).map((line) => line.slice(5).trim()).join('\n')
      if (!data) continue
      try { addEvent(JSON.parse(data)) } catch { /* Ignore malformed stream frames. */ }
    }
  }
}

async function sendMessage(text = draft.value) {
  const content = text.trim()
  if (!content || busy.value || approval.value) return
  messages.value.push({ role: 'user', text: content })
  draft.value = ''
  busy.value = true
  try {
    const response = await fetch('/api/agent/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: content, thread_id: threadId.value || undefined }),
    })
    await consumeEvents(response)
  } catch (error) {
    ElMessage.error(error.message || '无法连接 Java 业务服务')
    events.value.push({ type: 'error', title: '连接失败', detail: error.message, time: new Date().toLocaleTimeString() })
  } finally {
    busy.value = false
  }
}

async function resume(action) {
  if (!approval.value || busy.value) return
  busy.value = true
  const body = { thread_id: threadId.value, action }
  if (action === 'confirm') {
    body.reason = refundReason.value.trim()
    body.notes = refundNotes.value.trim()
    messages.value.push({ role: 'user', text: `已确认退款申请：${body.reason}` })
  } else {
    messages.value.push({ role: 'user', text: '取消了本次退款申请。' })
  }
  approval.value = null
  try {
    const response = await fetch('/api/agent/resume', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    await consumeEvents(response)
  } catch (error) {
    ElMessage.error(error.message || '恢复 Agent 工作流失败')
    events.value.push({ type: 'error', title: '恢复失败', detail: error.message, time: new Date().toLocaleTimeString() })
  } finally {
    busy.value = false
  }
}

function submitOnEnter(event) {
  if (!event.shiftKey) {
    event.preventDefault()
    sendMessage()
  }
}

const demoScenario = '快递没收到，帮我退款并投诉'

async function openTickets() {
  activeView.value = 'tickets'
  await refreshTickets()
}

async function refreshTickets() {
  ticketsLoading.value = true
  ticketsError.value = ''
  try {
    const response = await fetch('/api/tickets')
    if (!response.ok) throw new Error(`工单读取失败 (${response.status})`)
    tickets.value = await response.json()
    if (!tickets.value.some((ticket) => ticket.ticket_id === selectedTicketId.value)) {
      selectedTicketId.value = tickets.value[0]?.ticket_id || ''
    }
  } catch (error) {
    ticketsError.value = error.message || '暂时无法读取工单'
  } finally {
    ticketsLoading.value = false
  }
}

async function advanceTicket() {
  if (!selectedTicket.value || !nextTicketStatus.value) return
  try {
    const response = await fetch(`/api/tickets/${encodeURIComponent(selectedTicket.value.ticket_id)}/status`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: nextTicketStatus.value }),
    })
    const result = await response.json()
    if (!response.ok) throw new Error(result.message || `状态更新失败 (${response.status})`)
    const index = tickets.value.findIndex((ticket) => ticket.ticket_id === result.ticket_id)
    if (index >= 0) tickets.value[index] = result
  } catch (error) {
    ElMessage.error(error.message || '工单状态更新失败')
  }
}
</script>

<template>
  <main class="page-shell">
    <header class="topbar">
      <div class="brand-lockup">
        <div class="brand-mark">售</div>
        <div>
          <div class="brand-title">售后智能客服</div>
          <div class="brand-subtitle">LangGraph 多工具 Agent 可行性 Demo</div>
        </div>
      </div>
    <nav class="surface-nav" aria-label="工作台">
      <button :class="{ active: activeView === 'chat' }" @click="activeView = 'chat'">客户聊天</button>
      <button :class="{ active: activeView === 'tickets' }" @click="openTickets">
        坐席工单<span v-if="openTicketCount" class="nav-count">{{ openTicketCount }}</span>
      </button>
    </nav>
      <div class="topbar-meta">
        <el-tag type="success" effect="light" round>模拟业务数据</el-tag>
        <span class="order-chip">订单 OD20261015001</span>
      </div>
    </header>

  <section v-if="activeView === 'chat'" class="workspace-grid">
      <section class="chat-panel panel">
        <div class="panel-heading chat-heading">
          <div>
            <h1>售后服务</h1>
            <p>描述问题后，Agent 会查询业务工具并展示执行事件。</p>
          </div>
          <span class="online-indicator"><i></i>演示会话</span>
        </div>

        <div ref="transcript" class="transcript">
          <div v-for="(message, index) in messages" :key="index" class="message-row" :class="message.role">
            <div class="avatar" :class="message.role">{{ message.role === 'assistant' ? '智' : '我' }}</div>
            <div class="message-content">
              <div class="message-label">{{ message.role === 'assistant' ? '售后 Agent' : '你' }}</div>
              <div class="bubble">{{ message.text }}</div>
              <span v-if="message.faqStatus && message.faqStatus !== 'not_checked'" class="message-status" :class="message.faqStatus">政策来源：{{ faqStatusLabel(message.faqStatus) }}</span>
              <div v-if="message.citations?.length" class="citation-list">
                <div v-for="citation in message.citations" :key="`${citation.doc_id}-${citation.quote}`" class="citation-card">
                  <div class="citation-heading"><strong>{{ citation.title }}</strong><span>{{ citation.version }}</span></div>
                  <blockquote>{{ citation.quote }}</blockquote>
                  <small>{{ citation.source }} · {{ citation.doc_id }}</small>
                </div>
              </div>
            </div>
          </div>

          <div v-if="approval" class="approval-card">
            <div class="approval-topline"><span class="approval-icon">✓</span><div><strong>退款申请待确认</strong><small>Java 已完成规则预检；确认后才会创建模拟申请</small></div></div>
            <div class="form-grid">
              <label>订单号<input :value="approval.order_id" readonly /></label>
              <label>商品<input :value="approval.item" readonly /></label>
              <label>退款原因<el-input v-model="refundReason" maxlength="60" show-word-limit /></label>
              <label>退款金额<input :value="`¥${Number(approval.amount).toFixed(2)}`" readonly /><small>业务规则计算，只读</small></label>
              <label class="full-width">补充说明<el-input v-model="refundNotes" type="textarea" :rows="2" maxlength="200" show-word-limit /></label>
            </div>
            <div class="approval-actions">
              <el-button :disabled="busy" @click="resume('cancel')">取消申请</el-button>
              <el-button type="primary" :disabled="busy || !refundReason.trim()" @click="resume('confirm')">确认并提交模拟申请</el-button>
            </div>
          </div>
          <div v-if="busy" class="typing-indicator"><span></span><span></span><span></span><small>Agent 正在执行</small></div>
        </div>

        <div class="composer-area">
          <div class="suggestion-row">
            <button class="suggestion-chip" :disabled="busy || approval" @click="sendMessage(demoScenario)">{{ demoScenario }}</button>
            <span>示例订单已预置，不会触发真实退款</span>
          </div>
          <div class="composer">
            <el-input v-model="draft" type="textarea" :rows="2" resize="none" placeholder="描述你的售后问题…（Enter 发送，Shift + Enter 换行）" @keydown.enter="submitOnEnter" />
            <el-button type="primary" :disabled="!canSend" :loading="busy" @click="sendMessage()">发送</el-button>
          </div>
        </div>
      </section>

      <aside class="timeline-panel panel">
        <div class="panel-heading timeline-heading">
          <div><h2>Agent 执行过程</h2><p>可观察业务动作与规则结果</p></div>
          <el-tag size="small" effect="plain">{{ events.length }} 个事件</el-tag>
        </div>
        <div class="timeline-scroll">
          <div v-for="(event, index) in events" :key="index" class="timeline-item" :class="event.type">
            <div class="timeline-rail"><span class="timeline-dot"></span><span v-if="index < events.length - 1" class="timeline-line"></span></div>
            <div class="timeline-body">
              <div class="timeline-title-row"><strong>{{ event.title }}</strong><time>{{ event.time }}</time></div>
              <div v-if="event.tool" class="tool-pill">{{ event.tool }}</div>
              <div v-if="event.provider" class="provider-pill">{{ event.provider }}<span v-if="event.model"> · {{ event.model }}</span></div>
              <p v-if="event.detail">{{ event.detail }}</p>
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
          <div v-if="events.length === 1" class="timeline-empty">执行工具、规则校验与确认状态会显示在这里。</div>
        </div>
        <div class="timeline-footnote"><span class="footnote-shield">◈</span>只展示可验证的业务事件，不展示模型隐藏推理内容。</div>
      </aside>
    </section>

  <section v-else class="tickets-layout">
    <aside class="panel ticket-queue">
      <div class="panel-heading ticket-queue-heading">
        <div><h1>坐席待办</h1><p>{{ openTicketCount }} 项待处理或处理中</p></div>
        <button class="quiet-button" :disabled="ticketsLoading" @click="refreshTickets">刷新</button>
      </div>
      <div v-if="ticketsError" class="ticket-state-message error-message">{{ ticketsError }}</div>
      <div v-else-if="ticketsLoading && !tickets.length" class="ticket-state-message">正在读取工单…</div>
      <div v-else-if="!tickets.length" class="ticket-state-message">暂无工单。用户明确投诉或需要人工协助后，工单会出现在这里。</div>
      <button
        v-for="ticket in tickets"
        :key="ticket.ticket_id"
        class="ticket-row"
        :class="{ selected: selectedTicketId === ticket.ticket_id }"
        @click="selectedTicketId = ticket.ticket_id"
      >
        <div class="ticket-row-top"><span class="ticket-type">{{ ticket.type }}</span><span class="ticket-priority" :class="ticket.priority === '高' ? 'priority-high' : ''">{{ ticket.priority }}优先级</span></div>
        <strong>{{ ticket.customer_goal }}</strong>
        <div class="ticket-row-bottom"><span class="ticket-status" :class="ticket.status === '已处理' ? 'done' : ticket.status === '处理中' ? 'progress' : 'pending'">{{ ticket.status }}</span><span>{{ ticket.ticket_id }}</span></div>
      </button>
    </aside>

    <section class="panel ticket-detail">
      <template v-if="selectedTicket">
          <div class="panel-heading ticket-detail-heading">
          <div><div class="ticket-kicker">{{ selectedTicket.ticket_id }} · {{ selectedTicket.type }}</div><h1>{{ selectedTicket.customer_goal }}</h1><p>用户 {{ selectedTicket.user_id }} · 订单 {{ selectedTicket.order_id }} · 创建于 {{ new Date(selectedTicket.created_at).toLocaleString() }} · 以下处理摘要为建单时记录</p></div>
          <button v-if="nextTicketStatus" class="primary-button" @click="advanceTicket">{{ nextTicketStatus === '处理中' ? '开始处理' : '标记已处理' }}</button>
          <span v-else class="ticket-status done">已处理</span>
        </div>
        <div class="ticket-detail-content">
          <div class="ticket-summary-grid">
            <article class="summary-card"><span>业务事实</span><p>{{ selectedTicket.facts || '暂无已查询事实' }}</p></article>
            <article class="summary-card"><span>Agent 已完成</span><p>{{ selectedTicket.completed_actions || '已记录用户售后诉求' }}</p></article>
            <article class="summary-card"><span>建单时未解决事项</span><p>{{ selectedTicket.unresolved_issues || '无' }}</p></article>
            <article class="summary-card next-action-card"><span>建单时建议下一步</span><p>{{ selectedTicket.next_action || '联系用户核实诉求' }}</p></article>
          </div>
          <div class="ticket-meta-strip"><span>优先级：{{ selectedTicket.priority }}</span><span>当前状态：{{ selectedTicket.status }}</span><span>最近更新：{{ new Date(selectedTicket.updated_at).toLocaleString() }}</span></div>
        </div>
      </template>
      <div v-else class="ticket-detail-empty">
        <div class="empty-mark">工</div>
        <h2>{{ ticketsError ? '工单暂不可用' : '选择一项工单' }}</h2>
        <p>{{ ticketsError || '从左侧待办列表打开工单，查看 Agent 已整理的事实与建议操作。' }}</p>
      </div>
    </section>
  </section>

    <footer class="page-footer"><span>毕业设计最小验证原型</span><span>前端 → Java 业务 API → Python LangGraph → Java 业务工具</span></footer>
  </main>
</template>
