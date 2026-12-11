<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  src: String, fallback: String, alt: { type: String, default: '' },
  width: [Number, String], height: [Number, String],
})
const failed = ref('')
const failedFallback = ref('')
const visible = computed(() => {
  if (props.src && props.src !== failed.value) return props.src
  return props.fallback && props.fallback !== failedFallback.value ? props.fallback : ''
})
function onError() {
  const current = visible.value
  if (current === props.src) failed.value = props.src
  if (current === props.fallback) failedFallback.value = props.fallback
}
</script>

<template>
  <img v-if="visible" :key="visible" :src="visible" :alt="alt" :width="width" :height="height" @error="onError">
  <slot v-else />
</template>
