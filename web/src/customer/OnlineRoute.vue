<script setup>
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { Aim, Plus, Minus } from '@element-plus/icons-vue'
import { loadMap, projector } from './amap.js'

const props = defineProps({route:Object,track:Array,position:Array,index:Number})
const emit = defineEmits(['ready','failed'])
const container = ref(null)
const project = props.route.geographic ? point=>point : projector(props.route)
const path = props.track.map(project)
let map, covered, marker, timer, disposed = false
function fit() { map?.setFitView(null,true,[38,28,38,28]) }
function update() {
  if (!marker) return
  const point = project(props.position)
  marker.setCenter(point)
  covered.setPath([...path.slice(0,props.index),point])
}
function dispose() {
  disposed = true
  clearTimeout(timer)
  map?.destroy()
  map = marker = null
}
function fail() {
  if (disposed) return
  dispose()
  emit('failed')
}
onBeforeUnmount(dispose)
watch(()=>props.position,update)
onMounted(async()=>{
  try {
    const AMap = await loadMap()
    if (disposed) return
    map = new AMap.Map(container.value,{center:path[0],zoom:props.route.zoom,viewMode:'2D',resizeEnable:true})
    timer = setTimeout(fail,9000)
    map.on('complete',()=>{
      if (disposed) return
      clearTimeout(timer)
      emit('ready')
    })
    map.on('error',fail)
    const line = {strokeOpacity:1,strokeWeight:6,isOutline:true,outlineColor:'#fff',lineCap:'round',lineJoin:'round'}
    const base = new AMap.Polyline({...line,path,strokeColor:'#9daea8'})
    covered = new AMap.Polyline({...line,path,strokeColor:'#b33d32',zIndex:55})
    marker = new AMap.CircleMarker({center:path[0],radius:7,strokeColor:'#fff',strokeWeight:3,fillColor:'#b33d32',fillOpacity:1,zIndex:80})
    const pins = ['发','收'].map((label,i)=>new AMap.Marker({
      position:i?path.at(-1):path[0],anchor:'bottom-center',content:'<span class="route-pin">'+label+'</span>'
    }))
    update()
    map.add([base,covered,marker,...pins])
    fit()
  } catch { fail() }
})
</script>
<template>
  <div class="online">
    <div ref="container" class="canvas" role="group" aria-label="高德在线地图，模拟运输路线"/>
    <div class="controls">
      <button aria-label="放大地图" @click="map?.zoomIn()"><Plus/></button>
      <button aria-label="缩小地图" @click="map?.zoomOut()"><Minus/></button>
      <button aria-label="查看全程" @click="fit"><Aim/></button>
    </div>
  </div>
</template>
<style scoped>
.online,.canvas {position:absolute;inset:0}
.controls {position:absolute;top:10px;right:10px;z-index:110;background:var(--paper);border-radius:12px;box-shadow:0 3px 12px #321c1726}
.controls button {color:var(--ink);width:40px;height:40px;display:grid;place-items:center}
.controls button+button {border-top:1px solid var(--line)}
.controls button:focus-visible {outline:2px solid var(--accent);outline-offset:-3px;border-radius:10px}
.online svg {width:19px}
.canvas :deep(.route-pin) {display:grid;place-items:center;width:26px;height:26px;border-radius:50%;color:white;background:#80352e;border:2px solid white;font-size:13px}
</style>
