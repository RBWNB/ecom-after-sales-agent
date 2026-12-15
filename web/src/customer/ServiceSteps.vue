<script setup>
import { serviceSteps } from './serviceGuide.js'
defineProps({ order: { type:Object, required:true } })
</script>
<template>
  <ol class="service-steps" aria-label="订单进度">
    <li v-for="step in serviceSteps(order)" :key="step">{{ step }}</li>
  </ol>
</template>
<style scoped>
.service-steps { display:flex; list-style:none; padding:0; margin:14px 0; font-size:.8125rem; color:var(--night-green,#216653); }
li { display:flex; align-items:center; gap:6px; }
li + li { flex:1; }
li + li::before { content:''; flex:1; height:2px; margin-left:6px; background:color-mix(in srgb,currentColor 26%,transparent); }
li:last-child { font-weight:650; }
@media(max-width:380px) { .service-steps { font-size:.75rem; } }
</style>
