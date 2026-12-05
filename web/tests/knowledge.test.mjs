import test from 'node:test'
import assert from 'node:assert/strict'
import { createKnowledgeTransport, knowledgeMetadata, knowledgeStates, validateKnowledgeFile } from '../src/knowledgeTransport.js'

test('document metadata exposes only input fields and never accepts a client scope', () => {
  const metadata = knowledgeMetadata({ title: ' A17 ', category: '商品', products: 'A17，A18', materials: ' F03 ', aliases: '', synthetic: false, scope_id: 'other' }, 'stable-id')
  assert.deepEqual(metadata.product_refs, ['A17', 'A18'])
  assert.equal(metadata.synthetic, false)
  assert.equal(metadata.request_id, 'stable-id')
  assert.equal('scope_id' in metadata, false)
})
test('format and size validation rejects empty, binary and oversized documents', () => {
  assert.equal(validateKnowledgeFile({ name: '说明.PDF', size: 20 }), '')
  for (const file of [null, { name: 'a.doc', size: 1 }, { name: 'a.md', size: 0 }, { name: 'a.txt', size: 10485761 }]) assert.notEqual(validateKnowledgeFile(file), '')
})
test('upload uses only Java multipart and confirmation binds the authority snapshot hash', async () => {
  const calls = []
  const api = createKnowledgeTransport(async (path, options) => { calls.push({ path, options }); return new Response('{}', { status: 200 }) })
  await api.upload({ request_id: 'same-id' }, new File(['A17'], 'a.txt'), null)
  await api.confirm({ version_id: 'v1', snapshot_hash: 'authority-hash', file_key: 'private' })
  assert.equal(calls[0].path, '/api/admin/knowledge/documents')
  assert.equal(calls[0].options.body.get('file').name, 'a.txt')
  assert.equal(calls[0].options.headers, undefined)
  assert.deepEqual(JSON.parse(calls[1].options.body), { confirmed: true, snapshot_hash: 'authority-hash' })
})
test('failed operation responses never echo untrusted server data', async () => {
  const api = createKnowledgeTransport(async () => new Response('secret path and raw source', { status: 500 }))
  await assert.rejects(() => api.detail('v1'), error => !error.message.includes('secret') && error.message.includes('尚未确认'))
})

test('K2 published status explicitly says document answering is not connected', () => {
  assert.match(knowledgeStates.READY, /索引已发布/)
  assert.match(knowledgeStates.READY, /问答尚未接入/)
})
