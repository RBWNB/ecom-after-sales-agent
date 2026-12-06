<script setup>
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { Box, Position, Van } from '@element-plus/icons-vue'
import { portalFetch } from '../portalTransport.js'
import { useConversations } from '../useConversations.js'
import ShopChatLayout from './ShopChatLayout.vue'

const props = defineProps({ order: Object, shop: Object, shopOrders: Array, thread: String })
const emit = defineEmits(['choose','refresh'])
const draft = ref(''), error = ref('')
const flow = useConversations({ storage: null, onError: msg => { error.value = msg }, fetchImpl(path, options = {}) {
  const headers = new Headers(options.headers)
  headers.set('X-After-Sales-Order', props.order.id)
  return portalFetch(path, { ...options, headers })
} })
const { messages, threadId, sessions, sessionCursor, hasMoreHistory, canChat, approval, question, busy, notice, syncError } = flow
const lines = computed(() => messages.value.map(m => ({ who: m.role === 'operator' ? 'staff' : m.role, text: m.text, citations: m.citations })))
async function open() {
  error.value = ''
  if (props.thread) await flow.selectSession(props.thread)
  else await flow.createSession()
  await flow.refreshSessions()
  emit('refresh')
}
async function send(text) {
  error.value = ''
  if (await flow.sendMessage(text)) draft.value = ''
  emit('refresh')
}
onMounted(open)
onBeforeUnmount(flow.dispose)
</script>
<template>
  <ShopChatLayout :order="order" :shop="shop" :shop-orders="shopOrders" :messages="lines" status="智能客服 · 订单查询" greeting="你好，可以查询这笔订单或它的物流。" @choose="emit('choose', $event)">
    <template #history><div v-if="sessions.length > 1 || sessionCursor" class="history-choice"><label>本单历史 <select :value="threadId" @change="emit('choose', order, $event.target.value)"><option v-for="s in sessions" :key="s.thread_id" :value="s.thread_id">{{ s.title }} · {{ s.created_at?.slice(0,10) }}</option></select></label><button v-if="sessionCursor" @click="flow.refreshSessions({append:true})">更多会话</button></div></template>
    <template #earlier><button v-if="hasMoreHistory" class="secondary" @click="flow.refreshCurrent({append:true})">继续载入记录</button></template>
    <template #composer><div class="composer">
      <p v-if="error || notice || syncError" role="alert">{{ error || notice || syncError }} <button class="secondary" @click="open">重新读取</button></p>
      <p v-if="approval" class="refund-preview">本单有待确认的模拟退款 · {{ approval.refund_draft.order_id }} · ¥{{ approval.refund_draft.amount }}。当前入口仅供查看。</p>
      <p v-if="question">历史会话有待回答的问题，当前入口仅供查看。</p>
      <div class="quick-actions"><button :disabled="!canChat || !!question" @click="send('查询订单状态')"><Box />查订单</button><button :disabled="!canChat || !!question" @click="send('查询物流状态')"><Van />查物流</button></div>
      <form class="write" @submit.prevent="send(draft)"><input v-model="draft" aria-label="咨询内容" maxlength="2000" placeholder="查询本单订单或物流"><button class="send" :disabled="!canChat || !!question || !draft.trim()" aria-label="发送消息"><Position /></button></form>
      <small v-if="busy" role="status">正在同步会话…</small>
    </div></template>
  </ShopChatLayout>
</template>
