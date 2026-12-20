<script setup>
import { vGlide, vRefresh } from './motion.js'
import PortalSelect from './PortalSelect.vue'
import ThemeToggle from './ThemeToggle.vue'
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { ArrowLeft, ChatDotRound, Close, Document, Notebook, Plus, Shop, User } from '@element-plus/icons-vue'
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
const sheet = ref(null)
const action = ref('')
const target = ref(null)
const selectedShop = ref(null)
const shopNames = computed(() => new Map(shops.value.map(shop => [shop.shop_id, shop.display_name])))
const roleOptions = [{ value: 'CUSTOMER', label: '客户' }, { value: 'AGENT', label: '坐席' }]
const shopOptions = computed(() => shops.value.map(shop => ({ value: shop.shop_id, label: shop.display_name })))
const customerOptions = computed(() => [
  { value: '', label: '建立新档案' },
  ...unbound.value.map(item => ({ value: item.customer_id, label: item.display_name + ' · ' + item.customer_id })),
])
const saving = computed(() => busy.value && action.value !== 'sessions')
const sessions = ref([])
const sessionCursor = ref(null)
const selectedThread = ref(null)
const messages = ref([])
const messageSequence = ref(0)
const hasMoreMessages = ref(false)
const form = reactive({ role: 'CUSTOMER', username: '', name: '', password: '', customerId: '', shopId: null })
const needsShop = computed(() => form.role === 'AGENT' && props.profile.shop_mode)
const busy = ref(false)
const error = ref('')
const notice = ref('')
/* 快速切换客户或会话时，丢弃过期响应，避免旧列表追加进新上下文。 */
let customerGeneration = 0

function sessionPath() {
  return `/api/admin/customers/${encodeURIComponent(target.value.customer_id)}/sessions`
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

async function openSheet(kind, account = null) {
  error.value = ''
  notice.value = ''
  target.value = account
  selectedShop.value = account?.shop_id || null
  action.value = kind
  await nextTick()
  sheet.value.showModal()
}

function resetSheet() {
  if (sheet.value?.open) return
  if (action.value === 'sessions') customerGeneration++
  target.value = null
  action.value = ''
  Object.assign(form, { role: 'CUSTOMER', username: '', name: '', password: '', customerId: '', shopId: null })
}

async function createAccount() {
  if (needsShop.value && !form.shopId) return
  await perform(async () => {
    try {
      await portalRequest('/api/admin/accounts', { method: 'POST', body: {
        role: form.role, username: form.username.trim(), display_name: form.name.trim(), password: form.password,
        shop_id: form.role === 'AGENT' && props.profile.shop_mode ? form.shopId : null,
        customer_id: form.role === 'CUSTOMER' && form.customerId ? form.customerId : null,
      } })
      sheet.value?.close()
      notice.value = '账号已创建。'
      try {
        await Promise.all([loadAccounts(0), loadUnbound()])
      } catch {
        error.value = '账号已创建，列表更新失败，请刷新页面。'
      }
    } finally {
      form.password = ''
    }
  })
}

async function loadUnbound() {
  unbound.value = await portalRequest('/api/admin/customers/unbound')
}

function saveAccount() {
  const account = target.value
  const assigning = action.value === 'shop'
  if (assigning && (!selectedShop.value || selectedShop.value === account.shop_id)) return
  const body = assigning ? { shop_id: selectedShop.value } : { enabled: !account.enabled }
  return perform(async () => {
    const path = '/api/admin/accounts/' + encodeURIComponent(account.id)
    await portalRequest(assigning ? path + '/shop' : path, { method: 'PATCH', body })
    Object.assign(account, body)
    notice.value = assigning ? '店铺分配已保存。' : account.enabled ? '账号已启用。' : '账号已停用。'
    sheet.value.close()
  })
}

function openCustomer(account) {
  return perform(async () => {
    const generation = ++customerGeneration
    selectedThread.value = null
    sessions.value = []
    sessionCursor.value = null
    messages.value = []
    messageSequence.value = 0
    hasMoreMessages.value = false
    await openSheet('sessions', account)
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
      <nav v-glide="view" class="surface-nav" aria-label="管理入口">
        <button v-for="section in sections" :key="section.id" type="button"
          :class="{ active: view === section.id }" :aria-current="view === section.id ? 'page' : undefined"
          @click="view = section.id"><component :is="section.icon" />{{ section.label }}</button>
      </nav>
      <div class="topbar-meta">
        <ThemeToggle />
        <span>{{ profile.display_name }}</span>
        <button class="quiet-button" type="button" @click="$emit('logout')">退出登录</button>
      </div>
    </header>

    <KnowledgeLibrary v-if="view === 'faqs'" />
    <AdminLogCenter v-else-if="view === 'logs'" />
    <template v-else>
      <p v-if="error && !action" class="conversation-notice error-notice" role="alert">{{ error }}</p>
      <p v-if="notice" class="conversation-notice" role="status">{{ notice }}</p>
      <section class="panel directory" aria-label="账号管理">
        <header class="directory-head">
          <h2>账号管理</h2>
          <button class="primary-button" :disabled="busy" @click="openSheet('create')">
            <Plus aria-hidden="true" />新建账号
          </button>
        </header>
        <div v-if="accounts.length" class="account-row column-labels" aria-hidden="true">
          <span>名称与账号</span><span>角色</span><span>状态</span><span>操作</span>
        </div>
        <ul v-if="accounts.length" v-refresh="page" class="account-list">
          <li v-for="account in accounts" :key="account.id" class="account-row">
            <div class="account-copy">
              <strong>{{ account.display_name }}</strong>
              <small>{{ account.username }}</small>
            </div>
            <div class="account-role">
              {{ roleLabels[account.role] || account.role }}
              <small v-if="profile.shop_mode && account.role === 'AGENT'">
                {{ shopNames.get(account.shop_id) || account.shop_id || '待分配店铺' }}
              </small>
            </div>
            <span class="account-state" :class="{ off: !account.enabled }">{{ account.enabled ? '已启用' : '已停用' }}</span>
            <div class="row-actions">
              <button v-if="account.customer_id" :disabled="busy" @click="openCustomer(account)">
                <ChatDotRound aria-hidden="true" />查看对话
              </button>
              <button v-if="profile.shop_mode && account.role === 'AGENT'" :disabled="busy" @click="openSheet('shop', account)">
                <Shop aria-hidden="true" />{{ account.shop_id ? '调整店铺' : '分配店铺' }}
              </button>
              <button class="change-state" :disabled="busy" @click="openSheet('status', account)">
                {{ account.enabled ? '停用' : '启用' }}
              </button>
            </div>
          </li>
        </ul>
        <p v-else-if="busy" role="status">正在读取账号…</p>
        <p v-else-if="!error">暂无账号，点击「新建账号」添加客户或坐席。</p>
        <div v-if="offset || hasMoreAccounts" class="portal-pager">
          <button class="quiet-button" type="button" :disabled="busy || !offset" @click="perform(() => loadAccounts(Math.max(0, offset - PAGE_SIZE)))">上一页</button>
          <span>第 {{ page }} 页</span>
          <button class="quiet-button" type="button" :disabled="busy || !hasMoreAccounts" @click="perform(() => loadAccounts(offset + PAGE_SIZE))">下一页</button>
        </div>
      </section>
      <dialog ref="sheet" class="portal-card account-sheet" aria-labelledby="sheet-heading"
        @cancel="saving && $event.preventDefault()" @close="resetSheet">
        <header class="sheet-head">
          <h2 id="sheet-heading">
            <template v-if="action === 'create'">新建账号</template>
            <template v-else-if="action === 'sessions'">{{ target.display_name }}的对话</template>
            <template v-else-if="action === 'shop'">{{ target.shop_id ? '调整店铺' : '分配店铺' }}</template>
            <template v-else-if="target">{{ target.enabled ? '停用账号' : '启用账号' }}</template>
          </h2>
          <button type="button" class="dismiss" aria-label="关闭" :disabled="saving" @click="sheet.close()"><Close /></button>
        </header>
        <p v-if="error" class="conversation-notice error-notice" role="alert">{{ error }}</p>
        <form v-if="action === 'create'" class="portal-create-form" @submit.prevent="createAccount" :aria-busy="busy">
          <fieldset :disabled="busy">
            <div class="account-choice">角色
              <PortalSelect v-model="form.role" label="角色" :options="roleOptions" :append-to="sheet" :disabled="busy"/>
            </div>
            <label>账号 <input v-model="form.username" autocomplete="off" minlength="3" maxlength="64" required></label>
            <label>显示名称 <input v-model="form.name" maxlength="120" required></label>
            <label>初始口令 <input v-model="form.password" type="password" autocomplete="new-password" minlength="12" maxlength="128" required placeholder="至少 12 位"></label>
            <div v-if="needsShop" class="account-choice">负责店铺
              <PortalSelect v-model="form.shopId" label="负责店铺" placeholder="选择店铺" :options="shopOptions"
                :append-to="sheet" :disabled="busy"/>
            </div>
            <div v-if="form.role === 'CUSTOMER'" class="account-choice">客户业务档案
              <PortalSelect v-model="form.customerId" label="客户业务档案" :options="customerOptions"
                :append-to="sheet" :disabled="busy"/>
            </div>
          </fieldset>
          <footer>
            <button type="button" class="quiet-button" :disabled="busy" @click="sheet.close()">取消</button>
            <button class="primary-button" type="submit" :disabled="busy || (needsShop && !form.shopId)">{{ busy ? '提交中…' : '创建账号' }}</button>
          </footer>
        </form>
        <form v-else-if="action === 'shop' || action === 'status'" @submit.prevent="saveAccount">
          <p class="target-name">{{ target.display_name }}（{{ target.username }}）</p>
          <template v-if="action === 'shop'">
            <div class="account-choice">负责店铺
              <PortalSelect v-model="selectedShop" label="负责店铺" placeholder="选择店铺" :options="shopOptions"
                :append-to="sheet" :disabled="busy"/>
            </div>
            <p v-if="target.shop_id" class="card-sub">调店后，进行中的接待将重新排队，正在处理的退款审核也会释放。</p>
          </template>
          <p v-else class="card-sub">{{ target.enabled ? '停用后，该账号将无法登录。' : '启用后，该账号可以重新登录。' }}</p>
          <footer>
            <button type="button" class="quiet-button" :disabled="busy" @click="sheet.close()">取消</button>
            <button v-if="action === 'shop'" class="primary-button" :disabled="busy || !selectedShop || selectedShop === target.shop_id">保存分配</button>
            <button v-else :class="target.enabled ? 'quiet-button danger' : 'primary-button'" :disabled="busy">
              {{ target.enabled ? '确认停用' : '确认启用' }}
            </button>
          </footer>
        </form>
        <template v-else-if="action === 'sessions'">
          <p v-if="busy && !sessions.length" role="status">正在读取对话…</p>
          <p v-else-if="!sessions.length && !error">该客户暂无对话。</p>
          <template v-else-if="!selectedThread">
            <ul class="portal-list session-rows">
              <li v-for="session in sessions" :key="session.thread_id">
                <button class="session-pick" type="button" :disabled="busy"
                  @click="perform(() => loadMessages(session.thread_id))">
                  <strong>{{ session.title || '新对话' }}</strong>
                  <small v-if="session.order_id">{{ session.order_id }}</small>
                </button>
              </li>
            </ul>
            <button v-if="sessionCursor" class="quiet-button" type="button" :disabled="busy" @click="perform(() => loadSessions())">更多对话</button>
          </template>
          <template v-else>
            <button class="back" :disabled="busy" @click="selectedThread = null"><ArrowLeft />返回对话列表</button>
            <section class="portal-messages" aria-label="会话消息">
              <p v-if="!messages.length && busy" role="status">正在读取消息…</p>
              <p v-else-if="!messages.length && !error">当前页没有消息。</p>
              <article v-for="message in messages" :key="message.id">
                <strong>{{ message.sender_name || senderLabels[message.role] || message.role }}</strong>
                <time v-if="message.timestamp">{{ new Date(message.timestamp).toLocaleString() }}</time>
                <p>{{ message.text }}</p>
              </article>
              <button v-if="hasMoreMessages" class="quiet-button" type="button" :disabled="busy"
                @click="perform(() => loadMessages(selectedThread, true))">更多消息</button>
            </section>
          </template>
        </template>
      </dialog>
    </template>
  </main>
</template>

<style scoped>
.brand-title, .directory h2, .sheet-head h2 { margin: 0; }
button svg { width: 17px; height: 17px; }
.directory-head, .sheet-head, .row-actions, footer { display: flex; align-items: center; gap: 12px; }
.directory-head, .sheet-head { justify-content: space-between; }
.directory-head { padding: 18px 24px; }
.directory h2 { font-size: 20px; }
.directory > p { margin: 20px 24px 40px; color: var(--text-2); }
.directory-head button, .row-actions button, .back, .dismiss {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
}
.account-list { list-style: none; padding: 0; margin: 0; }
.account-row {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr) minmax(84px, .7fr) 186px;
  align-items: center;
  gap: 16px;
  padding: 12px 24px;
  border-top: 1px solid var(--border);
  overflow-wrap: anywhere;
}
.column-labels { background: var(--surface-2); color: var(--text-2); font-size: 13px; }
.column-labels span:last-child { text-align: right; padding-right: 12px; }
.account-list li:focus-within { background: var(--surface-2); }
.account-copy strong { font-size: 15px; }
.account-row small { display: block; margin-top: 4px; color: var(--text-2); font-size: 13px; }
.account-state { display: inline-flex; gap: 7px; align-items: center; color: var(--night-green, #24634b); font-size: 13px; }
.account-state::before { content: ''; width: 7px; height: 7px; border-radius: 50%; background: var(--success); }
.account-state.off { color: var(--text-2); }
.account-state.off::before { background: #999d99; }
.row-actions, footer { justify-content: flex-end; }
.row-actions button, .back, .dismiss {
  background: transparent;
  color: var(--primary-deep);
  border: 0;
  padding: 0 10px;
  min-width: 44px;
  cursor: pointer;
  border-radius: 10px;
  font-size: 14px;
  font-weight: 500;
}
.row-actions .change-state, .dismiss { color: var(--text-2); }
.row-actions button:hover, .back:hover, .dismiss:hover { background: var(--primary-soft); color: var(--primary-deep); }
button:disabled { opacity: .55; cursor: not-allowed; }
.portal-pager { display: flex; justify-content: flex-end; align-items: center; gap: 12px; padding: 14px 20px; border-top: 1px solid var(--border); }
.account-sheet {
  width: min(480px, calc(100% - 24px));
  max-width: none;
  max-height: 92dvh;
  border: 0;
  border-radius: 20px;
  color: var(--text-1);
  padding: 0 24px 24px;
  overflow-wrap: anywhere;
}
.account-sheet::backdrop { background: rgb(24 22 20 / 36%); }
.sheet-head { position: sticky; top: 0; background: var(--night-panel, white); padding: 12px 0; margin-right: -10px; }
.account-sheet fieldset { display: grid; gap: 14px; border: 0; min-width: 0; padding: 0; margin: 0; }
.account-sheet label, .account-choice { min-width: 0; }
.account-sheet footer { margin-top: 16px; }
.account-sheet footer button { min-width: 82px; font-size: 14px; }
.danger { color: var(--night-accent, #b22621); border-color: var(--night-accent, #e9b8b4); }
.target-name { margin: 0 0 14px; font-weight: 600; }
.card-sub { margin: 12px 0; color: var(--text-2); line-height: 1.65; }
.session-rows li { padding: 0; border-top: 0; }
.session-rows li + li { margin-top: 6px; }
.session-pick { width: 100%; display: grid; gap: 3px; justify-items: start; padding: 11px 12px; border: 1px solid transparent; border-radius: var(--r-md); background: transparent; color: var(--text-2); text-align: left; cursor: pointer; transition: .15s; }
.session-pick:hover { background: var(--surface-2); }
.session-pick strong { color: var(--text-1); font-size: var(--fs-sm); font-weight: 600; line-height: 1.5; overflow-wrap: anywhere; }
.session-pick small { color: var(--text-2); font-size: var(--fs-xs); }
.session-pick:disabled { opacity: .6; cursor: not-allowed; }
.portal-messages time { display: block; margin-top: 2px; color: var(--text-2); font-size: var(--fs-xs); }
@media (max-width: 900px) {
  .topbar { flex-wrap: wrap; }
  .surface-nav { order: 3; width: 100%; justify-content: center; }
}
@media (max-width: 720px) {
  .topbar-meta span, .column-labels { display: none; }
  .surface-nav button { padding-inline: 6px; white-space: nowrap; gap: 4px; }
  .directory-head { padding: 14px 16px; }
  .directory h2 { font-size: 17px; }
  .account-list .account-row { grid-template-columns: minmax(0, 1fr) auto; padding: 14px 16px 4px; gap: 6px 10px; }
  .account-state { grid-area: 1 / 2; }
  .account-role { grid-column: 1 / -1; font-size: 13px; color: var(--text-2); }
  .account-role small { display: inline; margin-left: 10px; }
  .row-actions { grid-column: 1 / -1; justify-content: space-between; margin: 0 -10px; }
  .change-state { margin-left: auto; }
  .account-sheet { padding-inline: 18px; }
}
@media (max-width: 380px) {
  .surface-nav svg { display: none; }
}
</style>
