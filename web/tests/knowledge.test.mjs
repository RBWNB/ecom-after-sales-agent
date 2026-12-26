import test from 'node:test'
import assert from 'node:assert/strict'
import { publicEvent } from '../src/conversationTransport.js'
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

test('published status does not imply that retrieval and answering are enabled', () => {
  assert.match(knowledgeStates.READY, /索引已发布/)
  assert.match(knowledgeStates.READY, /需单独开启/)
})

test('K3 source cards retain bound document identity and safe locators only', async () => {
  const { publicEvent, publicCitation } = await import('../src/conversationTransport.js')
  const raw = { source_type: 'document', document_id: 'd', version_id: 'v', chunk_id: 'p', hash: 'h',
    title: '材料', quote: '原文摘录', synthetic: false, locator: { page: 2, paragraph: 1, path: '/private/raw' },
    text: 'entire document', file_key: 'private', lease_token: 'private' }
  const card = publicCitation(raw)
  assert.deepEqual(card.locator, { page: 2, paragraph: 1 })
  assert.equal(card.synthetic, false)
  const event = publicEvent({ type: 'knowledge_search_result', schema: 1, round: 1, status: 'verified_sources', source_refs: [raw], hidden_reasoning: 'private' })
  assert.equal(event.schema, 1)
  assert.deepEqual(event.source_refs, [card])
  assert.equal(JSON.stringify(event).includes('private'), false)
  assert.equal(JSON.stringify(event).includes('entire document'), false)
})


test('knowledge_answer retains bound source cards without exposing private knowledge state', () => {
  const result = publicEvent({ type: 'knowledge_answer', schema: 1, status: 'partial', content: '受控资料答复',
    citations: [{ source_type: 'document', document_id: 'd', version_id: 'v', chunk_id: 'c', hash: 'a'.repeat(64),
      title: '资料', quote: '连续原文', synthetic: false, locator: { paragraph: 1, file_key: 'private' }, text: 'private' }],
    knowledge_state: { reasoning: 'private' }, prompt: 'safe field', lease_token: 'private' })
  assert.equal(result.type, 'knowledge_answer')
  assert.equal(result.schema, 1)
  assert.deepEqual(result.citations[0].locator, { paragraph: 1 })
  assert.equal('knowledge_state' in result, false)
  assert.equal('prompt' in result, false)
  assert.equal('text' in result.citations[0], false)
  assert.equal(JSON.stringify(result).includes('private'), false)
})

test('an unresolved embedding call requires reconciliation before retry', async () => {
  const { knowledgeFailure } = await import('../src/knowledgeTransport.js')
  assert.match(knowledgeFailure({ safe_error_code: 'INDEX_USAGE_UNKNOWN' }), /核对用量/)
  assert.doesNotMatch(knowledgeFailure({ confirmed_at: 'now' }), /长句/)
})

test('review excludes foreign products, preserves uncertainty and sends only reviewed fields', async () => {
  const { reviewFields, previewMarkdown } = await import('../src/knowledgeTransport.js')
  const item = { version_id: 'doc', snapshot_hash: 'digest', metadata: { title: 'a.pdf', suggestions: [
    { field: 'product_refs', value: 'foreign', matched: false },
    { field: 'category', value: '灯具', matched: true },
  ] }, snapshot: { blocks: [{ text: '商品 | 期限\n台灯 | 7天', kind: 'table_row' }] } }
  const form = reviewFields(item)
  assert.equal(form.synthetic, null)
  assert.equal(form.products, '')
  assert.match(previewMarkdown(item.snapshot), /--- \| ---/)
  const api = createKnowledgeTransport(async (_, opts) => {
    const payload = JSON.parse(opts.body)
    assert.equal(payload.metadata.title, '人工改名')
    assert.equal(payload.metadata.synthetic, false)
    assert.equal(payload.metadata.category, '灯具')
    assert.equal(payload.snapshot_hash, 'digest')
    assert.equal('suggestions' in payload.metadata, false)
    return new Response('{}')
  })
  await api.confirm(item, undefined, knowledgeMetadata({ ...form, title:'人工改名', synthetic:false }, 'id'))
})

test('version controls send only the action and the revision observed on this version', async () => {
  const api=createKnowledgeTransport(async (path,options)=>{
    assert.equal(path,'/api/staff/knowledge/muchuan/versions/v-1/control')
    assert.equal(options.method,'POST')
    assert.deepEqual(JSON.parse(options.body),{action:'REINDEX',revision:4})
    return new Response('{}',{status:409})
  },'/api/staff/knowledge/muchuan')
  await assert.rejects(api.control({version_id:'v-1',control_revision:4,scope_id:'other'},'REINDEX'),
    error=>error.status===409)
})
