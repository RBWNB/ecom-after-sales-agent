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
