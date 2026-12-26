<script setup>
import { useId } from 'vue'
const id = useId()
</script>
<template>
  <svg class="buddy" viewBox="0 0 220 180" aria-hidden="true">
    <defs>
      <radialGradient :id="id" cx=".42" cy=".23" r=".78">
        <stop stop-color="#fff6b0"/><stop offset=".59" stop-color="#ffda65"/><stop offset=".9" stop-color="#ffb535"/><stop offset="1" stop-color="#f89a24"/>
      </radialGradient>
    </defs>
    <g fill="#f5a020">
      <path class="twinkle" d="M33 32Q35 48 47 49Q35 51 33 66Q31 51 19 49Q31 47 33 32"/>
      <path class="twinkle" d="M191 11Q193 34 211 35Q193 37 191 58Q188 38 172 35Q189 33 191 11"/>
      <circle cx="165" cy="14" r="3"/><circle cx="14" cy="75" r="3"/>
    </g>
    <g class="float">
      <path :fill="'url(#'+id+')'" stroke="#ffb735" stroke-width="1.4" d="M44 122C7 63 60 24 112 24C205 23 220 141 121 149Q97 152 79 145Q64 156 41 155Q31 154 38 144Q45 133 44 122"/>
      <path d="M62 56Q70 46 85 43" stroke="#fffadb" stroke-width="7" stroke-linecap="round" fill="none"/>
      <g fill="#ff9066"><ellipse cx="67" cy="104" rx="11" ry="6"/><ellipse cx="151" cy="104" rx="11" ry="6"/></g>
      <g class="blink" fill="#613619">
        <ellipse cx="81" cy="88" rx="5" ry="8"/><ellipse cx="136" cy="88" rx="5" ry="8"/>
      </g>
      <path d="M98 98Q109 114 120 98" fill="none" stroke="#613619" stroke-width="5" stroke-linecap="round"/>
      <path d="M43 115C12 94 12 137 42 133M174 114C206 79 208 128 177 131" fill="#ffcc51" stroke="#f7ad35" stroke-width="2"/>
    </g>
  </svg>
</template>
