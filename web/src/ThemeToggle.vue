<script setup>
import { Moon, Sunny } from '@element-plus/icons-vue'
import './theme.css'

function toggle(event) {
  // 键盘激活也以实际按钮中心为起点，兼容移动聊天页的独立入口。
  const bounds = event.currentTarget.getBoundingClientRect()
  window.dispatchEvent(new CustomEvent('youying:toggle-theme', {
    detail: { x: bounds.left + bounds.width / 2, y: bounds.top + bounds.height / 2 },
  }))
}
</script>

<template>
  <button type="button" class="theme-toggle" @click="toggle">
    <span class="night" title="切换到深色模式"><Moon aria-hidden="true" /><span>切换到深色模式</span></span>
    <span class="day" title="切换到浅色模式"><Sunny aria-hidden="true" /><span>切换到浅色模式</span></span>
  </button>
</template>

<style scoped>
button.theme-toggle {
  flex: none;
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border: 0;
  border-radius: 50%;
  padding: 0;
  color: inherit;
  background: transparent;
  cursor: pointer;
}
button.theme-toggle:hover { background: color-mix(in srgb, currentColor 9%, transparent); }
.theme-toggle > span { display: grid; place-items: center; width: 100%; height: 100%; }
.theme-toggle svg { width: 21px; height: 21px; fill: currentColor; }
.theme-toggle span span { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
.theme-toggle .day, html.dark .theme-toggle .night { display: none; }
html.dark .theme-toggle .day { display: grid; }
.sign-in .theme-toggle, .portal-empty .theme-toggle { position: absolute; top: 12px; right: 12px; }
.bar-inner .theme-toggle { margin-left: 8px; }
@media (min-width: 701px) {
  .chat-header .theme-toggle { display: none; }
}
</style>
