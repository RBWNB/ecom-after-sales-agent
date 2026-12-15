<script setup>
import { vArrival, vProduct } from '../motion.js'
import ThemeToggle from '../ThemeToggle.vue'
import { nextTick, onMounted, ref, watch } from 'vue'
import { ArrowLeft, Box, Check, Close } from '@element-plus/icons-vue'

import Xiaoying from './Xiaoying.vue'
import ChatAttachment from '../ChatAttachment.vue'
import ManagedImage from '../ManagedImage.vue'

const props = defineProps({ order: Object, shop: Object, shopOrders: Array, messages: Array, status: String,
  progress: String, preview: String, returning:Boolean,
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
watch(() => [props.progress, props.preview], () => {
  const el = stream.value
  if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 96) scrollToLatest()
})
onMounted(() => { title.value?.focus({ preventScroll: true }); if (props.messages.length) scrollToLatest() })
</script>
<template>
  <main class="conversation">
    <div class="chat-column">
      <header class="chat-header"><a href="#messages" class="icon-action back" aria-label="返回客服消息"><ArrowLeft /></a>
        <Xiaoying v-if="returning" small class="returning" />
        <span v-else class="seal large" :class="shop.color">{{ shop.monogram }}</span>
        <div class="chat-title"><h1 ref="title" tabindex="-1">{{ shop.name }}</h1><small>{{ status }}</small></div>
        <button class="order-toggle secondary" @click="dialog.showModal()"><Box />本店订单</button>
        <ThemeToggle />
      </header>
      <div class="context-strip" v-product="order.id"><ManagedImage :src="order.photo" :fallback="order.photoFallback" /><div><small>正在咨询</small><strong>{{ order.name }}</strong></div><span>¥{{ order.price }}</span></div>
      <slot name="history" />
      <div ref="stream" v-arrival:chat="messages.length" class="stream" role="log" aria-label="咨询记录" aria-live="polite">
        <slot name="earlier" />
        <slot name="welcome" :scrollToLatest="scrollToLatest"><div class="welcome"><Xiaoying small /><p>{{ greeting }}</p></div></slot>
        <div v-for="(line, index) in messages" :key="line.id || index" class="line" :class="line.who">
          <template v-if="line.who === 'system'"><span>{{ line.text }}</span></template>
          <template v-else><small><Xiaoying v-if="line.who === 'assistant'" small />{{ { user: '我', assistant: '小应', staff: '本店坐席' }[line.who] }}</small><ChatAttachment v-if="line.photoUrl" :src="line.photoUrl" /><slot v-else-if="line.shipment" name="shipment" :snapshot="line.shipment" /><slot v-else-if="line.who === 'assistant'" name="reply" :line="line"><p>{{ line.text }}</p></slot><p v-else>{{ line.text }}</p><details v-for="(source, sourceIndex) in line.citations || []" :key="sourceIndex" class="chat-source"><summary>{{ source.title || '查看引用来源' }}</summary><p>{{ source.quote }}</p></details></template>
        </div>
        <div v-if="progress || preview" class="line live-reply" aria-live="polite">
          <small><Xiaoying small />小应</small>
          <p v-if="preview">{{ preview }}</p>
          <p v-else class="waiting" role="status"><span aria-hidden="true"><i/><i/><i/></span>{{ progress }}</p>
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

<style scoped>
@media(min-width:701px) { .chat-header .theme-toggle { display:none; } }
.chat-header .returning { margin:0 5px; }
.chat-header .returning :deep(.mascot) { font-size:34px; }
@media(max-width:420px) { .chat-header .returning :deep(.mascot) { font-size:24px; } }
.stream { padding-block:16px; }
.stream:has(.shop-guide):not(:has(.line)) { background:var(--paper); }
.waiting { display:flex; align-items:center; gap:10px; font-size:.9rem }
.waiting span { display:inline-flex; gap:4px }
.waiting i { width:5px; height:5px; background:currentColor; border-radius:50%; animation:pulse 1.2s infinite ease-in-out }
.waiting i:nth-child(2) { animation-delay:.15s }
.waiting i:nth-child(3) { animation-delay:.3s }
@keyframes pulse { 0%,65%,100% { opacity:.35 } 30% { opacity:1; transform:translateY(-3px) } }
@media (prefers-reduced-motion:reduce) { .waiting i { animation:none } }
</style>
