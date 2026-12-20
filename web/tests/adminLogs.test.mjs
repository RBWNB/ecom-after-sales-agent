import test from 'node:test'
import assert from 'node:assert/strict'
import { fromPage, localDate, toCsv } from '../src/logPresentation.js'
import { sampleRequest } from '../prototype/logs/samples.js'

test('local calendar periods include the first day and cross month boundaries',()=>{
  assert.equal(localDate(6,new Date(2026,0,4,2)),'2025-12-29')
})
test('unavailable tool counts remain unknown and distinct from model calls',()=>{
  const [a,b]=fromPage({items:[{id:'a',call_count:3},{id:'b',call_count:0}],traces:{a:{tool_count:0}}})
  assert.equal(a.tool_count,0)
  assert.equal(a.call_count,3)
  assert.equal(b.tool_count,undefined)
})
test('CSV preserves quotes and guards spreadsheet formulas',()=>{
  assert.equal(toCsv([['a"b',' =1+2','+3','1,2']]), `\ufeff"a""b","' =1+2","'+3","1,2"`)
})
test('isolated samples paginate failed logins and distinguish model and tool calls',async()=>{
  const base='/api/admin/logs/'
  const page=await sampleRequest(base+'logins?result=FAILED&limit=1')
  assert.ok(page.has_more)
  assert.equal(page.items[0].result,'FAILED')
  const [run]=(await sampleRequest(base+'agent-runs')).items
  assert.equal((await sampleRequest(base+'agent-runs/'+run.id+'/calls')).items.length,run.call_count)
  assert.equal((await sampleRequest(base+'agent-runs/'+run.id+'/events')).items.filter(e=>e.type==='tool_result').length,run.tool_count)
})
