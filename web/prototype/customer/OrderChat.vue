<script setup>
import { computed, ref } from 'vue'
import { Document, Position, Service, Van } from '@element-plus/icons-vue'
import ShopChatLayout from '../../src/customer/ShopChatLayout.vue'
import { orders, shops } from './orders.js'

const props = defineProps({ order: { type: Object, required: true }, thread: { type: Object, required: true } })
const emit = defineEmits(['change', 'choose'])
const shop = computed(() => shops[props.order.shop])
const shopOrders = computed(() => orders.filter(item => item.shop === props.order.shop))
const field = ref(null)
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
</script>
<template>
  <ShopChatLayout :order="order" :shop="shop" :shop-orders="shopOrders" :messages="thread.messages" :status="handoffLabel" @choose="emit('choose', $event)">
    <template #composer>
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
    </template>
  </ShopChatLayout>
</template>
