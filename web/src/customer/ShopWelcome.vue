<script setup>
import { computed, onMounted, ref } from 'vue'
import { portalRequest } from '../portalTransport.js'

import { ArrowRight, Guide, Service, Tools, Van } from '@element-plus/icons-vue'
import Xiaoying from './Xiaoying.vue'
import ServiceSteps from './ServiceSteps.vue'
import { serviceGuide } from './serviceGuide.js'

const props = defineProps({
  order:Object, loading:Boolean, entering:Boolean, available:Boolean, connected:Boolean, human:Boolean, transfer:Boolean, transferDisabled:Boolean,
})
defineEmits(['suggest','transfer'])
const hints = computed(() => serviceGuide(props.order))
const intents = computed(() => [
  { icon:Tools, title:'售后排查', sub:hints.value.issueHint, text:hints.value.issue },
  { icon:Van, title:'物流与签收', sub:'查看配送进度', text:hints.value.shipping },
  { icon:Guide, title:'商品使用', sub:hints.value.usageHint, text:hints.value.usage },
])
const guide = ref(null)
const selected = ref(-1)
let revision = 0
async function read(index = -1) {
  if (!props.order.shopRegistered) return
  const generation = ++revision
  const previous = guide.value?.topics?.[index]
  selected.value = -1
  try {
    const next = await portalRequest('/api/customer/orders/' + encodeURIComponent(props.order.id) + '/welcome')
    if (generation !== revision) return
    guide.value = next
    // 展开前重读当前版本，删除或排序变化时不展示旧答复。
    if (previous && next.topics?.[index]?.question === previous.question) selected.value = index
  } catch {
    if (generation === revision) guide.value = null
  }
}
onMounted(() => read())
</script>
<template>
  <section class="shop-guide" :class="{ entering }" aria-label="本店服务指南">
    <div class="hero">
      <Xiaoying :entering="entering" />
      <div>
        <small class="linked" :class="{ online:connected && !human }">
          {{ loading && !human ? '正在连接中 · ' : connected && !human ? '小应已接入 · ' : '' }}已关联订单 {{ order.id }}
        </small>
        <h2><span class="day-greeting">你好，我是小应。</span><span class="night-greeting">晚上好，小应在这里。</span></h2>
        <p>{{ guide?.greeting || '关于这款' + order.name + '，有什么我能帮你的？' }}</p>
      </div>
    </div>
    <ServiceSteps :order="order" />
    <template v-if="!human">
      <div class="intents">
        <button v-for="item in intents" :key="item.title" :disabled="!available" @click="$emit('suggest', item.text)">
          <component :is="item.icon" /><span>{{ item.title }}<small>{{ item.sub }}</small></span><ArrowRight />
        </button>
        <button v-if="transfer" aria-label="转人工" :disabled="transferDisabled" @click="$emit('transfer')">
          <Service /><span>人工客服<small>转接本店坐席</small></span><ArrowRight />
        </button>
      </div>
      <section class="prompts">
        <h3>猜你想问</h3>
        <button v-for="q in hints.prompts" :key="q" :disabled="!available" @click="$emit('suggest',q)">{{ q }}<ArrowRight /></button>
      </section>
    </template>
    <div v-if="guide?.topics?.length || $slots.default" class="questions">
      <slot><small>本店常见问题</small></slot>
      <small v-if="guide?.topics?.length"> · 演示资料</small>
      <div v-for="(topic,index) in guide?.topics" :key="topic.question + index">
        <button type="button" :aria-expanded="selected === index"
          @click="selected === index ? read() : read(index)">{{ topic.question }}<span aria-hidden="true">{{ selected === index ? '−' : '＋' }}</span></button>
        <p v-if="selected === index" class="answer">{{ topic.answer }}</p>
      </div>
    </div>
  </section>
</template>
<style scoped>
.shop-guide {
  --ai:var(--night-green,#885013);
  --glow:var(--night-sage,#fff1d5);
  container-type:inline-size;
  overflow-wrap:anywhere;
}
.line + .shop-guide { margin-top:18px; }
.line + .shop-guide.entering:last-child { min-height:100%; }
.hero { display:flex; align-items:center; padding:18px 28px; gap:28px; border-radius:18px;
  background:linear-gradient(110deg,var(--glow),color-mix(in srgb,var(--glow) 28%,var(--paper))); }
.linked { display:inline-flex; align-items:center; gap:6px; border-radius:18px; padding:3px 9px; color:var(--ai); background:color-mix(in srgb,var(--paper) 68%,transparent); }
.online::before { content:''; width:7px; height:7px; border-radius:50%; background:#399879; flex:none; }
.hero h2 { margin:7px 0 0; font-size:24px; line-height:1.25; }
.hero p { color:var(--muted); font-size:14px; }
.intents { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; }
button { min-height:44px; display:flex; align-items:center; gap:8px; }
button:disabled { cursor:default; opacity:.65; }
.intents button { text-align:left; background:var(--paper); padding:10px 12px; border:1px solid var(--line); border-radius:14px; font-size:15px; font-weight:600; }
.intents small { display:block; margin-top:2px; font-weight:400; }
.intents svg:first-child { width:34px; height:34px; padding:7px; border-radius:10px; background:var(--glow); color:var(--ai); }
.intents svg:last-child { margin-left:auto; color:var(--muted); width:16px; }
.prompts { margin-top:16px; display:flex; flex-wrap:wrap; gap:6px; }
.prompts h3 { width:100%; font-size:14px; margin:0; color:var(--ai); }
.prompts button { background:var(--canvas); border-radius:22px; padding:6px 12px; font-size:13px; }
.prompts svg { width:14px; color:var(--ai); }
@media(hover:hover) { .intents button:enabled:hover,.prompts button:enabled:hover { background:var(--glow); } }
@container (max-width:590px) {
  .hero { padding:16px; gap:16px; }
  .hero :deep(.mascot) { font-size:46px; }
  .hero h2 { font-size:clamp(16px,5.4cqi,19px); }
  .linked { font-size:12px; padding:3px 6px; }
  .intents { gap:8px; }
  .intents button { display:block; padding:10px; }
  .intents svg:first-child { width:26px; height:26px; padding:4px; margin-right:6px; vertical-align:middle; }
  .intents svg:last-child { display:none; }
  .prompts { display:block; }
  .prompts button { background:transparent; width:100%; justify-content:space-between; padding:0; text-align:left; }
}
@media(prefers-reduced-motion:no-preference) {
  .shop-guide.entering { animation:welcome-in .44s cubic-bezier(.2,.8,.26,1); transform-origin:50% 16%; }
  @keyframes welcome-in {
    from { opacity:0; translate:0 20px; scale:.96; }
    72% { opacity:1; translate:0 -2px; scale:1.005; }
    to { translate:0 0; scale:1; }
  }
  .intents { animation:arrive .32s .07s backwards; }
  .prompts { animation:arrive .32s .14s backwards; }
  @keyframes arrive { from { opacity:0; translate:0 7px; } }
}
.shop-guide p { margin:.3rem 0; border:0; padding:0; background:transparent }
.questions { margin-top:.65rem }
.questions button { background:transparent; border:0; border-top:1px solid var(--night-edge,#e6e7e2);
  color:var(--night-accent,#336556); font:inherit; text-align:left; display:flex; justify-content:space-between;
  width:100%; min-height:44px; padding:.55rem 0; gap:1rem; align-items:center }
.answer { white-space:pre-wrap; font-size:.94em }
</style>

<style>
.shop-guide .night-greeting, html.dark .shop-guide .day-greeting { display:none; }
html.dark .shop-guide .night-greeting { display:inline; }
html.dark .shop-guide .hero {
  background:radial-gradient(ellipse at 12% 50%, #59d5b02b, transparent 46%),linear-gradient(110deg,#1e4038,#202e2b);
}
</style>
