<script setup>
import { computed } from 'vue'
import { Check, Clock, Van, Warning } from '@element-plus/icons-vue'
import { serviceSteps } from './serviceGuide.js'

const props = defineProps({ order: { type:Object, required:true } })
const steps = computed(() => serviceSteps(props.order))
const current = computed(() => steps.value.at(-1))
const phase = computed(() => {
  if (['运输中','派送中'].includes(current.value)) return 'moving'
  if (['运输停滞','配送终止'].includes(current.value)) return 'attention'
  if (['已签收','已退款'].includes(current.value)) return 'complete'
  if (current.value === '已取消') return 'closed'
  return 'waiting'
})
const icons = { moving:Van, attention:Warning, complete:Check, waiting:Clock }
</script>

<template>
  <ol class="service-steps" :class="phase" aria-label="订单进度">
    <li v-for="step in steps" :key="step" :aria-current="step === current ? 'step' : undefined">
      <span class="stage">
        <component v-if="step !== current || icons[phase]" :is="step === current ? icons[phase] : Check" aria-hidden="true" />
        {{ step }}
      </span>
    </li>
  </ol>
</template>

<style scoped>
.service-steps {
  --done:var(--night-green,#216653);
  --active:var(--night-amber,#854708);
  --tint:var(--night-sand,#fff0d3);
  container-type:inline-size;
  display:flex;
  list-style:none;
  padding:0;
  margin:14px 0;
  font-size:.8125rem;
  color:var(--muted);
}
.complete { --active:var(--done); --tint:var(--night-sage,#def3ec); }
.attention { --active:var(--accent); --tint:var(--rose); }
.closed { --active:var(--muted); --tint:var(--canvas); }
li,.stage { display:flex; align-items:center; gap:5px; }
li + li { flex:1; }
li + li::before {
  content:'';
  flex:1;
  height:3px;
  margin-inline:5px;
  border-radius:3px;
  background:color-mix(in srgb,var(--done) 36%,transparent);
}
.stage { line-height:1.4; }
svg { width:16px; height:16px; }
li:not(:last-child) svg { background:var(--done); color:var(--paper); border-radius:50%; padding:2px; }
[aria-current] .stage { background:var(--tint); color:var(--active); padding:6px 11px; border-radius:20px; font-weight:650; }
@container (max-width:360px) {
  li,.stage { gap:3px; font-size:12px; }
  li + li::before { margin-inline:1px; }
  [aria-current] .stage { padding:5px 7px; }
  li:first-child:nth-last-child(4) ~ li:not(:last-child) svg,
  li:first-child:nth-last-child(4) svg { display:none; }
}
@media(prefers-reduced-motion:no-preference) {
  .moving [aria-current]::before {
    background:linear-gradient(90deg, transparent, var(--active), transparent) no-repeat,
      color-mix(in srgb,var(--done) 36%,transparent);
    background-size:50% 100%;
    background-position:200% 0;
    animation:travel 1.5s ease-in-out 2;
  }
  :is(.moving,.waiting) [aria-current] .stage { animation:signal 1.5s ease-out 2; }
  @keyframes travel { from { background-position:-100% 0; } to { background-position:200% 0; } }
  @keyframes signal {
    0%, 45% { box-shadow:0 0 0 0 transparent; }
    60% { box-shadow:0 0 0 1px color-mix(in srgb,var(--active) 32%,transparent); }
    100% { box-shadow:0 0 0 7px transparent; }
  }
}
</style>
