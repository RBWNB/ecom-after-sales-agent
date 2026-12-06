<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { ArrowLeft, Box, Check, Close, Document, Headset, Position, Service, Van } from '@element-plus/icons-vue'
import { orders, shops } from './orders.js'

const props = defineProps({ order: { type: Object, required: true }, thread: { type: Object, required: true } })
const emit = defineEmits(['change', 'choose'])
const shop = computed(() => shops[props.order.shop])
const shopOrders = computed(() => orders.filter(item => item.shop === props.order.shop))
const dialog = ref(null)
const stream = ref(null)
const field = ref(null)
const title = ref(null)
const handoffLabel = computed(() => ({ ai: '智能客服', waiting: '等待人工接入', staff: '人工客服 · 模拟接待' })[props.thread.handoff])
function post(lines, changes = {}) {
  const at = Date.now()
  emit('change', { ...changes, messages: [...props.thread.messages, ...lines.map(([who, text]) => ({ who, text, at }))] })
}
function action(kind) {
  if (kind === 'tracking') {
    post([['user', '查询本单物流'], ['assistant', '模拟物流记录显示：' + props.order.tracking + '。']])
  } else if (kind === 'refund') {
    if (props.thread.refund === 'submitted') {
      post([['assistant', '你已在原型中确认过这笔订单的模拟申请。']])
    } else if (props.order.status === '已签收') {
      post([['user', '体验模拟退款'], ['assistant', '已展示本单的示例确认卡。请核对订单后选择确认或取消。']], { refund: 'pending' })
    } else {
      post([['assistant', '这笔台灯订单用于演示物流查询。可切换到耳机订单体验退款确认卡。']])
    }
  } else if (kind === 'handoff' && props.thread.handoff === 'ai') {
    post([['user', '转人工'], ['system', '已进入本店模拟队列，等待期间可以继续留言。']], { handoff: 'waiting' })
  }
}
function send() {
  const text = props.thread.draft.trim()
  if (!text) return
  const lines = [['user', text]]
  if (props.thread.handoff === 'ai') lines.push(['assistant', '已收到关于「' + props.order.name + '」的留言。你可以体验下方的查物流或转人工。'])
  if (props.thread.handoff === 'staff') lines.push(['staff', '收到你的留言，我会结合这笔订单继续处理。（模拟回复）'])
  post(lines, { draft: '' })
  field.value?.focus()
}
function choose(item) {
  if (dialog.value?.open) dialog.value.close()
  if (item.id !== props.order.id) emit('choose', item)
}
function scrollToLatest() {
  nextTick(() => { if (stream.value) stream.value.scrollTop = stream.value.scrollHeight })
}
watch(() => props.thread.messages.length, scrollToLatest)
onMounted(() => { title.value?.focus({ preventScroll: true }); scrollToLatest() })
</script>

<template>
  <main class="conversation">
    <div class="chat-column">
      <header class="chat-header"><a href="#messages" class="icon-action back" aria-label="返回客服消息"><ArrowLeft /></a><span class="seal large" :class="shop.color">{{ shop.monogram }}</span>
        <div class="chat-title"><h1 ref="title" tabindex="-1">{{ shop.name }}</h1><small>{{ handoffLabel }}</small></div>
        <button class="order-toggle secondary" @click="dialog.showModal()"><Box />本店订单</button>
      </header>
      <div class="context-strip"><img :src="order.photo" alt=""><div><small>正在咨询</small><strong>{{ order.name }}</strong></div><span>¥{{ order.price }}</span></div>
      <div ref="stream" class="stream" role="log" aria-label="咨询记录" aria-live="polite">
        <div class="welcome"><span class="agent-icon"><Headset /></span><div><small>{{ shop.name }} · 智能客服</small><p>你好，想咨询这笔订单的什么问题？</p></div></div>
        <div v-for="(line, index) in thread.messages" :key="index" class="line" :class="line.who">
          <template v-if="line.who === 'system'"><span>{{ line.text }}</span></template>
          <template v-else><small>{{ { user: '我', assistant: '智能客服', staff: '本店坐席' }[line.who] }}</small><p>{{ line.text }}</p></template>
        </div>
      </div>
      <div class="composer">
        <div v-if="thread.refund === 'pending'" class="refund-preview" role="region" aria-label="模拟退款确认"><div><strong>模拟退款确认</strong><small>{{ order.name }} · ¥{{ order.price }} · {{ order.id }}</small></div>
          <div><button class="secondary" @click="post([['system','已取消本单模拟退款。']], { refund: '' })">取消</button><button class="contact" @click="post([['system', '已确认本单模拟退款，仅保存原型回执。']], { refund: 'submitted' })">确认模拟退款</button></div>
        </div>
        <div v-if="thread.handoff === 'waiting'" class="queue"><span>正在等待本店坐席</span><button @click="post([['system', '已取消模拟排队，返回智能客服。']], { handoff: 'ai' })">取消等待</button><button @click="post([['system', '本店模拟坐席已接入。']], { handoff: 'staff' })">模拟接入</button></div>
        <div v-if="thread.handoff === 'ai'" class="quick-actions"><button @click="action('tracking')"><Van />查物流</button><button @click="action('refund')"><Document />模拟退款</button><button @click="action('handoff')"><Service />转人工</button></div>
        <div v-if="thread.handoff === 'staff'" class="queue"><span>本店坐席已接入</span><button @click="post([['system','本次模拟接待已结束。']], { handoff: 'ai' })">结束模拟接待</button></div>
        <form class="write" @submit.prevent="send"><textarea ref="field" rows="1" :value="thread.draft" maxlength="1500" aria-label="咨询内容" placeholder="输入你想咨询的问题…" @input="emit('change', { draft: $event.target.value })" @keydown.enter.exact="event => { if (!event.isComposing && event.keyCode !== 229) { event.preventDefault(); send() } }"></textarea>
          <button class="send" :disabled="!thread.draft.trim()" aria-label="发送消息"><Position /></button></form>
      </div>
    </div>
    <aside class="order-inspector"><h2>本店订单 <small>{{ shopOrders.length }}</small></h2><button v-for="item in shopOrders" :key="item.id" :class="['pick-order', { selected: item.id === order.id }]" :aria-pressed="item.id === order.id" @click="choose(item)">
      <img :src="item.photo" alt=""><span><strong>{{ item.name }}</strong><small>{{ item.status }} · ¥{{ item.price }}</small><em v-if="item.id === order.id">当前咨询</em></span></button>
    </aside>
    <dialog ref="dialog" aria-label="选择本店订单" class="order-sheet" @click="event => { if (event.target === dialog) dialog.close() }">
      <div class="sheet-body"><header><h2>本店订单</h2><button class="icon-action" aria-label="关闭订单选择" @click="dialog.close()"><Close /></button></header>
      <button v-for="item in shopOrders" :key="item.id" :class="['pick-order', { selected: item.id === order.id }]" :aria-pressed="item.id === order.id" @click="choose(item)"><img :src="item.photo" alt=""><span><strong>{{ item.name }}</strong><small>{{ item.status }} · ¥{{ item.price }}</small></span><Check v-if="item.id === order.id" /></button></div>
    </dialog>
  </main>
</template>
