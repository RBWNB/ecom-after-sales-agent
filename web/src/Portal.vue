<script setup>
import ThemeToggle from './ThemeToggle.vue'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Hide, Lock, View } from '@element-plus/icons-vue'
import App from './App.vue'
import AdminWorkspace from './AdminWorkspace.vue'
import { portalRequest, SESSION_ENDED } from './portalTransport.js'
import { closeLoginCaptcha, openLoginCaptcha } from './loginCaptcha.js'

const mode = ref(null)
const profile = ref(null)
const busy = ref(false)
const ready = ref(false)
const error = ref('')
const captchaEnabled = ref(false)
const showPassword = ref(false)

watch(profile, actor => {
  if (actor?.role === 'CUSTOMER' && actor.customer_orders_enabled) location.replace('/customer/')
}, { flush: 'sync' })

function sessionEnded() {
  profile.value = null
}

async function initialize() {
  ready.value = false
  error.value = ''
  try {
    const result = await portalRequest('/api/auth/mode')
    mode.value = result.mode
    captchaEnabled.value = result.captcha_enabled === true
    if (mode.value === 'sa-token') {
      try { profile.value = await portalRequest('/api/auth/me') } catch { profile.value = null }
    }
  } catch {
    error.value = '身份服务暂不可用。'
  } finally {
    ready.value = true
  }
}

async function login(event) {
  if (busy.value) return
  const form = event.currentTarget
  const credentials = new FormData(form)
  const username = String(credentials.get('username') || '')
  const password = String(credentials.get('password') || '')
  showPassword.value = false
  error.value = ''
  busy.value = true
  if (!captchaEnabled.value) {
    await submitLogin(username, password, null, form)
    return
  }
  try {
    await openLoginCaptcha({
      onSuccess: ticket => submitLogin(username, password, ticket, form),
      onClose: () => { busy.value = false },
    })
  } catch {
    error.value = '安全验证加载失败，请稍后重试。'
    busy.value = false
  }
}

async function submitLogin(username, password, ticket, form) {
  try {
    await portalRequest('/api/auth/login', {
      method: 'POST',
      body: { username, password, ...(ticket ? { captcha_ticket: ticket } : {}) },
    })
    profile.value = await portalRequest('/api/auth/me')
  } catch (failure) {
    error.value = failure.status ? failure.message : '连接失败，请检查网络后重试。'
  } finally {
    form.elements.namedItem('password').value = ''
    busy.value = false
  }
}

async function logout() {
  error.value = ''
  try {
    await portalRequest('/api/auth/logout', { method: 'POST' })
    sessionEnded()
  } catch (failure) {
    error.value = failure.message
  }
}

onMounted(() => {
  window.addEventListener(SESSION_ENDED, sessionEnded)
  initialize()
})
onBeforeUnmount(() => {
  window.removeEventListener(SESSION_ENDED, sessionEnded)
  closeLoginCaptcha()
})
</script>

<template>
  <App v-if="mode === 'demo'" />
  <main v-else-if="!ready || !mode || !profile" class="portal-entry sign-in">
    <section class="sign-in-sheet" aria-labelledby="login-heading">
      <ThemeToggle />
      <img class="sign-in-logo" src="/project-logo-256.png" width="80" height="80" alt="">
      <h1 id="login-heading"><strong>有应</strong>登录售后工作台</h1>
      <p v-if="!ready" role="status">正在连接售后服务…</p>
      <template v-else-if="!mode">
        <p role="alert">{{ error }}</p>
        <button class="sign-in-action" @click="initialize">重试</button>
      </template>
      <form v-else @submit.prevent="login" :aria-busy="busy">
        <div class="credentials">
          <div class="credential">
            <label for="login-account">账号</label>
            <input id="login-account" name="username" autocomplete="username" autocapitalize="none"
              :spellcheck="false" maxlength="64" required :readonly="busy">
          </div>
          <div class="credential">
            <label for="login-password">口令</label>
            <input id="login-password" name="password" :type="showPassword ? 'text' : 'password'"
              autocomplete="current-password" :spellcheck="false" maxlength="128" required :readonly="busy">
            <button type="button" class="password-toggle" :aria-label="showPassword ? '隐藏口令' : '显示口令'"
              :disabled="busy" @click="showPassword = !showPassword">
              <Hide v-if="showPassword" aria-hidden="true" />
              <View v-else aria-hidden="true" />
            </button>
          </div>
        </div>
        <p v-if="error" role="alert">{{ error }}</p>
        <button class="sign-in-action" type="submit" :disabled="busy">
          {{ busy ? '登录中…' : '登录' }}
        </button>
        <p v-if="captchaEnabled" class="sign-in-hint"><Lock aria-hidden="true" />登录时需完成滑块验证</p>
      </form>
    </section>
  </main>
  <template v-else>
    <aside v-if="error" class="portal-session-error" role="alert">{{ error }}</aside>
    <AdminWorkspace v-if="profile.role === 'ADMIN'" :profile="profile" @logout="logout" />
    <main v-else-if="profile.customer_orders_enabled" class="portal-entry" role="status">正在打开我的订单…</main>
    <main v-else-if="profile.role === 'CUSTOMER' && !profile.order_id" class="portal-entry">
      <section class="portal-empty panel">
        <ThemeToggle />
        <h1>暂无可查询的订单</h1>
        <el-button @click="logout">退出登录</el-button>
      </section>
    </main>
    <App v-else :key="profile.id" :profile="profile" @logout="logout" />
  </template>
</template>
