<script setup>
import Xiaoying from './Xiaoying.vue'
defineProps({ loading:Boolean })
</script>
<template>
  <div class="echo-state" :class="{ loading }" :role="loading ? 'status' : undefined">
    <Xiaoying/>
    <template v-if="loading">小应正在赶来…<i aria-hidden="true"></i></template>
    <slot v-else>这里暂时空空的，问问小应吧</slot>
  </div>
</template>
<style scoped>
.echo-state {display:grid;justify-items:center;gap:16px;padding:32px 8px 16px;color:var(--muted)}
.echo-state :deep(.mascot) {font-size:48px}
.echo-state:not(.loading) :deep(.portrait) {transform:rotate(-12deg)}
.loading i {width:min(320px,80%);height:52px;border-radius:12px;background:linear-gradient(100deg,var(--rose),var(--night-sand,#fff0cc))}
@media(prefers-reduced-motion:no-preference) {
  .loading i {animation:warm 1.6s ease-in-out alternate infinite}
  @keyframes warm {from {opacity:.4} to {opacity:.92}}
}
</style>
