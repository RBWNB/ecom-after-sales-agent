<script setup>
import PortalSelect from '../PortalSelect.vue'
import { computed, ref, onBeforeUnmount, watch } from 'vue'
import { shippingPercent } from './shipping.js'
import { demoRoutes, stopLabel, trackToStop } from './demo-routes.js'
import { portalRequest } from '../portalTransport.js'
import OnlineRoute from './OnlineRoute.vue'
import { configured, directions, mapPlugin, mapResult, projector } from './amap.js'
import { Aim, Minus, Plus, Van, Location, EditPen, TopRight } from '@element-plus/icons-vue'

const props = defineProps({ snapshot: { type: Object, required: true }, address:Object })
const emit = defineEmits(['apply'])
const editing = ref(false), selected = ref(null)
const stop = computed(() => props.address?.stop ?? 100)
const routeKey = computed(() => props.address?.route_key || props.snapshot.route_key || (props.snapshot.simulated
  ? Object.keys(demoRoutes)[parseInt(props.snapshot.order_id.slice(-1),16) % Object.keys(demoRoutes).length]
  : props.snapshot.order_id))
const book=ref([]), editError=ref('')
const destination=computed(()=>props.address?.street || props.snapshot.street)
async function editStop() {
  selected.value=null
  editError.value=''
  if (destination.value) {
    try {
      book.value=(await portalRequest('/api/customer/assets')).book
      if (!book.value.length) { editError.value='请先在「我的」中添加地址。'; return }
    } catch { editError.value='暂时无法读取地址，请重试。'; return }
  }
  editing.value=true
}
const stopOptions = computed(() => destination.value ? book.value.map(a=>({
  value:a.id,label:a.recipient+' · '+a.street+' '+a.detail,
})) : [82, 91, 100].filter(n => n !== stop.value)
  .map(n => ({ value: n, label: stopLabel(routeKey.value, n) })))
function applyAddress() {
  if (!stopOptions.value.some(item => item.value === selected.value)) return
  const entry=book.value.find(a=>a.id===selected.value)
  emit('apply', destination.value ? {addressId:entry.id,addressRevision:entry.revision} : selected.value)
  editing.value = false
}
const planned=ref(null), hint=ref('')
const route=computed(()=>destination.value ? planned.value : demoRoutes[routeKey.value])
const target=computed(()=>[props.address?.lng ?? props.snapshot.lng,props.address?.lat ?? props.snapshot.lat].join(','))
// 仅在目标变化时请求规划。轮询刷新物流状态不重复发送坐标，过期回调不覆盖新路线。
watch([destination,target],async ([street,key],_,cleanup)=>{
  let stale=false
  cleanup(()=>{stale=true})
  planned.value=null
  if (!street) return
  const end=key.split(',').map(Number)
  if (!end.every(Boolean)) {hint.value='手填地址未标注地图位置，以下为模拟物流状态。';return}
  hint.value='正在规划模拟配送路线…'
  try {
    const Driving=await mapPlugin('Driving')
    if (stale) return
    const hub=demoRoutes.MC12010462
    const start=projector(hub)(hub.track[0])
    const result=await mapResult(done=>new Driving().search(start,end,done))
    if (stale) return
    const first=result.routes[0]
    const track=first.steps.flatMap(step=>step.path.map(p=>[p.lng,p.lat]))
      .filter(([x,y],i,path)=>!i || x!==path[i-1][0] || y!==path[i-1][1])
    if (track.length<2) throw new Error()
    // 规划落点通常在道路上，末段补齐到用户确认的地图位置。
    if (track.at(-1).some((n,i)=>n!==end[i])) track.push(end)
    planned.value={geographic:true,zoom:12,originLabel:hub.originLabel,city:'模拟配送',
      roads:[...new Set(first.steps.map(s=>s.road).filter(Boolean))].slice(0,4),distanceMeters:first.distance,track}
  } catch {if (!stale) hint.value='路线暂时不可用，物流状态仍会更新。'}
},{immediate:true})
const track = computed(() => trackToStop(route.value?.track || [],stop.value))
const labels = { NOT_SHIPPED:'待发货', OUT_FOR_DELIVERY:'派送中', ARRIVED:'已送达', CANCELLED:'配送终止', IN_TRANSIT: '运输中', STALLED: '物流停滞', DELIVERED: '已签收' }
const status = computed(() => props.snapshot.logistics_status)
const delivered = computed(() => status.value === 'DELIVERED')
const hasRoute = computed(() => !!route.value
  && Object.hasOwn(labels, status.value) && status.value !== 'CANCELLED')
const eventTime = computed(() => props.snapshot.last_event_at
  ? new Intl.DateTimeFormat('zh-CN', {dateStyle:'short', timeStyle:'short'}).format(new Date(props.snapshot.last_event_at)) : '')
// 按轨迹累计长度截取已走路段，图标和读数使用同一个模拟里程。
const distances = computed(() => {
  const values = [0]
  for (let i = 1; i < track.value.length; i++) {
    values.push(values[i - 1] + Math.hypot(track.value[i][0] - track.value[i - 1][0],
      track.value[i][1] - track.value[i - 1][1]))
  }
  return values
})
const total = computed(() => distances.value.at(-1))
const stage = computed(() => props.snapshot.simulated
  ? (shippingPercent[status.value] ?? 0) / 100
  : delivered.value ? 1 : 62 / stop.value)
const playback = ref(null)
const fraction = computed(() => playback.value ?? stage.value)
const online = ref(false), failed = ref(false)
const segment = computed(()=>Math.max(1, distances.value.findIndex(end=>end>=total.value*fraction.value)))
watch([routeKey,stop,target,destination],()=>{ online.value=false; failed.value=false; stopReplay(); resetMap() })
const position = computed(() => {
  const distance = total.value * fraction.value
  const i = segment.value
  const t = (distance - distances.value[i - 1]) / (distances.value[i] - distances.value[i - 1])
  return track.value[i].map((n, axis) => track.value[i - 1][axis] + (n - track.value[i - 1][axis]) * t)
})
const points = computed(() => track.value.map(p => p.join(',')).join(' '))
const pins = computed(() => [{ at: track.value[0], label: '发' }, { at: track.value.at(-1), label: '收' }])
let frame
function stopReplay() {
  cancelAnimationFrame(frame)
  playback.value = null
}
function replay() {
  if (playback.value !== null) return stopReplay()
  // 历史会话中回放按钮可能可见，但地图已滚出消息区。
  panel.value?.scrollIntoView({block:'center',behavior:'instant'})
  const started = performance.now()
  function draw(now) {
    const t = Math.min(1, (now - started) / 4000)
    playback.value = stage.value * t
    if (t < 1) frame = requestAnimationFrame(draw)
    else stopReplay()
  }
  frame = requestAnimationFrame(draw)
}
// 视口与路线进度独立，拖动和缩放只改变地图的观察范围。
const panel = ref(null)
const viewport = ref(null)
const camera = ref({x: 0, y: 0, zoom: 1})
const dragging = ref(false)
const pointers = new Map()
const viewBox = computed(() => {
  const {x, y, zoom} = camera.value
  return [x, y, 410 / zoom, 356 / zoom].join(' ')
})
// 比例尺随每张底图的中心纬度、地图级别及当前视口计算。
const metersPerUnit = computed(() => 40075016.686 * Math.cos(route.value.latitude * Math.PI / 180) / (256 * 2 ** route.value.zoom))
const scaleMeters = computed(() => {
  const target = metersPerUnit.value * 90 / camera.value.zoom
  const power = 10 ** Math.floor(Math.log10(target))
  return [5, 2, 1].map(n => n * power).find(n => n <= target) || power / 2
})
const scaleWidth = computed(() => scaleMeters.value / metersPerUnit.value / (410 / camera.value.zoom) * 100)
function setCamera(x, y, zoom) {
  camera.value = {
    x: Math.min(410 - 410 / zoom, Math.max(0, x)),
    y: Math.min(356 - 356 / zoom, Math.max(0, y)),
    zoom,
  }
}
function zoomAt(factor, anchor = {x: 0.5, y: 0.5}) {
  const {x, y, zoom} = camera.value
  const next = Math.min(4, Math.max(1, zoom * factor))
  setCamera(x + anchor.x * (410 / zoom - 410 / next),
    y + anchor.y * (356 / zoom - 356 / next), next)
}
function resetMap() {
  camera.value = {x: 0, y: 0, zoom: 1}
}
function localPoint(event) {
  const rect = viewport.value.getBoundingClientRect()
  return {x: (event.clientX - rect.left) / rect.width, y: (event.clientY - rect.top) / rect.height}
}
function gesture() {
  const values = [...pointers.values()]
  if (values.length === 1) return {...values[0], distance: 0}
  return {
    x: (values[0].x + values[1].x) / 2,
    y: (values[0].y + values[1].y) / 2,
    distance: Math.hypot((values[0].x - values[1].x) * 410, (values[0].y - values[1].y) * 356),
  }
}
function pointerDown(event) {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  viewport.value.setPointerCapture(event.pointerId)
  pointers.set(event.pointerId, localPoint(event))
  dragging.value = true
}
function pointerMove(event) {
  if (!pointers.has(event.pointerId)) return
  const before = gesture()
  pointers.set(event.pointerId, localPoint(event))
  const after = gesture()
  const {x, y, zoom} = camera.value
  const next = before.distance > 0 ? Math.min(4, Math.max(1, zoom * after.distance / before.distance)) : zoom
  setCamera(x + before.x * 410 / zoom - after.x * 410 / next,
    y + before.y * 356 / zoom - after.y * 356 / next, next)
}
function pointerUp(event) {
  pointers.delete(event.pointerId)
  dragging.value = pointers.size > 0
}
function wheel(event) {
  if (!event.ctrlKey && !event.metaKey) return
  event.preventDefault()
  zoomAt(Math.exp(-event.deltaY * 0.005), localPoint(event))
}
function keydown(event) {
  const {x, y, zoom} = camera.value
  switch (event.key) {
    case '+': case '=': zoomAt(1.5); break
    case '-': zoomAt(1 / 1.5); break
    case 'Home': resetMap(); break
    case 'ArrowLeft': setCamera(x - 30 / zoom, y, zoom); break
    case 'ArrowRight': setCamera(x + 30 / zoom, y, zoom); break
    case 'ArrowUp': setCamera(x, y - 30 / zoom, zoom); break
    case 'ArrowDown': setCamera(x, y + 30 / zoom, zoom); break
    default: return
  }
  event.preventDefault()
}
watch(status, stopReplay)
watch(() => props.snapshot.order_id, () => { stopReplay(); resetMap() })
onBeforeUnmount(stopReplay)
</script>

<template>
  <article class="shipment" aria-label="模拟物流地图">
    <header><span><Van />模拟物流</span><strong>{{ labels[status] || '暂无轨迹' }}</strong></header>
    <div class="event" v-if="destination && !route">{{ hint }}</div>
    <template v-if="hasRoute">
      <div ref="panel" class="map-panel">
      <OnlineRoute v-if="configured && !failed" :key="routeKey+':'+stop" :route="route" :track="track" :position="position"
        :index="segment" :style="{visibility:online?'visible':'hidden'}" @ready="online=true" @failed="failed=true;online=false"/>
      <div v-if="!online && destination" class="event">{{ failed?'在线地图暂不可用':'地图加载中…' }}</div>
      <template v-else-if="!online">
      <div ref="viewport" class="map-viewport" :class="{dragging}" tabindex="0" role="group"
        aria-label="物流地图，可拖动，按加减号缩放，方向键移动，Home 查看全程"
        @pointerdown="pointerDown" @pointermove="pointerMove" @pointerup="pointerUp"
        @pointercancel="pointerUp" @lostpointercapture="pointerUp" @wheel="wheel" @keydown="keydown">
      <svg class="route" :viewBox="viewBox" role="img" :aria-label="`${route.city}模拟运输路线，进度 ${Math.round(fraction * 100)}%`">
        <image :href="route.basemap" width="410" height="356"/>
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
      </div>
      <div class="map-controls" aria-label="地图控制">
        <button aria-label="放大地图" :disabled="camera.zoom >= 4" @click="zoomAt(1.5)"><Plus /></button>
        <button aria-label="缩小地图" :disabled="camera.zoom <= 1" @click="zoomAt(1 / 1.5)"><Minus /></button>
        <button aria-label="查看全程" title="查看全程" @click="resetMap"><Aim /></button>
      </div>
      <div class="map-scale" :style="{width: scaleWidth + '%'}" aria-label="地图比例尺">
        {{ scaleMeters >= 1000 ? scaleMeters / 1000 + ' 公里' : scaleMeters + ' 米' }}
      </div>
      <a class="map-credit" href="https://www.amap.com/" target="_blank" rel="noopener noreferrer">高德地图</a>
      </template>
      </div>
      <div class="map-hint">
        <span>{{ route.city }} · {{ online?'在线地图':failed?'离线底图':configured?'地图加载中':'路线快照' }}</span>
        <a v-if="!destination" :href="directions(route,track)" aria-label="在高德地图查看路线" target="_blank" rel="noopener noreferrer">高德导航<TopRight/></a>
      </div>
      <div class="mileage"><span>模拟行程 <b>{{ Math.round(fraction * 100) }}%</b></span>
        <span>{{ (route.distanceMeters * stop / 100 * fraction / 1000).toFixed(1) }} / {{ (route.distanceMeters * stop / 100 / 1000).toFixed(1) }} 公里</span></div>
      <div class="meter" aria-hidden="true"><i :style="{width: fraction * 100 + '%'}"/></div>
      <button v-if="stage" class="replay" @click="replay">{{ playback === null ? '回放已走路线' : '结束回放' }}</button>
    </template>
    <div v-if="snapshot.last_event_summary || eventTime || !hasRoute" class="event">{{ snapshot.last_event_summary || (hasRoute ? '' : '本单暂时没有可展示的物流路线。') }}<small v-if="eventTime">最近更新 {{ eventTime }}</small></div>
    <details v-if="hasRoute"><summary>查看路线详情</summary><div class="itinerary">{{ route.originLabel }} → <template v-if="stop === 100">{{ route.roads.join(' → ') }} → </template>{{ destination || stopLabel(routeKey,stop) }}<small>高德驾车规划 · 约 {{ (route.distanceMeters * stop / 100 / 1000).toFixed(1) }} 公里</small></div></details>
    <section v-if="address && (route || destination)" class="destination">
      <div class="point"><Location/><div><small>收货点</small>{{ destination || stopLabel(routeKey,stop) }}</div></div>
      <p v-if="address.pending">等待本店审核<template v-if="!destination && address.requests[0]?.status === 'PENDING'"> · {{ stopLabel(routeKey,address.requests[0].requested_stop) }}</template></p>
      <template v-else-if="address.eligible">
        <button v-if="!editing" class="edit-stop" @click="editStop"><EditPen/>申请改址</button>
        <form v-else @submit.prevent="applyAddress">
          <div class="stop-choice">新收货点
            <PortalSelect v-model="selected" label="新收货点" :options="stopOptions" placeholder="请选择"/>
          </div>
          <button type="button" class="secondary" @click="editing=false">取消</button>
          <button class="primary-button" :disabled="!selected">提交申请</button>
        </form>
        <small v-if="editError">{{ editError }}</small>
      </template>
    </section>
  </article>
</template>

<style scoped>
.destination {padding:12px 14px;border-top:1px solid var(--line);display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px;align-items:center;font-size:.875rem}
.point,.edit-stop,.map-hint a {display:flex;align-items:center;gap:5px}
.point {gap:8px;line-height:1.45;font-weight:550}
.point small {font-weight:400}
.point svg {flex:none;width:17px;color:var(--night-green,#456e58)}
.edit-stop,.map-hint a {color:var(--accent);font-size:13px;font-weight:600}
.edit-stop {height:44px;white-space:nowrap;border-radius:12px;padding:0 4px}
.edit-stop:hover {background:var(--rose)}
.edit-stop svg,.map-hint svg {width:15px;height:15px}
.destination p,.destination form {grid-column:1/-1}
.destination p {color:var(--night-amber,#8d5a22)}
.destination form {display:flex;justify-content:flex-end;flex-wrap:wrap;gap:8px}
.stop-choice {width:100%;min-width:0;display:grid;gap:6px}
.shipment {width:min(410px,65vw);background:var(--paper,#fff);border:1px solid var(--line);border-radius:3px 14px 14px;overflow:hidden;margin-top:4px}
.shipment header,.caption,.event,.itinerary,.shipment summary {padding:10px 14px}
.shipment header,.shipment header span,.caption {display:flex;align-items:center;gap:6px}
.shipment header {justify-content:space-between;font-size:.875rem}
.shipment header strong {color:var(--night-green, #34654c)}
.shipment header svg,.caption svg {width:16px;height:16px}
.mileage {display:flex;justify-content:space-between;align-items:baseline;gap:6px;padding:12px 14px 6px;font-size:.8rem;font-variant-numeric:tabular-nums}
.mileage b {color:var(--night-accent, #97352e)}
.meter {height:4px;background:var(--night-raised, #e7e6e2);border-radius:3px;margin:0 14px;overflow:hidden}
.meter i {height:100%;display:block;background:#b33d32}
.replay {min-height:44px;margin-left:14px;color:var(--night-accent, #80352e);font-size:.8rem}
.map-panel {aspect-ratio:410/356;position:relative;background:#f1f2e9}
.map-viewport {aspect-ratio:410 / 356;overflow:hidden;touch-action:none;cursor:grab}
.map-viewport.dragging {cursor:grabbing}
.map-viewport:focus-visible {outline:3px solid var(--accent,#a44437);outline-offset:-3px}
.route {display:block;width:100%;height:100%;user-select:none;pointer-events:none}
.map-controls {position:absolute;right:8px;top:8px;display:flex;flex-direction:column;background:var(--night-panel, white);border:1px solid var(--line);border-radius:9px;overflow:hidden}
.map-controls button {width:44px;height:44px;display:grid;place-items:center}
.map-controls button + button {border-top:1px solid var(--line)}
.map-controls button:hover:not(:disabled) {background:var(--night-tint, #f4e4dc)}
.map-controls button:disabled {opacity:.4;cursor:default}
.map-controls button:focus-visible {outline:2px solid var(--accent,#a44437);outline-offset:-3px}
.map-controls svg {width:18px;height:18px}
.map-scale {position:absolute;left:10px;bottom:9px;border:solid #333;border-width:0 2px 2px;text-align:center;color:#222;font-size:10px;background:#ffffffe8;pointer-events:none}
.map-credit {position:absolute;bottom:6px;right:8px;background:white;color:#333;font-size:10px;padding:2px 4px}
.map-hint {display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;font-size:.75rem;color:var(--muted);padding:0 14px}
.map-hint a {min-height:38px}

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
