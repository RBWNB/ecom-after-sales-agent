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
        <span>{{ reviewStatus(row.status) }} · {{ { AI: '智能客服', STAFF: '人工表单', LEGACY: '历史申请' }[row.source] }}</span>
        <small>{{ row.refund_id }}</small>
        <button type="button" :disabled="busy" @click="open(row)">{{ row.assigned ? '查看审核' : '领取审核' }}</button>
      </li>
    </ul>
    <button v-if="cursor" type="button" :disabled="busy" @click="run(() => loadQueue(cursor))">加载更多申请</button>
    <article v-if="selected" class="refund-review-detail">
      <header>
        <h3>{{ reviewStatus(selected.status) }}</h3>
        <button type="button" :disabled="busy" @click="run(() => loadDetail(selected.refund_id))">刷新核验</button>
      </header>
      <p>订单 {{ selected.order_id }} · ¥{{ Number(selected.amount).toFixed(2) }} · 资料版本 {{ selected.revision }}</p>
      <p>{{ selected.reason }} <span v-if="selected.notes"> · {{ selected.notes }}</span></p>
      <dl class="refund-checks">
        <dt>当前核验</dt><dd>{{ selected.checks.decision_message }}</dd>
        <dt>订单及物流</dt><dd>{{ selected.checks.order_status || '未知' }} · {{ selected.checks.logistics_status || '未知' }} · {{ selected.checks.last_event_at || '无末次物流时间' }}</dd>
        <dt>规则</dt><dd>{{ selected.checks.rule }}（{{ selected.checks.rule_version }}）</dd>
        <dt>顾客确认</dt><dd>{{ selected.checks.customer_confirmed ? '已记录' : '缺少确认依据' }}</dd>
        <dt>金额与规则校验</dt><dd>金额{{ selected.checks.amount_matches ? '一致' : '已变化或不可核验' }}，规则{{ selected.checks.rule_matches ? '一致' : '已变化或不可核验' }}</dd>
        <dt v-if="selected.tickets.length">关联工单</dt><dd v-if="selected.tickets.length">{{ selected.tickets.join('、') }}</dd>
      </dl>
      <details>
        <summary>提交时的依据与资料版本</summary>
        <article v-for="item in selected.submissions" :key="item.revision">
          <p>版本 {{ item.revision }} · ¥{{ Number(item.amount).toFixed(2) }} · {{ item.reason }} {{ item.notes }}</p>
          <pre v-if="item.confirmation_snapshot">{{ item.confirmation_snapshot }}</pre>
        </article>
      </details>
      <details>
        <summary>审核记录</summary>
        <p v-for="(item, index) in selected.history" :key="index">
          {{ { CLAIM: '领取审核', RELEASE: '释放领取', SUBMIT: '已提交', SUPPLEMENT: '已补充',
            APPROVE: '通过', REJECT: '驳回', REQUEST_INFO: '退回补充' }[item.action] }} ·
          版本 {{ item.revision }} · {{ item.actor_id || '系统' }} · {{ item.created_at }} {{ item.opinion }}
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
  </section>
</template>
