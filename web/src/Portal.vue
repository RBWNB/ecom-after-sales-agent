<script setup>
import { playSound, vLoginSound } from './sound/feedback.js'
import LoginFriend from './LoginFriend.vue'
import ThemeToggle from './ThemeToggle.vue'
import { defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Hide, Lock, User, View, CircleCheckFilled } from '@element-plus/icons-vue'
import App from './App.vue'
import AdminWorkspace from './AdminWorkspace.vue'
import { portalRequest, SESSION_ENDED } from './portalTransport.js'
import { closeLoginCaptcha, openLoginCaptcha } from './loginCaptcha.js'

const PhonePreview = import.meta.env.DEV && ['localhost','127.0.0.1'].includes(location.hostname)
  ? defineAsyncComponent(() => import('./PhonePreview.vue')) : null
const mode = ref(null)
const profile = ref(null)
const busy = ref(false)
const ready = ref(false)
const error = ref('')
const captchaEnabled = ref(false)
const showPassword = ref(false)

const challenge = ref(null)
const verifying = ref(false)
const passed = ref(false)
const dragging = ref(false)
// 只观察手势，不拦截或改写验证码组件的轨迹采样。
function startDrag(event) {
  if (event.target.closest('.slider-move-btn')) { dragging.value = true; playSound('switch') }
}
function stopDrag() {
  dragging.value = false
}
const leaving = ref(false)
const reduce = window.matchMedia('(prefers-reduced-motion: reduce)')
function lean(event) {
  if (event.pointerType !== 'mouse' || reduce.matches || busy.value) return
  const card = event.currentTarget
  if (card.matches(':focus-within')) return
  const rect = card.getBoundingClientRect()
  card.style.setProperty('--rx', (0.5 - (event.clientY - rect.top) / rect.height) * 4 + 'deg')
  card.style.setProperty('--ry', ((event.clientX - rect.left) / rect.width - 0.5) * 4 + 'deg')
}
function resetTilt(event) {
  event.currentTarget.style.removeProperty('--rx')
  event.currentTarget.style.removeProperty('--ry')
}
function drift(event) {
  if (event.pointerType !== 'mouse' || reduce.matches || busy.value) return
  if (document.activeElement?.matches('input')) return
  const sky = event.currentTarget.querySelector('.sky-motes')
  sky.style.transform = `translate(${(event.clientX / innerWidth - .5)*16}px,${(event.clientY / innerHeight - .5)*12}px)`
}
function shake(element) {
  if (!reduce.matches) element?.animate([0,-4,3,-2,0].map(x => ({transform:`translateX(${x}px)`})), 260)
}
function cancelCheck(failure) {
  stopDrag()
  closeLoginCaptcha()
  verifying.value = busy.value = false
  playSound(failure ? 'retry' : 'back')
  if (failure) error.value = '安全验证加载失败，请稍后重试。'
  nextTick(() => document.getElementById('login-password')?.focus())
}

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
    verifying.value = true
    await nextTick()
    challenge.value.focus()
    await openLoginCaptcha({
      container: challenge.value,
      onSuccess: ticket => submitLogin(username, password, ticket, form),
      onRetry: () => playSound('retry'),
      onClose: cancelCheck,
    })
  } catch {
    cancelCheck(true)
  }
}

async function submitLogin(username, password, ticket, form) {
  try {
    passed.value = Boolean(ticket)
    if (ticket) playSound('verify')
    await portalRequest('/api/auth/login', {
      method: 'POST',
      body: { username, password, ...(ticket ? { captcha_ticket: ticket } : {}) },
    })
    const actor = await portalRequest('/api/auth/me')
    playSound('success')
    if (!reduce.matches) {
      leaving.value = true
      await new Promise(resolve => setTimeout(resolve, 360))
    }
    profile.value = actor
  } catch (failure) {
    playSound('retry')
    verifying.value = false
    await nextTick()
    shake(form.querySelector('.credentials'))
    error.value = failure.status ? failure.message : '连接失败，请检查网络后重试。'
  } finally {
    verifying.value = passed.value = leaving.value = false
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
  window.addEventListener('pointerup', stopDrag, true)
  window.addEventListener('pointercancel', stopDrag, true)
  window.addEventListener('blur', stopDrag)
  window.addEventListener(SESSION_ENDED, sessionEnded)
  initialize()
})
onBeforeUnmount(() => {
  window.removeEventListener('pointerup', stopDrag, true)
  window.removeEventListener('pointercancel', stopDrag, true)
  window.removeEventListener('blur', stopDrag)
  window.removeEventListener(SESSION_ENDED, sessionEnded)
  closeLoginCaptcha()
})
</script>

<template>
  <App v-if="mode === 'demo'" />
  <main v-else-if="!ready || !mode || !profile" v-login-sound class="portal-entry sign-in" :class="{ verifying, leaving, dragging }"
    @pointermove="drift" @keydown.esc="verifying && !passed && cancelCheck()">
    <div class="login-sky" aria-hidden="true">
      <div class="echo-orbits"><i/><i/><i/></div>
      <div class="sky-motes"><i v-for="n in 10" :key="n"/></div>
    </div>
    <PhonePreview v-if="PhonePreview" />
    <ThemeToggle />
    <section class="sign-in-sheet" aria-labelledby="login-heading"
      @pointermove="lean" @pointerleave="resetTilt" @focusin="resetTilt">
      <div class="echo-brand" aria-hidden="true">
        <svg viewBox="0 0 200 80" fill="none">
          <path d="M47 31q-7 9 0 18M38 23q-13 17 0 34M29 15q-18 25 0 50M153 31q7 9 0 18M162 23q13 17 0 34M171 15q18 25 0 50" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
        </svg>
        <i/><i/>
        <img class="sign-in-logo" src="/project-logo-256.png" width="80" height="80" alt="">
      </div>
      <h1 id="login-heading"><strong>有应</strong>欢迎回来，有求必应</h1>
      <p v-if="!ready" role="status">正在连接售后服务…</p>
      <template v-else-if="!mode">
        <p role="alert">{{ error }}</p>
        <button class="sign-in-action" @click="initialize">重试</button>
      </template>
      <form v-else @submit.prevent="login" :aria-busy="busy">
        <div v-show="!verifying" class="credentials">
          <div class="credential">
            <label for="login-account"><User aria-hidden="true"/>账号</label>
            <input id="login-account" name="username" autocomplete="username" autocapitalize="none"
              :spellcheck="false" maxlength="64" required :readonly="busy">
          </div>
          <div class="credential">
            <label for="login-password"><Lock aria-hidden="true"/>口令</label>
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
        <button v-show="!verifying" class="sign-in-action" type="submit" :disabled="busy">
          <span v-if="busy" class="login-dots" aria-hidden="true"><i/><i/><i/></span>
          {{ busy ? '登录中…' : '登录' }}
        </button>
        <div v-if="verifying" class="check-stage">
          <div v-if="passed" role="status" class="check-ok"><CircleCheckFilled/>验证通过 · 小应正在为你开门</div>
          <template v-else>
            <div ref="challenge" tabindex="-1" class="check-host" @pointerdown.capture="startDrag" aria-label="滑块验证"/>
            <button type="button" class="check-back" @click="cancelCheck()">返回修改账号或口令</button>
          </template>
        </div>
        <p v-else-if="captchaEnabled" class="sign-in-hint"><Lock aria-hidden="true" />登录时需完成滑块验证</p>
      </form>
      <LoginFriend/>
    </section>
    <div v-if="leaving" class="login-flash" aria-hidden="true"/>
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
