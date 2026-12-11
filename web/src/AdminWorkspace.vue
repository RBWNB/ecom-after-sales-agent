<script setup>
import { onMounted, reactive, ref } from 'vue'
import AdminLogCenter from './AdminLogCenter.vue'
import KnowledgeLibrary from './KnowledgeLibrary.vue'
import { portalRequest } from './portalTransport.js'

const props = defineProps({ profile: { type: Object, required: true } })
defineEmits(['logout'])
const view = ref('accounts')
const accounts = ref([])
const unbound = ref([])
const shops = ref([])
async function assignShop(account, select) {
  const shop = select.value
  select.value = account.shop_id || ''
  await perform(async () => {
    await portalRequest('/api/admin/accounts/' + account.id + '/shop', { method:'PATCH', body:{shop_id:shop} })
    account.shop_id = shop
    notice.value = '店铺分配已保存。'
  })
}
const offset = ref(0)
const hasMoreAccounts = ref(false)
const customer = ref(null)
const sessions = ref([])
const sessionCursor = ref(null)
const selectedThread = ref(null)
const messages = ref([])
const messageSequence = ref(0)
const hasMoreMessages = ref(false)
const form = reactive({ role: 'CUSTOMER', username: '', name: '', password: '', customerId: '', shopId: '' })
const busy = ref(false)
const error = ref('')
const notice = ref('')

function sessionPath() {
  return `/api/admin/customers/${encodeURIComponent(customer.value.customer_id)}/sessions`
}

async function perform(action) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await action() } catch (failure) { error.value = failure.message }
  finally { busy.value = false }
}

async function loadAccounts(next = offset.value) {
  const result = await portalRequest(`/api/admin/accounts?offset=${next}`)
  accounts.value = result.items
  offset.value = next
  hasMoreAccounts.value = result.has_more
}

async function createAccount() {
  await perform(async () => {
    try {
      await portalRequest('/api/admin/accounts', { method: 'POST', body: {
        role: form.role, username: form.username, display_name: form.name, password: form.password,
        shop_id: form.role === 'AGENT' && props.profile.shop_mode ? form.shopId : null,
        customer_id: form.role === 'CUSTOMER' && form.customerId ? form.customerId : null,
      } })
      const role = form.role
      Object.assign(form, { role, username: '', name: '', password: '', customerId: '', shopId: '' })
      await Promise.all([loadAccounts(0), loadUnbound()])
      notice.value = '账号已创建。'
    } finally {
      form.password = ''
    }
  })
}

async function loadUnbound() {
  unbound.value = await portalRequest('/api/admin/customers/unbound')
}

function toggleAccount(account) {
  return perform(async () => {
    await portalRequest(`/api/admin/accounts/${encodeURIComponent(account.id)}`, {
      method: 'PATCH', body: { enabled: !account.enabled },
    })
    await loadAccounts()
    notice.value = account.enabled ? '账号已停用。' : '账号已启用。'
  })
}

function openCustomer(account) {
  return perform(async () => {
    customer.value = account
    selectedThread.value = null
    sessions.value = []
    sessionCursor.value = null
    await loadSessions()
  })
}

async function loadSessions() {
  const cursor = sessionCursor.value
  const page = await portalRequest(sessionPath() + (cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''))
  sessions.value = [...sessions.value, ...page.items]
  sessionCursor.value = page.next_cursor
}

async function loadMessages(threadId, append = false) {
  if (!append) {
    selectedThread.value = threadId
    messages.value = []
    messageSequence.value = 0
    hasMoreMessages.value = false
  }
  const page = await portalRequest(`${sessionPath()}/${encodeURIComponent(threadId)}?after_sequence=${messageSequence.value}`)
  messages.value = [...messages.value, ...page.messages]
  messageSequence.value = page.next_sequence
  hasMoreMessages.value = page.has_more
}

onMounted(() => perform(async () => {
  await Promise.all([loadAccounts(), loadUnbound()])
  if (props.profile.shop_mode) shops.value = await portalRequest('/api/admin/shops')
}))
</script>

<template>
  <main class="page-shell portal-admin">
    <header class="topbar">
      <div class="brand-lockup">
        <img class="brand-mark" src="/project-logo-256.png" alt="">
        <h1 class="brand-title">售后管理后台</h1>
      </div>
      <nav class="surface-nav" aria-label="管理入口">
        <button :class="{ active: view === 'accounts' }" @click="view = 'accounts'">账号与对话</button>
        <button :class="{ active: view === 'logs' }" @click="view = 'logs'">日志中心</button>
        <button v-if="!profile.shop_mode" :class="{ active: view === 'faqs' }" @click="view = 'faqs'">知识库</button>
      </nav>
      <div class="topbar-meta">{{ profile.display_name }}
        <button class="quiet-button" @click="$emit('logout')">退出登录</button>
      </div>
    </header>
    <KnowledgeLibrary v-if="view === 'faqs'" />
    <AdminLogCenter v-else-if="view === 'logs'" />
    <template v-else>
      <p v-if="error" role="alert" class="portal-error">{{ error }}</p>
      <p v-if="notice" role="status">{{ notice }}</p>
      <div class="portal-admin-grid">
        <section class="panel portal-card">
          <h2>账号管理</h2>
          <form class="portal-create-form" @submit.prevent="createAccount">
            <label>角色
              <select v-model="form.role"><option value="CUSTOMER">客户</option><option value="AGENT">坐席</option></select>
            </label>
            <label>账号 <input v-model="form.username" autocomplete="off" minlength="3" maxlength="64" required></label>
            <label>显示名称 <input v-model="form.name" maxlength="120" required></label>
            <label>初始口令 <input v-model="form.password" type="password" autocomplete="new-password" minlength="12" maxlength="128" required></label>
            <label v-if="form.role === 'AGENT' && profile.shop_mode">负责店铺
              <select v-model="form.shopId" required><option value="" disabled>选择店铺</option>
                <option v-for="shop in shops" :key="shop.shop_id" :value="shop.shop_id">{{ shop.display_name }}</option>
              </select>
            </label>
            <label v-if="form.role === 'CUSTOMER'">客户业务档案
              <select v-model="form.customerId">
                <option value="">建立新档案</option>
                <option v-for="item in unbound" :key="item.customer_id" :value="item.customer_id">{{ item.display_name }} · {{ item.customer_id }}</option>
              </select>
            </label>
            <el-button native-type="submit" type="primary" :disabled="busy">创建账号</el-button>
          </form>
          <ul v-if="accounts.length" class="portal-list">
            <li v-for="account in accounts" :key="account.id">
              <div><strong>{{ account.display_name }}</strong><small>{{ account.username }} · {{ account.role === 'AGENT' ? '坐席' : '客户' }} · {{ account.enabled ? '启用' : '停用' }}</small></div>
              <div class="portal-list-actions">
                <label v-if="profile.shop_mode && account.role === 'AGENT'">负责店铺
                  <select :value="account.shop_id || ''" :disabled="busy" @change="assignShop(account,$event.target)">
                    <option value="" disabled>待分配</option>
                    <option v-for="shop in shops" :key="shop.shop_id" :value="shop.shop_id">{{ shop.display_name }}</option>
                  </select>
                </label>
                <button v-if="account.customer_id" class="quiet-button" :disabled="busy" @click="openCustomer(account)">查看对话</button>
                <button class="quiet-button" :disabled="busy" @click="toggleAccount(account)">{{ account.enabled ? '停用' : '启用' }}</button>
              </div>
            </li>
          </ul>
          <p v-else-if="!busy">暂无客户或坐席账号</p>
          <div v-if="offset || hasMoreAccounts" class="portal-list-actions">
            <button class="quiet-button" :disabled="busy || !offset" @click="perform(() => loadAccounts(offset - 20))">上一页</button>
            <button class="quiet-button" :disabled="busy || !hasMoreAccounts" @click="perform(() => loadAccounts(offset + 20))">下一页</button>
          </div>
        </section>
        <section class="panel portal-card">
          <h2>{{ customer ? `${customer.display_name}的对话` : '客户对话' }}</h2>
          <p v-if="!customer">选择客户查看历史对话。</p>
          <p v-else-if="!sessions.length && !busy">该客户暂无对话。</p>
          <template v-else>
            <ul class="portal-list">
              <li v-for="session in sessions" :key="session.thread_id">
                <span>{{ session.title || '新对话' }} <small>{{ session.order_id }}</small></span>
                <button class="quiet-button" :disabled="busy" :aria-pressed="selectedThread === session.thread_id"
                        @click="perform(() => loadMessages(session.thread_id))">查阅</button>
              </li>
            </ul>
            <button v-if="sessionCursor" class="quiet-button" :disabled="busy" @click="perform(loadSessions)">更多对话</button>
            <section v-if="selectedThread" class="portal-messages" aria-label="会话消息">
              <p v-if="!messages.length && !busy">当前页没有消息。</p>
              <article v-for="message in messages" :key="message.id">
                <strong>{{ message.sender_name || ({user:'客户', operator:'人工坐席', system:'系统', assistant:'客服助手'}[message.role]) }}</strong>
                <time v-if="message.timestamp">{{ new Date(message.timestamp).toLocaleString() }}</time>
                <p>{{ message.text }}</p>
              </article>
              <button v-if="hasMoreMessages" class="quiet-button" :disabled="busy"
                      @click="perform(() => loadMessages(selectedThread, true))">更多消息</button>
            </section>
          </template>
        </section>
      </div>
    </template>
  </main>
</template>
