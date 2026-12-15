<script setup>
import { computed, nextTick, onUnmounted, reactive, ref } from 'vue'
import { ArrowLeft, ArrowRight, Check, Connection, Guide, Promotion, Service, Tools, Van } from '@element-plus/icons-vue'
import ThemeToggle from '../../src/ThemeToggle.vue'
import { play, rememberProduct, vProduct } from '../../src/motion.js'
import { orders, shops } from './orders.js'

// 原型用固定示例比较两种引导方式。回复、转接和订单状态仅在当前页面模拟。
const samples = [
  { ...orders[2], id: 'MC12010999', status: '已签收', tracking: '包裹已签收', short: '台灯',
    issue: '台灯不亮或调光失灵', usage: '色温与阅读模式',
    questions: ['刚收到台灯，怎么调节亮度？', '触控调光没反应怎么办？', '阅读时怎么选色温？'],
    tip: '先看灯座上有没有亮度标记。你看到的是加减键，还是一个触控区？' },
  { ...orders[0], short: '耳机', issue: '单侧无声或连接中断', usage: '配对与降噪模式',
    questions: ['耳机怎么连接新手机？', '只有一边有声音怎么办？', '怎么切换降噪模式？'],
    tip: '先打开手机的蓝牙设置。设备列表里能看到这副耳机吗？' },
  { ...orders[2], short: '台灯', issue: '签收时发现破损', usage: '调光与安装准备',
    questions: ['我的包裹到哪了？', '收货时要检查什么？', '台灯需要自己组装吗？'],
    tip: '签收时可以先检查外箱和灯罩是否完整。如有破损，可以拍照留存，再联系店铺。' },
]
const lantern = ref(new URLSearchParams(location.search).get('xiaoying') === 'lantern')
const current = ref(samples[0])
const directory = ref(location.hash === '#orders')
function syncDirectory() {
  directory.value = location.hash === '#orders'
}
window.addEventListener('hashchange', syncDirectory)
onUnmounted(() => window.removeEventListener('hashchange', syncDirectory))
const threads = reactive(Object.fromEntries(samples.map(o => [o.id, { draft: '', lines: [], human: false, pending: false }])))
const thread = computed(() => threads[current.value.id])
const input = ref(null)
const timers = new Set()
const intents = computed(() => [
  { title: '售后排查', sub: current.value.issue, icon: Tools, question: current.value.questions[1] },
  { title: '物流与签收', sub: '查看配送进度', icon: Van, question: '我的包裹到哪了？' },
  { title: '商品使用', sub: current.value.usage, icon: Guide, question: current.value.questions[2] },
  { title: '人工客服', sub: '转接本店坐席', icon: Service },
])
function variant(value) {
  lantern.value = value
  const url = new URL(location.href)
  url.searchParams.set('xiaoying', value ? 'lantern' : 'echo')
  history.replaceState(null, '', url)
}
function showOrders(value) {
  directory.value = value
  history.replaceState(null, '', value ? '#orders' : '#chat')
  window.scrollTo(0, 0)
}
function choose(event, order, prefill = false) {
  if (directory.value) rememberProduct(event.currentTarget, order.id)
  current.value = order
  showOrders(false)
  if (prefill && !thread.value.draft && !thread.value.lines.length) suggest(order.questions[0])
}
async function suggest(text) {
  const draft = thread.value.draft.trim()
  const suggested = [...current.value.questions, ...intents.value.map(item => item.question)]
  thread.value.draft = draft && !suggested.includes(draft) ? draft + ' ' + text : text
  await nextTick()
  input.value.focus({ preventScroll: true })
  input.value.scrollIntoView({ block: 'nearest' })
  play(input.value, [{ transform: 'translateY(5px)', opacity: .45 }, { transform: 'none', opacity: 1 }], 240)
}
function handoff() {
  thread.value.human = !thread.value.human
  thread.value.lines.push({ who: '系统', text: thread.value.human ? '模拟转接完成，店铺坐席已接入。' : '已返回小应。' })
}
function reply(order, text) {
  if (/物流|包裹|到哪|配送/.test(text)) return order.tracking + '。需要我帮你核对签收情况吗？'
  if (/订单号|查订单/.test(text)) return order.id + ' · ' + order.name + ' · ' + order.status
  if (text === order.questions[0]) return order.tip
  if (text === order.questions[1]) return order.status === '运输中' ? order.tip : '我们先确认一下，收到时就有这个问题，还是使用一段时间后才出现的？'
  if (text === order.questions[2]) return '我可以按说明书帮你找对应的步骤。你手边有这款' + order.short + '的说明书吗？'
  return '我记下了这笔' + order.short + '订单。可以再说说你遇到的具体情况吗？'
}
function send() {
  const state = thread.value
  const order = current.value
  const text = state.draft.trim()
  if (!text || state.pending) return
  state.lines.push({ who: '我', text })
  state.draft = ''
  state.pending = true
  const timer = setTimeout(() => {
    timers.delete(timer)
    state.pending = false
    state.lines.push(state.human ? { who: '模拟坐席', text: '你好，我已收到你的留言，可以继续补充情况。' }
      : { who: '小应', text: reply(order, text) })
    if (thread.value === state) nextTick(() => input.value?.scrollIntoView({ block: 'nearest' }))
  }, 850)
  timers.add(timer)
}
onUnmounted(() => timers.forEach(clearTimeout))
document.title = '小应 · 有应交互原型'
</script>

<template>
  <div class="preview" :class="{ lantern }">
    <header class="toolbar">
      <a class="brand" href="#orders" @click.prevent="showOrders(true)"><img src="/project-logo-256.png" alt="" width="36"><b>有应</b></a>
      <small>交互原型 · 模拟数据</small>
      <div class="versions" aria-label="原型方案" role="group">
        <button :aria-pressed="!lantern" @click="variant(false)">回声气泡</button>
        <button :aria-pressed="lantern" @click="variant(true)">青瓷灯笼</button>
      </div>
      <ThemeToggle />
    </header>
    <main v-if="directory" class="catalog enter">
      <h1>我的订单</h1>
      <article class="order-card" v-for="o in samples" :key="o.id">
        <header><strong>{{ shops[o.shop].name }}</strong><small>{{ o.id }}</small></header>
        <div class="product order-body"><img :src="o.photo" :alt="o.name"><div><h2>{{ o.name }}</h2><small>{{ o.variant }}</small></div><b>¥{{ o.price }}</b></div>
        <ol class="steps"><li v-for="step in ['已下单','已发货',o.status]" :key="step">{{ step }}</li></ol>
        <footer><button @click="choose($event,o)">联系店铺客服</button>
          <button class="ask" @click="choose($event,o,true)"><Connection />问问有应</button></footer>
      </article>
    </main>
    <main v-else class="desk">
      <aside>
        <button class="return" @click="showOrders(true)"><ArrowLeft />我的订单</button>
        <h2>选择咨询商品</h2>
        <button v-for="o in samples" :key="o.id" class="pick" :aria-pressed="current.id === o.id" @click="choose($event,o)">
          <img :src="o.photo" alt=""><span>{{ o.name }}<small>{{ shops[o.shop].name }} · {{ o.status }}</small></span>
          <Check v-if="current.id === o.id" />
        </button>
      </aside>
      <section class="studio">
        <button class="return compact" @click="showOrders(true)"><ArrowLeft />返回订单</button>
        <div :key="current.id" class="enter">
          <div class="product" v-product="current.id"><img :src="current.photo" alt="">
            <div><small>{{ shops[current.shop].name }}</small><h2>{{ current.name }}</h2></div>
            <span class="state">{{ current.status }}</span>
          </div>
          <div v-if="!thread.lines.length" :key="lantern" class="welcome-stage enter">
            <div class="hero">
              <div class="mascot" aria-hidden="true"><i></i><b></b></div>
              <div><small class="linked">小应已接入 · 已关联订单 {{ current.id }}</small>
                <h1>{{ lantern ? current.tracking : '你好，我是小应。' }}</h1>
                <p>{{ lantern ? '我会结合这笔' + current.short + '订单，陪你一步步确认。' : '关于这款' + current.short + '，有什么我能帮你的？' }}</p>
              </div>
            </div>
            <ol v-if="lantern" class="steps"><li>已下单</li><li>已发货</li><li>{{ current.status }}</li></ol>
            <div class="intents">
              <button v-for="item in intents" :key="item.title" @click="item.question ? suggest(item.question) : handoff()">
                <component :is="item.icon" /><span>{{ item.title }}<small>{{ item.sub }}</small></span><ArrowRight />
              </button>
            </div>
            <section class="prompts"><h2>猜你想问</h2>
              <button v-for="q in current.questions" :key="q" @click="suggest(q)">{{ q }}<ArrowRight /></button>
            </section>
          </div>
          <section v-else class="history" role="log" aria-label="模拟咨询">
            <p v-for="(line,i) in thread.lines" :key="i" class="enter" :class="{ mine: line.who === '我' }">
              <small><span v-if="line.who === '小应'" class="mascot" aria-hidden="true"><i></i><b></b></span>{{ line.who }}</small>{{ line.text }}
            </p>
            <p v-if="thread.pending" role="status">{{ thread.human ? '坐席正在回复' : '小应正在查看这笔订单' }}<span class="dots">•••</span></p>
            <div v-else-if="!thread.human" class="follow">
              <button @click="suggest('查订单')">查订单</button>
              <button @click="suggest('我的包裹到哪了？')">查物流</button>
              <button @click="suggest(current.questions[1])">售后排查</button>
            </div>
          </section>
        </div>
        <form @submit.prevent="send">
          <button v-if="thread.lines.length" type="button" class="handoff" :disabled="thread.pending" @click="handoff">{{ thread.human ? '返回小应' : '转人工' }}</button>
          <input ref="input" v-model="thread.draft" aria-label="咨询内容" :placeholder="thread.human ? '给模拟坐席留言' : '问问小应，或选择上面的问题…'">
          <button class="submit" :disabled="!thread.draft.trim() || thread.pending" aria-label="发送"><Promotion /></button>
        </form>
      </section>
    </main>
  </div>
</template>
<style scoped src="./xiaoying.css"></style>
