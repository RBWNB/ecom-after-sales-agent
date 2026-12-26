import './motion.css'

// 只跟随显式的选中项、当前记录和新消息。轮询及同一消息的流式更新不触发动效。
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
const running = new Map()
const previous = new WeakMap()

export function motionEnabled() {
  return !reduced.matches && !document.documentElement.hasAttribute('data-quiet') && !document.documentElement.classList.contains('theme-switching')
}

function stop(el) {
  running.get(el)?.cancel()
  running.delete(el)
}

export function stopAll() {
  for (const el of running.keys()) stop(el)
}
reduced.addEventListener('change', stopAll)
window.addEventListener('youying:toggle-theme', stopAll, true)
if (import.meta.hot) import.meta.hot.dispose(() => {
  stopAll()
  reduced.removeEventListener('change', stopAll)
  window.removeEventListener('youying:toggle-theme', stopAll, true)
})

export function play(el, frames, duration, options = {}) {
  if (!motionEnabled() || !el?.animate) return
  stop(el)
  const easing = document.body.classList.contains('customer-app')
    ? 'cubic-bezier(.22,1,.36,1)' : 'cubic-bezier(.2,.78,.22,1)'
  const animation = el.animate(frames, { duration, easing, ...options })
  running.set(el, animation)
  animation.onfinish = animation.oncancel = () => {
    if (running.get(el) === animation) running.delete(el)
  }
  return animation
}

function arrive(el, x, y, duration) {
  play(el, [
    { opacity: .38, translate: x + 'px ' + y + 'px' },
    { opacity: 1, translate: '0 0' },
  ], duration)
}

// 仅记住发起咨询的商品位置。路由更新后直接移动目标缩略图，不复制图片或页面快照。
let source
export function rememberProduct(button, orderId) {
  source = null
  if (!motionEnabled()) return
  const image = button.closest('.order-card')?.querySelector('.order-body img')
  if (!image?.naturalWidth) return
  const box = image.getBoundingClientRect()
  if (box.width && box.top >= 0 && box.bottom <= innerHeight) {
    source = { orderId, box, time:performance.now() }
  }
}

export const vProduct = {
  mounted(el, { value }) {
    const from = source
    source = null
    if (!motionEnabled() || !from || from.orderId !== value || performance.now() - from.time > 700) return
    const image = el.querySelector('img')
    if (!image) return
    const to = image.getBoundingClientRect()
    if (!to.width) return
    const scale = from.box.width / to.width
    const x = from.box.left - to.left + (from.box.width - to.width) / 2
    const y = from.box.top - to.top + (from.box.height - to.height) / 2
    play(image, [
      { translate: x + 'px ' + y + 'px', scale },
      { translate:'0 0', scale:1 },
    ], 400)
  },
}

// 使用稳定业务键区分内容，保留原组件、输入焦点和滚动位置。
export const vRefresh = {
  updated(el, { value, oldValue }) {
    if (value !== oldValue && value != null) arrive(el, 0, 5, 190)
  },
  beforeUnmount: stop,
}

export const vArrival = {
  updated(el, { value, oldValue, arg }) {
    if (value !== oldValue + 1 || !motionEnabled()) return
    const rows = el.querySelectorAll(arg === 'room' ? ':scope > li'
      : arg === 'chat' ? ':scope > .line:not(.live-reply)' : ':scope > .message-row')
    const row = rows[rows.length - 1]
    if (row) arrive(row, row.matches('.user,.CUSTOMER') ? 3 : -3, 7, 220)
  },
}

function selection(el) {
  return el.querySelector(':scope > :is(.active,[aria-current="page"],[aria-pressed="true"])')
}

// 只移动选中项背板，文字与点击区域保持原位。跨行切换时用短淡入。
export const vGlide = {
  beforeUpdate(el, { value, oldValue }) {
    if (value === oldValue) return
    const old = selection(el)
    if (!old) return
    old.removeAttribute('data-glide')
    if (motionEnabled()) previous.set(el, { old, box:old.getBoundingClientRect() })
  },
  updated(el) {
    const prior = previous.get(el)
    if (!prior) return
    previous.delete(el)
    const next = selection(el)
    if (!next || next === prior.old || !motionEnabled()) return
    const box = next.getBoundingClientRect()
    if (!box.width || !prior.box.width) return
    const dx = prior.box.left - box.left
    const dy = prior.box.top - box.top
    if (Math.abs(dx) > 2 && Math.abs(dy) > 2) return
    next.style.setProperty('--glide-x', dx + 'px')
    next.style.setProperty('--glide-y', dy + 'px')
    next.style.setProperty('--glide-width', String(prior.box.width / box.width))
    next.setAttribute('data-glide', '')
  },
}

// 只显示已确认的新值，增减方向由旧值决定，不插值金额。
export const vAmount = {
  updated(el, { value, oldValue }) {
    if (value === oldValue || !motionEnabled()) return
    play(el, [
      { translate: value > oldValue ? '0 5px' : '0 -5px', opacity: .45, scale: .96 },
      { translate: '0 0', opacity: 1, scale: 1.07, offset: .62 },
      { translate: '0 0', opacity: 1, scale: 1 },
    ], 180)
  },
  beforeUnmount: stop,
}
