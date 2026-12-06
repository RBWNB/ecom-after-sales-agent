<script setup>
import { computed, ref, onBeforeUnmount, watch } from 'vue'
import route from './hangzhou-route.json'
import basemap from './hangzhou-basemap.png'
import track from './hangzhou-track.json'
import { Van } from '@element-plus/icons-vue'

const props = defineProps({ snapshot: { type: Object, required: true } })
const labels = { IN_TRANSIT: '运输中', STALLED: '物流停滞', DELIVERED: '已签收' }
const status = computed(() => props.snapshot.logistics_status)
const delivered = computed(() => status.value === 'DELIVERED')
const hasRoute = computed(() => ['QH12050318','QH12020826','MC12010462','MC12010999'].includes(props.snapshot.order_id)
  && Object.hasOwn(labels, status.value))
const eventTime = computed(() => props.snapshot.last_event_at
  ? new Intl.DateTimeFormat('zh-CN', {dateStyle:'short', timeStyle:'short'}).format(new Date(props.snapshot.last_event_at)) : '')
// 按轨迹累计长度截取已走路段，图标和读数使用同一个模拟里程。
const distances = [0]
for (let i = 1; i < track.length; i++) {
  distances.push(distances[i - 1] + Math.hypot(track[i][0] - track[i - 1][0], track[i][1] - track[i - 1][1]))
}
const total = distances.at(-1)
const stage = computed(() => delivered.value ? 1 : 0.62)
const playback = ref(null)
const fraction = computed(() => playback.value ?? stage.value)
const position = computed(() => {
  const distance = total * fraction.value
  const i = Math.max(1, distances.findIndex(end => end >= distance))
  const t = (distance - distances[i - 1]) / (distances[i] - distances[i - 1])
  return track[i].map((n, axis) => track[i - 1][axis] + (n - track[i - 1][axis]) * t)
})
const points = track.map(p => p.join(',')).join(' ')
const pins = [{ at: track[0], label: '发' }, { at: track.at(-1), label: '收' }]
let frame
function stopReplay() {
  cancelAnimationFrame(frame)
  playback.value = null
}
function replay() {
  if (playback.value !== null) return stopReplay()
  const started = performance.now()
  function draw(now) {
    const t = Math.min(1, (now - started) / 4000)
    playback.value = stage.value * t
    if (t < 1) frame = requestAnimationFrame(draw)
    else stopReplay()
  }
  frame = requestAnimationFrame(draw)
}
watch(status, stopReplay)
onBeforeUnmount(stopReplay)
</script>

<template>
  <article class="shipment" aria-label="模拟物流地图">
    <header><span><Van />模拟物流</span><strong>{{ labels[status] || '暂无轨迹' }}</strong></header>
    <template v-if="hasRoute">
      <svg class="route" viewBox="0 0 410 356" role="img" :aria-label="`杭州模拟运输路线，进度 ${Math.round(fraction * 100)}%`">
        <image :href="basemap" width="410" height="356"/>
        <g fill="none" stroke-linecap="round" stroke-linejoin="round">
          <polyline :points="points" stroke="white" stroke-width="9"/>
          <polyline :points="points" stroke="#acb8bc" stroke-width="6"/>
          <polyline :points="points" pathLength="100" :stroke-dasharray="`${fraction * 100} 101`" stroke="#b33d32" stroke-width="6"/>
        </g>
        <g v-for="pin in pins" :key="pin.label" :transform="`translate(${pin.at.join(' ')})`">
          <path d="M0 0 L-8 -10 A14 14 0 1 1 8 -10 Z" fill="#80352e" stroke="white" stroke-width="2"/>
          <text y="-15" text-anchor="middle" fill="white" font-weight="700" font-size="14">{{ pin.label }}</text>
        </g>
        <circle :cx="position[0]" :cy="position[1]" r="8" fill="#b33d32" stroke="white" stroke-width="4"/>
      </svg>
      <div class="mileage"><span>模拟行程 <b>{{ Math.round(fraction * 100) }}%</b></span>
        <span>{{ (route.distanceMeters * fraction / 1000).toFixed(1) }} / {{ (route.distanceMeters / 1000).toFixed(1) }} 公里</span></div>
      <div class="meter" aria-hidden="true"><i :style="{width: fraction * 100 + '%'}"/></div>
      <button class="replay" @click="replay">{{ playback === null ? '回放已走路线' : '结束回放' }}</button>
    </template>
    <div v-if="snapshot.last_event_summary || eventTime || !hasRoute" class="event">{{ snapshot.last_event_summary || (hasRoute ? '' : '本单暂时没有可展示的物流路线。') }}<small v-if="eventTime">最近更新 {{ eventTime }}</small></div>
    <details v-if="hasRoute"><summary>查看路线详情</summary><div class="itinerary">城东演示仓 → {{ route.roads.join(' → ') }} → 湖滨演示收货点<small>高德驾车规划 · 约 {{ (route.distanceMeters / 1000).toFixed(1) }} 公里</small><a :href="route.mapUrl" target="_blank" rel="noopener noreferrer">在高德地图查看路线 ↗</a></div></details>
  </article>
</template>

<style scoped>
.shipment {width:min(410px,65vw);background:var(--paper,#fff);border:1px solid var(--line);border-radius:3px 14px 14px;overflow:hidden;margin-top:4px}
.shipment header,.caption,.event,.itinerary,.shipment summary {padding:10px 14px}
.shipment header,.shipment header span,.caption {display:flex;align-items:center;gap:6px}
.shipment header {justify-content:space-between;font-size:.875rem}
.shipment header strong {color:#34654c}
.shipment header svg,.caption svg {width:16px;height:16px}
.mileage {display:flex;justify-content:space-between;align-items:baseline;gap:6px;padding:12px 14px 6px;font-size:.8rem;font-variant-numeric:tabular-nums}
.mileage b {color:#97352e}
.meter {height:4px;background:#e7e6e2;border-radius:3px;margin:0 14px;overflow:hidden}
.meter i {height:100%;display:block;background:#b33d32}
.replay {min-height:44px;margin-left:14px;color:#80352e;font-size:.8rem}
.route {display:block;width:100%;height:auto}
.caption,.shipment small {color:var(--muted);font-size:.75rem}
.caption {padding-bottom:0}
.event,.itinerary {font-size:.875rem;line-height:1.6}
.shipment small {display:block}
.shipment details {border-top:1px solid var(--line)}
.shipment summary {cursor:pointer;min-height:44px;font-size:.875rem}
.shipment summary:focus-visible {outline:2px solid var(--accent);outline-offset:-3px}
.itinerary {padding-top:0}
@media(max-width:600px){.shipment{width:min(300px,73vw)}}
</style>
