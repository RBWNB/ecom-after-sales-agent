<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import App from './App.vue'
import AdminWorkspace from './AdminWorkspace.vue'
import { portalRequest, SESSION_ENDED } from './portalTransport.js'

const mode = ref(null)
const profile = ref(null)
const busy = ref(false)
const ready = ref(false)
const error = ref('')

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
  busy.value = true
  error.value = ''
  try {
    await portalRequest('/api/auth/login', {
      method: 'POST', body: { username: credentials.get('username'), password: credentials.get('password') },
    })
    profile.value = await portalRequest('/api/auth/me')
  } catch (failure) {
    error.value = failure.message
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
onBeforeUnmount(() => window.removeEventListener(SESSION_ENDED, sessionEnded))
</script>

<template>
  <App v-if="mode === 'demo'" />
  <main v-else-if="!ready || !mode" class="portal-entry">
    <div v-if="!ready" role="status">正在连接售后服务…</div>
    <div v-else role="alert">{{ error }} <button class="quiet-button" @click="initialize">重试</button></div>
  </main>
  <main v-else-if="!profile" class="portal-entry">
    <section class="portal-login panel" aria-labelledby="login-heading">
      <div class="brand-mark" aria-hidden="true">售</div>
      <h1 id="login-heading">登录售后工作台</h1>
      <form @submit.prevent="login">
        <label>账号 <input name="username" autocomplete="username" maxlength="64" required></label>
        <label>口令 <input name="password" type="password" autocomplete="current-password" maxlength="128" required></label>
        <p v-if="error" role="alert" class="portal-error">{{ error }}</p>
        <el-button native-type="submit" type="primary" :loading="busy">登录</el-button>
      </form>
    </section>
  </main>
  <template v-else>
    <aside v-if="error" class="portal-session-error" role="alert">{{ error }}</aside>
    <AdminWorkspace v-if="profile.role === 'ADMIN'" :profile="profile" @logout="logout" />
    <main v-else-if="profile.customer_orders_enabled" class="portal-entry" role="status">正在打开我的订单…</main>
    <main v-else-if="profile.role === 'CUSTOMER' && !profile.order_id" class="portal-entry">
      <section class="portal-login panel">
        <h1>暂无可查询的订单</h1>
        <el-button @click="logout">退出登录</el-button>
      </section>
    </main>
    <App v-else :key="profile.id" :profile="profile" @logout="logout" />
  </template>
</template>
