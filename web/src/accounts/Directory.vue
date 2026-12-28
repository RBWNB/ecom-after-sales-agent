<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { portalRequest } from '../portalTransport.js'
const props = defineProps({ shopMode: Boolean, request: { type: Function, default: portalRequest } })
const host = ref(null)
let root
onMounted(async () => {
  const { mount } = await import('./Directory.jsx')
  if (host.value) root = mount(host.value, props.request, props.shopMode)
})
onBeforeUnmount(() => root?.unmount())
</script>
<template><div ref="host">正在读取账号…</div></template>
