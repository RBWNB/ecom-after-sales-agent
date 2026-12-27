<script setup>
import { vChatOrigin } from './echo.js'
import { withWelcome } from './serviceGuide.js'
import { vArrival, vProduct } from '../motion.js'
import ThemeToggle from '../ThemeToggle.vue'
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { ArrowLeft, Box, Check, Close } from '@element-plus/icons-vue'

import AgentTrace from './AgentTrace.vue'
import Xiaoying from './Xiaoying.vue'
import ChatAttachment from '../ChatAttachment.vue'
import ManagedImage from '../ManagedImage.vue'

const props = defineProps({ order: Object, shop: Object, shopOrders: Array, messages: Array, status: String,
  followRequest: Number, progress: String, preview: String, returning:Boolean, welcome:Object,
  greeting: { type: String, default: '你好，想咨询这笔订单的什么问题？' } })
const emit = defineEmits(['choose','displayed'])
const dialog = ref(null)
const stream = ref(null)
const title = ref(null)
// 仅观察已经进入消息流的正式回复。用户上滑、页面隐藏时不替尚未看到的回复发送回执。
let observer
function observeReplies() {
  observer?.disconnect()
  if (!observer || document.hidden) return
  for (const node of stream.value.querySelectorAll('[data-reply]')) observer.observe(node)
}
onMounted(()=>{
  if (!window.IntersectionObserver) return
  observer = new IntersectionObserver(entries=>{
    if (document.hidden) return
    const ids = entries.filter(e=>e.isIntersecting && e.target.isConnected && stream.value?.contains(e.target))
      .map(e=>e.target.dataset.reply).filter(Boolean)
    if (ids.length) emit('displayed',ids)
  },{root:stream.value})
  observeReplies()
  document.addEventListener('visibilitychange',observeReplies)
})
onBeforeUnmount(()=>{
  observer?.disconnect()
  document.removeEventListener('visibilitychange',observeReplies)
})
// 流式预览只更新文本，正式回复新增或替换后才改变观察目标。
const vReply = {
  mounted(node) {
    if (node.dataset.reply && !document.hidden) observer?.observe(node)
  },
  updated(node, { value, oldValue }) {
    if (value===oldValue) return
    observer?.unobserve(node)
    if (value && !document.hidden) observer?.observe(node)
  },
  beforeUnmount(node) { observer?.unobserve(node) },
}
function replyId(line) {
  if (/^(address-reviewed-|refund-review:)/.test(line.id)) return line.id
  if (line.who==='staff') return line.id
  if (line.who==='assistant' && line.sequence && !line.traceOnly) return 'ai:'+line.sequence
}
function choose(item) {
  if (dialog.value?.open) dialog.value.close()
  if (item.id !== props.order.id) emit('choose', item)
}
// 用稳定消息 ID 定位欢迎卡，载入更多历史时不会把它推到新回复后面。
const guideRow = { id: Symbol('welcome') }
const rows = computed(() => withWelcome(props.messages, props.welcome, guideRow))
// 欢迎卡之前的历史消息不播放新消息上浮动画，避免从视口上沿露出。
const liveTrace = computed(() => props.messages.findLast(row => row.trace?.status === 'running'))
const arrivals = computed(() => rows.value.length - rows.value.indexOf(guideRow) - 1)
function scrollToLatest() {
  nextTick(() => {
    const el = stream.value
    if (!el) return
    const guide = el.querySelector(':scope > .shop-guide')
    // 欢迎卡可能高于聊天视口，从卡片顶部开始阅读，后续消息正常滚到底部。
    if (props.welcome?.entering && rows.value.at(-1) === guideRow && guide) {
      el.scrollTop = guide.offsetTop - 16
    } else {
      el.scrollTop = el.scrollHeight
    }
  })
}
// 新发言和主动查询定位到最新消息。收到后台更新时尊重用户上滑阅读的位置。
watch([() => props.welcome, () => props.followRequest], scrollToLatest)
watch([() => props.messages.length, () => props.messages.find(row => row.shipment)?.id,
  () => props.progress, () => props.preview, () => liveTrace.value?.trace.steps.length,
  () => props.messages.at(-1)?.text], () => {
  const el = stream.value
  if (!el) return
  if (el.scrollHeight - el.scrollTop - el.clientHeight < 96) scrollToLatest()
})
onMounted(() => { title.value?.focus({ preventScroll: true }); if (props.messages.length) scrollToLatest() })
</script>
<template>
  <main class="conversation">
    <div class="chat-column">
      <header v-chat-origin="order.id" class="chat-header"><a href="#messages" class="icon-action back" aria-label="返回客服消息"><ArrowLeft /></a>
        <Xiaoying v-if="returning" small class="returning" />
        <span v-else class="seal large" :class="shop.color">{{ shop.monogram }}</span>
        <div class="chat-title"><h1 ref="title" tabindex="-1">{{ shop.name }}</h1><small>{{ status }}</small></div>
        <button class="order-toggle secondary" @click="dialog.showModal()"><Box />本店订单</button>
        <ThemeToggle />
      </header>
      <div class="context-strip" v-product="order.id"><ManagedImage :src="order.photo" :fallback="order.photoFallback" /><div><small>正在咨询</small><strong>{{ order.name }}</strong></div><span>¥{{ order.price }}</span><slot name="contextActions" /></div>
      <slot name="history" />
      <div ref="stream" v-arrival:chat="arrivals" class="stream" role="log" aria-label="咨询记录" aria-live="polite">
        <slot name="earlier" />
        <template v-for="(line, index) in rows" :key="line.trace ? 'trace-' + line.turnId : line.id ?? index">
          <slot v-if="line === guideRow" name="welcome"><div class="welcome"><Xiaoying small /><p>{{ greeting }}</p></div></slot>
          <div v-else class="line" :class="line.who"
            v-reply="replyId(line)" :data-reply="replyId(line)">
            <template v-if="line.who === 'system'"><span>{{ line.text }}</span></template>
            <template v-else>
              <small><Xiaoying v-if="line.who === 'assistant'" small />{{ { user: '我', assistant: '小应', staff: '本店坐席' }[line.who] }}</small>
              <ChatAttachment v-if="line.photoUrl" :src="line.photoUrl" />
              <slot v-else-if="line.shipment" name="shipment" :snapshot="line.shipment" />
              <template v-else-if="line.traceOnly"><p v-if="line.text">{{ line.text }}</p></template>
              <slot v-else-if="line.who === 'assistant'" name="reply" :line="line"><p>{{ line.text }}</p></slot>
              <p v-else>{{ line.text }}</p>
              <details v-for="(source, sourceIndex) in line.citations || []" :key="sourceIndex" class="chat-source"><summary>{{ source.title || '查看引用来源' }}</summary>
                <p>{{ source.quote }}</p>
              </details>
              <AgentTrace v-if="line.trace" :turn="line.trace" />
            </template>
          </div>
        </template>
        <div v-if="!liveTrace && (progress || preview)" class="line live-reply" aria-live="polite">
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
.stream { position:relative; padding-block:16px; }
.stream:has(> .shop-guide.entering:last-child), .stream:has(.shop-guide):not(:has(.line)) { background:var(--paper); }
.waiting { display:flex; align-items:center; gap:10px; font-size:.9rem }
.waiting span { display:inline-flex; gap:4px }
.waiting i { width:5px; height:5px; background:currentColor; border-radius:50%; animation:pulse 1.2s infinite ease-in-out }
.waiting i:nth-child(2) { animation-delay:.15s }
.waiting i:nth-child(3) { animation-delay:.3s }
@keyframes pulse { 0%,65%,100% { opacity:.35 } 30% { opacity:1; transform:translateY(-3px) } }
@media (prefers-reduced-motion:reduce) { .waiting i { animation:none } }
</style>
