<script setup>
import { serviceGuide } from './serviceGuide.js'
import { vGlide, vAmount } from '../motion.js'
import ThemeToggle from '../ThemeToggle.vue'
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { ArrowRight, Shop, ShoppingCart, Box, ChatDotRound, SwitchButton, User } from '@element-plus/icons-vue'
import { portalRequest, SESSION_ENDED } from '../portalTransport.js'
import ShoppingDesk from './ShoppingDesk.vue'
import OrderDirectory from './OrderDirectory.vue'
import CustomerOrderChat from './CustomerOrderChat.vue'
import AccountAvatar from '../AccountAvatar.vue'
import earbuds from '../../prototype/customer/photos/earbuds.jpg'
import keyboard from '../../prototype/customer/photos/keyboard.jpg'
import lamp from '../../prototype/customer/photos/lamp.jpg'

const photos = { earbuds, keyboard, lamp }
const labels = { WAITING_FOR_SHIPMENT:'待发货', REFUNDED:'已退款', DELIVERED: '已签收', WAITING_FOR_DELIVERY: '待收货', CANCELLED: '已取消' }
const navigation = [
  { id: 'mall', label: '商城', icon: Shop },
  { id: 'cart', label: '购物车', icon: ShoppingCart },
  { id: 'orders', label: '我的订单', icon: Box },
  { id: 'messages', label: '客服消息', icon: ChatDotRound },
  { id: 'me', label: '我的', icon: User },
]
const cart = ref(null)
const cartFailed = ref(false)
const busy = ref(false)
const notice = ref('')
const cartCount = computed(() => cart.value?.products.reduce((sum, p) => sum + p.quantity, 0) || 0)
let requestId = 0
async function refreshCart() {
  if (busy.value) return
  cartFailed.value = false
  const id = ++requestId
  try {
    const data = await portalRequest('/api/customer/cart')
    if (id === requestId) cart.value = data
  } catch {
    if (id === requestId) {
      cartFailed.value = true
      cart.value = null
    }
  }
}

async function updateCart(change, onAdded) {
  if (busy.value || !cart.value) return
  busy.value = true
  requestId++
  notice.value = ''
  const checkout = Boolean(change.versions)
  try {
    cart.value = await portalRequest('/api/customer/cart' + (checkout ? '/checkout' : ''), {
      method: 'POST', body: { revision: cart.value.revision, ...change },
    })
    if (checkout) {
      await load()
      location.hash = 'orders'
      hash.value = 'orders'
      notice.value = '模拟支付成功，已生成 ' + Object.keys(change.versions).length + ' 笔订单。'
    } else if (tab.value === 'mall') onAdded?.()
  } catch (e) {
    notice.value = e.status === 409 ? '购物车或商品已变化，请重新核对。'
      : e.status === 422 ? '模拟余额不足，请减少购买数量。'
      : '操作结果待确认，请刷新购物车和订单后核对。'
    busy.value = false
    await refreshCart()
  } finally {
    busy.value = false
  }
}
const account = ref(null), orders = ref([]), history = ref([]), ready = ref(false)
const error = ref(''), historyError = ref('')
const hash = ref(location.hash.slice(1))
let listVersion = 0
const shops = computed(() => Object.fromEntries(orders.value.map(o => [o.shop, {
  name: o.shopName, registered: o.shopRegistered, monogram: o.shopName.slice(0, 1), color: o.shop === 'muchuan' ? 'clay' : 'jade',
}])))
const active = computed(() => orders.value.find(o => 'chat/' + encodeURIComponent(o.id) === hash.value.split('/').slice(0, 2).join('/')))
const thread = computed(() => hash.value.split('/')[2] || '')
const tab = computed(() => hash.value.startsWith('chat/') ? 'messages' : navigation.some(n => n.id === hash.value) ? hash.value : 'orders')
const contacts = computed(() => {
  const seen = new Set(), result = []
  for (const row of history.value) {
    const order = orders.value.find(item => item.id === row.order_id)
    if (order && !seen.has(order.shop)) {
      seen.add(order.shop)
      result.push({ order, ...row })
    }
  }
  return result
})
async function refreshHistory() {
  const version = ++listVersion
  try {
    const rows = await portalRequest('/api/customer/recent')
    if (version === listVersion) { history.value = rows; historyError.value = '' }
  } catch (e) { if (version === listVersion) historyError.value = e.message }
}
const returning = ref(false)
function route() {
  if (hash.value !== location.hash.slice(1)) notice.value = ''
  returning.value = Boolean(active.value)
  hash.value = location.hash.slice(1)
  if (ready.value) {
    refreshHistory()
    if (tab.value === 'orders') syncOrders()
    if (['cart', 'mall', 'me'].includes(tab.value)) refreshCart()
  }
}
// 仅在本页保留文字草稿。显式选择的历史会话与订单入口分开，不写入浏览器存储。
const drafts = ref(new Map())
const draft = computed({
  get: () => drafts.value.get(hash.value) || '',
  set: value => value ? drafts.value.set(hash.value, value) : drafts.value.delete(hash.value),
})
function ask(order) {
  const key = 'chat/' + encodeURIComponent(order.id)
  if (!drafts.value.has(key)) drafts.value.set(key, serviceGuide(order).prompts[0])
  choose(order)
}
function choose(order, threadId = '') {
  location.hash = 'chat/' + encodeURIComponent(order.id) + (threadId ? '/' + encodeURIComponent(threadId) : '')
}
function signIn() { location.replace('/') }
async function logout() {
  try { await portalRequest('/api/auth/logout', { method: 'POST' }); signIn() }
  catch (e) { error.value = e.message }
}
let orderVersion = 0, timer
async function refreshOrders() {
    const version = ++orderVersion
    const rows = await portalRequest('/api/customer/orders')
    if (version !== orderVersion) return
    orders.value = rows.map(o => ({
      id: o.order_id, shopRegistered: !!o.shop_id, shop: o.shop_id || 'legacy/' + o.order_id, shopName: o.shop_name || '历史订单（店铺未登记）',
      name: o.item_name, quantity: o.quantity, price: o.amount, status: labels[o.order_status] || o.order_status, variant: o.variant || '',
      date: o.paid_date, day: o.paid_date,
      simulated: !!o.simulated, returned: !!o.returned, refundPending: !!o.refund_pending,
      shipment: o.logistics_status ? {order_id:o.order_id, simulated:!!o.simulated, logistics_status:o.logistics_status,
        last_event_summary:o.last_event_summary, last_event_at:o.last_event_at} : null,
      photo: account.value.media_enabled && o.image_id
        ? '/api/customer/orders/' + encodeURIComponent(o.order_id) + '/image?v=' + encodeURIComponent(o.image_id) : '',
      photoFallback: photos[o.photo_key],
    }))
}

const shippingError = ref('')
async function syncOrders() {
  try {
    await refreshOrders()
    shippingError.value = ''
  } catch {
    shippingError.value = '订单进度暂时无法同步，请刷新重试。'
  }
}
async function load() {
  error.value = ''
  try {
    account.value = await portalRequest('/api/auth/me')
    if (!account.value.customer_orders_enabled) return signIn()
    refreshCart()
    await refreshOrders()
    ready.value = true
    await refreshHistory()
  } catch (e) { error.value = e.message }
}
onMounted(() => {
  timer = setInterval(() => {
    if (!document.hidden && tab.value === 'orders' && orders.value.some(o =>
      o.simulated && !o.returned && o.shipment?.logistics_status !== 'DELIVERED')) syncOrders()
  }, 5000)
  window.addEventListener('hashchange', route); window.addEventListener(SESSION_ENDED, signIn); load() })
onBeforeUnmount(() => { clearInterval(timer); window.removeEventListener('hashchange', route); window.removeEventListener(SESSION_ENDED, signIn) })
</script>
<template>
  <header class="masthead">
    <div class="bar-inner">
      <a class="brand" href="#orders">
        <img class="brand-icon" src="/project-logo-256.png" alt="">
        <b>有应</b><span class="brand-divider"></span><span class="brand-service">售后服务</span>
      </a>
      <a v-if="account" href="#me" class="bar-account"><AccountAvatar :id="account.avatar_id" />{{ account.display_name }}</a>
      <ThemeToggle />
    </div>
  </header>
  <p v-if="error" class="empty" role="alert">{{ error }} <button class="secondary" @click="load">重试</button></p>
  <p v-if="!ready && !error" class="empty" role="status">正在读取本人订单…</p>
  <div v-if="ready" class="shell" :data-returning="returning || undefined" :class="{ 'chat-shell': active }">
    <aside class="rail"><nav v-glide="tab" aria-label="顾客服务导航"
      @animationend="event => { if (event.animationName === 'yy-glide') event.target.removeAttribute('data-glide') }"><a v-for="n in navigation" :key="n.id" :href="'#'+n.id" :class="{ active: tab === n.id }" :aria-current="tab === n.id ? 'page' : null"><component :is="n.icon" />{{ n.label }}<b v-if="n.id === 'cart' && cartCount" v-amount="cartCount" class="count">{{ cartCount }}</b></a></nav>
      <div v-if="contacts.length" class="rail-recents"><h2>最近联系</h2><button v-for="c in contacts" :key="c.order.shop" class="rail-shop" @click="choose(c.order,c.thread_id)"><span class="seal" :class="shops[c.order.shop].color">{{ shops[c.order.shop].monogram }}</span>{{ c.order.shopName }}</button></div>
    </aside>
    <ShoppingDesk v-if="tab === 'mall' || tab === 'cart'" :tab="tab" :cart="cart" :busy="busy"
      :failed="cartFailed" :photos="photos" :media="account.media_enabled" :notice="notice" @refresh="refreshCart" @update="updateCart" />
    <CustomerOrderChat v-else-if="active" v-model:draft="draft" :key="hash" :shop-mode="account.shop_mode" :order="active" :shop="shops[active.shop]" :shop-orders="orders.filter(o => o.shop === active.shop)" :thread="thread" @choose="choose" @refresh="refreshHistory" />
    <main v-else-if="hash.startsWith('chat/')" class="empty"><h1>未找到本人订单</h1><a class="contact" href="#orders">返回我的订单</a></main>
    <OrderDirectory @ask="ask" v-else-if="tab === 'orders'" :notice="shippingError || notice" @refresh="syncOrders" :orders="orders" :shops="shops" @choose="choose" />
    <main v-else-if="tab === 'messages'" class="workspace"><div class="page-heading"><h1>客服消息</h1></div>
      <p v-if="historyError" role="alert">{{ historyError }} <button class="secondary" @click="refreshHistory">重新读取</button></p>
      <section class="list-panel"><button v-for="c in contacts" :key="c.order.shop" class="contact-row" @click="choose(c.order,c.thread_id)"><span class="seal large" :class="shops[c.order.shop].color">{{ shops[c.order.shop].monogram }}</span><span class="row-copy"><strong>{{ c.order.shopName }}</strong><small>{{ c.order.name }} · {{ c.title }}</small></span><ArrowRight /></button>
      <div v-if="!contacts.length && !historyError" class="empty">暂无店铺咨询。<a class="contact" href="#orders">从订单联系店铺</a></div></section>
    </main>
    <main v-else class="workspace">
      <div class="page-heading"><h1>我的</h1></div>
      <section class="list-panel">
        <div class="profile profile-media">
          <strong>{{ account.display_name }}</strong>
          <AccountAvatar v-if="account.media_enabled" :id="account.avatar_id" editable @updated="account.avatar_id = $event" />
        </div>
        <div class="profile-link">模拟余额 <strong v-if="cart">¥{{ cart.balance }}</strong>
          <button v-else class="secondary" @click="refreshCart">重新读取</button>
        </div>
        <a class="profile-link" href="#cart"><ShoppingCart />购物车</a>
        <a class="profile-link" href="#orders"><Box />我的订单</a><a class="profile-link" href="#messages"><ChatDotRound />客服消息</a>
        <button class="profile-link" @click="logout"><SwitchButton />退出登录</button>
      </section>
    </main>
  </div>
  <nav v-if="ready && !active" class="tabbar" aria-label="手机导航"><a v-for="n in navigation" :key="n.id" :href="'#'+n.id" :aria-current="tab === n.id ? 'page' : null"><component :is="n.icon" />{{ n.label }}<b v-if="n.id === 'cart' && cartCount" v-amount="cartCount" class="count">{{ cartCount }}</b></a></nav>
</template>

<style scoped>
.count {
  background: var(--accent);
  color: var(--night-action, white);
  font-size: 12px;
  padding: 0 5px;
  border-radius: 12px;
}
.tabbar a { position: relative; min-width: 0; flex: 1; }
.tabbar .count { position: absolute; top: 0; left: 56%; }
.profile-link strong { margin-left: auto; color: var(--accent); }
.profile-media{display:grid;gap:12px}
</style>
