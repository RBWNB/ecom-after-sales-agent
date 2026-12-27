import assert from 'node:assert/strict'
import test from 'node:test'
import { mapHandler } from '../amapProxy.js'

// 合成配置和上游响应，测试不对外请求。
async function request(url,options={},reply=()=>new Response('ok')) {
  const req={method:'GET',headers:{host:'127.0.0.1:5173',cookie:'private'},socket:{remoteAddress:'127.0.0.1'},url,...options}
  const res={statusCode:200,setHeader(){},end(data){ this.data=data?.toString() }}
  await mapHandler('test-public','test-private',reply)(req,res)
  return res
}
test('sign only AMap requests and strip portal headers',async()=>{
  const rest=['/v3/log/init','/v3/assistant/coordinate/convert','/v3/geocode/regeo','/v3/place/text','/v3/direction/driving']
  for (const [path,host] of [...rest.map(path=>[path,'restapi.amap.com']),['/v4/map/styles','webapi.amap.com']]) {
    let sent
    const result=await request(path+'?key=test-public&jscode=other&v=2',{},(url,options)=>{
      sent={url,options}
      return new Response('ok')
    })
    assert.equal(result.data,'ok')
    assert.equal(sent.url.hostname,host)
    assert.equal(sent.url.searchParams.get('v'),'2')
    assert.deepEqual(sent.url.searchParams.getAll('jscode'),['test-private'])
    assert.equal(sent.options.headers,undefined)
    assert.equal(sent.options.redirect,'error')
  }
})
test('block unrelated services, foreign callers and error bodies',async()=>{
  for (const [url,options,expected] of [
    ['/v3/geocode/geo',{},404],
    ['/v3/log/init?key=other',{},403],
    ['/v3/log/init',{headers:{host:'localhost:5173',origin:'https://example.org'}},403],
    ['/v3/log/init',{socket:{remoteAddress:'192.0.2.1'}},403],
    ['/v3/log/init',{method:'POST'},405],
  ]) assert.equal((await request(url,options)).statusCode,expected)
  for (const reply of [()=>new Response('test-private'),()=>new Response('details',{status:400}),()=>{throw Error('private')}]) {
    const result=await request('/v3/log/init',{},reply)
    assert.equal(result.statusCode,502)
    assert.equal(result.data,undefined)
  }
})
