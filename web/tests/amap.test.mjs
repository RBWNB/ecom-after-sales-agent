import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {directions,projector} from '../src/customer/amap.js'

for (const city of ['hangzhou','shanghai','nanjing','suzhou']) {
  test(city+' 导航只使用公开演示点，改址后更新终点',()=>{
    const route=JSON.parse(readFileSync(new URL('../src/customer/demo-routes/'+city+'.json',import.meta.url)))
    const point=projector(route)
    assert.equal(directions(route,route.track),route.mapUrl)
    const end=route.track[Math.floor(route.track.length/2)]
    const revised=new URL(directions(route,[route.track[0],end]))
    assert.equal(revised.host,'uri.amap.com')
    assert.deepEqual(revised.searchParams.get('to').split(',').slice(0,2).map(Number),point(end))
    assert.notEqual(revised.searchParams.get('to'),new URL(route.mapUrl).searchParams.get('to'))
    const center=projector({...route,longitude:120})([205,178])
    assert.equal(center[0],120)
    assert.ok(Math.abs(center[1]-route.latitude)<1e-8)
  })
}
