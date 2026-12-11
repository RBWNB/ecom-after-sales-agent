<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { Document, Notebook, User } from '@element-plus/icons-vue'
import AdminLogCenter from './AdminLogCenter.vue'
import KnowledgeLibrary from './KnowledgeLibrary.vue'
import { portalRequest } from './portalTransport.js'

const props = defineProps({ profile: { type: Object, required: true } })
defineEmits(['logout'])
const PAGE_SIZE = 20
const sections = [
  { id: 'accounts', label: '账号与对话', icon: User },
  { id: 'logs', label: '日志中心', icon: Document },
  ...(!props.profile.shop_mode ? [{ id: 'faqs', label: '知识库', icon: Notebook }] : []),
]
const view = ref('accounts')
const accounts = ref([])
const unbound = ref([])
const shops = ref([])
const offset = ref(0)
const hasMoreAccounts = ref(false)
const page = computed(() => Math.floor(offset.value / PAGE_SIZE) + 1)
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
/* 快速切换客户或会话时，丢弃过期响应，避免旧列表追加进新上下文。 */
let customerGeneration = 0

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
        role: form.role, username: form.username.trim(), display_name: form.name.trim(), password: form.password,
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

async function assignShop(account, select) {
  const shop = select.value
  select.value = account.shop_id || ''
  await perform(async () => {
    await portalRequest('/api/admin/accounts/' + account.id + '/shop', { method:'PATCH', body:{shop_id:shop} })
    account.shop_id = shop
    notice.value = '店铺分配已保存。'
  })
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
    const generation = ++customerGeneration
    customer.value = account
    selectedThread.value = null
    sessions.value = []
    sessionCursor.value = null
    messages.value = []
    messageSequence.value = 0
    hasMoreMessages.value = false
    await loadSessions(generation)
  })
}

async function loadSessions(generation = customerGeneration) {
  const cursor = sessionCursor.value
  const pageResult = await portalRequest(sessionPath() + (cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''))
  if (generation !== customerGeneration) return
  sessions.value = [...sessions.value, ...pageResult.items]
  sessionCursor.value = pageResult.next_cursor
}

async function loadMessages(threadId, append = false) {
  const generation = customerGeneration
  if (!append) {
    selectedThread.value = threadId
    messages.value = []
    messageSequence.value = 0
    hasMoreMessages.value = false
  }
  const path = `${sessionPath()}/${encodeURIComponent(threadId)}?after_sequence=${messageSequence.value}`
  const pageResult = await portalRequest(path)
  if (generation !== customerGeneration || selectedThread.value !== threadId) return
  messages.value = [...messages.value, ...pageResult.messages]
  messageSequence.value = pageResult.next_sequence
  hasMoreMessages.value = pageResult.has_more
}

const roleLabels = { CUSTOMER: '客户', AGENT: '坐席' }
const senderLabels = { user: '客户', operator: '人工坐席', system: '系统', assistant: '客服助手' }

onMounted(() => perform(async () => {
  await Promise.all([loadAccounts(), loadUnbound()])
  if (props.profile.shop_mode) shops.value = await portalRequest('/api/admin/shops')
}))
</script>

<template>
  <main class="page-shell admin-shell">
    <header class="topbar">
      <div class="brand-lockup">
        <img class="brand-mark" src="/project-logo-256.png" alt="">
        <h1 class="brand-title">有应 · 管理后台</h1>
      </div>
      <nav class="surface-nav" aria-label="管理入口">
        <button v-for="section in sections" :key="section.id" type="button"
          :class="{ active: view === section.id }" :aria-current="view === section.id ? 'page' : undefined"
          @click="view = section.id"><component :is="section.icon" />{{ section.label }}</button>
      </nav>
      <div class="topbar-meta">
        <span>{{ profile.display_name }}</span>
        <button class="quiet-button" type="button" @click="$emit('logout')">退出登录</button>
      </div>
    </header>

    <KnowledgeLibrary v-if="view === 'faqs'" />
    <AdminLogCenter v-else-if="view === 'logs'" />
    <template v-else>
      <p v-if="error" class="conversation-notice error-notice" role="alert">{{ error }}</p>
      <p v-if="notice" class="conversation-notice" role="status">{{ notice }}</p>
      <div class="portal-admin-grid">
        <section class="panel portal-card" aria-label="账号管理">
          <h2>账号管理</h2>
          <p class="card-sub">创建客户与坐席账号，分配店铺或停用。</p>
          <form class="portal-create-form" @submit.prevent="createAccount" :aria-busy="busy">
            <label>角色
              <select v-model="form.role"><option value="CUSTOMER">客户</option><option value="AGENT">坐席</option></select>
            </label>
            <label>账号 <input v-model="form.username" autocomplete="off" minlength="3" maxlength="64" required></label>
            <label>显示名称 <input v-model="form.name" maxlength="120" required></label>
            <label>初始口令 <input v-model="form.password" type="password" autocomplete="new-password" minlength="12" maxlength="128" required placeholder="至少 12 位"></label>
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
            <button class="primary-button" type="submit" :disabled="busy">{{ busy ? '提交中…' : '创建账号' }}</button>
          </form>

          <p v-if="busy && !accounts.length" class="card-sub" role="status">正在读取账号…</p>
          <ul v-if="accounts.length" class="portal-list account-list">
            <li v-for="account in accounts" :key="account.id">
              <div class="account-copy">
                <strong>{{ account.display_name }}</strong>
                <small>{{ account.username }} · {{ roleLabels[account.role] || account.role }}</small>
              </div>
              <div class="portal-list-actions">
                <span class="account-state" :class="{ off: !account.enabled }">{{ account.enabled ? '启用' : '停用' }}</span>
                <label v-if="profile.shop_mode && account.role === 'AGENT'" class="shop-pick">负责店铺
                  <select :value="account.shop_id || ''" :disabled="busy" @change="assignShop(account,$event.target)">
                    <option value="" disabled>待分配</option>
                    <option v-for="shop in shops" :key="shop.shop_id" :value="shop.shop_id">{{ shop.display_name }}</option>
                  </select>
                </label>
                <button v-if="account.customer_id" class="quiet-button" type="button" :disabled="busy" @click="openCustomer(account)">查看对话</button>
                <button class="quiet-button" type="button" :disabled="busy" @click="toggleAccount(account)">{{ account.enabled ? '停用' : '启用' }}</button>
              </div>
            </li>
          </ul>
          <p v-else-if="!busy" class="card-sub">暂无客户或坐席账号。用上方表单创建第一个账号。</p>
          <div v-if="offset || hasMoreAccounts" class="portal-pager">
            <button class="quiet-button" type="button" :disabled="busy || !offset" @click="perform(() => loadAccounts(Math.max(0, offset - PAGE_SIZE)))">上一页</button>
            <span>第 {{ page }} 页</span>
            <button class="quiet-button" type="button" :disabled="busy || !hasMoreAccounts" @click="perform(() => loadAccounts(offset + PAGE_SIZE))">下一页</button>
          </div>
        </section>

        <section class="panel portal-card" aria-label="客户对话">
          <h2>{{ customer ? `${customer.display_name}的对话` : '客户对话' }}</h2>
          <div v-if="!customer" class="portal-empty-state">
            <div class="empty-mark" aria-hidden="true">话</div>
            <h3>选择客户查看历史对话</h3>
            <p>在账号列表点击「查看对话」，这里会展示该客户的会话与公开消息。</p>
          </div>
          <p v-else-if="busy && !sessions.length" class="card-sub" role="status">正在读取对话…</p>
          <p v-else-if="!sessions.length" class="card-sub">该客户暂无对话。</p>
          <template v-else>
            <ul class="portal-list session-rows">
              <li v-for="session in sessions" :key="session.thread_id">
                <button class="session-pick" type="button" :class="{ selected: selectedThread === session.thread_id }"
                  :disabled="busy" :aria-pressed="selectedThread === session.thread_id"
                  @click="perform(() => loadMessages(session.thread_id))">
                  <strong>{{ session.title || '新对话' }}</strong>
                  <small v-if="session.order_id">{{ session.order_id }}</small>
                </button>
              </li>
            </ul>
            <button v-if="sessionCursor" class="quiet-button" type="button" :disabled="busy" @click="perform(() => loadSessions())">更多对话</button>
            <section v-if="selectedThread" class="portal-messages" aria-label="会话消息">
              <p v-if="!messages.length && !busy">当前页没有消息。</p>
              <article v-for="message in messages" :key="message.id">
                <strong>{{ message.sender_name || senderLabels[message.role] || message.role }}</strong>
                <time v-if="message.timestamp">{{ new Date(message.timestamp).toLocaleString() }}</time>
                <p>{{ message.text }}</p>
              </article>
              <button v-if="hasMoreMessages" class="quiet-button" type="button" :disabled="busy"
                @click="perform(() => loadMessages(selectedThread, true))">更多消息</button>
            </section>
          </template>
        </section>
      </div>
    </template>
  </main>
</template>

<style scoped>
.brand-title { margin: 0; }
.surface-nav svg { width: 16px; height: 16px; }
.card-sub { margin: 0 0 14px; color: var(--text-2); font-size: var(--fs-sm); line-height: 1.7; }
.portal-create-form { margin-bottom: 18px; }
.portal-create-form .primary-button { justify-self: start; padding-inline: 22px; }
.account-list li { align-items: flex-start; }
.account-copy { min-width: 0; display: grid; gap: 3px; }
.account-state { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 99px; background: var(--success-soft); color: var(--text-1); font-size: var(--fs-xs); font-weight: 600; white-space: nowrap; }
.account-state::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: var(--success); }
.account-state.off { background: var(--surface-2); color: var(--text-2); }
.account-state.off::before { background: var(--border-strong); }
.shop-pick { display: grid; gap: 4px; color: var(--text-2); font-size: var(--fs-xs); font-weight: 600; }
.shop-pick select { font-size: var(--fs-xs); }
.portal-pager { display: flex; align-items: center; justify-content: flex-end; gap: 10px; margin-top: 14px; color: var(--text-2); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }
.session-rows li { padding: 0; border-top: 0; }
.session-rows li + li { margin-top: 6px; }
.session-pick { width: 100%; display: grid; gap: 3px; justify-items: start; padding: 11px 12px; border: 1px solid transparent; border-radius: var(--r-md); background: transparent; color: var(--text-2); text-align: left; cursor: pointer; transition: .15s; }
.session-pick:hover { background: var(--surface-2); }
.session-pick.selected { border-color: var(--primary-border); background: var(--primary-soft); }
.session-pick strong { color: var(--text-1); font-size: var(--fs-sm); font-weight: 600; line-height: 1.5; overflow-wrap: anywhere; }
.session-pick small { color: var(--text-2); font-size: var(--fs-xs); }
.session-pick:disabled { opacity: .6; cursor: not-allowed; }
.portal-empty-state { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; min-height: 260px; padding: 24px; color: var(--text-2); text-align: center; }
.portal-empty-state h3 { margin: 10px 0 0; color: var(--text-1); font-size: 15px; }
.portal-empty-state p { max-width: 300px; margin: 0; font-size: var(--fs-sm); line-height: 1.7; }
.portal-messages time { display: block; margin-top: 2px; color: var(--text-2); font-size: var(--fs-xs); }
@media (max-width: 900px) {
  .topbar { flex-wrap: wrap; }
  .surface-nav { order: 3; width: 100%; justify-content: center; }
}
</style>