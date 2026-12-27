<script setup>
defineProps({ show:Boolean })
</script>
<template>
  <Transition name="dot">
    <i v-if="show" class="unread-dot" role="img" aria-label="有未读消息"></i>
  </Transition>
</template>
<style scoped>
.unread-dot {
  position:absolute;right:-3px;top:-3px;width:9px;height:9px;pointer-events:none;
  background:#d84532;border-radius:50%;box-shadow:0 0 0 2px var(--paper);
}
@media(prefers-reduced-motion:no-preference) {
  .unread-dot {animation:arrival 180ms var(--yy-ease),pulse 3.6s ease-in-out 180ms infinite}
  .dot-leave-active {animation:none;transition:opacity 160ms,transform 160ms var(--yy-ease)}
  .dot-leave-to {opacity:0;transform:scale(.3)}
  @keyframes arrival {from{transform:scale(.4)}65%{transform:scale(1.22)}}
  @keyframes pulse {65%,80%,95%{transform:scale(1)}73%,87%{transform:scale(1.24)}}
}
</style>
