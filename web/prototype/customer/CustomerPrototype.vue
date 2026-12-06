<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ArrowRight, Box, ChatDotRound, CircleCheck, Document, Headset, Search, Shop, SwitchButton, User, Van } from '@element-plus/icons-vue'
import { orders, shops } from './orders.js'
import OrderChat from './OrderChat.vue'
import iconLicense from './icons-LICENSE.txt?url&no-inline'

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
const query = ref('')
const filter = ref('全部')
const filters = ['全部', '运输中', '已签收']
const currentOrder = computed(() => orders.find(order => route.value === 'chat/' + order.id))
const tab = computed(() => currentOrder.value ? 'messages' : route.value)
const visibleOrders = computed(() => orders.filter(order => (filter.value === '全部' || order.status === filter.value)
  && [order.id, order.name, shops[order.shop].name].some(field => field.toLowerCase().includes(query.value.trim().toLowerCase()))))
const recent = computed(() => {
  const sorted = orders.filter(order => threads[order.id].updated)
    .sort((a, b) => threads[b.id].updated - threads[a.id].updated)
  return sorted.filter((order, i) => sorted.findIndex(item => item.shop === order.shop) === i)
})
function syncRoute() {
  const hash = location.hash.slice(1)
  route.value = hash === 'exit' || orders.some(order => hash === 'chat/' + order.id) || navigation.some(item => item.id === hash) ? hash : 'orders'
  if (currentOrder.value && !threads[currentOrder.value.id].updated) threads[currentOrder.value.id].updated = Date.now()
  document.title = (currentOrder.value ? shops[currentOrder.value.shop].name : navigation.find(item => item.id === tab.value)?.label || '体验入口') + ' · 有应售后'
  nextTick(() => heading.value?.focus({ preventScroll: true }))
}
function openChat(order) {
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
      <a class="brand" href="#orders" aria-label="有应售后，返回我的订单"><span class="brand-icon"><Headset /></span><b>有应</b><span class="brand-divider"></span><span class="brand-service">售后服务</span></a>
      <div class="bar-account"><span class="demo-mark">模拟体验</span><a href="#me"><span class="initial">林</span><span class="account-name">小林</span></a></div>
    </div>
  </header>

  <main v-if="route === 'exit'" class="demo-entry"><span class="brand-icon"><Headset /></span><h1>有应售后</h1><p>使用小林的模拟订单体验店铺客服。</p><a class="contact" href="#orders">进入顾客原型</a></main>
  <div v-else class="shell" :class="{ 'chat-shell': currentOrder }">
    <aside class="rail">
      <nav aria-label="顾客服务导航">
        <a v-for="link in navigation" :key="link.id" :href="'#' + link.id" :class="{ active: tab === link.id }" :aria-current="tab === link.id ? 'page' : null"><component :is="link.icon" />{{ link.label }}</a>
      </nav>
      <div v-if="recent.length" class="rail-recents"><h2>最近联系</h2>
        <button v-for="order in recent" :key="order.shop" class="rail-shop" @click="openChat(order)"><span class="seal" :class="shops[order.shop].color">{{ shops[order.shop].monogram }}</span>{{ shops[order.shop].name }}</button>
      </div>
    </aside>

    <OrderChat v-if="currentOrder" :key="currentOrder.id" :order="currentOrder" :thread="threads[currentOrder.id]" @change="recordChange" @choose="openChat" />

    <main v-else-if="tab === 'orders'" class="workspace">
      <div class="page-heading"><div><h1 ref="heading" tabindex="-1">我的订单</h1><p>{{ orders.length }} 笔模拟订单 · {{ Object.keys(shops).length }} 家店铺</p></div>
        <label class="search-field"><Search /><input v-model="query" type="search" aria-label="搜索商品、店铺或订单号" placeholder="搜索商品、店铺或订单号"></label>
      </div>
      <div class="order-filters" role="group" aria-label="订单状态"><button v-for="item in filters" :key="item" :class="{ chosen: filter === item }" :aria-pressed="filter === item" @click="filter = item">{{ item }}<span>{{ item === '全部' ? orders.length : orders.filter(o => o.status === item).length }}</span></button></div>
      <div class="order-list">
        <article v-for="order in visibleOrders" :key="order.id" class="order-card">
          <header><div class="shop-name"><Shop />{{ shops[order.shop].name }}</div><span class="order-status" :class="{ shipping: order.status === '运输中' }"><component :is="order.status === '运输中' ? Van : CircleCheck" />{{ order.status }}</span></header>
          <div class="order-body"><img :src="order.photo" :alt="order.name" width="104" height="104"><div class="product-info"><h2>{{ order.name }}</h2><p>{{ order.variant }}</p><small>数量 1</small></div><strong class="price"><span>¥</span>{{ order.price }}</strong></div>
          <footer><span class="order-meta"><time :datetime="order.date">{{ order.day }}</time><i></i><span>{{ order.id }}</span></span><button class="contact" @click="openChat(order)"><ChatDotRound />联系店铺客服</button></footer>
        </article>
        <div v-if="!visibleOrders.length" class="empty"><Search /><h2>没有找到相关订单</h2><button class="secondary" @click="query = ''; filter = '全部'">查看全部订单</button></div>
      </div>
    </main>

    <main v-else-if="tab === 'messages'" class="workspace"><div class="page-heading"><div><h1 ref="heading" tabindex="-1">客服消息</h1><p>最近联系的店铺</p></div></div>
      <section class="list-panel"><button v-for="order in recent" :key="order.shop" class="contact-row" @click="openChat(order)"><span class="seal large" :class="shops[order.shop].color">{{ shops[order.shop].monogram }}</span><span class="row-copy"><strong>{{ shops[order.shop].name }}</strong><small>{{ lastMessage(order) }}</small></span><time>{{ shortDate(threads[order.id].updated) }}</time><ArrowRight /></button></section>
    </main>

    <main v-else class="workspace"><div class="page-heading"><h1 ref="heading" tabindex="-1">我的</h1></div><section class="list-panel">
      <div class="profile"><span class="initial">林</span><div><h2>小林</h2><small>模拟顾客账号</small></div></div>
      <a class="profile-link" href="#orders"><Box />我的订单<ArrowRight /></a><a class="profile-link" href="#messages"><ChatDotRound />客服消息<ArrowRight /></a>
      <a class="profile-link" :href="iconLicense" target="_blank" rel="noopener"><Document />开源图标许可<ArrowRight /></a>
      <a class="profile-link" href="#exit"><SwitchButton />退出模拟体验<ArrowRight /></a>
    </section></main>
  </div>

  <nav v-if="!currentOrder && route !== 'exit'" class="tabbar" aria-label="手机导航"><a v-for="link in navigation" :key="link.id" :href="'#' + link.id" :aria-current="tab === link.id ? 'page' : null"><component :is="link.icon" />{{ link.label }}</a></nav>
</template>
