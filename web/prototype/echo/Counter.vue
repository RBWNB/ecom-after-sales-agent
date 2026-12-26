<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { enabled } from './motion'
const props = defineProps({value:Number})
const shown = ref(props.value)
let handle
onMounted(()=>{
  const start = performance.now()
  function tick(now) {
    const t = enabled.value ? Math.min(1,(now-start)/620) : 1
    shown.value = Math.round(props.value*(1-(1-t)**3))
    if(t<1) handle=requestAnimationFrame(tick)
  }
  tick(start)
})
onUnmounted(()=>cancelAnimationFrame(handle))
</script>
<template>{{shown}}</template>
