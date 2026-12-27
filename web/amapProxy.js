import { loadEnv } from 'vite'

// 仅用于回环开发服务器，绝不转发商城 Cookie、认证头或上游错误正文。
export function amapProxy() {
  return {
    name:'customer-amap-proxy',
    apply:'serve',
    configureServer({config,middlewares}) {
      if (config.envDir === false || process.env.S5_VITE_DISABLE_DOTENV === '1') return
      const { AMAP_SECURITY_JS_CODE:secret } = loadEnv(config.mode,config.root,'AMAP_SECURITY_JS_CODE')
      if (!secret || !config.env.VITE_AMAP_JS_KEY) return
      middlewares.use('/_AMapService',mapHandler(config.env.VITE_AMAP_JS_KEY,secret))
    },
  }
}

export function mapHandler(key,secret,send=fetch) {
  return async (req,res) => {
    const reject = code => { res.statusCode=code; res.end() }
    const {host,origin}=req.headers
    if (!/^(127\.0\.0\.1|localhost):\d+$/.test(host)
        || (origin && origin!=='http://'+host)
        || (req.headers['sec-fetch-site'] && req.headers['sec-fetch-site']!=='same-origin')
        || !['127.0.0.1','::1','::ffff:127.0.0.1'].includes(req.socket.remoteAddress)) return reject(403)
    if (req.method!=='GET') return reject(405)
    try {
      const path=req.url.split('?')[0]
      if (!['/v3/log/init','/v4/map/styles','/v3/assistant/coordinate/convert',
        '/v3/geocode/regeo','/v3/place/text','/v3/direction/driving'].includes(path)) return reject(404)
      const target=new URL(path==='/v4/map/styles'?'https://webapi.amap.com':'https://restapi.amap.com')
      target.pathname=path
      target.search=new URL(req.url,'http://localhost').search
      if (target.searchParams.has('key') && target.searchParams.get('key')!==key) return reject(403)
      target.searchParams.set('key',key)
      target.searchParams.set('jscode',secret)
      const response=await send(target,{redirect:'error',signal:AbortSignal.timeout(10000)})
      if (!response.ok) return reject(502)
      const data=Buffer.from(await response.arrayBuffer())
      if (data.includes(secret)) return reject(502)
      res.setHeader('Content-Type',response.headers.get('content-type') || 'application/octet-stream')
      res.setHeader('Cache-Control','no-store')
      res.end(data)
    } catch { reject(502) }
  }
}
