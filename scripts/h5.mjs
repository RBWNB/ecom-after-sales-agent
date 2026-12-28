// 仅用于可信局域网演示。构建产物和临时凭据隔离在 work，Java 继续由 IDEA 管理。
import { createServer } from 'node:https'
import { request } from 'node:http'
import { randomBytes } from 'node:crypto'
import { networkInterfaces } from 'node:os'
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { once } from 'node:events'
import { createReadStream, mkdirSync, readFileSync, statSync, writeFileSync, mkdtempSync, rmSync, copyFileSync } from 'node:fs'
import { resolve, sep } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const run = promisify(execFile)
const root = fileURLToPath(new URL('../',import.meta.url))
const folder = resolve(root,'work/h5')
const dist = resolve(folder,'dist')
const java = '127.0.0.1:8080'
const types = {html:'text/html; charset=utf-8',js:'text/javascript',css:'text/css',svg:'image/svg+xml',
  png:'image/png',jpg:'image/jpeg',jpeg:'image/jpeg',webp:'image/webp',gif:'image/gif',woff2:'font/woff2',ico:'image/x-icon'}
const pages = new Map([['/','index.html'],['/customer/','customer/index.html']])
const api = /^\/api\/(?:auth\/(?:mode|login|logout|me(?:\/avatar)?|captcha\/(?:generate|check))$|customer\/|agent\/(?:sessions(?:\/|$)|chat$|resume$)|refund-forms(?:\/|$)|handoffs(?:$|\/current$|\/[^/]+\/events$))/
const mapPath = /^\/_AMapService\/(?:v3\/(?:log\/init|assistant\/coordinate\/convert|geocode\/regeo|place\/text|direction\/driving)|v4\/map\/styles)$/
const cookie = (req,name) => (req.headers.cookie || '').split(/;\s*/).find(c=>c.startsWith(name+'='))?.slice(name.length+1)
const forwarded = ['accept','content-type','content-length','x-after-sales-request','x-after-sales-order','range']
function headers(req) {
  const result = Object.fromEntries(forwarded.filter(k=>k in req.headers).map(k=>[k,req.headers[k]]))
  const session = cookie(req,'after_sales_session')
  if (session) result.cookie = 'after_sales_session='+session
  return result
}

function proxy(req,res,map) {
  const target = request({hostname:'127.0.0.1',port:map?5173:8080,path:req.url,method:req.method,
    headers:map?{accept:'*/*'}:headers(req)}, upstream=>{
    res.statusCode = upstream.statusCode
    for (const key of ['content-type','content-length','content-disposition','content-range','x-request-id']) {
      if (upstream.headers[key]) res.setHeader(key,upstream.headers[key])
    }
    const cookies = upstream.headers['set-cookie']
    if (!map && cookies) res.setHeader('Set-Cookie',cookies.map(c=>c+'; Secure'))
    res.flushHeaders()
    upstream.on('error',()=>res.destroy()).pipe(res)
  })
  res.on('close',()=>target.destroy())
  target.on('error',()=>{
    if (!res.headersSent) res.writeHead(502)
    res.end()
  })
  req.pipe(target)
}

export function gateway(tls,host,pass,buildDir=()=>dist) {
  const origin = 'https://'+host
  const allowed = req => req.headers.host===host && cookie(req,'__Host-yyDemo')===pass &&
    (!req.headers.origin || req.headers.origin===origin)
  const server = createServer(tls,(req,res)=>{
    res.setHeader('Cache-Control','no-store')
    res.setHeader('Referrer-Policy','no-referrer')
    res.setHeader('X-Content-Type-Options','nosniff')
    const deny = status=>res.writeHead(status).end()
    if (req.headers.host!==host) return deny(403)
    if (req.method==='GET' && req.url==='/open/'+pass) {
      res.writeHead(303,{'Set-Cookie':'__Host-yyDemo='+pass+'; HttpOnly; Secure; SameSite=Lax; Path=/',Location:'/'})
      return res.end()
    }
    if (!allowed(req)) return deny(403)
    const path = req.url.split('?')[0]
    if (!/^\/[a-zA-Z0-9_./-]*$/.test(path) || path.includes('..') || path.includes('//')) return deny(404)
    if (api.test(path)) {
      if (!['GET','HEAD','POST','PUT','DELETE','PATCH'].includes(req.method)) return deny(405)
      return proxy(req,res,false)
    }
    if (!['GET','HEAD'].includes(req.method)) return deny(405)
    if (mapPath.test(path)) return proxy(req,res,true)
    const name = pages.get(path) || path.slice(1)
    if (!pages.has(path) && !/^(assets\/|vendor\/tianai\/|project-logo[\w-]*\.png$|theme\.js$)/.test(name)) return deny(404)
    const dist = buildDir()
    const file = resolve(dist,name)
    const type = types[name.split('.').pop()]
    if (!file.startsWith(dist+sep) || !type || !statSync(file,{throwIfNoEntry:false})?.isFile()) return deny(404)
    res.setHeader('Content-Type',type)
    createReadStream(file).on('error',()=>res.destroy()).pipe(res)
  })
  // 浏览器先通过外部同源检查，再把 Host 和 Origin 一起映射至 Java 回环地址。
  server.on('upgrade',(req,socket,head)=>{
    if (!allowed(req) || req.headers.origin!==origin || req.url.split('?')[0]!=='/api/handoffs/ws'
      || req.headers.upgrade?.toLowerCase()!=='websocket') return socket.destroy()
    const h = {connection:'Upgrade',upgrade:'websocket',origin:'http://'+java,
      'sec-websocket-version':'13','sec-websocket-key':req.headers['sec-websocket-key'] || ''}
    if (headers(req).cookie) h.cookie=headers(req).cookie
    const upstream = request('http://'+java+req.url,{headers:h})
    socket.on('error',()=>socket.destroy()).on('close',()=>upstream.destroy())
    upstream.on('error',()=>socket.destroy()).on('response',r=>{r.resume();socket.destroy()})
    upstream.on('upgrade',(response,peer,rest)=>{
      peer.on('error',()=>socket.destroy()).on('close',()=>socket.destroy())
      socket.on('close',()=>peer.destroy())
      socket.write('HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Accept: '+response.headers['sec-websocket-accept']+'\r\n\r\n')
      if (head.length) peer.write(head)
      if (rest.length) socket.write(rest)
      socket.pipe(peer).pipe(socket)
    })
    upstream.end()
  })
  return server
}

// 默认只选物理网络，避免将 VPN、Docker 或回环接口作为二维码地址。
export function lanAddress(networks,preferred) {
  const names = preferred ? [preferred] : Object.keys(networks).filter(n=>/^en\d+$/.test(n)).sort()
  for (const name of names) {
    const ip=networks[name]?.find(i=>!i.internal && i.family==='IPv4' &&
      /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(i.address))
    if (ip) return ip.address
  }
}

export async function buildPhone(host,dir,signal) {
  await run(process.execPath,[resolve(root,'web/node_modules/vite/bin/vite.js'),'build','--outDir',dir,'--logLevel','error'],{
    cwd:resolve(root,'web'), signal, timeout:90000,
    env:{...process.env,NODE_ENV:'production',STOREFRONT_H5:'0',VITE_AMAP_SERVICE_HOST:'https://'+host+'/_AMapService'},
  })
}

async function credentials(ip,dir,signal) {
  const pass=randomBytes(18).toString('base64url')
  const options={cwd:dir,signal,timeout:60000}
  writeFileSync(resolve(dir,'url.txt'),'https://'+ip+':8443/open/'+pass,{mode:0o600})
  await run('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN='+ip,
    '-addext','subjectAltName=IP:'+ip,'-addext','basicConstraints=critical,CA:FALSE',
    '-keyout','key.pem','-out','cert.pem'],options)
  await run('swift',[resolve(root,'scripts/h5-qr.swift')],options)
  return {pass,qr:readFileSync(resolve(dir,'youying.png')).toString('base64'),
    tls:{key:readFileSync(resolve(dir,'key.pem')),cert:readFileSync(resolve(dir,'cert.pem'))}}
}

// Vite 和单独运行的脚本共用生命周期。源码变化只切换构建目录，保留当前证书、入口和连接。
export function phoneDemo({address=()=>lanAddress(networkInterfaces()),directory=folder,
  build=buildPhone,issue=credentials,serve=gateway,port=8443,standalone=false}={}) {
  let current, previous, pending, timer, debounce, failedIp, dirty=false, stopped=false
  let status={phase:'starting'}
  function discard(dir) {
    if (dir) {
      try { rmSync(dir,{recursive:true,force:true}) }
      catch { console.warn('[H5] 临时目录未能清理') }
    }
  }
  function retire() {
    if (!current) return
    current.server.close()
    for (const socket of current.sockets) socket.destroy()
    discard(current.dir)
    discard(previous)
    previous=current=null
  }
  function refresh(force=false) {
    if (stopped) return
    const ip=address()
    if (current && (ip!==current.ip || Date.now()>=current.renewAt)) retire()
    if (pending) {
      if (ip!==pending.ip) pending.controller.abort()
      dirty ||= force
      return pending.done
    }
    if (!ip) {
      failedIp=undefined
      status={phase:'offline'}
      return
    }
    if (!force && (current || ip===failedIp)) return
    failedIp=undefined
    status=current?{...status,phase:'updating'}:{phase:'starting'}
    const job={ip,controller:new AbortController()}
    pending=job
    job.done=update(job).catch(error=>{
      if (!stopped && !job.controller.signal.aborted) {
        failedIp=ip
        status=current?{...status,phase:'stale'}:{phase:error.code==='EADDRINUSE'?'occupied':'failed'}
        console.warn('[H5]',status.phase,error.code || '请检查构建、OpenSSL 和 Swift')
      }
    }).finally(()=>{
      pending=null
      if (!stopped && (dirty || job.controller.signal.aborted || ip!==address())) {
        dirty=false
        refresh(true)
      }
    })
    return job.done
  }
  async function update({ip,controller}) {
    const {signal}=controller
    mkdirSync(directory,{recursive:true,mode:0o700})
    const dir=mkdtempSync(resolve(directory,'build-'))
    const host=ip+':'+port
    let server
    try {
      await build(host,dir,signal)
      if (signal.aborted || address()!==ip) return
      if (current) {
        discard(previous)
        previous=current.dir
        current.dir=dir
        status={...status,phase:'ready'}
        return
      }
      const {pass,qr,tls}=await issue(ip,dir,signal)
      if (signal.aborted || address()!==ip) return
      const sockets=new Set()
      server=serve(tls,host,pass,()=>current.dir)
      server.on('connection',socket=>{
        sockets.add(socket)
        socket.on('close',()=>sockets.delete(socket))
      })
      server.listen(port,ip)
      await once(server,'listening')
      if (signal.aborted || address()!==ip) return
      for (const file of ['url.txt','cert.pem','youying.png']) copyFileSync(resolve(dir,file),resolve(directory,file))
      if (standalone) writeFileSync(resolve(directory,'pid'),String(process.pid))
      else rmSync(resolve(directory,'pid'),{force:true})
      current={server,ip,dir,sockets,renewAt:Date.now()+23*3600000}
      status={phase:'ready',host,qr}
      console.log('[H5] 手机体验已就绪',host)
    } finally {
      if (dir!==current?.dir) {
        server?.close()
        discard(dir)
      }
    }
  }
  return {
    status:()=>status,refresh,
    start() {
      if (!timer) timer=setInterval(()=>refresh(),5000)
      return refresh()
    },
    changed() {
      clearTimeout(debounce)
      debounce=setTimeout(()=>refresh(true),350)
    },
    stop() {
      stopped=true
      clearInterval(timer)
      clearTimeout(debounce)
      pending?.controller.abort()
      retire()
      status={phase:'stopped'}
    },
  }
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  const demo=phoneDemo({address:()=>lanAddress(networkInterfaces(),process.argv[2]),standalone:true})
  process.once('SIGTERM',demo.stop)
  process.once('SIGINT',demo.stop)
  demo.start()
}
