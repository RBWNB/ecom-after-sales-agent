import test from 'node:test'
import assert from 'node:assert/strict'
import { EventEmitter } from 'node:events'
import { mkdtempSync, writeFileSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { phoneDemo, lanAddress } from '../../scripts/h5.mjs'
import { phonePreview } from '../h5Dev.js'

test('Wi-Fi selection skips public and tunnel addresses',()=>{
  const nic=address=>[{address,family:'IPv4'}]
  const devices={utun0:nic('10.0.0.1'),en0:nic('203.0.113.1'),en1:nic('172.20.0.4')}
  assert.equal(lanAddress(devices),'172.20.0.4')
  assert.equal(lanAddress(devices,'en0'),undefined)
  assert.equal(lanAddress({en0:nic('192.168.1.10')}),'192.168.1.10')
})

// 只模拟构建、证书和监听，不绑定测试机端口或生成可用凭据。
function fixture(t) {
  const directory=mkdtempSync(join(tmpdir(),'phone-test-'))
  const state={ip:'192.168.0.7',builds:0,servers:[],issued:0}
  const demo=phoneDemo({
    directory,address:()=>state.ip,
    async build(host,dir,signal) {
      state.builds++
      if (state.fail) throw Error('test build')
      if (state.wait) await state.wait(signal)
      writeFileSync(join(dir,'index.html'),host)
    },
    async issue(ip,dir) {
      for (const file of ['url.txt','cert.pem','youying.png']) writeFileSync(join(dir,file),'fixture')
      return {qr:'sample-'+ ++state.issued}
    },
    serve(tls,host,pass,dir) {
      const server=new EventEmitter()
      server.close=()=>{server.closed=true}
      server.listen=port=>{
        assert.equal(port,8443)
        queueMicrotask(()=>state.busy ? server.emit('error',{code:'EADDRINUSE'}) : server.emit('listening'))
      }
      server.dir=dir
      state.servers.push(server)
      return server
    },
  })
  t.after(()=>{demo.stop();rmSync(directory,{recursive:true,force:true})})
  return {demo,state}
}

test('refresh keeps QR and last good build, IP change rotates, offline and stop close sockets',async t=>{
  const {demo,state}=fixture(t)
  await demo.start()
  const first=state.servers[0],old=first.dir()
  await demo.refresh(true)
  assert.notEqual(first.dir(),old)
  assert.equal(state.issued,1)
  const next=first.dir()
  state.fail=true
  await demo.refresh(true)
  assert.equal(demo.status().phase,'stale')
  assert.equal(first.dir(),next)
  state.fail=false
  state.ip='10.1.0.2'
  await demo.refresh()
  assert.ok(first.closed)
  assert.equal(demo.status().qr,'sample-2')
  assert.equal(demo.status().host,'10.1.0.2:8443')
  state.ip=null
  await demo.refresh()
  assert.deepEqual(demo.status(),{phase:'offline'})
  assert.ok(state.servers[1].closed)
  state.ip='10.1.0.3'
  await demo.refresh()
  demo.stop()
  assert.ok(state.servers.at(-1).closed)
  assert.deepEqual(demo.status(),{phase:'stopped'})
})

test('occupied port stays isolated until retry and stopping cancels a pending rebuild',async t=>{
  const {demo,state}=fixture(t)
  state.busy=true
  await demo.start()
  assert.deepEqual(demo.status(),{phase:'occupied'})
  await demo.refresh()
  assert.equal(state.builds,1)
  state.busy=false
  await demo.refresh(true)
  assert.equal(demo.status().phase,'ready')
  state.wait=signal=>new Promise(resolve=>signal.addEventListener('abort',resolve))
  const pending=demo.refresh(true)
  demo.stop()
  await pending
  assert.equal(demo.status().phase,'stopped')
  assert.ok(state.servers.at(-1).closed)
})

test('VS Code web task owns H5, limits QR reads to loopback and follows relevant source events',t=>{
  const tasks=JSON.parse(readFileSync(new URL('../../.vscode/tasks.json',import.meta.url))).tasks
  const group=tasks.find(x=>x.label.endsWith('Web + Agent'))
  const task=tasks.find(x=>x.label.includes('Web (5173)'))
  assert.ok(group.dependsOn.includes(task.label))
  assert.equal(task.options.env.STOREFRONT_H5,'1')
  const saved=process.env.STOREFRONT_H5
  t.after(()=>{if(saved===undefined) delete process.env.STOREFRONT_H5; else process.env.STOREFRONT_H5=saved})
  process.env.STOREFRONT_H5='1'
  let middleware
  const events=[],watcher=new EventEmitter(),httpServer=new EventEmitter()
  httpServer.address=()=>({port:5173})
  phonePreview(()=>({
    start:()=>events.push('start'),changed:()=>events.push('change'),stop:()=>events.push('stop'),
    status:()=>({phase:'ready'}),
  })).configureServer({config:{root:'/web'},httpServer,watcher,middlewares:{
    use(path,fn) {middleware=fn},
  }})
  httpServer.emit('listening')
  function access(remoteAddress,origin) {
    const headers={host:'127.0.0.1:5173',origin,'x-youying-preview':'1'}
    const res={setHeader(){},writeHead(code){this.code=code;return this},end(data){this.data=data}}
    middleware({headers,method:'GET',socket:{remoteAddress}},res)
    return res
  }
  assert.equal(access('192.168.1.1').code,403)
  assert.equal(access('127.0.0.1','https://other.test').code,403)
  assert.equal(JSON.parse(access('127.0.0.1').data).phase,'ready')
  watcher.emit('all','change','/web/src/Portal.vue')
  watcher.emit('all','change','/web/dist/index.html')
  httpServer.emit('close')
  watcher.emit('all','change','/web/customer/main.js')
  assert.deepEqual(events,['start','change','stop'])
})
