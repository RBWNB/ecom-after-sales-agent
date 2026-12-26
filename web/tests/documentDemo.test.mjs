import test from 'node:test'
import assert from 'node:assert/strict'
import { createDocumentDemo } from '../prototype/staff/documents.js'

test('document walkthrough publishes a reviewed revision and keeps retrieval opt-in', async t=>{
  t.mock.timers.enable({apis:['setTimeout']})
  const api=createDocumentDemo()
  const first=api.list(0).items[0]
  const draft=await api.upload({title:'新说明',assist:true},new File(['正文'], 'new.md'),first.document_id)
  assert.equal(draft.state,'AWAITING_CONFIRMATION')
  assert.equal(draft.snapshot.blocks[0].text,'正文')
  const id=draft.version_id
  const pending=api.confirm(draft,null,{title:'核对版',category:'说明书',aliases:[]})
  assert.equal(pending.state,'INDEX_PENDING')
  assert.equal(api.detail(first.version_id).index_published,true)
  t.mock.timers.tick(1200)
  assert.equal(api.detail(first.version_id).state,'RETIRED')
  assert.equal(api.detail(id).state,'READY')
  assert.equal(api.detail(id).answering,false)
  assert.equal(api.change(id,'开启检索与回答').answering,true)
  assert.equal(api.change(id,'停用').stopped,true)
  assert.equal(api.change(id,'启用').stopped,false)
  assert.equal(api.detail(id).answering,true)
  api.change(id,'重新索引')
  api.remove(first.document_id)
  t.mock.timers.tick(1200)
  assert.equal(api.detail(id).index_published,false)
  assert.equal(api.detail(first.version_id).deleted,true)
  assert.equal(createDocumentDemo().list(0).items[0].state,'READY')
})
