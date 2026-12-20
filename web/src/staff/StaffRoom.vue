<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { Box, Promotion, Close, Memo } from '@element-plus/icons-vue'
import { vArrival } from '../motion.js'
import ChatAttachment from '../ChatAttachment.vue'
import ManagedImage from '../ManagedImage.vue'
import Xiaoying from '../customer/Xiaoying.vue'
import AgentTrace from '../customer/AgentTrace.vue'
import { brief, orderLabels, logisticsLabels, traceFor } from './desk.js'
import lamp from '../../prototype/customer/photos/lamp.jpg'
import keyboard from '../../prototype/customer/photos/keyboard.jpg'
import earbuds from '../../prototype/customer/photos/earbuds.jpg'

const photos = { lamp, keyboard, earbuds }
const props = defineProps({
  room:Object, context:Array, messages:Array, connected:Boolean, busy:Boolean,
  sending:Boolean, shop:Boolean, media:Boolean,
})
const emit = defineEmits(['end','ticket','change','details','send'])
const draft = defineModel('draft',{default:''})
const field = ref(null)
const list = ref(null)
const panel = ref(false)
const history = computed(() => props.context.flatMap(t => (t.conversation || []).map(line => ({
  ...line, trace:traceFor(line.steps || []),
}))))
const steps = computed(() => history.value.flatMap(line => line.trace?.steps || []))
const photo = computed(() => props.media && props.room.image_id && props.room.product_id
  ? '/api/staff/products/' + encodeURIComponent(props.room.product_id) + '/image?v=' + encodeURIComponent(props.room.image_id) : '')
const replies = computed(() => [
  ['问候','您好，我已接入，接下来由我为您跟进。'],
  ['确认问题',props.room.item_name ? '请问您在使用' + props.room.item_name + '时遇到了什么问题？' : '请问您需要我帮您核实什么问题？'],
  ['补充照片','方便发一张故障位置的照片吗？请注意遮挡个人信息。'],
  ['核实进度','我先为您核实订单和物流进度，请稍等。'],
])
function insert(text) {
  const el = field.value
  const start = el.selectionStart
  const end = el.selectionEnd
  if (draft.value.length + text.length - (end-start) > 2000) return
  draft.value = draft.value.slice(0,start) + text + draft.value.slice(end)
  panel.value = false
  nextTick(() => { el.focus(); el.setSelectionRange(start+text.length,start+text.length) })
}
function resize() {
  const el = field.value
  el.style.height = 'auto'
  el.style.height = Math.min(88,el.scrollHeight) + 'px'
}
function bottom() {
  list.value.scrollTop = list.value.scrollHeight
}
const ready = computed(() => props.connected && !props.sending && draft.value.trim())
function keydown(event) {
  if (event.isComposing || event.keyCode === 229 || event.shiftKey) return
  event.preventDefault()
  if (ready.value) emit('send',draft.value)
}
onMounted(() => { bottom(); resize(); if (matchMedia('(min-width:761px)').matches) field.value.focus({preventScroll:true}) })
watch(() => props.messages.length, bottom, {flush:'post'})
watch(history,bottom,{flush:'post'})
watch(draft,resize,{flush:'post'})
</script>
<template>
  <section id="current-reception" class="operator-chat" :class="{ 'panel-open':panel }" @keydown.esc="panel=false">
    <header class="seat-room-head">
      <div><h2>{{ room.customer_name || '顾客' }} <span class="seat-tag">{{ room.issue_type || '人工请求' }}</span></h2>
        <p>{{ connected ? '已连接' : '连接中…' }} · {{ room.item_name || '订单咨询' }}
          <template v-if="room.amount"> ¥{{ room.amount }} · {{ orderLabels[room.order_status] || room.order_status }}</template>
        </p>
      </div>
      <button class="seat-link seat-expand" :aria-expanded="panel" @click="panel=!panel"><Memo/>交接信息</button>
      <button class="seat-link" @click="$emit('details')">会话详情</button>
      <button class="quiet-button end-room" :disabled="busy" @click="$emit('end')">结束接待</button>
    </header>
    <div class="seat-chat">
      <ul ref="list" v-arrival:room="messages.length" aria-label="人工接待消息" aria-live="polite">
        <li v-for="(line,i) in history" :key="i" :class="line.role==='客户'?'CUSTOMER':'BOT'">
          <strong><Xiaoying v-if="line.role!=='客户'" small/>{{ line.role==='客户' ? room.customer_name || '客户' : '小应' }}</strong>
          <div class="seat-bubble">{{ line.content }}</div>
          <AgentTrace v-if="line.trace" :turn="line.trace"/>
        </li>
        <li v-if="history.length" class="SYSTEM">人工接待记录</li>
        <li v-for="event in messages" :key="event.key" :class="event.sender_role">
          <strong v-if="event.sender_role!=='SYSTEM'">{{ event.sender_name }}</strong>
          <ChatAttachment v-if="event.photoUrl" :src="event.photoUrl"/>
          <div v-else class="seat-bubble">{{ event.content }}</div>
        </li>
      </ul>
      <slot/>
      <footer>
        <div class="seat-quick"><button v-for="[label,text] in replies" :key="label" :title="text" @click="insert(text)">{{ label }}</button></div>
        <form @submit.prevent="ready && $emit('send',draft)">
          <textarea ref="field" v-model="draft" @keydown.enter="keydown" aria-label="回复客户" rows="1" maxlength="2000" placeholder="回复客户…"></textarea>
          <button class="primary-button" aria-label="发送回复" title="发送回复" :disabled="!ready"><Promotion/></button>
        </form>
      </footer>
    </div>
    <aside class="seat-context" aria-label="交接信息">
      <button class="seat-link seat-expand" @click="panel=false"><Close/>收起交接信息</button>
      <section><h3>订单与售后 <span v-if="room.order_status" class="seat-tag sage">{{ orderLabels[room.order_status] || room.order_status }}</span></h3>
        <div class="seat-order">
          <ManagedImage :src="photo" :fallback="photos[room.photo_key]" :alt="room.item_name"><Box/></ManagedImage>
          <div>{{ room.item_name || '订单咨询' }}<small v-if="room.quantity">{{ room.variant }} × {{ room.quantity }}</small>
            <b v-if="room.amount">¥{{ room.amount }}</b></div>
        </div>
        <p v-if="room.order_id">订单 {{ room.order_id }}</p>
        <p v-if="room.logistics_status">{{ logisticsLabels[room.logistics_status] || room.logistics_status }} · {{ room.last_event_summary }}</p>
      </section>
      <section><h3><Xiaoying small/>小应交接摘要</h3>
        <p>{{ brief(room) }}</p>
        <template v-for="ticket in context" :key="ticket.ticket_id">
          <p v-if="ticket.completed_actions">已处理 · {{ ticket.completed_actions }}</p>
          <p v-if="ticket.unresolved_issues">待核实 · {{ ticket.unresolved_issues }}</p>
          <p v-if="ticket.next_action">建议 · {{ ticket.next_action }}</p>
        </template>
        <p v-for="(step,i) in steps" :key="i">{{ step.label }} · {{ {done:'成功',failed:'失败',unknown:'待核实'}[step.state] }}</p>
      </section>
      <section><h3>推荐话术</h3>
        <button v-for="[label,text] in replies.slice(1)" :key="label" class="seat-phrase" @click="insert(text)">{{ text }}</button>
      </section>
      <section><h3>快捷操作</h3>
        <button class="seat-link" @click="$emit('ticket',room.ticket_id)">关联工单</button>
        <button class="seat-link" @click="$emit('change','review')">打开退款审核</button>
        <button v-if="shop" class="seat-link" @click="$emit('change','address')">打开改址审核</button>
        <button v-if="shop" class="seat-link" @click="$emit('change','knowledge')">查阅本店语料</button>
      </section>
    </aside>
  </section>
</template>
