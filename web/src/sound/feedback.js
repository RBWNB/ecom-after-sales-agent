import { reactive } from 'vue'
import { createPlayer, render } from './engine.js'
import { sounds, scenes } from './presets.js'

const key = 'youying-feedback-v1'
const defaults = { enabled:true, volume:30, actions:true, messages:true, mascot:true }
function read() {
  const result = {...defaults}
  try {
    const saved = JSON.parse(localStorage.getItem(key))
    for (const field of Object.keys(result)) {
      if (typeof saved?.[field] === typeof result[field]) result[field] = saved[field]
    }
    result.volume = Math.max(0, Math.min(100, result.volume))
  } catch { /* 隐私模式仅使用当前页设置 */ }
  return result
}

export const sound = reactive(read())
const player = createPlayer()
const clips = new Map([...sounds,...scenes].map(clip => [clip.id,clip]))
const cache = new Map()
const groups = { hello:'mascot', think:'mascot', send:'messages', reply:'messages', notice:'messages' }
let activated = false, last, lastAt = -Infinity
function silence() {
  player.stop()
  last = undefined
}
export function configure(field,value) {
  sound[field] = value
  if (field === 'volume' && value) player.volume(value)
  else silence()
  try { localStorage.setItem(key,JSON.stringify(sound)) } catch { /* 设置仍对当前页生效 */ }
}

export function playSound(id, preview = false) {
  if (!activated || document.hidden || !sound.enabled || !sound.volume || !clips.has(id)) return
  if (!preview && !sound[groups[id] || 'actions']) return
  const now = performance.now()
  if (!preview && last === id && now-lastAt < 90) return
  last = id
  lastAt = now
  if (!cache.has(id)) cache.set(id,render(clips.get(id)))
  player.start(cache.get(id),sound.volume).catch(()=>{})
}

function activate(event) {
  if (!event.isTrusted || document.hidden) return
  activated = true
  if (!sound.enabled || !sound.volume) return
  player.unlock(sound.volume).catch(()=>{})
}
function click(event) {
  if (!event.isTrusted || !(event.target instanceof Element)) return
  const el = event.target.closest('button,a[href],summary,input[type=checkbox],input[type=radio],[role=button],[role=tab]')
  if (!el || el.matches(':disabled,[aria-disabled=true],.chat-entry .send,.catalog .add,.photo-strip button:first-of-type') || el.closest('[data-silent]')) return
  if (el.matches('.theme-toggle')) playSound(document.documentElement.classList.contains('dark')?'day':'night')
  else if (el.matches('.login-friend,.ask')) playSound('hello')
  else if (el.matches('.back,.check-back,[aria-label^="关闭"]')) playSound('back')
  else if (el.matches('[role=switch],.password-toggle')) playSound('switch')
  else if (el.matches('input')) playSound('check')
  else if (el.matches('nav a,.order-filters button,[role=tab],.pick-order,.contact-row,.rail-shop')) playSound('tab')
  else playSound('tap')
}

// 顾客端独占文档，登录页只绑定自己的根元素，避免坐席和管理端继承点击声。
export function listenForSound(root) {
  const controller = new AbortController()
  const options = {capture:true,signal:controller.signal}
  for (const event of ['pointerdown','touchend','keydown','click']) root.addEventListener(event,activate,options)
  root.addEventListener('click',click,options)
  window.addEventListener('pagehide',silence,options)
  document.addEventListener('visibilitychange',()=>{ if (document.hidden) silence() },options)
  window.addEventListener('storage',event=>{
    if (event.key === key || event.key === null) {
      silence()
      Object.assign(sound,read())
    }
  },options)
  return () => controller.abort()
}
export const vLoginSound = {
  mounted(el) { el.detachSound = listenForSound(el) },
  unmounted(el) { el.detachSound() },
}
