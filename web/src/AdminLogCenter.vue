<script setup>
import { vGlide, vRefresh } from './motion.js'
import { computed, onMounted, reactive, ref } from 'vue'
import { portalRequest } from './portalTransport.js'

import { Close, ArrowRight, ArrowLeft, Refresh, Download, CopyDocument, Document, CircleCheck, Warning, Calendar, Cpu, Search, Monitor } from '@element-plus/icons-vue'
import { diagnostic, fromPage, localDate, intents, toCsv, toolNames } from './logPresentation.js'
import Xiaoying from './customer/Xiaoying.vue'

const props = defineProps({ request: { type:Function, default:portalRequest } })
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
  plan_proposed:'提出计划', business_check_planned:'安排业务核验',
  business_check_tool_scheduled:'调度核验工具', business_check_completed:'业务核验完成',
  order:'订单查询', logistics:'物流查询', agent_started:'开始处理', plan_validated:'计划已核验',
  plan_created:'生成计划', route_plan:'识别问题', tool_start:'开始调用', tool_retry:'重试工具',
  knowledge_search_started:'开始检索资料', knowledge_search_result:'资料检索结果', model_step:'模型响应',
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
const size = ref(20)
const today = ref(null)
const recent = ref([])
const recentFailures = ref(null)
const recentError = ref(false)
const copied = ref('')
const exporting = ref(false)
const pageNo = computed(() => Math.floor(offset.value / size.value) + 1)
const pages = computed(() => Math.max(1, Math.ceil((summary.value.total || 0) / size.value)))
const range = ref(7)
const isRun = computed(() => category.value === 'agent-runs')
const isModel = computed(() => category.value === 'model-calls')
const visible = computed(() => {
  if (isRun.value) return [['logged_at','时间'],['thread_id','会话 / 订单'],['username','用户'],['intent','意图'],['id','Trace ID'],['duration_ms','耗时'],['tool_count','工具'],['result','状态']]
  return columns[category.value].filter(([key]) => key !== 'fail_code')
})
const metrics = computed(() => {
  const s = summary.value
  const successes = isRun.value ? s.successes : isModel.value ? s.successful_calls : s.total != null ? s.total - s.failures : null
  const failures = isModel.value && s.total != null ? s.total - s.successful_calls : s.failures
  return [
    ['总记录',s.total,Document], [isRun.value?'本段完成':'成功',successes,CircleCheck], ['失败',failures,Warning],
    isRun.value || isModel.value ? ['模型调用',s.call_count,Cpu] : ['今日新增',today.value,Calendar],
  ]
})
const recentKey = computed(() => detail.value?.username)
const outcome = computed(() => events.value.find(e => e.type === 'done' && typeof e.degraded === 'boolean') || detail.value)
const raw = computed(() => {
  if (!detail.value) return null
  if (!isRun.value) return JSON.stringify(detail.value, null, 2)
  return JSON.stringify({...detail.value, degraded: outcome.value.degraded ?? null,
    degradation_reasons: outcome.value.degradation_reasons, tool_events: tools.value,
    has_more_events: eventsMore.value}, null, 2)
})
const tools = computed(() => events.value.filter(e => e.type==='tool_result' && e.dispatched!==false))
const enriched = ref({})
const baseFields = computed(() => [...columns[category.value],...extras[category.value]].filter(([k])=>!['ip_address','browser','fail_code'].includes(k)))
const environment = [['ip_address','来源 IP'],['browser','浏览器'],['user_agent','User-Agent（脱敏）']]
function quick(n) {
  filters.from = localDate(n-1)
  filters.to = localDate()
  range.value = n
  search()
}
function shortId(value) {
  return value && value.length > 14 ? value.slice(0,7)+'…'+value.slice(-4) : value || '—'
}
function ip(address) {
  return ['127.0.0.1','::1','0:0:0:0:0:0:0:1'].includes(address) ? '本机' : address || '—'
}
async function copy(value, label) {
  try {
    await navigator.clipboard.writeText(value)
    copied.value = label + '已复制'
  } catch { copied.value = '复制失败，请手动选择文本' }
}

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
const tableScroll = ref(null)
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
  if (field === 'intent') return intents[value] || '未记录'
  if (field === 'user_agent' && !value) return '未采集，仅记录浏览器类型'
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
  return ['username','id','thread_id','biz_id','model_name','user_agent','ip_address'].includes(field) ? value : labels[value] || value
}

function resetFilters() {
  Object.assign(filters, filterDefaults, {from:localDate(6),to:localDate()})
  range.value = 7
}

function closeSheet() {
  detailRequest++
  drawer.value = false
  sheet.value?.close()
}

function select(id) {
  category.value = id
  resetFilters()
  closeSheet()
  today.value = null
  rows.value = []
  summary.value = {}
  offset.value = 0
  more.value = false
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

async function load(next, pageSize = size.value) {
  const request = ++listRequest
  const root = '/api/admin/logs/' + category.value
  const filter = activeParams.value
  busy.value = true
  error.value = ''
  try {
    const todayParams = new URLSearchParams(filter)
    const midnight = new Date(localDate()+'T00:00:00')
    const start = Math.max(midnight.getTime(),Date.parse(todayParams.get('from')))
    const end = Math.min(Date.now(),Date.parse(todayParams.get('to')))
    todayParams.set('from',new Date(start).toISOString())
    todayParams.set('to',new Date(end).toISOString())
    const [result, totals, added] = await Promise.all([
      props.request(root + '?' + filter + '&offset=' + next + '&limit=' + pageSize),
      props.request(root + '/summary?' + filter),
      isRun.value || isModel.value || start>=end ? {total:0} : props.request(root+'/summary?'+todayParams).catch(()=>null),
    ])
    if (request !== listRequest) return
    if (next && !result.items.length) return load(0,pageSize)
    size.value = pageSize
    today.value = added?.total
    rows.value = fromPage(result)
    more.value = result.has_more
    summary.value = totals
    offset.value = next
    tableScroll.value?.scrollTo(0,0)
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
  if (!sheet.value.open) sheet.value.showModal()
  copied.value = ''
  recent.value = []
  recentError.value = false
  recentFailures.value = null
  enriched.value = row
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
    const result = await props.request('/api/admin/logs/' + category.value + '/' + encodeURIComponent(row.id))
    if (request !== detailRequest) return
    detail.value = result
    if (result.username) loadRecent(result,request)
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
  const page = await props.request(runPath(detail.value.id, '/calls?offset=' + runningCalls.value.length))
  if (request !== detailRequest) return
  runningCalls.value.push(...page.items)
  callsMore.value = page.has_more
}

async function loadEvents(request = detailRequest) {
  try {
    const page = await props.request(runPath(detail.value.id, '/events?after_sequence=' + eventCursor.value))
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
  const page = await props.request(path)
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

async function loadRecent(row,request) {
  const params = new URLSearchParams({username:row.username,from:new Date(Date.now()-7*day).toISOString(),to:new Date().toISOString()})
  const root = '/api/admin/logs/'+category.value
  try {
    const [page,totals] = await Promise.all([
      props.request(root+'?'+params+'&limit=6'),
      props.request(root+'/summary?'+params),
    ])
    if (request !== detailRequest) return
    recent.value = fromPage(page).filter(item=>item.id!==row.id).slice(0,5)
    recentFailures.value = totals.failures ?? (totals.successful_calls!=null ? totals.total-totals.successful_calls : null)
  } catch {
    if (request===detailRequest) recentError.value = true
  }
}
async function exportRows() {
  const request = listRequest
  const fields = [['id','日志 ID'],...columns[category.value]]
  if (isRun.value) fields.push(['order_id','订单'],['intent','意图'],['tool_count','工具调用数'])
  const records = [fields.map(([,label])=>label)]
  const ids = new Set()
  exporting.value = true
  try {
    const params = new URLSearchParams(activeParams.value)
    if (Date.parse(params.get('to'))>Date.now()) params.set('to',new Date().toISOString())
    for (let i=0; ;i+=100) {
      const page = await props.request('/api/admin/logs/'+category.value+'?'+params+'&limit=100&offset='+i)
      if (request!==listRequest) return
      for (const row of fromPage(page)) {
        if (ids.has(row.id)) continue
        ids.add(row.id)
        records.push(fields.map(([key])=>display(row[key],key,row)))
      }
      if (!page.has_more) break
    }
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([toCsv(records)],{type:'text/csv;charset=utf-8'}))
    link.download = '有应-'+category.value+'-'+localDate()+'.csv'
    link.click()
    setTimeout(()=>URL.revokeObjectURL(link.href),1000)
  } catch {
    if (request===listRequest) error.value='导出失败，请缩小查询范围后重试。'
  } finally { exporting.value=false }
}

onMounted(()=>quick(7))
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
    <div class="log-totals" aria-label="符合筛选条件的统计">
      <div v-for="[label,value,icon] in metrics" :key="label">
        <component :is="icon"/><span>{{ label }}</span><strong>{{ display(value) }}</strong>
      </div>
    </div>
    <div v-if="summary.call_count!=null" class="log-meta">
      <span>调用成功率 {{ summary.call_count ? (100*summary.successful_calls/summary.call_count).toFixed(1)+'%' : '—' }}</span>
      <span>已知输入 / 输出 Token {{ display(summary.input_tokens,'input_tokens') }} / {{ display(summary.output_tokens,'output_tokens') }}</span>
      <span>用量未知 {{ summary.unknown_usage }}</span>
      <span v-if="isRun">完整性待核对 {{ summary.unresolved_runs }}</span>
      <span>仅统计已入库调用，异步记录可能延迟或缺失。</span>
    </div>
    <form v-refresh="category" class="log-filters" @submit.prevent="search">
      <label>开始日期<input v-model="filters.from" type="date" @input="range=0"></label>
      <label>结束日期<input v-model="filters.to" type="date" @input="range=0"></label>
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
        <div class="log-ranges">
          <button v-for="n in [1,7,30]" :key="n" type="button" :aria-pressed="range===n" @click="quick(n)">{{ n===1?'今天':'最近'+n+'天' }}</button>
        </div>
        <button type="button" :disabled="busy" @click="resetFilters();search()">重置</button>
        <button class="primary-button" type="submit" :disabled="busy"><Search/>{{ busy?'查询中':'查询' }}</button>
        <button type="button" class="quiet-button" :disabled="busy || !rows.length || exporting || !!error" @click="exportRows">
          <Download/>{{ exporting?'导出中':'导出' }}
        </button>
        <button type="button" aria-label="刷新" title="刷新当前结果" :disabled="busy" @click="load(offset)"><Refresh/></button>
      </div>
    </form>
    <p v-if="error" role="alert" class="conversation-notice error-notice">{{ error }}</p>
    <div ref="tableScroll" class="log-table-scroll" tabindex="0" role="region" aria-label="日志表格" :aria-busy="busy">
      <table v-refresh="category + ':' + offset + ':' + activeParams" class="log-table">
        <thead><tr>
          <th v-for="[key,title] in visible" :key="key" scope="col">{{ title }}</th><th scope="col">详情</th>
        </tr></thead>
        <tbody><tr v-for="row in rows" :key="row.id">
          <td v-for="[key] in visible" :key="key">
            <span v-if="key==='result'" class="log-status" :class="resultTone(row.result)">{{ display(row.result) }}</span>
            <span v-else-if="key==='role'" class="log-role" :class="row.role">{{ display(row.role) }}</span>
            <time v-else-if="key==='logged_at'" :title="display(row.logged_at,key)">{{ localDate(0,row.logged_at) }} <small>{{ new Date(row.logged_at).toLocaleTimeString('zh-CN',{hour12:false}) }}</small></time>
            <code v-else-if="key==='ip_address'" :title="row.ip_address">{{ ip(row.ip_address) }}</code>
            <small v-else-if="key==='browser'" class="log-browser"><Monitor/>{{ display(row.browser) }}</small>
            <code v-else-if="['id','thread_id','biz_id'].includes(key)" :title="row[key]">{{ shortId(row[key]) }}<small v-if="key==='thread_id' && row.order_id">{{ row.order_id }}</small></code>
            <span v-else class="log-value" :title="String(display(row[key],key,row))">{{ display(row[key],key,row) }}</span>
          </td>
          <td><button type="button" class="log-view" aria-label="查看" @click="openDetail(row)">查看<ArrowRight/></button></td>
        </tr></tbody>
      </table>
      <p v-if="busy && !rows.length" class="log-empty" role="status">正在读取日志…</p>
      <p v-else-if="!rows.length && !error" class="log-empty" role="status">当前条件下没有日志。可调整日期或筛选后重新查询。</p>
    </div>
    <div class="log-pagination">
      <span>共 {{ summary.total ?? '—' }} 条</span>
      <select :value="size" aria-label="每页条数" :disabled="busy" @change="load(0,Number($event.target.value))">
        <option v-for="n in [10,20,50,100]" :key="n" :value="n">{{ n }} 条 / 页</option>
      </select>
      <button aria-label="上一页" :disabled="busy || !offset" @click="load(offset-size)"><ArrowLeft/></button>
      <span>第 {{ pageNo }} / {{ pages }} 页</span>
      <button aria-label="下一页" :disabled="busy || !more" @click="load(offset+size)"><ArrowRight/></button>
    </div>

    <dialog ref="sheet" class="log-sheet" aria-labelledby="log-sheet-title" @cancel.prevent="closeSheet" @click.self="closeSheet">
      <header>
        <h2 id="log-sheet-title">日志详情</h2>
        <span role="status">{{ copied }}</span>
        <button type="button" aria-label="关闭" @click="closeSheet"><Close/></button>
      </header>
      <div v-if="drawer" :key="detail?.id" class="log-sheet-body">
        <p v-if="detailBusy && !detail" role="status">正在读取…</p>
        <p v-if="detailError" role="alert">{{ detailError }}</p>
        <template v-if="detail">
          <section class="log-banner" :class="resultTone(detail.result)">
            <div><span class="log-status" :class="resultTone(detail.result)">{{ display(detail.result) }}</span>
              <strong>{{ display(detail.action || detail.kind || detail.call_type) }} · {{ display(detail.username,'username',detail) }}</strong>
            </div>
            <button @click="copy(detail.id,'编号')" :aria-label="isRun?'复制 Trace ID':'复制日志 ID'">
              <code>{{ isRun?'Trace ID':'日志 ID' }} · {{ detail.id }}</code><CopyDocument/>
            </button>
          </section>
          <template v-if="isRun">
            <section class="log-group">
              <h3><Xiaoying small/>小应的处理摘要</h3>
              <p>{{ intents[enriched.intent] || '意图未记录' }} · {{ enriched.order_id || '订单未记录' }} · {{ display(detail.result) }}</p>
              <p>工具调用 {{ enriched.tool_count ?? (events.length && !eventsMore ? tools.length : '—') }} 次 · 模型调用 {{ detail.call_count }} 次 · 降级{{ outcome.degraded == null ? (eventsMore ? '待加载' : '未记录') : outcome.degraded ? '已发生' : '未发生' }}</p>
              <p v-if="outcome.degradation_reasons?.length">降级原因 · {{ outcome.degradation_reasons.join('、') }}</p>
              <p v-if="tools.length">{{ tools.map(t=>toolNames[t.tool] || t.tool).join(' → ') }}</p>
              <p v-if="!detail.turn_id">此运行段没有关联轮次，无法回放。</p>
            </section>
          </template>
          <template v-if="isRun && detail.turn_id">
            <details open class="log-group"><summary>工具调用时间轴</summary>
              <ol class="log-events">
                <li v-for="e in tools" :key="e.sequence">
                  <strong>{{ toolNames[e.tool] || e.tool }}</strong> · {{ e.tool }} · {{ display(e.duration_ms,'duration_ms') }}
                  <p>{{ e.ok===true?'成功':e.ok===false?'失败':'结果待核对' }} {{ e.error_code }} · {{ e.input_summary || '未记录入参' }}</p>
                </li>
              </ol>
              <p v-if="!tools.length">{{ timelineError || (detailBusy?'正在加载…':'已加载的事件中没有工具返回记录。') }}</p>
            </details>
          </template>
          <component :is="isRun?'details':'section'" class="log-group">
            <summary v-if="isRun">运行基础信息与用量</summary>
            <h3 v-else>基础信息</h3>
            <dl class="log-detail">
              <div v-for="[key,title] in baseFields" :key="key"><dt>{{ title }}</dt><dd>{{ display(detail[key],key,detail) }}</dd></div>
            </dl>
          </component>
          <section v-if="category==='logins'" class="log-group">
            <h3>环境信息</h3>
            <dl class="log-detail">
              <div v-for="[key,title] in environment" :key="key" :class="{wide:key==='user_agent'}">
                <dt>{{ title }}</dt><dd>{{ display(detail[key],key) }} {{ key==='ip_address' && ip(detail[key])==='本机'?'（本机）':'' }}</dd>
              </div>
            </dl>
          </section>
          <section class="log-group diagnosis" :class="resultTone(detail.result)">
            <h3>诊断信息</h3>
            <template v-if="resultTone(detail.result)==='failed'">
              <p>失败原因 · {{ display(detail.fail_code || detail.error_code || detail.result) }}</p>
              <p v-if="recentFailures!=null">同账号近 7 天同类失败 {{ recentFailures }} 次</p>
              <p>{{ diagnostic(detail) }}</p>
            </template>
            <p v-else-if="isRun && outcome.degraded">{{ display(detail.result) }} · 运行中触发了降级。请结合处理摘要和模型调用记录核对原因。</p>
            <p v-else>{{ display(detail.action || detail.kind || detail.call_type) }} · {{ display(detail.result) }}。{{ detail.error_code || (resultTone(detail.result)==='success'?'本条记录未报告异常。':'请结合关联记录核对当前进度。') }}</p>
          </section>
          <template v-if="isRun && detail.turn_id">
            <details class="log-group" open><summary>模型调用 · {{ detail.call_count }} 次</summary>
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
            </details>
            <section class="log-group">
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
            </section>
          </template>
          <details class="log-group"><summary>原始日志 JSON</summary>
            <button class="log-view" @click="copy(raw,'JSON')"><CopyDocument/>复制 JSON</button>
            <pre>{{ raw }}</pre>
          </details>
          <section v-if="recentKey" class="log-group">
            <h3>同账号最近日志 · 近 7 天</h3>
            <p v-if="recentError">暂时无法获取关联记录。</p>
            <p v-else-if="!recent.length">暂无其他同类记录。</p>
            <button v-for="r in recent" :key="r.id" class="log-recent" @click="openDetail(r)">
              <span>{{ display(r.logged_at,'logged_at') }} · {{ display(r.action || r.kind || r.call_type) }}</span>
              <span class="log-status" :class="resultTone(r.result)">{{ display(r.result) }}</span><ArrowRight/>
            </button>
          </section>
        </template>
      </div>
    </dialog>
  </section>
</template>
<style scoped src="./adminLogs.css"></style>
