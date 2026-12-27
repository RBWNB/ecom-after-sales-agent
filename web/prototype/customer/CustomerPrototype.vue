<script setup>
import { vGlide } from '../../src/motion.js'
import ThemeToggle from '../../src/ThemeToggle.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ArrowRight, Box, ChatDotRound, User } from '@element-plus/icons-vue'
import { orders, shops } from './orders.js'
import { serviceSamples } from './serviceSamples.js'
import CustomerProfile from '../../src/customer/CustomerProfile.vue'
import OrderDirectory from '../../src/customer/OrderDirectory.vue'
import OrderChat from './OrderChat.vue'
import iconLicense from './icons-LICENSE.txt?url&no-inline'

const samples=reactive(serviceSamples(orders))
const navigation = [
  { id: 'orders', label: '我的订单', icon: Box },
  { id: 'messages', label: '客服消息', icon: ChatDotRound },
  { id: 'me', label: '我的', icon: User },
]
const storageKey = 'customer-prototype:conversations:v1'
const blankThread = () => ({ messages: [], handoff: 'ai', refund: '', updated: 0, draft: '' })
const threads = reactive(Object.fromEntries(orders.map(order => [order.id, blankThread()])))
const sampleTime = new Date('2026-12-05T11:12:00+08:00').getTime()
Object.assign(threads[orders[1].id], { updated: sampleTime, messages: [
  { who: 'user', text: '我想查一下键盘的物流。', at: sampleTime - 60000 },
  { who: 'assistant', text: '这笔键盘订单的包裹已签收。', at: sampleTime },
] })
try {
  const saved = JSON.parse(sessionStorage.getItem(storageKey))
  for (const order of orders) {
    const savedThread = saved?.[order.id]
    if (Array.isArray(savedThread?.messages)) Object.assign(threads[order.id], savedThread)
  }
} catch { /* 隐私模式下仍可在当前页面体验。 */ }
watch(threads, () => {
  try { sessionStorage.setItem(storageKey, JSON.stringify(threads)) } catch { /* 保留内存会话。 */ }
}, { deep: true })

const route = ref('orders')
const heading = ref(null)
const currentOrder = computed(() => orders.find(order => route.value === 'chat/' + order.id))
const tab = computed(() => currentOrder.value ? 'messages' : route.value)
const recent = computed(() => {
  const sorted = orders.filter(order => threads[order.id].updated)
    .sort((a, b) => threads[b.id].updated - threads[a.id].updated)
  return sorted.filter((order, i) => sorted.findIndex(item => item.shop === order.shop) === i)
})
function syncRoute() {
  const hash = location.hash.slice(1)
  if (hash==='me' || route.value==='me') window.scrollTo({top:0,behavior:'instant'})
  route.value = hash === 'exit' || orders.some(order => hash === 'chat/' + order.id) || navigation.some(item => item.id === hash) ? hash : 'orders'
  if (currentOrder.value && !threads[currentOrder.value.id].updated) threads[currentOrder.value.id].updated = Date.now()
  document.title = (currentOrder.value ? shops[currentOrder.value.shop].name : navigation.find(item => item.id === tab.value)?.label || '体验入口') + ' · 有应售后'
  nextTick(() => heading.value?.focus({ preventScroll: true }))
}
function exitDemo() { location.hash='exit' }
function openChat(order,question) {
  if (typeof question==='string' && !threads[order.id].draft) threads[order.id].draft=question
  threads[order.id].updated = Date.now()
  location.hash = 'chat/' + order.id
}
function lastMessage(order) {
  const thread = threads[order.id]
  if (thread.handoff === 'waiting') return '正在等待本店坐席'
  return thread.messages.at(-1)?.text || '继续咨询这笔订单'
}
function shortDate(time) {
  return new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric' }).format(time)
}
function recordChange(changes) {
  Object.assign(threads[currentOrder.value.id], changes, { updated: Date.now() })
}
onMounted(() => {
  syncRoute()
  window.addEventListener('hashchange', syncRoute)
})
onBeforeUnmount(() => window.removeEventListener('hashchange', syncRoute))
</script>

<template>
  <header class="masthead">
    <div class="bar-inner">
      <a class="brand" href="#orders" aria-label="有应售后，返回我的订单"><img class="brand-icon" src="/project-logo-256.png" alt=""><b>有应</b><span class="brand-divider"></span><span class="brand-service">售后服务</span></a>
      <div class="bar-account"><span class="demo-mark">模拟体验</span><a href="#me"><span class="initial">林</span><span class="account-name">小林</span></a></div>
      <ThemeToggle />
    </div>
  </header>

  <main v-if="route === 'exit'" class="demo-entry"><img class="brand-icon" src="/project-logo-256.png" alt=""><h1>有应售后</h1><p>使用小林的模拟订单体验店铺客服。</p><a class="contact" href="#orders">进入顾客原型</a></main>
  <div v-else class="shell" :class="{ 'chat-shell': currentOrder }">
    <aside class="rail">
      <nav v-glide="tab" aria-label="顾客服务导航">
        <a v-for="link in navigation" :key="link.id" :href="'#' + link.id" :class="{ active: tab === link.id }" :aria-current="tab === link.id ? 'page' : null"><component :is="link.icon" />{{ link.label }}</a>
      </nav>
      <div v-if="recent.length" class="rail-recents"><h2>最近联系</h2>
        <button v-for="order in recent" :key="order.shop" class="rail-shop" @click="openChat(order)"><span class="seal" :class="shops[order.shop].color">{{ shops[order.shop].monogram }}</span>{{ shops[order.shop].name }}</button>
      </div>
    </aside>

    <OrderChat v-if="currentOrder" :key="currentOrder.id" :order="currentOrder" :thread="threads[currentOrder.id]" @change="recordChange" @choose="openChat" />

    <OrderDirectory v-else-if="tab === 'orders'" :orders="orders" :shops="shops" @choose="openChat" />

    <main v-else-if="tab === 'messages'" class="workspace"><div class="page-heading"><div><h1 ref="heading" tabindex="-1">客服消息</h1><p>最近联系的店铺</p></div></div>
      <section class="list-panel"><button v-for="order in recent" :key="order.shop" class="contact-row" @click="openChat(order)"><span class="seal large" :class="shops[order.shop].color">{{ shops[order.shop].monogram }}</span><span class="row-copy"><strong>{{ shops[order.shop].name }}</strong><small>{{ lastMessage(order) }}</small></span><time>{{ shortDate(threads[order.id].updated) }}</time><ArrowRight /></button></section>
    </main>

    <CustomerProfile v-else :account="{display_name:'小林'}" :orders="orders"
      :history="recent.map(o=>({order_id:o.id,title:lastMessage(o)}))" balance="3993.00"
      :demo="{samples}"
      @ask="openChat" @choose="openChat" @logout="exitDemo">
      <a :href="iconLicense" target="_blank" rel="noopener">开源图标许可</a>
    </CustomerProfile>
  </div>

  <nav v-if="!currentOrder && route !== 'exit'" class="tabbar" aria-label="手机导航"><a v-for="link in navigation" :key="link.id" :href="'#' + link.id" :aria-current="tab === link.id ? 'page' : null"><component :is="link.icon" />{{ link.label }}</a></nav>
</template>
