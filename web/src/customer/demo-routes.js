import hangzhou from './demo-routes/hangzhou.json'
import hangzhouMap from './demo-routes/hangzhou.png'
import shanghai from './demo-routes/shanghai.json'
import shanghaiMap from './demo-routes/shanghai.png'
import nanjing from './demo-routes/nanjing.json'
import nanjingMap from './demo-routes/nanjing.png'
import suzhou from './demo-routes/suzhou.json'
import suzhouMap from './demo-routes/suzhou.png'

// 固定演示订单映射公开地点。实际物流状态仍取 Java 快照。
export const demoRoutes = {
  QH12050318: {...hangzhou, basemap: hangzhouMap},
  QH12020826: {...shanghai, basemap: shanghaiMap},
  MC12010462: {...nanjing, basemap: nanjingMap},
  MC12010999: {...suzhou, basemap: suzhouMap},
}

export function stopLabel(order, stop) {
  const route = demoRoutes[order]
  if (!route) return '收货点'
  if (stop === 100) return route.destinationLabel
  return route.city + (stop === 82 ? ' · 沿线服务站' : ' · 社区自提点')
}

// 预设收货点都在模拟车辆前方，截取原折线并精确插入终点，已行路段保留。
export function trackToStop(track, stop) {
  if (stop === 100 || track.length < 2) return track
  const lengths = track.slice(1).map(([x,y],i) => Math.hypot(x-track[i][0],y-track[i][1]))
  let remaining = lengths.reduce((sum,n) => sum+n,0) * stop / 100
  for (const [i,length] of lengths.entries()) {
    if (length > 0 && remaining <= length) {
      const end = track[i].map((n,axis) => n+(track[i+1][axis]-n)*remaining/length)
      return [...track.slice(0,i+1),end]
    }
    remaining -= length
  }
  return track
}
