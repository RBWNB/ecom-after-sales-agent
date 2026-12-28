import { relative } from 'node:path'
import { phoneDemo } from '../scripts/h5.mjs'

// 只给本机开发登录页提供内存中的有效二维码，不对外暴露 work/ 或返回明文入口。
export function phonePreview(create=phoneDemo) {
  return {
    name:'youying-phone-preview',
    apply:'serve',
    configureServer({httpServer,config,watcher,middlewares}) {
      if (!httpServer) return
      let demo
      function start() {
        if (demo) return
        demo=create()
        demo.start()
      }
      function changed(event,file) {
        if (!demo || !['add','change','unlink'].includes(event)) return
        const path=relative(config.root,file).replaceAll('\\','/')
        if (/^(src\/|public\/|customer\/|prototype\/customer\/|index\.html$)/.test(path)) demo.changed()
      }
      watcher.on('all',changed)
      httpServer.once('listening',()=>{
        if (process.env.STOREFRONT_H5==='1') start()
      })
      httpServer.once('close',()=>{
        watcher.off('all',changed)
        demo?.stop()
      })
      middlewares.use('/__youying/phone',(req,res)=>{
        const {host,origin}=req.headers
        const remote=req.socket.remoteAddress
        const port=httpServer.address()?.port
        res.setHeader('Cache-Control','no-store')
        if (!['127.0.0.1','::1','::ffff:127.0.0.1'].includes(remote)
          || !['127.0.0.1:'+port,'localhost:'+port].includes(host)
          || req.headers['x-youying-preview']!=='1'
          || (origin && origin!=='http://'+host)
          || (req.headers['sec-fetch-site'] && req.headers['sec-fetch-site']!=='same-origin')) {
          res.writeHead(403).end()
          return
        }
        if (req.method==='POST' && origin==='http://'+host) {
          if (demo) demo.refresh(true)
          else start()
        } else if (req.method!=='GET') {
          res.writeHead(405).end()
          return
        }
        res.setHeader('Content-Type','application/json')
        res.end(JSON.stringify(demo?.status() || {phase:'idle'}))
      })
    },
  }
}
