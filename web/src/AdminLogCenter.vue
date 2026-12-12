<script setup>
import { vGlide, vRefresh } from './motion.js'
import { onMounted, reactive, ref } from 'vue'
import { portalRequest } from './portalTransport.js'

const tabs = [
  { id: 'logins', label: '登录日志' },
  { id: 'operations', label: '操作日志' },
  { id: 'agent-runs', label: '智能体运行日志' },
]
const columns = {
  logins: [['logged_at', '时间'], ['username', '账号'], ['role', '角色'], ['action', '事件'],
    ['result', '结果'], ['ip_address', '来源 IP'], ['browser', '浏览器'], ['fail_code', '失败原因']],
  operations: [['logged_at', '时间'], ['username', '操作者'], ['role', '角色'], ['module', '模块'],
    ['action', '操作'], ['biz_id', '目标编号'], ['result', '结果'], ['fail_code', '原因']],
  'agent-runs': [['logged_at', '请求时间'], ['username', '账号'], ['thread_id', '会话编号'], ['kind', '请求'],
    ['result', '运行状态'], ['duration_ms', '执行耗时'], ['proxy_ms', '服务端流耗时'],
    ['call_count', '已入库调用'], ['input_tokens', '已知输入 Token'], ['output_tokens', '已知输出 Token'],
    ['log_state', '记录状态']],
  'model-calls': [['logged_at', '开始时间'], ['username', '账号'], ['source', '来源'], ['model_name', '模型'],
    ['call_type', '类型'], ['result', '结果'], ['duration_ms', '调用耗时'], ['input_tokens', '输入 Token'],
    ['output_tokens', '输出 Token'], ['error_code', '错误码']],
}
const labels = {
  CUSTOMER: '客户', AGENT: '坐席', ADMIN: '管理员', SYSTEM: '系统', SUCCESS: '成功', FAILED: '失败',
  LOGIN: '登录', LOGOUT: '退出', INVALID_CREDENTIALS: '账号或口令无效', IDLE: '本段完成',
  PENDING: '执行中', WAITING_APPROVAL: '等待确认', WAITING_USER: '等待补充', UNKNOWN: '结果待核对',
  REJECTED: '请求被拒绝', EXISTING_CONFIRMATION: '沿用已有确认', NOT_ELIGIBLE: '表单预检未通过', INTERRUPTED: '执行中断', NO_CALLS: '无模型调用', MATCHED: '调用数已对齐',
  INCOMPLETE: '尚未对齐', CHAT: '聊天', FOLLOW_UP: '追问回复', CONFIRM: '确认', CANCEL: '取消确认',
  FORM_PREPARE: '人工表单预检', UNLINKED: '未关联', DISCONNECTED: '连接断开', ENDED: '连接已结束',
  ERROR: '代理异常', CREATE_ACCOUNT: '创建账号', ENABLE_ACCOUNT: '启用账号', DISABLE_ACCOUNT: '停用账号',
  READ_LOG_DETAIL: '查看日志详情', PORTAL_HISTORY_READ: '查看对话', CLAIM_HANDOFF: '领取接待',
  END_HANDOFF: '结束接待', REQUEST_HANDOFF: '请求人工', CANCEL_HANDOFF: '取消接待', CREATE_FAQ: '新增 FAQ',
  DELETE_FAQ: '删除 FAQ', RETRY_FAQ_SYNC: '重试 FAQ 同步', AGENT_CHAT: '对话模型',
  EVIDENCE_CHECK: '证据核验', QUERY_EMBEDDING: '查询向量', INDEX_EMBEDDING: '知识索引',
  SEND_REFUND_FORM: '发送退款表单', WITHDRAW_REFUND_FORM: '撤回退款表单', CANCEL_REFUND_FORM: '取消退款表单',
  CREATE_TICKET: '创建工单', CREATE_FOLLOW_UP_TICKET: '新建后续工单', REUSE_TICKET: '复用工单',
  UPDATE_TICKET_STATUS: '推进工单', PREVIEW_REFUND: '退款预检', SUBMIT_REFUND: '提交退款申请',
  ACCOUNT: '账号', SERVICE_TICKET: '工单', HANDOFF: '人工接待', FAQ_DOCUMENT: 'FAQ',
  REFUND_FORM: '退款表单', REFUND_PREVIEW: '退款预检', REFUND_APPLICATION: '退款申请',
  CONVERSATION: '客户对话', LOGIN_LOG: '登录日志', OPERATION_LOG: '操作日志', AGENT_RUN_LOG: '运行日志',
  MODEL_CALL_LOG: '模型调用日志', user_message: '客户消息', assistant_message: '助手答复',
  done: '运行段结束', node_start: '节点开始', node_end: '节点结束', tool_call: '调用工具',
  tool_result: '工具返回', error: '执行错误',
}
const extras = {
  logins: [],
  operations: [['actor_id', '操作者编号'], ['customer_id', '受影响客户'], ['thread_id', '会话编号'], ['request_id', '请求编号']],
  'agent-runs': [['started_at', '执行开始'], ['finished_at', '执行结束'], ['transport', '连接状态'],
    ['provider', '适配器'], ['turn_id', '轮次编号'], ['task_id', '任务编号'], ['error_code', '错误码']],
  'model-calls': [['finished_at', '结束时间'], ['thread_id', '会话编号'], ['turn_id', '轮次编号'],
    ['node_name', '节点'], ['provider', '供应商'], ['call_id', '调用编号']],
}
const tokenFields = ['input_tokens', 'output_tokens']
/* 结果着语义色：成功 / 失败 / 等待或待核对 / 中性，供扫读；文字始终用高对比主文本色。 */
const failedResults = ['FAILED', 'REJECTED', 'INTERRUPTED', 'ERROR']
const successResults = ['SUCCESS', 'IDLE', 'MATCHED']
const waitingResults = ['PENDING', 'WAITING_APPROVAL', 'WAITING_USER', 'UNKNOWN', 'INCOMPLETE', 'NOT_ELIGIBLE']
function resultTone(value) {
  if (failedResults.includes(value)) return 'failed'
  if (successResults.includes(value)) return 'success'
  if (waitingResults.includes(value)) return 'waiting'
  return 'neutral'
}
const PAGE_SIZE = 20
const category = ref('logins')
const filterDefaults = { from: '', to: '', username: '', result: '', role: '', action: '', module: '', biz_id: '', thread_id: '', model_name: '' }
const filters = reactive({ ...filterDefaults })
const activeParams = ref('')
const offset = ref(0)
const rows = ref([])
const more = ref(false)
const summary = ref({})
const busy = ref(false)
const error = ref('')
const sheet = ref(null)
const drawer = ref(false)
const detail = ref(null)
const detailError = ref('')
const detailBusy = ref(false)
const runningCalls = ref([])
const callsMore = ref(false)
const events = ref([])
const eventCursor = ref(0)
const eventsMore = ref(false)
const timelineError = ref('')
const messages = ref([])
const messageCursor = ref(0)
const messagesMore = ref(false)
const showMessages = ref(false)
const day = 86_400_000
let listRequest = 0
let detailRequest = 0

function display(value, field, row = {}) {
  if (field === 'username' && value == null && row.source === 'SYSTEM') return '系统'
  if (field === 'username' && value == null && row.module) return row.role === 'SYSTEM' ? '系统' : '未关联账号'
  if (field === 'log_state' && value === 'UNKNOWN') return '完整性未知'
  if (value == null) {
    if (!tokenFields.includes(field)) return '—'
    if (field === 'output_tokens' && row.call_type?.endsWith('EMBEDDING')) return '未提供'
    return '未知'
  }
  if (field?.endsWith('_at')) {
    const time = new Date(value)
    return Number.isNaN(time.getTime()) ? '未记录' : time.toLocaleString()
  }
  if (field?.endsWith('_ms')) return Number(value).toLocaleString() + ' ms'
  if (typeof value === 'number') return value.toLocaleString()
  return labels[value] || value
}

function resetFilters() {
  Object.assign(filters, filterDefaults)
}

function closeSheet() {
  drawer.value = false
  sheet.value?.close()
}

function select(id) {
  category.value = id
  resetFilters()
  closeSheet()
  detailRequest += 1
  rows.value = []
  summary.value = {}
  search()
}

function search() {
  const params = new URLSearchParams()
  const right = filters.to ? new Date(filters.to + 'T00:00:00') : new Date()
  if (filters.to) right.setDate(right.getDate() + 1)
  const left = filters.from ? new Date(filters.from + 'T00:00:00') : new Date(right.getTime() - 7 * day)
  if (left >= right) {
    error.value = '开始日期须早于结束日期。'
    return
  }
  params.set('from', left.toISOString())
  params.set('to', right.toISOString())
  for (const [key, value] of Object.entries(filters)) {
    if (key !== 'from' && key !== 'to' && value?.trim()) params.set(key, value.trim())
  }
  activeParams.value = params.toString()
  load(0)
}

async function load(next) {
  const request = ++listRequest
  const root = '/api/admin/logs/' + category.value
  const filter = activeParams.value
  busy.value = true
  error.value = ''
  try {
    const [result, totals] = await Promise.all([
      portalRequest(root + '?' + filter + '&offset=' + next),
      portalRequest(root + '/summary?' + filter),
    ])
    if (request !== listRequest) return
    rows.value = result.items
    more.value = result.has_more
    summary.value = totals
    offset.value = next
  } catch (failure) {
    if (request === listRequest) error.value = failure.message
  } finally {
    if (request === listRequest) busy.value = false
  }
}

function runPath(id, suffix = '') {
  return '/api/admin/logs/agent-runs/' + encodeURIComponent(id) + suffix
}

async function openDetail(row) {
  const request = ++detailRequest
  drawer.value = true
  sheet.value?.showModal()
  detail.value = null
  detailError.value = ''
  timelineError.value = ''
  detailBusy.value = true
  events.value = []
  eventsMore.value = false
  eventCursor.value = 0
  runningCalls.value = []
  callsMore.value = false
  messages.value = []
  messageCursor.value = 0
  messagesMore.value = false
  showMessages.value = false
  try {
    const result = await portalRequest('/api/admin/logs/' + category.value + '/' + encodeURIComponent(row.id))
    if (request !== detailRequest) return
    detail.value = result
    if (category.value === 'agent-runs' && result.turn_id) {
      await Promise.all([loadEvents(request), loadCalls(request)])
    }
  } catch (failure) {
    if (request === detailRequest) detailError.value = failure.message
  } finally {
    if (request === detailRequest) detailBusy.value = false
  }
}

async function loadCalls(request = detailRequest) {
  const page = await portalRequest(runPath(detail.value.id, '/calls?offset=' + runningCalls.value.length))
  if (request !== detailRequest) return
  runningCalls.value.push(...page.items)
  callsMore.value = page.has_more
}

async function loadEvents(request = detailRequest) {
  try {
    const page = await portalRequest(runPath(detail.value.id, '/events?after_sequence=' + eventCursor.value))
    if (request !== detailRequest) return
    events.value.push(...page.items)
    eventCursor.value = page.next_sequence
    eventsMore.value = page.has_more
  } catch (failure) {
    if (request === detailRequest) timelineError.value = failure.message
  }
}

async function loadMessages(request = detailRequest) {
  const customer = encodeURIComponent(detail.value.customer_id)
  const thread = encodeURIComponent(detail.value.thread_id)
  const path = '/api/admin/customers/' + customer + '/sessions/' + thread + '?after_sequence=' + messageCursor.value
  const page = await portalRequest(path)
  if (request !== detailRequest) return
  messages.value.push(...page.messages)
  messageCursor.value = page.next_sequence
  messagesMore.value = page.has_more
  showMessages.value = true
}

async function moreDetail(action) {
  if (detailBusy.value) return
  const request = detailRequest
  detailBusy.value = true
  detailError.value = ''
  try {
    await action(request)
  } catch (failure) {
    if (request === detailRequest) detailError.value = failure.message
  } finally {
    if (request === detailRequest) detailBusy.value = false
  }
}

onMounted(search)
</script>

<template>
  <section class="panel log-center" aria-label="日志中心">
    <nav v-glide="category" class="surface-nav log-tabs" aria-label="日志分类">
      <button v-for="tab in tabs" :key="tab.id" type="button"
        :class="{ active: category === tab.id || tab.id === 'agent-runs' && category === 'model-calls' }"
        :aria-pressed="category === tab.id || tab.id === 'agent-runs' && category === 'model-calls'"
        @click="select(tab.id)">{{ tab.label }}</button>
    </nav>
    <nav v-if="['agent-runs', 'model-calls'].includes(category)" v-glide="category" class="surface-nav log-subtabs" aria-label="智能体日志分类">
      <button type="button" :class="{ active: category === 'agent-runs' }" :aria-pressed="category === 'agent-runs'" @click="select('agent-runs')">运行记录</button>
      <button type="button" :class="{ active: category === 'model-calls' }" :aria-pressed="category === 'model-calls'" @click="select('model-calls')">模型调用明细</button>
    </nav>
    <form v-refresh="category" class="log-filters" @submit.prevent="search">
      <label>开始日期<input v-model="filters.from" type="date"></label>
      <label>结束日期<input v-model="filters.to" type="date"></label>
      <label>账号<input v-model="filters.username" maxlength="64" placeholder="精确账号名"></label>
      <label>状态
        <select v-model="filters.result">
          <option value="">全部</option>
          <template v-if="category === 'agent-runs'">
            <option v-for="value in ['IDLE','PENDING','WAITING_APPROVAL','WAITING_USER','UNKNOWN','INTERRUPTED','REJECTED','EXISTING_CONFIRMATION','NOT_ELIGIBLE']"
              :key="value" :value="value">{{ labels[value] }}</option>
          </template>
          <template v-else>
            <option value="SUCCESS">成功</option><option value="FAILED">失败</option>
          </template>
        </select>
      </label>
      <label v-if="['logins', 'operations'].includes(category)">角色
        <select v-model="filters.role">
          <option value="">全部</option>
          <option v-for="value in (category === 'operations' ? ['CUSTOMER','AGENT','ADMIN','SYSTEM'] : ['CUSTOMER','AGENT','ADMIN'])"
            :key="value" :value="value">{{ labels[value] }}</option>
        </select>
      </label>
      <label v-if="category === 'logins'">事件
        <select v-model="filters.action"><option value="">全部</option><option value="LOGIN">登录</option><option value="LOGOUT">退出</option></select>
      </label>
      <template v-if="category === 'operations'">
        <label>模块
          <select v-model="filters.module">
            <option value="">全部</option>
            <option v-for="value in ['ACCOUNT','SERVICE_TICKET','HANDOFF','FAQ_DOCUMENT','REFUND_FORM','REFUND_PREVIEW',
              'REFUND_APPLICATION','CONVERSATION','ORDER','LOGISTICS','LOGIN_LOG','OPERATION_LOG','AGENT_RUN_LOG','MODEL_CALL_LOG']"
              :key="value" :value="value">{{ labels[value] || value }}</option>
          </select>
        </label>
        <label>业务编号<input v-model="filters.biz_id" maxlength="80"></label>
      </template>
      <template v-if="['agent-runs', 'model-calls'].includes(category)">
        <label>会话编号<input v-model="filters.thread_id" maxlength="80"></label>
        <label>模型<input v-model="filters.model_name" maxlength="100"></label>
      </template>
      <div class="log-buttons">
        <span v-if="!filters.from && !filters.to" class="log-help">默认查询最近 7 天</span>
        <button class="quiet-button" type="button" :disabled="busy" @click="resetFilters(); search()">重置</button>
        <button class="primary-button" type="submit" :disabled="busy">{{ busy ? '查询中…' : '查询' }}</button>
      </div>
    </form>
    <p v-if="error" role="alert" class="conversation-notice error-notice">{{ error }}</p>
    <div v-if="summary.total != null" class="log-totals" aria-label="符合筛选条件的统计">
      <span>{{ category === 'agent-runs' ? '运行段' : '记录' }} <strong>{{ display(summary.total) }}</strong></span>
      <span v-if="summary.failures != null">失败 <strong>{{ display(summary.failures) }}</strong></span>
      <template v-if="summary.call_count != null">
        <span>已入库调用 <strong>{{ display(summary.call_count) }}</strong></span>
        <span>调用成功率 <strong>{{ summary.call_count ? (100 * summary.successful_calls / summary.call_count).toFixed(1) + '%' : '—' }}</strong></span>
        <span>已知输入 / 输出 Token <strong>{{ display(summary.input_tokens, 'input_tokens') }} / {{ display(summary.output_tokens, 'output_tokens') }}</strong></span>
        <span>用量未知 <strong>{{ display(summary.unknown_usage) }}</strong></span>
        <span v-if="summary.unresolved_runs != null">完整性待核对 <strong>{{ display(summary.unresolved_runs) }}</strong></span>
      </template>
    </div>
    <p v-if="['agent-runs', 'model-calls'].includes(category)" class="log-help">
      模型用量以已入库记录为准，异步投递可能延迟，异常退出可能丢失未投递记录。
    </p>
    <div class="log-table-scroll" tabindex="0" role="region" aria-label="日志表格" :aria-busy="busy">
      <table v-refresh="category + ':' + offset + ':' + activeParams" class="log-table">
        <thead><tr>
          <th v-for="[key, title] in columns[category]" :key="key" scope="col">{{ title }}</th>
          <th scope="col">详情</th>
        </tr></thead>
        <tbody><tr v-for="row in rows" :key="row.id">
          <td v-for="[key] in columns[category]" :key="key">
            <span v-if="key === 'result'" class="log-status" :class="resultTone(row.result)">{{ display(row[key], key, row) }}</span>
            <template v-else>{{ display(row[key], key, row) }}</template>
          </td>
          <td><button type="button" class="quiet-button" @click="openDetail(row)">查看</button></td>
        </tr></tbody>
      </table>
      <p v-if="busy && !rows.length" class="log-empty" role="status">正在读取日志…</p>
      <p v-else-if="!rows.length && !error" class="log-empty" role="status">当前条件下没有日志。可调整日期或筛选后重新查询。</p>
    </div>
    <div class="log-buttons log-pagination">
      <button class="quiet-button" type="button" :disabled="busy || !offset" @click="load(Math.max(0, offset - PAGE_SIZE))">上一页</button>
      <span>第 {{ offset / PAGE_SIZE + 1 }} 页</span>
      <button class="quiet-button" type="button" :disabled="busy || !more" @click="load(offset + PAGE_SIZE)">下一页</button>
    </div>

    <dialog ref="sheet" class="log-sheet" aria-labelledby="log-sheet-title" @close="drawer = false">
      <header>
        <h2 id="log-sheet-title">日志详情</h2>
        <button type="button" class="quiet-button" @click="closeSheet">关闭</button>
      </header>
      <div v-if="drawer" class="log-sheet-body">
        <p v-if="detailBusy && !detail" role="status">正在读取…</p>
        <p v-if="detailError" role="alert" class="conversation-notice error-notice">{{ detailError }}</p>
        <template v-if="detail">
          <dl class="log-detail">
            <div v-for="[key, title] in [...columns[category], ...extras[category]]" :key="key">
              <dt>{{ title }}</dt><dd>{{ display(detail[key], key, detail) }}</dd>
            </div>
          </dl>
          <template v-if="category === 'agent-runs' && detail.turn_id">
            <h3>模型调用</h3>
            <ul v-if="runningCalls.length" class="portal-list">
              <li v-for="call in runningCalls" :key="call.id">
                <span>{{ call.model_name }} · {{ display(call.call_type) }}
                  <small>{{ display(call.logged_at, 'logged_at') }} · {{ display(call.result) }} · {{ display(call.duration_ms, 'duration_ms') }}</small>
                  <small>输入 / 输出 Token {{ display(call.input_tokens, 'input_tokens', call) }} / {{ display(call.output_tokens, 'output_tokens', call) }}
                    <template v-if="call.error_code"> · {{ call.error_code }}</template>
                  </small>
                </span>
              </li>
            </ul>
            <p v-else class="log-help">暂无已入库调用。</p>
            <button v-if="callsMore" class="quiet-button" type="button" :disabled="detailBusy" @click="moreDetail(loadCalls)">更多调用</button>
            <h3>执行时间线</h3>
            <p v-if="timelineError" class="conversation-notice warning-notice" role="status">{{ timelineError }}，历史会话可能已清理。</p>
            <ol v-else class="log-events">
              <li v-for="event in events" :key="event.sequence">
                <time>{{ display(event.timestamp, 'logged_at') }}</time> · {{ display(event.type) }}
                <span v-if="event.node || event.tool"> · {{ event.node || event.tool }}</span>
                <span v-if="event.status || event.error_code"> · {{ display(event.status || event.error_code) }}</span>
              </li>
            </ol>
            <button v-if="eventsMore" class="quiet-button" type="button" :disabled="detailBusy" @click="moreDetail(loadEvents)">更多事件</button>
            <h3>关联对话</h3>
            <button v-if="!showMessages" class="quiet-button" type="button" :disabled="detailBusy" @click="moreDetail(loadMessages)">查阅公开消息</button>
            <div v-else class="portal-messages">
              <p v-if="!messages.length">当前页没有消息。</p>
              <article v-for="message in messages" :key="message.id">
                <strong>{{ message.sender_name || ({ user: '客户', assistant: '客服助手', operator: '坐席', system: '系统' }[message.role]) }}</strong>
                <time v-if="message.timestamp"> · {{ display(message.timestamp, 'logged_at') }}</time>
                <p>{{ message.text }}</p>
              </article>
              <button v-if="messagesMore" class="quiet-button" type="button" :disabled="detailBusy" @click="moreDetail(loadMessages)">更多消息</button>
            </div>
          </template>
        </template>
      </div>
    </dialog>
  </section>
</template>

<style scoped>
.log-center { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; padding: 20px; min-width: 0; }
.log-center .surface-nav { order: 0; flex-wrap: wrap; width: max-content; max-width: 100%; }
.log-subtabs { margin-top: -6px; }
.log-filters { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); align-items: end; gap: 12px; }
.log-filters .log-buttons { grid-column: 1 / -1; justify-content: flex-end; }
.log-filters .log-help { margin-right: auto; }
.log-filters button { min-width: 80px; }
.log-filters label { display: grid; gap: 5px; font-size: var(--fs-xs); font-weight: 600; color: var(--text-2); }
.log-filters input, .log-filters select {
  min-height: var(--control-h); min-width: 0; width: 100%; padding: 6px 10px; border: 1px solid var(--border-strong);
  border-radius: 10px; background: var(--surface); color: var(--text-1); font-size: var(--fs-sm); transition: .15s;
}
.log-filters input:focus, .log-filters select:focus { border-color: var(--primary); box-shadow: 0 0 0 3px color-mix(in srgb, var(--primary) 12%, transparent); }
.log-buttons, .log-totals { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.log-totals span { background: var(--surface-2); border: 1px solid var(--border); padding: 7px 12px; border-radius: 10px; font-size: var(--fs-xs); color: var(--text-2); font-variant-numeric: tabular-nums; }
.log-totals strong { color: var(--text-1); }
.log-help { font-size: var(--fs-sm); margin: 0; color: var(--text-2); line-height: 1.7; }
.log-table-scroll { overflow: auto; max-height: min(620px, 65dvh); border: 1px solid var(--border); border-radius: var(--r-md); }
.log-table { width: 100%; border-collapse: collapse; text-align: left; font-size: var(--fs-sm); font-variant-numeric: tabular-nums; }
.log-table th, .log-table td { padding: 10px 12px; border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
.log-table th { position: sticky; top: 0; z-index: 1; white-space: nowrap; background: var(--surface-2); color: var(--text-2); font-size: var(--fs-xs); font-weight: 700; }
.log-table tbody tr:last-child td { border-bottom: 0; }
.log-table tbody tr:hover td { background: var(--surface-2); }
.log-table td:first-child { min-width: 9rem; color: var(--text-2); }
.log-status { display: inline-flex; align-items: center; gap: 6px; padding: 2px 9px; border-radius: 99px; background: var(--surface-2); color: var(--text-1); font-size: var(--fs-xs); font-weight: 600; white-space: nowrap; }
.log-status::before { content: ''; flex: 0 0 6px; width: 6px; height: 6px; border-radius: 50%; background: var(--border-strong); }
.log-status.success { background: var(--success-soft); }
.log-status.success::before { background: var(--success); }
.log-status.failed { background: var(--danger-soft); }
.log-status.failed::before { background: var(--danger); }
.log-status.waiting { background: var(--warning-soft); }
.log-status.waiting::before { background: var(--warning); }
.log-status.neutral { color: var(--text-2); }
.log-empty { margin: 0; padding: 34px 16px; color: var(--text-2); font-size: var(--fs-sm); line-height: 1.8; text-align: center; }
.log-pagination { justify-content: flex-end; color: var(--text-2); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }
.log-detail { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin: 0; }
.log-detail div { padding: 10px 12px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface-2); overflow-wrap: anywhere; }
.log-detail dt { font-size: var(--fs-xs); color: var(--text-2); font-weight: 600; }
.log-detail dd { margin: 4px 0 0; font-size: var(--fs-sm); color: var(--text-1); line-height: 1.65; }
.log-events { margin: 0; padding-left: 18px; }
.log-events li { margin: 6px 0; font-size: var(--fs-sm); color: var(--text-2); line-height: 1.7; }
.log-events time { font-variant-numeric: tabular-nums; }

/* 详情用原生 dialog 作右侧薄板（sheet）：焦点陷阱、Esc 关闭与焦点归还由浏览器负责。 */
.log-sheet { inset: 0; margin: 0 0 0 auto; width: min(760px, 100vw); max-width: none; height: 100dvh; max-height: none; padding: 0; border: 0; border-left: 1px solid var(--border); border-radius: 16px 0 0 16px; background: var(--surface); color: var(--text-1); }
.log-sheet[open] { display: flex; flex-direction: column; }
.log-sheet::backdrop { background: rgba(24, 22, 20, .42); }
.log-sheet header { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex: none; padding: 15px 20px; border-bottom: 1px solid var(--border); }
.log-sheet h2 { margin: 0; font-size: 16px; }
.log-sheet-body { flex: 1; min-height: 0; overflow: auto; display: grid; gap: 14px; align-content: start; padding: 18px 20px; }
.log-sheet-body h3 { margin: 4px 0 0; font-size: 14px; }
@media (max-width: 700px) {
  .log-center { padding: 12px; }
  .log-center .surface-nav { width: 100%; }
  .log-center .surface-nav button { padding-inline: 4px; white-space: nowrap; font-size: 12px; }
  .log-filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .log-filters .log-help { width: 100%; }
  .log-filters button { flex: 1; }
  .log-filters label { min-width: 0; }
  .log-table { min-width: 720px; }
  .log-sheet { width: 100vw; border-left: 0; border-radius: 0; }
}
@media (prefers-reduced-motion: no-preference) {
  .log-sheet[open] { animation: log-sheet-in .22s cubic-bezier(.19, 1, .22, 1); }
  @keyframes log-sheet-in { from { transform: translateX(26px); opacity: .6; } }
}
</style>
