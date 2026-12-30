// 独立浏览器回归。可选传入合成验收的 turn 文件，在内存中投影公开事件。
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'
import vue from '@vitejs/plugin-vue'
import { attachTraces } from '../src/customer/agentTrace.js'

const root = fileURLToPath(new URL('../', import.meta.url))
const { chromium } = createRequire(import.meta.url)(process.env.S6_PLAYWRIGHT_MODULE)
const events = process.argv[2] ? JSON.parse(readFileSync(process.argv[2], 'utf8')).events : [
  {type:'agent_started'}, {type:'knowledge_search_started'},
  {type:'knowledge_search_result', status:'ok'},
  {type:'knowledge_evidence_result', status:'verification_error'},
  {type:'assistant_message'}, {type:'done', status:'IDLE'},
].map(e => ({...e, turn_id:'fixture'}))

function project(frames, active) {
  const rows = []
  attachTraces(rows, frames, active ? frames[0].turn_id : '')
  return rows.at(-1).trace
}
const pending = project(events.slice(0, 1), true)
const failed = project(events, false)
assert.equal(pending.status, 'running')
assert.equal(failed.status, 'failed')
assert.equal(failed.summary, '部分步骤未完成')

const result = await build({
  root, configFile:false, envDir:false, plugins:[vue()], logLevel:'error',
  build:{
    write:false,
    lib:{entry:root + 'src/customer/AgentTrace.vue', name:'Trace', formats:['iife']},
    rolldownOptions:{external:['vue'], output:{globals:{vue:'Vue'}}},
  },
})
const files = [result].flat().flatMap(item => item.output)
const browser = await chromium.launch({executablePath:process.env.S6_CHROMIUM_EXECUTABLE})
try {
  const page = await browser.newPage()
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => {
    if (message.type() === 'error') errors.push(message.text())
  })
  await page.route('**/*', route => route.abort())
  await page.addScriptTag({path:root + 'node_modules/vue/dist/vue.global.prod.js'})
  await page.addScriptTag({content:files.find(f => f.type === 'chunk').code})
  for (const f of files.filter(f => f.fileName.endsWith('.css'))) await page.addStyleTag({content:f.source})
  const [live, history, manual] = await page.evaluate(async ([pending, failed]) => {
    async function render(initial, interact) {
      const el = document.body.appendChild(document.createElement('div'))
      const turn = Vue.shallowRef(initial)
      const app = Vue.createApp({render:() => Vue.h(Trace, {turn:turn.value})})
      app.mount(el)
      const button = el.querySelector('button')
      if (interact) {
        button.click()
        await Vue.nextTick()
        button.click()
      }
      turn.value = failed
      await Vue.nextTick()
      const snapshot = [el.innerText, button.getAttribute('aria-expanded'), button.ariaLabel]
      app.unmount()
      return snapshot
    }
    return [await render(pending), await render(failed), await render(pending,true)]
  }, [pending,failed])
  assert.deepEqual(errors, [])
  assert.deepEqual(live, history)
  assert.equal(live[1], 'false')
  assert.match(live[0], /部分步骤未完成/)
  assert.equal(manual[1], 'true')
  console.log('异常轨迹即时展示、历史恢复及手动展开通过')
} finally {
  await browser.close()
}
