// 仅用于可信局域网演示。构建产物和临时凭据隔离在 work，Java 继续由 IDEA 管理。
import { createServer } from 'node:https'
import { request } from 'node:http'
import { randomBytes } from 'node:crypto'
import { networkInterfaces } from 'node:os'
import { execFileSync } from 'node:child_process'
import { createReadStream, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { resolve, sep } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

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

export function gateway(tls,host,pass) {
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

if (import.meta.url===pathToFileURL(process.argv[1]).href) {
  process.umask(0o077)
  const ip = networkInterfaces()[process.argv[2] || 'en0']?.find(i=>i.family==='IPv4' &&
    /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(i.address))?.address
  if (!ip) throw Error('请指定连接可信局域网的网卡')
  const host=ip+':8443', pass=randomBytes(18).toString('base64url')
  mkdirSync(folder,{recursive:true})
  const run=(cmd,args,options={})=>execFileSync(cmd,args,{cwd:folder,stdio:'inherit',...options})
  run(process.execPath,[resolve(root,'web/node_modules/vite/bin/vite.js'),'build','--outDir',dist,'--emptyOutDir'],
    {cwd:resolve(root,'web'),env:{...process.env,VITE_AMAP_SERVICE_HOST:'https://'+host+'/_AMapService'}})
  run('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN='+ip,
    '-addext','subjectAltName=IP:'+ip,'-addext','basicConstraints=critical,CA:FALSE',
    '-keyout','key.pem','-out','cert.pem'],{stdio:['ignore','ignore','pipe']})
  const url='https://'+host+'/open/'+pass
  const server=gateway({key:readFileSync(resolve(folder,'key.pem')),cert:readFileSync(resolve(folder,'cert.pem'))},host,pass)
  server.listen(8443,ip,()=>{
    writeFileSync(resolve(folder,'url.txt'),url)
    writeFileSync(resolve(folder,'pid'),String(process.pid))
    run('swift',[resolve(root,'scripts/h5-qr.swift')])
    console.log('有应 H5 已启动，扫码图片位于 work/h5/youying.png，按 Ctrl+C 关闭。')
  })
}
