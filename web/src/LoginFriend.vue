<script setup>
import { ref, onBeforeUnmount, onMounted } from 'vue'

import Xiaoying from './customer/Xiaoying.vue'

const greeting = ref(false)
let timer
function greet() {
  greeting.value = true
  clearTimeout(timer)
  timer = setTimeout(() => { greeting.value = false }, 3000)
}
onMounted(() => {
  if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) greet()
})
onBeforeUnmount(() => clearTimeout(timer))
</script>

<template>
  <button type="button" class="login-friend" aria-label="和小应打招呼" @click="greet">
    <Xiaoying/>
    <svg viewBox="0 0 112 116" fill="none" aria-hidden="true">
      <defs>
        <radialGradient id="honey" cx=".35" cy=".2" r=".85">
          <stop stop-color="#fff4bd"/><stop offset=".55" stop-color="#ffdc87"/>
          <stop offset=".91" stop-color="#ffb857"/><stop offset="1" stop-color="#ffcf76"/>
        </radialGradient>
      </defs>
      <g transform="rotate(14 55 60)">
        <path d="M30 90C-5 69 12 21 53 21c28 0 48 17 48 40 0 24-21 41-52 40q-8 9-24 10 8-10 5-21Z" fill="url(#honey)" stroke="#fff4d6"/>
        <path d="M23 45q3-12 18-15" stroke="white" stroke-opacity=".8" stroke-width="5" stroke-linecap="round"/>
        <g class="friend-eyes" fill="#67301a"><ellipse cx="38" cy="56" rx="3.8" ry="6"/><ellipse cx="68" cy="56" rx="3.8" ry="6"/></g>
        <g fill="#ff9465"><ellipse cx="26" cy="64" rx="8" ry="3"/><ellipse cx="79" cy="64" rx="8" ry="3"/></g>
        <path d="M45 65h16q-1 12-8 12t-8-12" fill="#893421"/><path d="M47 73q6-6 12 0-6 9-12 0" fill="#ff8261"/>
      </g>
      <g fill="url(#honey)" stroke="#ffd082"><circle cx="12" cy="59" r="8"/><circle cx="18" cy="95" r="8"/></g>
      <path d="m72 13 5-10m4 15 7-6" stroke="#ffb44e" stroke-width="4" stroke-linecap="round"/>
    </svg>
    <span class="hello" :class="{greeting}">小应在，随时待命</span>
  </button>
</template>
