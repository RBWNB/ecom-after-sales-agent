<script setup>
import { ref, nextTick, onBeforeUnmount } from 'vue'
import { Aim, Location, Search } from '@element-plus/icons-vue'
import { loadMap, mapPlugin, mapResult } from './amap.js'

const emit=defineEmits(['pick'])
const query=ref(''), results=ref([]), info=ref(''), canvas=ref(null), visible=ref(false)
let map, seq=0
onBeforeUnmount(()=>{seq++;map?.destroy()})
async function run(action) {
  const id=++seq
  results.value=[]
  info.value='正在查询位置…'
  try { await action(id) }
  catch (error) {
    if (id===seq) info.value=error.code===1?'定位权限未开启，可搜索地点或手动填写。':'暂时无法获取位置，请重试或手动填写。'
  }
}
function coordinates(p) { return [+p.lng.toFixed(6),+p.lat.toFixed(6)] }
async function show(point,id) {
  const A=await loadMap()
  if (seq!==id) return
  visible.value=true
  await nextTick()
  if (seq!==id) return
  if (!map) {
    map=new A.Map(canvas.value,{center:point,zoom:16,resizeEnable:true,viewMode:'2D'})
    map.on('dragend',()=>run(i=>reverse(coordinates(map.getCenter()),i)))
    map.on('click',e=>run(i=>reverse(coordinates(e.lnglat),i)))
  } else map.setCenter(point,true)
}
async function reverse(point,id) {
  await show(point,id)
  const Geo=await mapPlugin('Geocoder')
  if (seq!==id) return
  const result=await mapResult(done=>new Geo().getAddress(point,done))
  if (seq===id) choose(point,result.regeocode.formattedAddress)
}
function choose([lng,lat],street) {
  if (!street) throw new Error()
  emit('pick',{lng,lat,street})
  info.value='已填入地图位置，可拖动地图微调。'
}
function locate() {
  run(async id=>{
    const pos=await new Promise((ok,fail)=>navigator.geolocation.getCurrentPosition(ok,fail,{timeout:10000,enableHighAccuracy:true}))
    if (id!==seq) return
    const api=await loadMap()
    const data=await mapResult(done=>api.convertFrom([pos.coords.longitude,pos.coords.latitude],'gps',done))
    if (id===seq) await reverse(coordinates(data.locations[0]),id)
  })
}
function search() {
  if (!query.value.trim()) return
  run(async id=>{
    const Searcher=await mapPlugin('PlaceSearch')
    const result=await mapResult(done=>new Searcher({city:'全国',pageSize:5}).search(query.value.trim(),done))
    if (seq!==id) return
    results.value=result.poiList.pois.filter(p=>p.location)
    info.value=results.value.length?'请选择收货地点':'没有匹配地点，试试加上城市名称。'
  })
}
function select(p) {
  run(async id=>{
    const point=coordinates(p.location)
    await show(point,id)
    if (seq===id) choose(point,[...new Set([p.pname,p.cityname,p.adname,p.address,p.name])].join(''))
  })
}
</script>
<template>
  <div class="picker">
    <button type="button" class="locate" @click="locate"><Aim/>定位当前位置</button>
    <div class="search"><input v-model="query" maxlength="60" placeholder="搜索小区、学校或写字楼" aria-label="搜索地点" @keydown.enter.prevent="search"/>
      <button type="button" aria-label="搜索" @click="search"><Search/></button></div>
    <small role="status">{{ info || '定位、搜索与路线规划使用高德地图，门牌号请单独填写。' }}</small>
    <button v-for="p in results" :key="p.id" class="result" type="button" @click="select(p)">{{ p.name }}<small>{{ p.cityname }}{{ p.adname }}{{ p.address }}</small></button>
    <div v-show="visible" class="map"><div ref="canvas"></div><Location/></div>
  </div>
</template>
<style scoped>
.picker {display:grid;gap:7px;min-width:0}
.locate,.search button {display:flex;align-items:center;justify-content:center;color:var(--accent);font-weight:600;gap:7px;height:40px;border-radius:12px;background:var(--rose)}
.search {display:flex;gap:6px}
.search input {min-width:0;flex:1}
.search button {width:42px}
svg {width:18px}
small {display:block;color:var(--muted);line-height:1.5}
.result {text-align:left;padding:6px;border-bottom:1px solid var(--edge)}
.map {position:relative;height:182px;border-radius:14px;overflow:hidden}
.map>div {width:100%;height:100%}
.map>svg {position:absolute;top:50%;left:50%;transform:translate(-50%,-95%);color:var(--accent);width:32px;pointer-events:none;z-index:150;filter:drop-shadow(0 0 2px white)}
</style>
