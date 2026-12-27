// 只加载 Web 端公开标识，签名交给部署方的代理。禁止复用路线生成脚本的服务端凭据。
const key = import.meta.env?.VITE_AMAP_JS_KEY
const serviceHost = import.meta.env?.VITE_AMAP_SERVICE_HOST
export const configured = Boolean(key && serviceHost)
let loading
export function loadMap() {
  if (!configured) return Promise.reject(new Error('地图未配置'))
  if (!loading) loading = new Promise((resolve, reject) => {
    window._AMapSecurityConfig = {serviceHost}
    const script = document.createElement('script')
    const fail = () => {
      clearTimeout(timer)
      script.remove()
      loading = null
      reject(new Error('地图不可用'))
    }
    const timer = setTimeout(fail, 10000)
    script.onerror = fail
    script.onload = () => {
      if (!window.AMap?.Map) return fail()
      clearTimeout(timer)
      resolve(window.AMap)
    }
    script.src = 'https://webapi.amap.com/maps?v=2.0&key=' + encodeURIComponent(key)
    document.head.append(script)
  })
  return loading
}

// 与 refresh_demo_route.py 的投影互逆。旧快照只有中心纬度，以公开出发点近似锚定经度。
export function projector(route) {
  const world = 256 * 2 ** route.zoom
  const start = Number(new URL(route.mapUrl).searchParams.get('from').split(',')[0])
  const center = route.longitude ?? start - (route.track[0][0]-205)*360/world
  const mercator = Math.asinh(Math.tan(route.latitude * Math.PI/180))
  return ([x,y]) => [
    center + (x-205)*360/world,
    Math.atan(Math.sinh(mercator - (y-178)*2*Math.PI/world))*180/Math.PI,
  ]
}

export function directions(route, track) {
  const url = new URL(route.mapUrl)
  if (track.at(-1) !== route.track.at(-1)) {
    const end = projector(route)(track.at(-1))
    url.searchParams.set('to',end.join(',')+',演示收货点')
  }
  return url.href
}

// SDK 回调超时或鉴权失败时，地址簿保留手填入口。
export function mapResult(start) {
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(new Error('地图服务超时')),12000)
    start((status,data)=>{
      clearTimeout(timer)
      if (status==='complete') resolve(data)
      else reject(new Error('地图服务未返回结果'))
    })
  })
}
export async function mapPlugin(name) {
  const api=await loadMap()
  await mapResult(done=>api.plugin('AMap.'+name,()=>done('complete')))
  return api[name]
}
