<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
const props = defineProps({ kind:String, session:Map, preview:Boolean })
const host = ref(null)
let root
onMounted(async () => {
  const { mount } = await import('./ReviewDesk.jsx')
  if (host.value) root = mount(host.value,props.kind,props.session,props.preview)
})
onBeforeUnmount(() => root?.unmount())
</script>
<template><div ref="host" class="review-host"><p role="status">正在打开审核队列…</p></div></template>
