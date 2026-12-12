import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'

const script = readFileSync(new URL('../public/theme.js', import.meta.url), 'utf8')

// 仅模拟主题脚本依赖的浏览器事件与存储，不需要登录或业务接口。
function openPage(storage, matches = false) {
  const window = new EventTarget()
  const system = Object.assign(new EventTarget(), { matches })
  const root = { style: {}, classList: {
    toggle(name, active) { root[name] = active },
    contains(name) { return root[name] },
  } }
  runInNewContext(script, {
    window, matchMedia: () => system, localStorage: storage,
    document: { documentElement: root, querySelector: () => null },
  })
  return { root, system, emit: (name, props) => window.dispatchEvent(Object.assign(new Event(name), props)) }
}

test('system changes apply until an explicit choice, which survives navigation and other tabs', () => {
  const values = new Map()
  const storage = { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value) }
  const first = openPage(storage)
  assert.equal(first.root.dark, false)
  first.system.matches = true
  first.system.dispatchEvent(new Event('change'))
  assert.equal(first.root.dark, true)
  first.emit('youying:toggle-theme')
  assert.equal(first.root.style.colorScheme, 'light')
  const next = openPage(storage, true)
  assert.equal(next.root.dark, false)
  next.emit('youying:toggle-theme')
  first.emit('storage', { key: 'youying.theme' })
  assert.equal(first.root.dark, true)
  first.system.matches = false
  first.system.dispatchEvent(new Event('change'))
  assert.equal(first.root.dark, true)
  values.clear()
  first.emit('pageshow', { persisted: true })
  assert.equal(first.root.dark, false)
})

test('blocked local storage still allows manual switching', () => {
  const page = openPage(null, true)
  page.emit('youying:toggle-theme')
  assert.equal(page.root.dark, false)
})
