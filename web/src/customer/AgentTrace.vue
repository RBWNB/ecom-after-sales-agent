<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ArrowDown, Check, Warning } from '@element-plus/icons-vue'

const props = defineProps({ turn:{ type:Object, required:true } })
const startedLive = props.turn.status === 'running' && !props.turn.syncing
const expanded = ref(props.turn.status === 'running')
const interacting = ref(false)
const tools = computed(() => props.turn.steps.filter(s => s.tool).length)
const last = computed(() => props.turn.steps.at(-1))
const running = computed(() => props.turn.status === 'running')
const caption = computed(() => {
  if (!running.value) return props.turn.summary
  if (props.turn.syncing) return '正在同步处理进度'
  if (props.turn.text) return '正在生成回复'
  if (last.value?.label === '接收请求') return '正在处理你的问题'
  if (last.value?.state !== 'running') return '正在整理信息'
  if (last.value?.retried) return '正在重试查询'
  return '正在' + (last.value?.label || '处理')
})
let timer
watch(() => props.turn.status, status => {
  clearTimeout(timer)
  if (interacting.value) return
  if (status === 'running') expanded.value = true
  // 异常摘要随终态立即展示，避免刷新前仍显示运行时标题。
  else if (status === 'failed') expanded.value = false
  else timer = setTimeout(() => {
    if (!interacting.value) expanded.value = false
  }, 600)
})
onBeforeUnmount(() => clearTimeout(timer))
function toggle() {
  interacting.value = true
  expanded.value = !expanded.value
}
</script>

<template>
  <section class="trace" :class="{ expanded, live:startedLive }" aria-label="小应的处理轨迹">
    <button type="button" class="summary" :aria-label="'小应的处理轨迹，' + caption" :aria-expanded="expanded" @click="toggle">
      <Warning v-if="turn.status === 'failed'" class="warning-icon" aria-hidden="true" />
      <span v-else class="spark" :class="{ running }" aria-hidden="true">✦</span>
      <span class="caption" aria-live="polite">{{ expanded ? '小应的处理轨迹' : caption }}</span>
      <span class="count" v-if="!running && tools">{{ tools }} 次工具调用</span>
      <ArrowDown aria-hidden="true" />
    </button>
    <div class="fold" :inert="!expanded" :aria-hidden="!expanded">
      <div class="clip">
        <ol>
          <li v-for="(step,index) in turn.steps" :key="index" :class="step.state">
            <span class="node" aria-hidden="true">
              <Check v-if="step.state === 'done'" />
              <Warning v-else-if="step.state === 'failed'" />
              <i v-else></i>
            </span>
            <details v-if="step.tool" @toggle="event => { if (event.target.open) interacting = true }">
              <summary>{{ step.label }} <ArrowDown aria-hidden="true" /><small>{{ step.duration != null ? step.duration + ' ms' : step.state === 'running' ? '调用中' : '' }}</small></summary>
              <div class="tool-info">
                <code>{{ step.tool }}</code>
                <span>{{ {running:'执行中',done:'调用成功',failed:'调用失败',unknown:'结果待核实'}[step.state] }}</span>
              </div>
            </details>
            <strong v-else>{{ step.label }}</strong>
            <div class="detail" v-if="step.detail">{{ step.detail }}</div>
          </li>
        </ol>
        <div class="foot" role="status">{{ caption }}</div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.trace {
  --ai:var(--night-green,#875014);
  --glow:var(--night-sage,#fff0ce);
  --jade:var(--night-green,#216653);
  --mint:var(--night-sage,#e0f3ea);
  width:fit-content; max-width:100%; border:1px solid transparent; border-radius:16px; color:var(--ai); }
.trace.expanded { margin-top:6px; width:min(100%,490px); border-color:color-mix(in srgb,var(--ai) 18%,var(--paper)); background:color-mix(in srgb,var(--glow) 34%,var(--paper)); }
.summary, summary { display:flex; align-items:center; gap:8px; cursor:pointer; min-height:44px; font-size:14px; }
.summary { color:inherit; background:transparent; border:0; padding:0 4px; width:100%; text-align:left; border-radius:13px; }
.expanded .summary { color:inherit; background:transparent; border:0; padding:0 15px; font-weight:650; }
.summary:hover { background:var(--glow); }
.spark { font-size:20px; }
.summary .warning-icon { color:var(--accent); width:17px; }
.caption { flex:1; }
.count,small { color:var(--muted); font-weight:400; font-size:12px; font-variant-numeric:tabular-nums; white-space:nowrap; }
.summary svg,summary svg { width:14px; }
.expanded .summary svg:last-child,details[open] summary svg { rotate:180deg; }
.trace:not(.expanded) .fold { contain:inline-size; }
.fold { display:grid; grid-template-rows:0fr; opacity:0; }
.expanded .fold { grid-template-rows:1fr; opacity:1; }
.clip { overflow:hidden; }
ol { list-style:none; margin:0; padding:0 16px; }
li { position:relative; padding:0 0 12px 28px; font-size:14px; color:var(--ink); }
li:not(:last-child)::after { content:''; position:absolute; top:26px; bottom:-4px; left:8px; width:1px; background:color-mix(in srgb,var(--ai) 25%,transparent); transform-origin:top; }
.node { position:absolute; top:5px; left:0; width:17px; height:17px; display:grid; place-items:center; color:var(--jade); background:var(--mint); border-radius:50%; }
.node svg { width:13px; }
.unknown .node,.waiting .node,.running .node { background:var(--glow); }
.node i { width:8px; height:8px; background:var(--ai); border-radius:100%; }
.failed .node,.failed .detail { color:var(--accent); }
.failed .node { background:var(--rose); }
strong,summary { font-weight:600; line-height:28px; }
summary { list-style:none; min-height:44px; margin-block:-8px; }
summary::-webkit-details-marker { display:none; }
summary:hover { color:var(--ai); }
small { margin-left:auto; }
.detail { margin:0; font-size:13px; color:var(--muted); overflow-wrap:anywhere; }
.tool-info { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:6px; padding:8px 10px; margin:6px 0; border-radius:8px; background:var(--paper); font-size:12px; color:var(--ai); }
.foot { border-top:1px solid color-mix(in srgb,var(--ai) 14%,transparent); padding:9px 16px; font-size:13px; }
@media(max-width:490px) { .trace:not(.expanded) .count { display:none; } .summary { font-size:13px; } }
@media(prefers-reduced-motion:no-preference) {
  .fold { transition:grid-template-rows .3s ease,opacity .22s; }
  .summary svg:last-child, summary svg { transition:rotate .22s; }
  .spark.running,.running .node i { animation:glint 1.5s ease-in-out infinite; }
  .live .node svg { animation:check-in .2s ease-out; }
  @keyframes check-in { from { opacity:0; scale:.65; } }
  .live li { animation:appear .22s ease-out; }
  .live li:not(:last-child)::after { animation:connect .22s ease; }
  @keyframes glint { 50% { opacity:.52; scale:1.25; } }
  @keyframes appear { from { opacity:0; translate:0 4px; } }
  @keyframes connect { from { scale:1 0; } }
}
</style>
