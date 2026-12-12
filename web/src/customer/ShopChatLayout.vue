<script setup>
import ThemeToggle from '../ThemeToggle.vue'
import { nextTick, onMounted, ref, watch } from 'vue'
import { ArrowLeft, Box, Check, Close, Headset } from '@element-plus/icons-vue'

import ChatAttachment from '../ChatAttachment.vue'
import ManagedImage from '../ManagedImage.vue'

const props = defineProps({ order: Object, shop: Object, shopOrders: Array, messages: Array, status: String,
  greeting: { type: String, default: '你好，想咨询这笔订单的什么问题？' } })
const emit = defineEmits(['choose'])
const dialog = ref(null)
const stream = ref(null)
const title = ref(null)
function choose(item) {
  if (dialog.value?.open) dialog.value.close()
  if (item.id !== props.order.id) emit('choose', item)
}
function scrollToLatest() {
  nextTick(() => { if (stream.value) stream.value.scrollTop = stream.value.scrollHeight })
}
watch(() => props.messages.length, scrollToLatest)
onMounted(() => { title.value?.focus({ preventScroll: true }); scrollToLatest() })
</script>
<template>
  <main class="conversation">
    <div class="chat-column">
      <header class="chat-header"><a href="#messages" class="icon-action back" aria-label="返回客服消息"><ArrowLeft /></a><span class="seal large" :class="shop.color">{{ shop.monogram }}</span>
        <div class="chat-title"><h1 ref="title" tabindex="-1">{{ shop.name }}</h1><small>{{ status }}</small></div>
        <button class="order-toggle secondary" @click="dialog.showModal()"><Box />本店订单</button>
        <ThemeToggle />
      </header>
      <div class="context-strip"><ManagedImage :src="order.photo" :fallback="order.photoFallback" /><div><small>正在咨询</small><strong>{{ order.name }}</strong></div><span>¥{{ order.price }}</span></div>
      <slot name="history" />
      <div ref="stream" class="stream" role="log" aria-label="咨询记录" aria-live="polite">
        <slot name="earlier" />
        <div class="welcome"><span class="agent-icon"><Headset /></span><div><small>{{ shop.name }} · 智能客服</small><p>{{ greeting }}</p></div></div>
        <div v-for="(line, index) in messages" :key="line.id || index" class="line" :class="line.who">
          <template v-if="line.who === 'system'"><span>{{ line.text }}</span></template>
          <template v-else><small>{{ { user: '我', assistant: '智能客服', staff: '本店坐席' }[line.who] }}</small><ChatAttachment v-if="line.photoUrl" :src="line.photoUrl" /><slot v-else-if="line.shipment" name="shipment" :snapshot="line.shipment" /><slot v-else-if="line.who === 'assistant'" name="reply" :line="line"><p>{{ line.text }}</p></slot><p v-else>{{ line.text }}</p><details v-for="(source, sourceIndex) in line.citations || []" :key="sourceIndex" class="chat-source"><summary>{{ source.title || '查看引用来源' }}</summary><p>{{ source.quote }}</p></details></template>
        </div>
        <slot name="after-messages" />
      </div>
      <slot name="composer" />
    </div>
    <aside class="order-inspector"><h2>本店订单 <small>{{ shopOrders.length }}</small></h2><button v-for="item in shopOrders" :key="item.id" :class="['pick-order', { selected: item.id === order.id }]" :aria-pressed="item.id === order.id" @click="choose(item)">
      <ManagedImage :src="item.photo" :fallback="item.photoFallback" /><span><strong>{{ item.name }}</strong><small>{{ item.status }} · ¥{{ item.price }}</small><em v-if="item.id === order.id">当前咨询</em></span></button>
    </aside>
    <dialog ref="dialog" aria-label="选择本店订单" class="order-sheet" @click="event => { if (event.target === dialog) dialog.close() }">
      <div class="sheet-body"><header><h2>本店订单</h2><button class="icon-action" aria-label="关闭订单选择" @click="dialog.close()"><Close /></button></header>
      <button v-for="item in shopOrders" :key="item.id" :class="['pick-order', { selected: item.id === order.id }]" :aria-pressed="item.id === order.id" @click="choose(item)"><ManagedImage :src="item.photo" :fallback="item.photoFallback" /><span><strong>{{ item.name }}</strong><small>{{ item.status }} · ¥{{ item.price }}</small></span><Check v-if="item.id === order.id" /></button></div>
    </dialog>
  </main>
</template>
