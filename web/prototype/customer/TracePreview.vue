<script setup>
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { Van, Reading, Wallet, Refresh, VideoPause, VideoPlay, Right } from '@element-plus/icons-vue'
import ThemeToggle from '../../src/ThemeToggle.vue'
import Xiaoying from '../../src/customer/Xiaoying.vue'
import { orders } from './orders.js'
import AgentTrace from '../../src/customer/AgentTrace.vue'
import { scenarios, demoEvents, applyDemoEvent, decisionDemo } from './traceDemo.js'

const icons = { delivery:Van, guide:Reading, refund:Wallet, retry:Refresh }
const selected = ref('')
const turns = ref([])
const current = computed(() => turns.value.at(-1))
const paused = ref(false)
const feed = ref(null)
const following = ref(true)
let nextId = 0
let timer, queue
function stop() {
  clearTimeout(timer)
  paused.value = false
}
onBeforeUnmount(stop)
function follow() {
  const el = feed.value
  if (el && following.value) el.scrollTop = el.scrollHeight
}
function advance() {
  const event = queue.shift()
  applyDemoEvent(current.value, event)
  nextTick(follow)
  if (queue.length) timer = setTimeout(advance, queue[0].delay)
}
function play(scene) {
  stop()
  following.value = true
  turns.value.push({ id:++nextId, question:scene.question, steps:[], status:'running', text:'' })
  queue = demoEvents(scene)
  advance()
}
function start(key) {
  selected.value = key
  const url = new URL(location.href)
  url.searchParams.set('scene', key)
  history.replaceState(null, '', url)
  turns.value = []
  play(scenarios[key])
}
function togglePause() {
  paused.value = !paused.value
  clearTimeout(timer)
  if (!paused.value) advance()
}
function decide(confirm) {
  if (current.value.status !== 'waiting') return
  current.value.status = 'done'
  current.value.summary = '已完成退款预检'
  play(decisionDemo(confirm))
}
const initial = new URLSearchParams(location.search).get('scene')
start(Object.hasOwn(scenarios,initial) ? initial : 'delivery')
document.title = '小应的处理轨迹 · 有应交互原型'
</script>

<template>
  <div class="trace-preview">
    <header class="toolbar">
      <a class="brand" href="?xiaoying"><img src="/project-logo-256.png" width="36" alt=""><b>有应</b></a>
      <small>交互原型 · 模拟数据</small>
      <ThemeToggle />
    </header>
    <main>
      <aside>
        <h1>小应的处理轨迹</h1>
        <p>选择场景，体验小应如何处理咨询。</p>
        <nav aria-label="演示场景">
          <button v-for="(scene,key) in scenarios" :key="key" :aria-pressed="selected === key" @click="start(key)">
            <component :is="icons[key]" />{{ scene.title }}<Right class="arrow" />
          </button>
        </nav>
        <small>工具调用、回复和耗时均为演示，切换场景将重新播放。</small>
      </aside>
      <section class="studio" aria-label="模拟对话">
        <header class="context">
          <img :src="orders[2].photo" alt="">
          <div><strong>{{ orders[2].name }}</strong><small>木川家居 · {{ orders[2].id }}</small></div>
          <button v-if="current.status === 'running'" @click="togglePause" :aria-label="paused ? '继续' : '暂停'">
            <VideoPlay v-if="paused" /><VideoPause v-else />{{ paused ? '继续' : '暂停' }}
          </button>
          <button @click="start(selected)" aria-label="重播"><Refresh />重播</button>
        </header>
        <div ref="feed" class="feed" role="log" aria-label="咨询记录"
          @scroll="following = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 60">
          <article v-for="turn in turns" :key="turn.id">
            <p class="mine">{{ turn.question }}</p>
            <div class="agent"><Xiaoying small entering /><b>小应</b><small>智能客服</small></div>
            <p v-if="turn.text" class="answer">{{ turn.text }}</p>
            <AgentTrace :turn="turn" />
          </article>
          <section v-if="current.status === 'waiting'" class="decision">
            <strong>模拟退款草稿 · ¥219.00</strong>
            <p>原因是物流停滞。此演示不会提交真实申请。</p>
            <div><button @click="decide(false)">取消</button><button class="confirm" @click="decide(true)">确认模拟提交</button></div>
          </section>
        </div>
        <footer>
          <small v-if="paused">演示已暂停，可展开工具查看详情</small>
          <small v-else-if="current.status === 'waiting'">等待你确认，未提交申请</small>
          <small v-else-if="current.status === 'running'">正在演示 · {{ scenarios[selected].title }}</small>
          <small v-else>点击回复下的摘要，查看处理步骤</small>
          <button v-if="current.status === 'done' && turns.length === 1 && selected !== 'refund'"
            @click="play(selected === 'guide' ? scenarios.delivery : scenarios.guide)">
            {{ selected === 'guide' ? '再问物流' : '再问台灯用法' }}<Right />
          </button>
        </footer>
      </section>
    </main>
  </div>
</template>

<style scoped>
.trace-preview {
  --ai:var(--night-green,#875014);
  --glow:var(--night-sage,#fff0ce);
  --jade:var(--night-green,#216653);
  --mint:var(--night-sage,#e0f3ea);
  min-height:100dvh;
  background:linear-gradient(130deg,color-mix(in srgb,var(--rose) 30%,var(--canvas)),var(--canvas) 63%);
}
.toolbar,.context,.agent,footer,button { display:flex; align-items:center; gap:9px; }
.toolbar { background:var(--paper); padding:12px max(4%,(100% - 1080px)/2); border-bottom:1px solid var(--line); gap:16px; }
.toolbar small { margin-right:auto; }
main { max-width:1080px; width:92%; margin:auto; padding:32px 0; display:grid; grid-template-columns:250px minmax(0,1fr); gap:36px; }
h1 { font-size:24px; margin:14px 0 6px; }
aside p { font-size:14px; color:var(--muted); line-height:1.7; }
nav { margin:24px 0; display:grid; gap:6px; }
button { min-height:44px; padding-inline:12px; border-radius:12px; font-size:14px; }
button:hover { background:var(--canvas); }
nav button { min-height:52px; font-size:15px; padding:0 16px; }
nav button:hover { background:var(--paper); }
nav [aria-pressed=true] { background:var(--paper); color:var(--accent); font-weight:650; box-shadow:0 3px 16px #4b23140c; }
.arrow { margin-left:auto; width:16px; opacity:0; }
[aria-pressed=true] .arrow { opacity:1; }
.studio { background:var(--paper); border:1px solid var(--line); border-radius:22px; box-shadow:0 12px 40px #57251008; height:clamp(570px,calc(100dvh - 140px),820px); display:flex; flex-direction:column; min-width:0; }
.context { padding:16px 24px; border-bottom:1px solid var(--line); }
.context img { width:46px; height:46px; border-radius:11px; object-fit:cover; }
.context div { margin-right:auto; }
.context small { display:block; }
.context button { color:var(--muted); }
.feed { flex:1; overflow-y:auto; padding:22px 28px; scrollbar-gutter:stable; }
.mine,.answer { width:fit-content; max-width:86%; padding:12px 16px; font-size:15px; line-height:1.7; }
.mine { margin:0 0 18px auto; border-radius:18px 18px 4px; background:var(--rose); }
article+article { margin-top:24px; }
.agent { font-size:14px; gap:6px; margin:0 0 7px 2px; }
.answer { background:var(--canvas); border-radius:4px 18px 18px; margin-bottom:6px; }
.decision { border:1px solid var(--line); border-radius:14px; padding:16px; max-width:490px; font-size:15px; }
.decision p { margin:6px 0 10px; font-size:14px; color:var(--muted); }
.decision div { display:flex; justify-content:flex-end; gap:8px; }
.confirm { background:var(--accent); color:var(--night-action,white); }
.confirm:hover { background:var(--accent); filter:brightness(1.07); }
footer { border-top:1px solid var(--line); padding:8px 22px; justify-content:space-between; min-height:62px; }
footer button { color:var(--accent); flex:none; }
@media(max-width:840px) {
  main { display:block; padding:10px 0; }
  h1 { font-size:18px; margin:0; }
  aside p,.arrow { display:none; }
  aside small { display:block; font-size:12px; margin-bottom:8px; }
  nav { margin:6px 0; grid-template-columns:1fr 1fr; }
  nav button { min-height:44px; font-size:14px; padding:0 8px; justify-content:center; }
  .toolbar { padding:5px 4%; gap:10px; }
  .studio { height:max(550px,calc(100dvh - 265px)); border-radius:16px; }
  .context { padding:10px 12px; gap:6px; }
  .context img { width:36px; height:36px; }
  .context strong { font-size:13px; }
  .context small { font-size:11px; }
  .context button { font-size:0; padding:0; width:44px; justify-content:center; flex:none; gap:0; }
  .context svg { width:20px; height:20px; }
  .feed { padding:14px 12px; scrollbar-gutter:auto; }
  .mine,.answer { max-width:96%; font-size:14px; }
  footer { padding:6px 10px; }
  footer button,footer small { font-size:12px; }
}
@media(prefers-reduced-motion:no-preference) {
  .mine,.answer,.decision { animation:enter .24s ease-out; }
  @keyframes enter { from { opacity:0; translate:0 6px; } }
}
</style>
