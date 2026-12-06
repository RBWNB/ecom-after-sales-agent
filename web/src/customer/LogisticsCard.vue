<script setup>
import { computed } from 'vue'
import route from './hangzhou-route.json'
import { Location, Van } from '@element-plus/icons-vue'

const props = defineProps({ snapshot: { type: Object, required: true } })
const labels = { IN_TRANSIT: '运输中', STALLED: '物流停滞', DELIVERED: '已签收' }
const status = computed(() => props.snapshot.logistics_status)
const delivered = computed(() => status.value === 'DELIVERED')
const hasRoute = computed(() => ['QH12050318','QH12020826','MC12010462','MC12010999'].includes(props.snapshot.order_id)
  && Object.hasOwn(labels, status.value))
const eventTime = computed(() => props.snapshot.last_event_at
  ? new Intl.DateTimeFormat('zh-CN', {dateStyle:'short', timeStyle:'short'}).format(new Date(props.snapshot.last_event_at)) : '')
</script>

<template>
  <article class="shipment" aria-label="模拟物流地图">
    <header><span><Van />模拟物流</span><strong>{{ labels[status] || '暂无轨迹' }}</strong></header>
    <template v-if="hasRoute">
      <svg class="route" viewBox="0 0 320 142" role="img" :aria-label="delivered ? '杭州演示路线，包裹已抵达收货点' : '杭州演示路线，包裹位于模拟中转点'">
        <rect width="320" height="142" fill="#f1f2e9"/>
        <path d="M-10 42 Q55 4 93 21 T177 12 L177 -10 H-10Z M206 145 Q231 90 331 82 V145Z" fill="#dce6d7"/>
        <path d="M-8 5 Q40 64 113 60 T240 100 T331 117" fill="none" stroke="#c4dfe4" stroke-width="12"/>
        <g fill="none" stroke="#fff" stroke-width="6"><path d="M20 0L92 150 M93 0L167 150 M209 0L280 150 M283 0L327 92 M0 83L320 14 M0 136L320 62"/></g>
        <path d="M265 30L246 37L228 26L161 65L109 78L121 100L78 113" fill="none" stroke="#8a978b" stroke-width="3" stroke-dasharray="5 4"/>
        <path :d="delivered ? 'M265 30L246 37L228 26L161 65L109 78L121 100L78 113' : 'M265 30L246 37L228 26L161 65'" fill="none" stroke="#42715c" stroke-width="4" stroke-linejoin="round"/>
        <g fill="white" stroke="#42715c" stroke-width="3"><circle cx="265" cy="30" r="5"/><circle cx="78" cy="113" r="5"/></g>
        <circle :cx="delivered ? 78 : 161" :cy="delivered ? 113 : 65" r="8" fill="#34654c" stroke="white" stroke-width="3"/>
        <g fill="#35473a" font-size="11"><text x="256" y="54">发货仓</text><text x="25" y="116">收货点</text></g>
      </svg>
      <div class="caption"><Location />杭州 · 模拟路线示意</div>
    </template>
    <div v-if="snapshot.last_event_summary || eventTime || !hasRoute" class="event">{{ snapshot.last_event_summary || (hasRoute ? '' : '本单暂时没有可展示的物流路线。') }}<small v-if="eventTime">最近更新 {{ eventTime }}</small></div>
    <details v-if="hasRoute"><summary>查看路线详情</summary><div class="itinerary">城东演示仓 → {{ route.roads.join(' → ') }} → 湖滨演示收货点<small>高德驾车规划 · 约 {{ (route.distanceMeters / 1000).toFixed(1) }} 公里</small><a :href="route.mapUrl" target="_blank" rel="noopener noreferrer">在高德地图查看路线 ↗</a></div></details>
  </article>
</template>

<style scoped>
.shipment {width:min(332px,65vw);background:var(--paper,#fff);border:1px solid var(--line);border-radius:3px 14px 14px;overflow:hidden;margin-top:4px}
.shipment header,.caption,.event,.itinerary,.shipment summary {padding:10px 14px}
.shipment header,.shipment header span,.caption {display:flex;align-items:center;gap:6px}
.shipment header {justify-content:space-between;font-size:.875rem}
.shipment header strong {color:#34654c}
.shipment header svg,.caption svg {width:16px;height:16px}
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
