<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { refundRequest, reviewStatus } from './refundReviewTransport.js'

const props = defineProps({ thread: String, order: String, pending: Boolean, busy: Boolean, latestEvent: Number })
const emit = defineEmits(['prepared', 'review-changed'])
const forms = ref([])
const reviews = ref([])
const editor = ref(null)
const activeEditor = computed(() => {
  const current = editor.value
  if (!current) return null
  const stillOpen = current.supplement
    ? reviews.value.some(item => item.refund_id === current.id && item.status === 'NEEDS_INFO' && item.version === current.version)
    : forms.value.some(item => item.form_id === current.id && item.status === 'OPEN' && item.version === current.version)
  return stillOpen ? current : null
})
const reason = ref('')
const notes = ref('')
const message = ref('')
const working = ref(false)
const cancelKeys = new Map()
let revision = 0
let timer

async function load() {
  if (!props.thread) return
  const sequence = ++revision
  try {
    const data = await refundRequest('/api/refund-forms?thread_id=' + encodeURIComponent(props.thread), undefined, props.order)
    if (sequence !== revision) return
    const changed = JSON.stringify(data.reviews) !== JSON.stringify(reviews.value)
    forms.value = data.forms
    reviews.value = data.reviews
    if (changed && !props.busy) emit('review-changed')
  } catch (failure) {
    if (sequence === revision && !forms.value.length && !reviews.value.length) message.value = failure.message
  }
}

function edit(item, supplement) {
  editor.value = { id: supplement ? item.refund_id : item.form_id, version: item.version, supplement }
  reason.value = item.reason || ''
  notes.value = item.notes || ''
  message.value = ''
}

async function prepare() {
  const form = activeEditor.value
  if (!form || !reason.value.trim()) return
  working.value = true
  message.value = ''
  try {
    const result = await refundRequest('/api/refund-forms/' + form.id + '/prepare', {
      thread_id: props.thread, version: form.version, revision: form.supplement, reason: reason.value, notes: notes.value,
    }, props.order)
    if (result.status === 'ready' || result.status === 'existing_confirmation') {
      emit('prepared')
    } else {
      message.value = result.message || '未获得有效预检，请核对后再试。'
    }
  } catch (failure) { message.value = failure.message }
  finally { working.value = false }
}

async function cancel(item) {
  if (!cancelKeys.has(item.form_id)) cancelKeys.set(item.form_id, crypto.randomUUID())
  working.value = true
  try {
    await refundRequest('/api/refund-forms/' + item.form_id + '/cancel', {
      version: item.version, request_id: cancelKeys.get(item.form_id),
    }, props.order)
    cancelKeys.delete(item.form_id)
    if (editor.value?.id === item.form_id) editor.value = null
    await load()
  } catch (failure) { message.value = failure.message }
  finally { working.value = false }
}

watch(() => props.thread, () => {
  ++revision
  forms.value = []
  reviews.value = []
  editor.value = null
  message.value = ''
  load()
})
watch(() => [props.latestEvent, props.pending, props.busy], load)
onMounted(() => { load(); timer = setInterval(load, 5000) })
onBeforeUnmount(() => { ++revision; clearInterval(timer) })
</script>

<template>
  <section v-if="forms.length || reviews.length || message" class="refund-workspace customer-refunds" aria-label="退款表单与审核结果">
    <h2>退款表单与审核结果</h2>
    <article v-for="form in forms.filter(item => item.status === 'OPEN')" :key="form.form_id" class="summary-card">
      <p>人工退款表单 · 订单 {{ form.order_id }}</p>
      <button type="button" :disabled="working || busy || pending" @click="edit(form, false)">填写退款表单</button>
      <button type="button" :disabled="working || busy || pending" @click="cancel(form)">撤销未提交表单</button>
      <p v-if="pending">请先处理当前会话的退款确认卡。</p>
    </article>
    <article v-for="item in reviews" :key="item.refund_id" class="summary-card">
      <strong>{{ reviewStatus(item.status) }}</strong>
      <p>{{ item.refund_id }} · ¥{{ Number(item.amount).toFixed(2) }}</p>
      <p v-if="item.status === 'APPROVED'">模拟结果，未执行真实打款。</p>
      <p v-if="item.customer_message">{{ item.customer_message }}</p>
      <button v-if="item.status === 'NEEDS_INFO'" type="button" :disabled="working || busy || pending" @click="edit(item, true)">补充退款资料</button>
    </article>
    <form v-if="activeEditor && !pending" @submit.prevent="prepare">
      <label>表单退款原因<input v-model="reason" required maxlength="60"></label>
      <label>表单补充说明<textarea v-model="notes" maxlength="200" rows="2" /></label>
      <button type="submit" :disabled="working || busy || !reason.trim()">核验并查看确认卡</button>
    </form>
    <p v-if="message" role="alert">{{ message }}</p>
  </section>
</template>
