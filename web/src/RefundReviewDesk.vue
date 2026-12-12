<script setup>
import { computed, onMounted, ref } from 'vue'
import { refundRequest, reviewStatus } from './refundReviewTransport.js'

const rows = ref([])
const selected = ref(null)
const assistance = ref(null)
const opinion = ref('')
const error = ref('')
const busy = ref(false)
const cursor = ref(null)
const retry = new Map()

const orderLabels = { WAITING_FOR_DELIVERY: '待收货', WAITING_FOR_SHIPMENT: '待发货', DELIVERED: '已签收', CANCELLED: '已取消' }
const logisticsLabels = { STALLED: '物流停滞', IN_TRANSIT: '运输中', DELIVERED: '已签收', OUT_FOR_DELIVERY: '派送中' }
const decisionLabels = { ELIGIBLE: '符合模拟退款预检条件', ORDER_STATUS: '订单状态不符合条件',
  LOGISTICS_STATUS: '物流状态不符合条件', STALLED_TOO_SHORT: '物流停滞未满 72 小时', INVALIDATED: '预检已失效' }
const dateFormat = new Intl.DateTimeFormat('zh-CN',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Shanghai'})
function dateLabel(value) {
  if (typeof value !== 'string' || !value) return '未记录'
  const date = new Date(value.replace(' ','T') + (/(Z|[+-]\d\d:\d\d)$/.test(value) ? '' : 'Z'))
  return Number.isNaN(date.getTime()) ? '未记录' : dateFormat.format(date)
}
function snapshotRows(raw) {
  let data = raw
  if (typeof raw === 'string') {
    try { data = JSON.parse(raw) } catch { return [] }
  }
  if (!data || typeof data !== 'object') return []
  const amount = data.paid_amount == null ? NaN : Number(data.paid_amount)
  return [
    ['预检结果', decisionLabels[data.decision_code] || data.decision_code],
    ['订单状态', orderLabels[data.order_status] || data.order_status],
    ['物流状态', logisticsLabels[data.logistics_status] || data.logistics_status],
    ['订单实付', Number.isFinite(amount) ? '¥' + amount.toFixed(2) : null],
    ['末次物流', data.last_event_at && dateLabel(data.last_event_at)],
    ['核验时间', data.checked_at && dateLabel(data.checked_at)],
    ['规则版本', data.rule_version],
  ].filter(([, value]) => typeof value === 'string' && value.length)
}
const submissions = computed(() => (selected.value?.submissions || []).map(item => ({
  ...item, fields:snapshotRows(item.confirmation_snapshot),
})))
const active = computed(() => selected.value?.status === 'PENDING_REVIEW')
const detailUrl = id => '/api/staff/refund-reviews/' + id

async function run(action) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { await action() } catch (failure) { error.value = failure.message }
  finally { busy.value = false }
}

async function loadQueue(before = null) {
  const suffix = before ? '?before=' + encodeURIComponent(before) : ''
  const page = await refundRequest('/api/staff/refund-reviews' + suffix)
  rows.value = before ? [...rows.value, ...page] : page
  cursor.value = page.length === 50 ? page.at(-1).refund_id : null
}

async function loadDetail(id) {
  const next = await refundRequest(detailUrl(id))
  if (selected.value?.refund_id !== id || selected.value.version !== next.version
      || selected.value.checks.fingerprint !== next.checks.fingerprint) {
    assistance.value = null
  }
  if (selected.value?.refund_id !== id) opinion.value = ''
  selected.value = next
}

async function write(path, payload) {
  const signature = JSON.stringify([path, payload])
  if (!retry.has(signature)) retry.set(signature, crypto.randomUUID())
  const result = await refundRequest(path, { ...payload, request_id: retry.get(signature) })
  retry.delete(signature)
  return result
}

function open(row) {
  if (selected.value?.refund_id === row.refund_id) {
    selected.value = null
    opinion.value = ''
    assistance.value = null
    return
  }
  return run(async () => {
    if (!row.assigned) {
      await write(detailUrl(row.refund_id) + '/claim', { version: row.version })
    }
    await loadDetail(row.refund_id)
    await loadQueue()
  })
}

function decide(action) {
  return run(async () => {
    const current = selected.value
    await write(detailUrl(current.refund_id) + '/decisions', {
      version: current.version, action, opinion: opinion.value.trim(), fingerprint: current.checks.fingerprint,
    })
    opinion.value = ''
    await loadDetail(current.refund_id)
    await loadQueue()
  })
}

function suggest() {
  return run(async () => {
    assistance.value = await refundRequest(detailUrl(selected.value.refund_id) + '/assistance', {})
  })
}

onMounted(() => run(loadQueue))
</script>

<template>
  <section class="refund-workspace">
    <header><h2>退款审核</h2><button type="button" :disabled="busy" @click="run(() => loadQueue())">刷新队列</button></header>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="!rows.length && !busy">暂无可领取或已领取的申请。</p>
    <ul class="refund-queue">
      <li v-for="row in rows" :key="row.refund_id">
        <div class="refund-queue-row">
          <span>{{ reviewStatus(row.status) }} · {{ { AI: '智能客服', STAFF: '人工表单', LEGACY: '历史申请' }[row.source] }}</span>
          <small>{{ row.refund_id }}</small>
          <button type="button" :disabled="busy" :aria-expanded="selected?.refund_id === row.refund_id"
            :aria-controls="'review-' + row.refund_id" @click="open(row)">
            {{ selected?.refund_id === row.refund_id ? '收起审核' : row.assigned ? '查看审核' : '领取审核' }}
          </button>
        </div>
        <article v-if="selected?.refund_id === row.refund_id" :id="'review-' + row.refund_id" class="refund-review-detail">
          <header>
            <h3>{{ reviewStatus(selected.status) }}</h3>
            <button type="button" :disabled="busy" @click="run(() => loadDetail(selected.refund_id))">刷新核验</button>
          </header>
          <p>订单 {{ selected.order_id }} · ¥{{ Number(selected.amount).toFixed(2) }} · 资料版本 {{ selected.revision }}</p>
          <p>{{ selected.reason }} <span v-if="selected.notes"> · {{ selected.notes }}</span></p>
          <dl class="refund-checks">
            <dt>当前核验</dt><dd>{{ selected.checks.decision_message }}</dd>
            <dt>订单及物流</dt><dd>{{ orderLabels[selected.checks.order_status] || selected.checks.order_status || '未知' }} · {{ logisticsLabels[selected.checks.logistics_status] || selected.checks.logistics_status || '未知' }} · {{ dateLabel(selected.checks.last_event_at) }}</dd>
            <dt>规则</dt><dd>{{ selected.checks.rule }}（{{ selected.checks.rule_version }}）</dd>
            <dt>顾客确认</dt><dd>{{ selected.checks.customer_confirmed ? '已记录' : '缺少确认依据' }}</dd>
            <dt>金额与规则校验</dt><dd>金额{{ selected.checks.amount_matches ? '一致' : '已变化或不可核验' }}，规则{{ selected.checks.rule_matches ? '一致' : '已变化或不可核验' }}</dd>
            <dt v-if="selected.tickets.length">关联工单</dt><dd v-if="selected.tickets.length">{{ selected.tickets.join('、') }}</dd>
          </dl>
          <details>
            <summary>提交时的依据与资料版本</summary>
            <article v-for="item in submissions" :key="item.revision" class="submission-record">
              <header><strong>资料版本 {{ item.revision }}</strong><span class="submission-amount">¥{{ Number(item.amount).toFixed(2) }}</span></header>
              <dl class="submission-fields">
                <div><dt>退款原因</dt><dd>{{ item.reason || '未填写' }}</dd></div>
                <div v-if="item.notes"><dt>补充说明</dt><dd>{{ item.notes }}</dd></div>
                <div v-for="[label,value] in item.fields" :key="label"><dt>{{ label }}</dt><dd>{{ value }}</dd></div>
              </dl>
              <p v-if="!item.fields.length">该版本暂无核验快照。</p>
            </article>
          </details>
          <details>
            <summary>审核记录</summary>
            <p v-for="(item, index) in selected.history" :key="index">
              {{ { CLAIM: '领取审核', RELEASE: '释放领取', SUBMIT: '已提交', SUPPLEMENT: '已补充',
                APPROVE: '通过', REJECT: '驳回', REQUEST_INFO: '退回补充' }[item.action] }} ·
              版本 {{ item.revision }} · {{ item.actor_id || '系统' }} · {{ dateLabel(item.created_at) }} {{ item.opinion }}
            </p>
          </details>
          <button type="button" :disabled="busy" @click="suggest">生成辅助建议</button>
          <div v-if="assistance" class="summary-card">
            <strong>模拟辅助建议</strong>
            <p>{{ assistance.summary }}</p>
            <ul v-if="assistance.gaps.length"><li v-for="gap in assistance.gaps" :key="gap">{{ gap }}</li></ul>
            <p v-if="assistance.basis.quote">{{ assistance.basis.rule_version }} · {{ assistance.basis.quote }}</p>
          </div>
          <template v-if="active || selected.status === 'NEEDS_INFO'">
            <label>顾客可见的审核意见<textarea v-model="opinion" maxlength="500" rows="3" /></label>
            <div class="refund-actions">
              <button v-if="active" type="button" class="review-approve" :disabled="busy || !opinion.trim() || !selected.checks.eligible" @click="decide('approve')">通过模拟申请</button>
              <button v-if="active" type="button" :disabled="busy || !opinion.trim()" @click="decide('request_info')">退回补充</button>
              <button type="button" class="review-reject" :disabled="busy || !opinion.trim()" @click="decide('reject')">驳回申请</button>
            </div>
          </template>
        </article>
      </li>
    </ul>
    <button v-if="cursor" type="button" :disabled="busy" @click="run(() => loadQueue(cursor))">加载更多申请</button>
  </section>
</template>

<style scoped>
.refund-queue li{display:block;min-width:0}
.refund-queue-row{display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap}
.refund-queue-row small{overflow-wrap:anywhere;min-width:0}
.refund-queue-row button{margin-inline-start:auto}
.refund-queue li:has(.refund-review-detail){border-color:var(--night-control, #b8c1b8)}

.submission-record{padding:13px 0;border-top:1px solid var(--border);margin-top:10px}
.submission-record header{display:flex;justify-content:space-between;gap:8px}
.submission-amount{font-size:1rem;font-weight:650;font-variant-numeric:tabular-nums}
.submission-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:1px;background:var(--border);border:1px solid var(--border);border-radius:10px;overflow:hidden;margin:10px 0 0}
.submission-fields div{background:var(--night-panel, white);padding:9px 12px;min-width:0}
.submission-fields dt{color:var(--night-muted, #526057);font-size:.78rem}.submission-fields dd{margin:3px 0 0;overflow-wrap:anywhere}
.refund-review-detail>label{padding-top:4px}.refund-review-detail textarea{min-height:76px;resize:vertical}
</style>
